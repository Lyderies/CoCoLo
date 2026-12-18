"""U17f Stage E: continuation offsets, ordinary output and bounded dot carry."""
from pathlib import Path
import unittest

import tests.support  # noqa: F401
from test_framework import requirements
from codex_agents import result_scrubbing as rs
from tests.test_golive_results_accb import delta


@requirements('GL-CON-5', why_not_scenario='Production feed/finish with synthetic frames; no engine or persistence.')
class ContinuationAcceptanceTests(unittest.TestCase):
    def test_e1_auth_offset_resets_for_every_cut(self):
        for scheme in ('Bearer', 'Basic'):
            for cut in (None, *range(1, 21)):
                with self.subTest(scheme=scheme, cut=cut):
                    scrub = rs.ResultScrubber([], {})
                    first = scheme + ' ' + 'Z' * 16 + '.'
                    fragments = [first] if cut is None else [scheme + ' ' + 'Z' * cut, 'Z' * (20 - cut) + '.']
                    # First consumes the held dot and releases its carry; the
                    # next long and short frames must start at offset zero.
                    fragments += ['ZZZ', 'Z' * 13, 'ZZ', '!']
                    output = []
                    for fragment in fragments:
                        emitted = scrub.feed(delta(fragment))
                        for frame in emitted:
                            self.assertNotIn('Z', frame['delta']['text'], 'auth continuation token character emitted')
                        output += emitted
                    output += scrub.finish()
                    self.assertEqual('[removed]!', ''.join(f['delta']['text'] for f in output))
                    self.assertEqual(len(fragments), len(output))
                    self.assertFalse(scrub._auth_continuations)

    def test_e1_short_frame_after_carry_release_never_escapes(self):
        for scheme in ('Bearer', 'Basic'):
            with self.subTest(scheme=scheme):
                scrub = rs.ResultScrubber([], {})
                output = []
                for fragment in (scheme + ' ' + 'Z' * 16 + '.', 'ZZZ', 'ZZ', 'Z' * 13, '!'):
                    emitted = scrub.feed(delta(fragment))
                    for frame in emitted:
                        self.assertNotIn('Z', frame['delta']['text'])
                    output += emitted
                output += scrub.finish()
                self.assertEqual('[removed]!', ''.join(f['delta']['text'] for f in output))
                self.assertEqual(5, len(output))

    def test_e2_long_nonsecret_text_flows_before_finish(self):
        for char in ('a', 'A', 'q', 'Z'):
            with self.subTest(char=char):
                scrub = rs.ResultScrubber([], {})
                frame = {'x': char * 65527}
                self.assertEqual([frame], scrub.feed(frame), 'ordinary long text must reach producer backpressure')
                self.assertEqual([], scrub.finish())

    def test_e4_dot_carry_is_bounded_and_never_leaks_continuation(self):
        for ending in ('Z!', ' !', ''):
            with self.subTest(ending=ending):
                scrub = rs.ResultScrubber([], {})
                output = scrub.feed(delta('Bearer ' + 'Z' * 16))
                with self.assertRaisesRegex(ValueError, rs.REFUSAL):
                    for _ in range(128):
                        output += scrub.feed(delta('.'))
                        output += scrub.feed(delta('plain.', 1))
                    output += scrub.feed(delta(ending)) + scrub.finish()
                self.assertNotIn('Z', ''.join(f['delta']['text'] for f in output))
                self.assertFalse(scrub._shape_continuations)
                self.assertFalse(scrub._auth_continuations)
                with self.assertRaisesRegex(ValueError, rs.REFUSAL):
                    scrub.finish()

    def test_e5_absent_path_conservative_redaction_is_documented(self):
        scrub = rs.ResultScrubber([], {'ACCESS_TOKEN': 'abc'})
        self.assertEqual([delta('q')], scrub.feed(delta('q')))
        absent = {'type': 'content_block_delta', 'index': 0, 'delta': {'other': 'plain.'}}
        self.assertEqual([absent], scrub.feed(absent))
        self.assertEqual([delta('[removed].')], scrub.feed(delta('abc.')))
        self.assertEqual([], scrub.finish())
        audit = (Path(__file__).resolve().parents[3] / 'docs/requirements/s26/assertions-u17f.md').read_text()
        self.assertIn('E5 accepted conservative over-redaction', audit)
