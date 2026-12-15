"""Stage F: continuation accounting and explicit ambiguous-dot refusals."""
from pathlib import Path
import unittest

import tests.support  # noqa: F401
from test_framework import requirements
from codex_agents import result_scrubbing as rs
from tests.test_golive_results_accb import delta


@requirements('GL-CON-5', why_not_scenario='Production feed/finish with synthetic frames and instrumented continuation iteration; no engine.')
class ContinuationBudgetTests(unittest.TestCase):
    def test_f1_large_continuation_paths_share_aggregate_budget(self):
        for suffix in ('', '.'):
            with self.subTest(suffix=suffix):
                scrub = rs.ResultScrubber([], {})
                refused_at = None
                for index in range(40):
                    try:
                        path = str(index) + 'p' * 32768
                        scrub.feed({'type': 'content_block_delta', 'index': 0,
                                    'delta': {path: 'Bearer ' + 'Z' * 16 + suffix}})
                    except ValueError as exc:
                        self.assertEqual(rs.REFUSAL, str(exc))
                        refused_at = index
                        break
                self.assertIsNotNone(refused_at, 'continuation path budget never refused')
                self.assertLessEqual(refused_at, 20 if suffix else 32, 'held frames and continuation keys must share the budget')
                self.assertFalse(scrub._shape_continuations)
                self.assertFalse(scrub._auth_continuations)
                self.assertEqual(0, scrub._continuation_bytes)
                with self.assertRaisesRegex(ValueError, rs.REFUSAL):
                    scrub.feed(delta('ZZ'))

    def test_f1_short_paths_refuse_without_dropping_live_continuations(self):
        scrub = rs.ResultScrubber([], {})
        peak = 0
        with self.assertRaisesRegex(ValueError, rs.REFUSAL):
            for index in range(10000):
                frame = {'type': 'content_block_delta', 'index': 0,
                         'delta': {str(index): 'Bearer ' + 'Z' * 16}}
                emitted = scrub.feed(frame)
                self.assertNotIn('Z', str(emitted))
                self.assertEqual(index + 1, len(scrub._shape_continuations), 'live continuation discarded')
                peak = max(peak, len(scrub._shape_continuations))
        self.assertLess(peak, 10000)
        self.assertFalse(scrub._shape_continuations)

    def test_f1_feed_does_not_scan_released_continuation_history(self):
        class MeasuredDict(dict):
            visited = 0

            def __iter__(self):
                type(self).visited += len(self)
                return super().__iter__()

            def items(self):
                type(self).visited += len(self)
                return super().items()

            def keys(self):
                type(self).visited += len(self)
                return super().keys()

            def values(self):
                type(self).visited += len(self)
                return super().values()

        scrub = rs.ResultScrubber([], {})
        for index in range(200):
            scrub.feed(delta('Bearer ' + 'Z' * 16, index))
        measured = MeasuredDict({family: MeasuredDict(group)
                                 for family, group in scrub._continuation_groups.items()})
        scrub._continuation_groups = measured
        for _ in range(20):
            self.assertEqual([delta('plain.', 201)], scrub.feed(delta('plain.', 201)))
        self.assertLessEqual(measured.visited, 20, 'each feed scanned unrelated continuation history')
        # Revisit a live path: its token continuation must still be removed.
        self.assertEqual([delta('', 0)], scrub.feed(delta('ZZ', 0)))
        scrub.finish()
        self.assertEqual(0, scrub._continuation_bytes)

    def test_f1_continuation_charge_releases_at_every_boundary(self):
        for boundary in ('delimiter', 'item', 'message', 'block', 'turn', 'finish', 'refusal'):
            with self.subTest(boundary=boundary):
                scrub = rs.ResultScrubber([], {})
                if boundary == 'item':
                    frame = {'type': 'item.updated', 'item': {'id': 'one', 'text': 'Bearer ' + 'Z' * 16}}
                    stop = {'type': 'item.completed', 'item': {'id': 'one'}}
                elif boundary == 'message':
                    frame = {'type': 'message', 'message': {'id': 'one', 'text': 'Bearer ' + 'Z' * 16}}
                    stop = {'type': 'message_stop'}
                else:
                    frame = delta('Bearer ' + 'Z' * 16)
                    stop = {'type': 'content_block_stop', 'index': 0}
                scrub.feed(frame)
                self.assertGreater(getattr(scrub, '_continuation_bytes', 0), 0, 'continuation key is uncharged')
                if boundary == 'finish':
                    scrub.finish()
                elif boundary == 'refusal':
                    with self.assertRaisesRegex(ValueError, rs.REFUSAL):
                        scrub.feed([])
                else:
                    scrub.feed(delta('!') if boundary == 'delimiter' else
                               {'type': 'turn.completed'} if boundary == 'turn' else stop)
                self.assertEqual(0, scrub._continuation_bytes)
                self.assertFalse(scrub._shape_continuations)
                self.assertFalse(scrub._auth_continuations)

    def test_f2_dot_boundary_preserves_or_refuses(self):
        for scheme in ('Bearer', 'Basic'):
            for count in (15, 16, 17):
                for ending in ('!', ''):
                    with self.subTest(scheme=scheme, count=count, ending=ending):
                        scrub = rs.ResultScrubber([], {})
                        output = scrub.feed(delta(scheme + ' ' + 'Z' * 16))
                        def send():
                            for _ in range(count):
                                output.extend(scrub.feed(delta('.')))
                            if ending:
                                output.extend(scrub.feed(delta(ending)))
                            output.extend(scrub.finish())
                        if count >= rs.MAX_AUTH_DOTS:
                            with self.assertRaisesRegex(ValueError, rs.REFUSAL):
                                send()
                        else:
                            send()
                            self.assertEqual('[removed]' + '.' * count + ending,
                                             ''.join(f['delta']['text'] for f in output))

    def test_f3_pre_match_dot_hold_refuses_at_same_bound(self):
        for scheme in ('Bearer', 'Basic'):
            for prefix in ('', 'Z' * 15):
                with self.subTest(scheme=scheme, prefix=prefix):
                    scrub = rs.ResultScrubber([], {})
                    self.assertEqual([], scrub.feed(delta(scheme + ' ' + prefix)))
                    for _ in range(rs.MAX_AUTH_DOTS - 1):
                        self.assertEqual([], scrub.feed(delta('.')))
                    with self.assertRaisesRegex(ValueError, rs.REFUSAL):
                        scrub.feed(delta('.'))
                    with self.assertRaisesRegex(ValueError, rs.REFUSAL):
                        scrub.finish()

    def test_f4_stage_e_native_comparison_is_explicit(self):
        status = (Path(__file__).resolve().parents[3] / 'docs/requirements/s26/STATUS-u17f.md').read_text()
        self.assertTrue('Stage E native run: no test fails on U17f alone (the list was empty).' in status,
                        'Stage E native comparison outcome missing')
