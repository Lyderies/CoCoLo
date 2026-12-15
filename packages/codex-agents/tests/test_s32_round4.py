"""S32 final capped regressions: real file API, fake transports and fake clock."""
import json
import unittest
from unittest import mock

from test_framework import requirements
from tests import test_s32_round2 as fixtures


class QueryReplay(unittest.TestCase):
    __why_not_scenario__ = 'Disposable core records and fake sends isolate multipart recovery without sockets.'
    setUp = fixtures.Corrections.setUp
    runner = fixtures.Corrections.runner
    core = fixtures.Corrections.core
    client = fixtures.Corrections.client
    transport = fixtures.Corrections.transport

    def replay(self, size, restart):
        r, core = self.core()
        client = self.client(core)
        text = 'QUESTION-START ' + 'x' * (size - 28) + ' QUESTION-END'
        self.assertEqual(size, len(text.encode()))
        qid = client.call('query.ask', {'text': text, 'mode': 'forward'})['query_id']
        transport = self.transport(r)

        def delivery(runner, adapter):
            before = adapter.send.call_count
            fragments = []
            for _ in range(20):
                runner.session.idle = True
                self.assertTrue(runner.deliver_safe_point())
                block = adapter.send.call_args.args[0]
                entries = [json.loads(line) for line in block.splitlines()[1:]]
                self.assertEqual([qid], [row['id'] for row in entries])
                row = entries[0]
                fragments.append(row)
                if not row['truncated']:
                    break
                runner.session.last_text = 'fragment received'
                runner._answer_turn()
            else:
                self.fail('multipart query never completed')
            self.assertGreater(len(fragments), 1)
            self.assertEqual(text, ''.join(row['text'] for row in fragments),
                             'recovery must replay the whole query exactly once')
            offset = 0
            for row in fragments:
                self.assertEqual(offset, row.get('offset', 0))
                offset += len(row['text'].encode())
            self.assertEqual(len(fragments), adapter.send.call_count - before)
            runner.session.idle = True
            self.assertFalse(runner.deliver_safe_point(), 'live query must not be replayed')
            self.assertEqual(len(fragments), adapter.send.call_count - before)

        delivery(r, transport)
        if restart:
            r.save_state()
            r = self.runner()
            r.load_state()
            transport = self.transport(r)
        else:
            r.session.last_text = '   '
            r._answer_turn()
            self.assertEqual('delivered', client.call('queries.get', {'id': qid})['query']['state'])
        delivery(r, transport)
        r.session.last_text = 'complete answer'
        r._answer_turn()
        self.assertEqual('complete answer', client.call('queries.get', {'id': qid})['query']['reply'])
        r.session.idle = True
        self.assertFalse(r.deliver_safe_point(), 'answered query must not replay')

    @requirements('S32-R4-1')
    def test_320_byte_query_replays_after_refusal(self):
        self.replay(320, False)

    @requirements('S32-R4-1')
    def test_630_byte_query_replays_after_refusal(self):
        self.replay(630, False)

    @requirements('S32-R4-1')
    def test_320_byte_query_replays_after_restart(self):
        self.replay(320, True)

    @requirements('S32-R4-1')
    def test_630_byte_query_replays_after_restart(self):
        self.replay(630, True)


class PendingHandoff(unittest.TestCase):
    __why_not_scenario__ = 'A deterministic clock proves retry bounds and evaluation without real waits or services.'
    setUp = fixtures.Corrections.setUp
    runner = fixtures.Corrections.runner
    transport = fixtures.Corrections.transport

    @requirements('S32-R4-2')
    def test_false_handoff_backoff_is_bounded_and_evaluates_every_retry(self):
        r = self.runner()
        transport = self.transport(r)
        now, attempts, evaluations, cap_checks = [0.0], [], [], []
        r.mono = r.clock = lambda: now[0]
        r._pending_handoff = ('hard', self.project / 'handoff.md', 'sealed', {'provider': 'codex', 'model': 'next'})
        phase = r.state_dir / 'PHASE_DONE'
        phase.parent.mkdir(parents=True, exist_ok=True)
        phase.write_text('done')
        r.lifetime = mock.Mock()
        def handoff(*args):
            attempts.append(now[0])
            self.assertTrue(evaluations and now[0] == evaluations[-1], 'evaluate must run before each retry')
            self.assertTrue(r.phase_done, 'pending handoff must consume PHASE_DONE')
            return len(attempts) == 8
        r.lifetime.handoff.side_effect = handoff
        original_evaluate, original_trigger = r.evaluate, r.automatic_trigger
        def evaluate(*args, **kwargs):
            evaluations.append(now[0])
            return original_evaluate(*args, **kwargs)
        def trigger():
            cap_checks.append(now[0])
            return original_trigger()
        r.evaluate, r.automatic_trigger = evaluate, trigger
        def poll(timeout):
            now[0] = round(now[0] + timeout, 1)
            if now[0] >= 100:
                r.request_stop('fixture_timeout')
            return None
        transport.poll.side_effect = poll
        def finish(pending):
            r._pending_handoff = None
            r.request_stop('fixture_complete')
        with mock.patch.object(r, 'drain_inbox'), mock.patch.object(r, 'deliver_safe_point'), mock.patch.object(
                r, '_finish_handoff', side_effect=finish), mock.patch.object(r, 'start_next', return_value=False):
            r.loop()
        self.assertEqual([0, 1, 3, 7, 15, 31, 61, 91], attempts)
        self.assertTrue(set(attempts).issubset(cap_checks), 'retry evaluation must reach cap checks')
        self.assertFalse(phase.exists())
        self.assertEqual(0, r._lifetime_failures)
        self.assertIsNone(r._lifetime_retry_call)
        transport.send.assert_not_called()

    @requirements('S32-R4-2')
    def test_pending_handoff_still_evaluates_unreadable_usage_cap(self):
        r = self.runner()
        transport = self.transport(r)
        r._pending_handoff = ('hard', self.project / 'handoff.md', 'sealed', {})
        transport.blocked = {'reason': 'usage_unreadable'}
        self.assertFalse(r.evaluate())
        self.assertEqual('codex_unavailable', r._stop)
