"""Stage G: all applicable close families and retained left-context key charges."""
import unittest

import tests.support  # noqa: F401
from test_framework import requirements
from codex_agents import result_scrubbing as rs
from tests.test_golive_results_accb import delta


@requirements('GL-CON-5', why_not_scenario='Production feed/finish with synthetic mixed-identity frames and bounded context paths; no engine.')
class ClosingFamilyTests(unittest.TestCase):
    def check_item_event_with_message_identity(self, kind):
        for scheme in ('Bearer', 'Basic'):
            with self.subTest(scheme=scheme, kind=kind):
                scrub = rs.ResultScrubber([], {})
                # Both families can be open; the mixed event must close both.
                scrub.feed({'type': 'message', 'message': {'id': 'earlier', 'text': scheme + ' ' + 'Z' * 16}})
                first = {'type': 'item.updated', 'item': {'id': 'one', 'text': scheme + ' ' + 'Z' * 16}}
                self.assertEqual([{'type': 'item.updated', 'item': {'id': 'one', 'text': '[removed]'}}], scrub.feed(first))
                self.assertFalse(scrub._carry, 'the regression requires an already drained continuation')
                boundary = {'type': kind, 'message': {'id': 'next'}}
                self.assertEqual([boundary], scrub.feed(boundary))
                later = {'type': 'item.updated', 'item': {'id': 'one', 'text': 'HELLO!'}}
                self.assertEqual([later], scrub.feed(later), 'closed item continuation deleted ordinary text')
                self.assertEqual(0, scrub._continuation_bytes)
                self.assertFalse(scrub._continuation_groups)
                self.assertEqual([], scrub.finish())

    def test_g1_item_updated_with_message_id_closes_item_continuation(self):
        self.check_item_event_with_message_identity('item.updated')

    def test_g1_item_completed_with_message_id_closes_item_continuation(self):
        self.check_item_event_with_message_identity('item.completed')

    def test_g2_left_context_keys_share_aggregate_budget(self):
        scrub = rs.ResultScrubber([], {'ACCESS_TOKEN': 'abcdefghijk'})
        with self.assertRaisesRegex(ValueError, rs.REFUSAL):
            for index in range(40):
                frame = {'type': 'content_block_delta', 'index': index,
                         'delta': {str(index) + 'p' * 32768: 'q'}}
                self.assertEqual([frame], scrub.feed(frame))
        self.assertFalse(scrub._left_context)
        self.assertEqual(0, scrub._left_context_bytes)
        self.assertEqual(0, scrub._left_context_key_bytes)
        with self.assertRaisesRegex(ValueError, rs.REFUSAL):
            scrub.finish()

    def test_g2_context_key_charge_releases_without_accumulating(self):
        for boundary in ('delimiter', 'block', 'turn', 'finish', 'refusal'):
            with self.subTest(boundary=boundary):
                scrub = rs.ResultScrubber([], {'ACCESS_TOKEN': 'abcdefghijk'})
                self.assertEqual([delta('é')], scrub.feed(delta('é')))
                charge = getattr(scrub, '_left_context_key_bytes', 0)
                self.assertGreater(charge, 0, 'retained context key is uncharged')
                self.assertEqual([delta('q')], scrub.feed(delta('q')))
                self.assertEqual(charge, scrub._left_context_key_bytes, 'same key charged twice')
                if boundary == 'finish':
                    self.assertEqual([], scrub.finish())
                elif boundary == 'refusal':
                    with self.assertRaisesRegex(ValueError, rs.REFUSAL):
                        scrub.feed([])
                else:
                    frame = (delta('!') if boundary == 'delimiter' else
                             {'type': 'content_block_stop', 'index': 0} if boundary == 'block' else
                             {'type': 'turn.completed'})
                    self.assertEqual([frame], scrub.feed(frame))
                self.assertEqual(0, scrub._left_context_key_bytes)
                self.assertEqual(0, scrub._left_context_bytes)
                self.assertFalse(scrub._left_context)
