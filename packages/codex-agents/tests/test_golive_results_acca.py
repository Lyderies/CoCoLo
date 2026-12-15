"""U17f acceptance Stage A: carry correctness through the production feed API."""
import json
import unittest
from unittest import mock

import tests.support  # noqa: F401
from test_framework import requirements
from codex_agents import result_scrubbing as rs

TOKEN = 'isolated-acceptance-token+/with=padding'


@requirements('GL-CON-5', why_not_scenario='Real feed/finish pipeline with synthetic credentials and provider frames; no engine or persistence.')
class CarryAcceptanceTests(unittest.TestCase):
    def scrub(self):
        return rs.ResultScrubber([], {'ACCESS_TOKEN': TOKEN})

    def test_a1_list_strings_share_identity_and_path_carry(self):
        for field in ('content', 'text', 'delta', 'error'):
            with self.subTest(field=field):
                scrub = self.scrub()
                frames = [{'type': 'assistant', 'message': {'id': 'm', field: [part, 'safe']}}
                          for part in (TOKEN[:18], TOKEN[18:])]
                output = []
                for frame in frames:
                    output.extend(scrub.feed(frame))
                output.extend(scrub.finish())
                joined = ''.join(frame['message'][field][0] for frame in output)
                self.assertNotIn(TOKEN, joined, 'list string credential bypassed carry')
                self.assertEqual('[removed]', joined)
                self.assertEqual(['safe', 'safe'], [f['message'][field][1] for f in output])
                self.assertEqual(['m', 'm'], [f['message']['id'] for f in output])

    def test_a2_terminal_strings_close_truncated_prefixes(self):
        for kind in ('result', 'turn.completed', 'turn/completed'):
            for cut in range(8, len(TOKEN)):
                with self.subTest(kind=kind, cut=cut):
                    scrub = self.scrub()
                    field = 'method' if '/' in kind else 'type'
                    output = scrub.feed({field: kind, 'result': TOKEN[:cut],
                                         'content': [TOKEN[:cut]], 'usage': {'input_tokens': 7}})
                    self.assertNotIn(TOKEN[:cut], json.dumps(output), 'terminal prefix released')
                    self.assertEqual([{field: kind, 'result': '[removed]', 'content': ['[removed]'],
                                       'usage': {'input_tokens': 7}}], output)
                    self.assertEqual([], scrub.finish())

    def test_a3_message_stop_delivers_before_finish(self):
        scrub = self.scrub()
        frame = {'type': 'assistant', 'message': {'id': 'm', 'content': TOKEN[:18]}}
        later = {'type': 'ping', 'text': 'plain.'}
        self.assertEqual([], scrub.feed(frame))
        self.assertEqual([], scrub.feed(later))
        stop = {'type': 'message_stop'}
        self.assertEqual([{'type': 'assistant', 'message': {'id': 'm', 'content': '[removed]'}},
                          later, stop], scrub.feed(stop), 'message_stop left earlier frames held')
        self.assertEqual([], scrub.finish())

    def test_a3_new_message_closes_previous_message(self):
        scrub = self.scrub()
        self.assertEqual([], scrub.feed({'type': 'assistant', 'message': {'id': 'old', 'text': TOKEN[:18]}}))
        frame = {'type': 'assistant', 'message': {'id': 'new', 'text': 'plain.'}}
        self.assertEqual([{'type': 'assistant', 'message': {'id': 'old', 'text': '[removed]'}}, frame],
                         scrub.feed(frame), 'new message did not close old message')
        self.assertEqual([], scrub.finish())

    def test_a3_exec_completion_and_different_item_deliver_before_finish(self):
        for item_id in ('old', 'new'):
            with self.subTest(item_id=item_id):
                scrub = self.scrub()
                frame = {'type': 'item.updated', 'item': {'id': 'old', 'text': TOKEN[:18]}}
                self.assertEqual([], scrub.feed(frame))
                end = {'type': 'item.completed', 'item': {'id': item_id, 'text': 'safe'}}
                self.assertEqual([{'type': 'item.updated', 'item': {'id': 'old', 'text': '[removed]'}}, end],
                                 scrub.feed(end), 'exec item boundary left earlier output held')
                self.assertEqual([], scrub.finish())

    def test_a3_content_block_stop_delivers_only_its_block(self):
        scrub = self.scrub()
        for index in (0, 1):
            self.assertEqual([], scrub.feed({'type': 'content_block_delta', 'index': index,
                                             'delta': {'text': TOKEN[:18]}}))
        stop0 = {'type': 'content_block_stop', 'index': 0}
        self.assertEqual([{'type': 'content_block_delta', 'index': 0, 'delta': {'text': '[removed]'}}],
                         scrub.feed(stop0))
        stop1 = {'type': 'content_block_stop', 'index': 1}
        self.assertEqual([{'type': 'content_block_delta', 'index': 1, 'delta': {'text': '[removed]'}},
                          stop0, stop1], scrub.feed(stop1))
        self.assertEqual([], scrub.finish())

    def test_a4_pending_serialization_work_is_linear(self):
        scrub = self.scrub()
        frames = [{'type': 'assistant', 'message': {'id': 'm', 'text': TOKEN[:18]}}]
        frames += [{'type': 'ping', 'text': 'z' * 1024} for _ in range(64)]
        baseline = sum(len(json.dumps(frame).encode()) for frame in frames)
        serialized = 0
        dumps = json.dumps
        def measured(value, *args, **kwargs):
            nonlocal serialized
            result = dumps(value, *args, **kwargs)
            serialized += len(result.encode())
            return result
        with mock.patch.object(rs.json, 'dumps', side_effect=measured):
            for frame in frames:
                self.assertEqual([], scrub.feed(frame))
        self.assertLess(serialized, baseline * 8, 'held queue is serialized again for each frame')
        output = scrub.feed({'type': 'result'})
        self.assertEqual(len(frames) + 1, len(output))
        self.assertEqual(frames[1:], output[1:-1])
        self.assertEqual([], scrub.finish())

    def test_a4_pending_aggregate_bound_and_release(self):
        scrub = self.scrub()
        held = {'type': 'assistant', 'message': {'id': 'm', 'text': TOKEN[:18]}}
        large = {'type': 'ping', 'text': 'z' * 550000}
        self.assertLess(len(json.dumps(large).encode()), rs.MAX_INSPECTION_BYTES)
        self.assertEqual([], scrub.feed(held))
        self.assertEqual([], scrub.feed(large))
        with self.assertRaisesRegex(ValueError, rs.REFUSAL):
            scrub.feed(large)
        with self.assertRaises(ValueError):
            scrub.finish()
        fresh = self.scrub()
        for _ in range(3):
            self.assertEqual([large], fresh.feed(large), 'released bytes still charged to queue')
        self.assertEqual([], fresh.finish())
