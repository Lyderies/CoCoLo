"""U15 Stage A: serialized Claude answers and terminal protocol refusals."""
import json
from types import SimpleNamespace
import unittest
from unittest import mock

import tests.support  # noqa: F401
from test_framework import requirements
from tests import test_golive_accounting as fixture


@requirements('GL-STORE-7', why_not_scenario='Disposable runner records and serialized fake contained frames; no provider, sockets or activation.')
class AcceptanceTests(unittest.TestCase):
    setUp = fixture.AccountingTests.setUp
    adapter = fixture.AccountingTests.adapter
    wire_result = fixture.AccountingTests.wire_result

    def wire(self, value):
        try:
            self.a.events.offer(json.dumps(value), self.a._abandon)
        except ValueError as error:
            self.fail('valid bounded result was refused by the wire reader: ' + str(error))
        return self.a.poll(0)

    def result(self, answer):
        output = {'cocolo_request_id': self.a._claude_request_id, 'answer': answer}
        return {'type': 'result', 'session_id': self.a.claude_session_id,
                'subtype': 'success', 'structured_output': output, 'result': json.dumps(output)}

    def observe(self):
        self.r.core.message = mock.Mock()
        self.r.display.on_text = mock.Mock()
        self.r.sync_records = mock.Mock()

    @requirements('GL-U15-A1')
    def test_structured_ordinary_long_and_tool_answers_record_and_display_once(self):
        for answer, tool, copy in [('ordinary answer', False, False), ('ordinary copy', False, True),
                                   ('x' * 60000, False, False), ('tool answer', True, True)]:
            with self.subTest(length=len(answer), tool=tool, copy=copy):
                self.a = self.adapter()
                self.r.session.adapter = self.a
                self.observe()
                self.a.send('answer')
                blocks = [{'type': 'text', 'text': answer}]
                if tool:
                    blocks.insert(0, {'type': 'tool_use', 'id': 'tool-a', 'name': 'Read', 'input': {}})
                # Even a copy with a different assistant message ID must not duplicate the result.
                if copy:
                    self.r.feed(self.wire({'type': 'assistant', 'session_id': self.a.claude_session_id,
                        'message': {'id': 'copy', 'content': blocks}}))
                def completed(**kwargs):
                    self.assertEqual(answer, self.r.session.last_text)
                    self.r.core.message.assert_called_once_with('orchestrator', answer)
                    self.r.display.on_text.assert_called_once_with(answer)
                self.r.sync_records.side_effect = completed
                event = self.wire(self.result(answer))
                self.r.feed(event)
                self.r.feed(event)
                self.r.sync_records.assert_called_once_with(answered=True, failed=False)

    @requirements('GL-U15-A2')
    def test_invalid_terminal_schema_refuses_records_failure_and_fences_queue(self):
        for case in ('missing', 'null', 'number', 'list', 'extra', 'no-output', 'null-output',
                     'empty-output', 'error', 'no-id', 'null-id', 'no-session-error'):
            with self.subTest(case=case):
                self.a = self.adapter()
                self.r.session.adapter = self.a
                self.observe()
                self.a.send('A')
                self.a.send('B')
                value = self.result('answer')
                output = value['structured_output']
                if case == 'missing':
                    del output['answer']
                elif case in ('null', 'number', 'list'):
                    output['answer'] = {'null': None, 'number': 3, 'list': []}[case]
                elif case == 'extra':
                    output['extra'] = 'not in schema'
                elif case in ('null-output', 'empty-output'):
                    value['structured_output'] = None if case == 'null-output' else {}
                elif case in ('no-output', 'error', 'no-session-error'):
                    del value['structured_output']
                    if case != 'no-output':
                        value.update(is_error=True, subtype='error_during_execution')
                    if case == 'no-session-error':
                        del value['session_id']
                elif case == 'no-id':
                    del output['cocolo_request_id']
                else:
                    output['cocolo_request_id'] = None
                value['total_cost_usd'] = 900
                event = self.wire(value)
                self.assertIsNotNone(event, 'unusable terminal silently left request in flight')
                self.assertTrue(event.get('is_error'), 'malformed answer acquired a success receipt')
                self.assertIn('protocol refusal', event.get('error', '').lower())
                self.r.feed(event)
                self.r.feed(event)
                self.r.sync_records.assert_called_once_with(answered=True, failed=True)
                self.assertIn('protocol refusal', self.r.display.on_text.call_args.args[0].lower())
                self.assertEqual(0, self.r.daily_cost, 'uncorrelated terminal acquired usage authority')
                self.assertFalse(self.a._inflight)
                self.assertEqual('transport_lost', self.a.end_reason)
                self.a.pump()
                self.assertEqual(1, self.a._write.call_count)
                self.assertEqual(['B'], self.a.unsent())

    @requirements('GL-U15-F1', 'GL-U15-C2')
    def test_valid_terminal_without_session_refuses_records_failure_and_fences_queue(self):
        for session in ('missing', None):
            with self.subTest(session=session):
                self.a = self.adapter()
                self.r.session.adapter = self.a
                self.observe()
                self.a.send('A')
                self.a.send('B')
                value = self.result('valid answer')
                if session == 'missing':
                    del value['session_id']
                else:
                    value['session_id'] = session
                value['total_cost_usd'] = 900
                event = self.wire(value)
                self.assertIsNotNone(event, 'missing session silently left request in flight')
                self.assertTrue(event.get('is_error'))
                self.assertIn('protocol refusal', event.get('error', '').lower())
                self.assertIn('session_id', event['error'])
                self.r.feed(event)
                self.r.feed(event)
                self.r.sync_records.assert_called_once_with(answered=True, failed=True)
                self.r.display.on_text.assert_called_once_with(event['error'])
                self.assertEqual(0, self.r.daily_cost)
                self.assertFalse(self.a._inflight)
                self.assertEqual('transport_lost', self.a.end_reason)
                self.a.pump()
                self.assertEqual(1, self.a._write.call_count)
                self.assertEqual(['B'], self.a.unsent())

    @requirements('GL-U15-A2', 'GL-U15-A4')
    def test_identified_stale_terminal_and_late_assistant_cannot_affect_next_request(self):
        self.a.send('A')
        old = self.result('A answer')
        self.r.feed(self.wire(old))
        self.a.send('B')
        self.observe()
        self.r.open_child_exchange('project-a', 'session-a', 'child-a')
        self.r._refuse_child_exchange = mock.Mock()
        stale_text = json.dumps({'type': 'child_exchange', 'data': '{}'})
        self.r.feed(self.wire({'type': 'assistant', 'session_id': self.a.claude_session_id,
            'message': {'id': 'late-A', 'content': [{'type': 'text', 'text': stale_text}]}}))
        self.r.core.message.assert_not_called()
        self.r.display.on_text.assert_not_called()
        self.r._refuse_child_exchange.assert_not_called()
        del old['structured_output']['answer']  # identified stale malformed frames remain harmless
        self.assertIsNone(self.wire(old))
        self.assertTrue(self.a._inflight)
        self.r.feed(self.wire(self.result('B answer')))
        self.r.core.message.assert_called_once_with('orchestrator', 'B answer')
        self.r.display.on_text.assert_called_once_with('B answer')

    @requirements('GL-U15-A3')
    def test_answer_utf8_limit_under_at_over_and_escaped_duplicate(self):
        for answer in ('x' * 65535, 'x' * 65536, '\x00' * 65536, 'é' * 32768, 'x' * 65537, 'é' * 32769):
            with self.subTest(bytes=len(answer.encode())):
                self.a = self.adapter()
                self.r.session.adapter = self.a
                self.observe()
                self.a.send('A')
                event = self.wire(self.result(answer))
                self.assertIsNotNone(event)
                self.r.feed(event)
                if len(answer.encode()) <= 65536:
                    self.r.display.on_text.assert_called_once_with(answer)
                    self.r.sync_records.assert_called_once_with(answered=True, failed=False)
                else:
                    self.assertTrue(event.get('is_error'))
                    self.assertIn('65536 UTF-8 bytes', event['error'])
                    self.r.sync_records.assert_called_once_with(answered=True, failed=True)

    @requirements('GL-U15-A3')
    def test_result_frame_limit_refuses_and_reader_uses_provider_bound(self):
        from tests import test_golive_transport
        for provider, bound in (('claude', 1048576), ('codex', 65536)):
            case = test_golive_transport.TransportTests()
            case.setUp()
            try:
                case.start(provider)
                self.assertEqual(bound, case.factory.call_args.kwargs['line_limit'])
                self.assertEqual('{"type":"_event_too_large"}\n', case.factory.call_args.kwargs['overflow_line'])
            finally:
                case.doCleanups()
        case = test_golive_transport.TransportTests()
        case.setUp()
        self.addCleanup(case.doCleanups)
        from codex_agents.adapters.contained_transport import ContainedTransport
        import time
        self.a = ContainedTransport({}, launcher=case.launcher,
            bridge_run_id=test_golive_transport.BRIDGE, session_id='usage-reader', provider='claude',
            deadline_ns=time.monotonic_ns() + 300_000_000_000, networked=False)
        self.a.reserve_writer()
        self.addCleanup(self.a.release_writer)
        self.a.proc = mock.Mock()
        self.a.proc.poll.return_value = None
        self.a._check_end = lambda: None
        self.a._write = mock.Mock()
        self.a._effort = 'high'
        self.r.session.adapter = self.a
        self.a.send('A')
        self.observe()
        # Reader receives the same bounded over-limit sentinel produced by ProcGroup.
        raw = json.dumps(self.result('x'))
        self.a.proc.stdout = iter([raw[:-1] + ', "padding": "' + 'x' * (1024 * 1024) + '"}'])
        self.a._read()
        event = self.a.poll(0)
        self.assertIsNotNone(event)
        self.r.feed(event)
        self.r.sync_records.assert_called_once_with(answered=True, failed=True)
        self.assertIn('1048576', self.r.display.on_text.call_args.args[0] if self.r.display.on_text.called else '',
                      'frame refusal must name its byte limit')

    @requirements('GL-U15-A3')
    def test_low_level_oversized_line_emits_one_bounded_marker(self):
        from codex_agents import runner_proc
        for chunks in ((b'x' * 65 + b'\n', b'ok\n', b''),
                       (b'x' * 65, b'ignored\nok\n', b'')):
            with self.subTest(chunks=len(chunks[0])):
                group = SimpleNamespace(_p=SimpleNamespace(stdout=mock.Mock()),
                                        _abandon=mock.Mock(is_set=lambda: False))
                lines = runner_proc._Lines(group, 0, line_limit=64)
                lines.overflow_line = '{"type":"_event_too_large"}\n'
                with mock.patch.object(runner_proc.select, 'poll') as poll, \
                        mock.patch.object(runner_proc.os, 'read', side_effect=chunks):
                    poll.return_value.poll.return_value = [(1, 1)]
                    self.assertEqual([lines.overflow_line, 'ok\n'], list(lines),
                                     'low-level reader silently discarded an unusable terminal')
