"""U17f Stage D: incremental auth redaction and released-path accounting."""
import json
import unittest
from unittest import mock
from pathlib import Path

import tests.support  # noqa: F401
from test_framework import requirements
from codex_agents import result_scrubbing as rs
from tests.test_golive_results_accb import delta


@requirements('GL-CON-5', why_not_scenario='Production feed/finish with synthetic frames; instrument inspected characters, no engine or persistence.')
class IncrementalAcceptanceTests(unittest.TestCase):
    def auth_run(self, length, scheme):
        scrub = rs.ResultScrubber([], {})
        work = 0
        tail = scrub._tail
        def measured(text, *args):
            nonlocal work
            work += len(text)
            return tail(text, *args)
        output, early = [], []
        with mock.patch.object(scrub, '_tail', side_effect=measured):
            def feed(frame):
                emitted = scrub.feed(frame)
                for result in emitted:
                    if result['index'] == 0:
                        self.assertNotIn('Z', result['delta']['text'], 'token character emitted before finish')
                return emitted
            output += feed(delta(scheme + ' '))
            for offset in range(0, length, 32):
                output += feed(delta('Z' * 32))
                other = delta('plain.', 1)
                emitted = feed(other)
                early.append(other in emitted)
                output += emitted
            output += feed(delta('.'))
            output += scrub.finish()
        self.assertEqual('[removed].', ''.join(f['delta']['text'] for f in output if f['index'] == 0))
        self.assertEqual(2 * (length // 32) + 2, len(output))
        return work, early

    def test_d2_long_auth_does_not_stall_other_identity(self):
        for scheme in ('Bearer', 'Basic'):
            with self.subTest(scheme=scheme):
                _, early = self.auth_run(4096, scheme)
                self.assertTrue(all(early), 'auth token blocked interleaved frames until finish')

    def test_d2_auth_rescanned_characters_are_linear(self):
        small, _ = self.auth_run(4096, 'Bearer')
        large, _ = self.auth_run(8192, 'Bearer')
        self.assertLessEqual(large, small * 2.1, (small, large))

    def test_d2_dots_are_only_held_until_their_boundary(self):
        for ending, expected in (('Q!', '[removed]!'), (' !', '[removed]... !'), ('', '[removed]...')):
            with self.subTest(ending=ending):
                scrub = rs.ResultScrubber([], {})
                output = scrub.feed(delta('Bearer ' + 'Z' * 16))
                self.assertEqual([delta('[removed]')], output)
                output += scrub.feed(delta('...'))
                output += scrub.feed(delta(ending)) + scrub.finish()
                self.assertEqual(expected, ''.join(f['delta']['text'] for f in output))

    def test_d3_distinct_released_paths_keep_context_and_work_bounded(self):
        scrub = rs.ResultScrubber([], {'ACCESS_TOKEN': 'abcdefghijk'})
        dumps = json.dumps
        serialized, peak_context, peak_work = 0, 0, 0
        def measured(value, *args, **kwargs):
            nonlocal serialized
            result = dumps(value, *args, **kwargs)
            serialized += len(result.encode())
            return result
        with mock.patch.object(rs.json, 'dumps', new=measured):
            for index in range(5000):
                path = 'field_' + str(index) + '_' + 'p' * 240
                frame = {'type': 'content_block_delta', 'index': 0, 'delta': {path: 'q'}}
                before = serialized
                try:
                    output = scrub.feed(frame)
                except ValueError:
                    self.fail(f'released path history refused frame {index}')
                self.assertEqual([frame], output)
                peak_context = max(peak_context, len(scrub._left_context))
                peak_work = max(peak_work, serialized - before)
            # The last active path still supplies B1 whole-token left context.
            frame['delta'][path] = 'abcdefghijk.'
            self.assertEqual([frame], scrub.feed(frame))
        self.assertLessEqual(peak_context, 1, 'released paths retained left-context keys')
        self.assertLess(peak_work, 4096, 'per-feed serialization grew with path history')
        self.assertEqual(0, scrub._left_context_bytes)
        self.assertEqual([], scrub.finish())


    def test_d5_fix2_actual_stat_is_recorded(self):
        status = (Path(__file__).resolve().parents[3] / 'docs/requirements/s26/STATUS-u17f.md').read_text()
        marker = '### D5 actual fix-2 commit stat'
        self.assertIn(marker, status, 'actual git show --stat list missing')
        stat = status.split(marker, 1)[1]
        for name in ('assertions-u17f.md', 'adapters/contained_transport.py', 'codex_agents/bridge.py',
                     'codex_agents/container_launch.py', 'codex_agents/owned_execution.py',
                     'codex_agents/result_scrubbing.py', 'tests/lifetime_caps.json',
                     'tests/test_golive_results_fix1.py', 'tests/test_golive_results_fix2.py',
                     'scripts/test-layers.json', 'scripts/test-requirements.json', 'scripts/test-stages.json',
                     'scripts/test-timings.json', 'tests/requirements/s26-golive-u17f.json',
                     '14 files changed, 535 insertions(+), 71 deletions(-)'):
            self.assertIn(name, stat)

    def test_d3_utf8_context_counts_actual_bytes_and_releases(self):
        scrub = rs.ResultScrubber([], {'ACCESS_TOKEN': 'abcdefghijk'})
        self.assertEqual([delta('é')], scrub.feed(delta('é')))
        self.assertEqual(2, scrub._left_context_bytes)
        self.assertEqual([delta('abcdefghijk.')], scrub.feed(delta('abcdefghijk.')))
        self.assertEqual(0, scrub._left_context_bytes)
        self.assertEqual({}, scrub._left_context)
        self.assertEqual([], scrub.finish())

    def test_d3_context_and_pending_bytes_share_existing_bound(self):
        frame = delta('é')
        budget = len(json.dumps(frame, ensure_ascii=False).encode()) + 2
        with mock.patch.object(rs, 'MAX_INSPECTION_BYTES', budget):
            self.assertEqual([frame], rs.ResultScrubber([], {}).feed(frame))
            scrub = rs.ResultScrubber([], {'ACCESS_TOKEN': 'abcdefghijk'})
            with self.assertRaisesRegex(ValueError, rs.REFUSAL):
                scrub.feed(frame)
            self.assertEqual(0, scrub._left_context_bytes)
            with self.assertRaisesRegex(ValueError, rs.REFUSAL):
                scrub.finish()
