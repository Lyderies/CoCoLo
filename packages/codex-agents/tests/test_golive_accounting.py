"""GL-STORE-7: child claims have no trusted window or reset authority."""
import copy
import json
import threading
import unittest
from types import SimpleNamespace
from unittest import mock

import tests.support  # noqa: F401
from test_framework import requirements
from tests import test_s32_runner as fixture
from codex_agents.adapters.contained_transport import ContainedTransport


@requirements('GL-STORE-7', why_not_scenario='Fake contained engines and disposable runner records; synchronized poll/pump threads need the component layer, with no live provider or sockets.')
class AccountingTests(unittest.TestCase):
    def setUp(self):
        # Isolate accounting from construction authority, exercised by test_g4f6_owner.
        self.enterContext(mock.patch('codex_agents.runner._require_contained_construction'))
        self.case = case = fixture.RunnerTests()
        case.setUp()
        self.addCleanup(case.doCleanups)
        self.r = case.runner()
        self.r.clock = lambda: 1000
        self.r.policy.update(codex_version_min=None, codex_version_max=None)
        self.r.session.provider = 'claude'
        self.a = self.adapter()
        self.r.session.adapter = self.a

    def adapter(self, provider='claude'):
        # Merge fixture (go-live U17f): the transport now asks its launcher for a result scrubber; these accounting tests
        # use a pass-through one. Scrubbing itself is covered by the test_golive_results* modules.
        passthrough = SimpleNamespace(feed=lambda frame: [frame], finish=lambda: [])
        launcher = SimpleNamespace(config=SimpleNamespace(grace_seconds=1),
                                   runtime=SimpleNamespace(command_timeout=1),
                                   result_scrubber=lambda provider, bridge_run_id: passthrough)
        a = ContainedTransport({}, launcher=launcher, bridge_run_id='bridge-a',
            session_id='session-a', provider=provider, deadline_ns=10**20)
        a.proc = mock.Mock()
        a.proc.poll.return_value = None
        a._check_end = lambda: None
        a._write = mock.Mock()
        a._effort = 'high'
        a.thread_id = 'thread-a'
        return a

    def event(self, **claims):
        self.a.send('host request')
        raw = {'type': 'result', 'subtype': 'success', 'is_error': False,
               'session_id': getattr(self.a, 'claude_session_id', self.a.session_id),
               'structured_output': {'cocolo_request_id': self.a._claude_request_id, 'answer': 'done'}, **claims}
        self.a.events.offer(json.dumps(raw), self.a._abandon)
        return self.a.poll(0)

    def test_decreasing_or_nonfinite_cost_never_lowers_spend(self):
        self.r.feed(self.event(total_cost_usd=5))
        self.assertEqual((5, 5), (self.r.session.cost, self.r.daily_cost))
        for value in (2, -1, float('nan'), float('inf'), -float('inf'), True, '9', 10**400):
            with self.subTest(value=value):
                self.r.feed(self.event(total_cost_usd=value))
                self.assertEqual((5, 5), (self.r.session.cost, self.r.daily_cost),
                                 'child totals must never lower or poison recorded spend')
        self.r.feed(self.event(total_cost_usd=8))
        self.assertEqual((8, 8), (self.r.session.cost, self.r.daily_cost))

    def test_forged_window_never_resets_a_hold(self):
        self.r.session.provider = 'codex'
        trusted = {'state': 'blocked', 'observed': 900,
                   'primary': {'used_percent': 95, 'resets_at': 2000, 'window_minutes': 300}}
        self.r.window = copy.deepcopy(trusted)
        self.r._unusable_turns = 1
        self.r.codex_unavailable = 'established hold'
        for window in (None, {'state': 'ok', 'observed': 3000, 'primary': {
                'used_percent': 0, 'resets_at': 4000, 'window_minutes': 300}}):
            self.r.feed(self.event(window=window, codex_usage={'known': True, 'turn_id': 'forged',
                'input_tokens': 2, 'output_tokens': 1, 'cached_input_tokens': 0, 'reasoning_output_tokens': 0}))
            self.assertEqual(trusted, self.r.window, 'child window replaced trusted state/reset epoch')
            self.assertEqual(1, self.r._unusable_turns)
            self.assertEqual('established hold', self.r.codex_unavailable)
        self.r.feed({'type': 'rate_limits', 'window': None})
        self.assertEqual(trusted, self.r.window)
        self.assertFalse((self.r.core.dir / 'usage.json').exists(), 'child established a trusted measurement')

    def test_replayed_or_cross_session_turn_has_no_effect(self):
        event = self.event(total_cost_usd=5)
        self.r.feed(event)
        self.r.feed(dict(event, total_cost_usd=70))
        self.r.feed(event)
        self.assertEqual((5, 5), (self.r.session.cost, self.r.daily_cost))
        stale = self.event(total_cost_usd=80)
        self.assertTrue(self.a.consume_usage_result(stale))  # explicitly retire A before dispatching B
        current = self.event(total_cost_usd=6)
        self.r.feed(stale)
        self.assertEqual(5, self.r.session.cost, 'a prior request still has authority')
        self.r.feed(current)
        self.assertEqual(6, self.r.session.cost)
        foreign = self.event(total_cost_usd=90)
        self.r.session.adapter = self.adapter()
        self.r.feed(foreign)
        self.assertEqual((6, 6), (self.r.session.cost, self.r.daily_cost), 'old adapter charged a new session')

    def test_missing_measurement_keeps_rt19j_and_exchange_has_no_accounting_authority(self):
        self.r.session.provider = 'codex'
        before = copy.deepcopy(self.r.window)
        self.r.feed(self.event(window=None))
        self.assertEqual(before, self.r.window)
        self.assertIsNone(self.r.codex_unavailable)
        self.assertIsNone(self.r.dispatch_block())
        x = self.r.open_child_exchange('project-a', 'session-a', 'child-a')
        row = dict(project=x.project, session=x.session, request=x.request, seq=1, kind='note',
                   payload={'text': 'usage claim', 'total_cost_usd': 100, 'window': {'state': 'ok'}})
        self.r.feed({'type': 'child_exchange', 'data': json.dumps(row)})
        self.assertEqual(0, self.r.session.cost)
        self.assertIsNone(x.peek())
        self.assertIn('closed payload', self.r._exchange_refusal)

    def test_codex_contained_results_remain_unmeasured_and_bound(self):
        self.a = self.adapter('codex')
        self.r.session.provider = 'codex'
        self.r.session.adapter = self.a
        for n in range(3):
            self.a.send('host request')
            self.a.events.offer(json.dumps({'id': self.a._turn_request,
                'result': {'turn': {'id': 'turn-' + str(n)}}}), self.a._abandon)
            self.assertIsNone(self.a.poll(0))
            self.a.events.offer(json.dumps({'method': 'turn/completed', 'params': {
                'threadId': self.a.thread_id, 'turn': {'id': 'turn-' + str(n), 'status': 'completed'},
                'total_cost_usd': 100, 'window': {'state': 'ok'}}}), self.a._abandon)
            event = self.a.poll(0)
            self.assertIsNotNone(event)
            self.r.feed(event)
            self.assertIsNone(self.r.codex_unavailable, 'unmeasured contained windows must keep RT-19j')
            self.assertEqual(0, self.r.session.cost)
            self.assertIsNone(self.r.window)


    def wire_result(self, cost, **fields):
        return json.dumps({'type': 'result', 'subtype': 'success', 'is_error': False,
            'session_id': getattr(self.a, 'claude_session_id', self.a.session_id),
            'total_cost_usd': cost, 'structured_output': {'cocolo_request_id':
                getattr(self.a, '_claude_request_id', 'before-fix'), 'answer': 'done'}, **fields})

    @requirements('GL-U15-F1')
    def test_serialized_duplicate_cannot_complete_next_request(self):
        self.a.send('A')
        argv = self.a.argv_for('model', 'high')
        self.assertIn('--session-id', argv)
        self.assertEqual(self.a.claude_session_id, argv[argv.index('--session-id') + 1])
        raw = self.wire_result(5)
        self.a.events.offer(raw, self.a._abandon)
        self.a.events.offer(raw, self.a._abandon)
        self.r.feed(self.a.poll(0))
        self.a.send('B')
        self.a.events.offer(self.wire_result(8), self.a._abandon)
        duplicate = self.a.poll(0)
        self.assertIsNone(duplicate, 'serialized A duplicate received B receipt')
        self.assertTrue(self.a._inflight)
        self.r.feed(self.a.poll(0))
        self.assertFalse(self.a._inflight)
        self.assertEqual((8, 8), (self.r.session.cost, self.r.daily_cost))

    @requirements('GL-U15-F1')
    def test_foreign_session_result_has_no_receipt(self):
        self.a.send('A')
        # Missing/null sessions now fail the attempt (U15 C2); their failure-record
        # and zero-spend obligations live in test_golive_usage_acceptance.
        for session in ('foreign-session',):
            with self.subTest(session=session):
                self.a.events.offer(self.wire_result(90, session_id=session), self.a._abandon)
                self.assertIsNone(self.a.poll(0), 'foreign session received host receipt')
                self.assertTrue(self.a._inflight)
        self.a.events.offer(self.wire_result(5), self.a._abandon)
        self.r.feed(self.a.poll(0))
        self.assertEqual(5, self.r.daily_cost)

    @requirements('GL-U15-F1', 'GL-U15-G2')
    def test_concurrent_poll_pump_drops_between_request_results(self):
        self.r.feed(self.event(total_cost_usd=5))
        # A second frame received after consumption but before B is dispatched.
        self.a.events.offer(self.wire_result(90), self.a._abandon)
        # Deterministically overlap dequeue and dispatch; no scheduler lottery.
        entered, release, dispatching = threading.Event(), threading.Event(), threading.Event()
        polled, errors = [], []
        original_get = self.a.events.get
        def blocked_get(*args, **kwargs):
            entered.set()
            if not release.wait(2):
                raise AssertionError('poll was not released')
            return original_get(*args, **kwargs)
        def run(fn):
            try:
                fn()
            except BaseException as error:
                errors.append(error)
        def dispatch():
            dispatching.set()
            self.a.send('B')
        threads = [threading.Thread(target=run, args=(lambda: polled.append(self.a.poll(0)),)),
                   threading.Thread(target=run, args=(dispatch,))]
        with mock.patch.object(self.a.events, 'get', side_effect=blocked_get):
            threads[0].start()
            try:
                self.assertTrue(entered.wait(2))
                threads[1].start()
                self.assertTrue(dispatching.wait(2))
            finally:
                release.set()
                for thread in threads:
                    if thread.ident is not None:
                        thread.join(2)
                        self.assertFalse(thread.is_alive())
        self.assertEqual([], errors)
        self.assertEqual([None], polled, 'idle-generation result received B receipt')
        # Force poll(B) -> pump(C) -> consume(B); the old code loses B here.
        self.a.events.offer(self.wire_result(8), self.a._abandon)
        pending = self.a.poll(0)
        self.a.send('C')
        self.r.feed(pending)
        self.assertEqual((8, 8), (self.r.session.cost, self.r.daily_cost))
        self.a.pump()
        self.a.events.offer(self.wire_result(8), self.a._abandon)
        self.r.feed(self.a.poll(0))
        self.assertEqual((8, 8), (self.r.session.cost, self.r.daily_cost))

    @requirements('GL-U15-F2')
    def test_restart_rejects_invalid_daily_totals_and_preserves_hold(self):
        for cost in (float('nan'), -1, '9', float('inf'), True, None, 10**400):
            with self.subTest(cost=cost):
                path = self.r.state_dir / 'state.json'
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(json.dumps({'daily': {'date': self.r._today(), 'cost_usd': cost}}))
                self.r = self.case.runner()
                self.r.clock = lambda: 1000
                self.r.load_state()
                try:
                    block = self.r.dispatch_block()
                except (TypeError, ValueError, OverflowError) as error:
                    self.fail('invalid persisted spend escaped validation: ' + str(error))
                self.assertEqual('daily_cap', block, 'invalid persisted spend reopened accounting gate')
                self.r.save_state()
                self.r = self.case.runner()
                self.r.clock = lambda: 1000
                self.r.load_state()
                self.assertEqual('daily_cap', self.r.dispatch_block())
                self.r.clock = lambda: 100000
                self.assertEqual('daily_cap', self.r.dispatch_block(), 'rollover erased invalid evidence')
                self.r.clock = lambda: 1000

    @requirements('GL-U15-F2')
    def test_restart_restores_valid_daily_total(self):
        path = self.r.state_dir / 'state.json'
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({'daily': {'date': self.r._today(), 'cost_usd': 5.5}}))
        self.r.load_state()
        self.assertEqual(5.5, self.r.daily_total())
        self.assertIsNone(self.r.dispatch_block())

    @requirements('GL-U15-F3')
    def test_new_adapter_or_process_starts_new_cost_baseline(self):
        for replace in ('adapter', 'process'):
            with self.subTest(replace=replace):
                self.r.feed(self.event(total_cost_usd=5))
                before = self.r.session.cost
                if replace == 'adapter':
                    self.a = self.adapter()
                    self.r.session.adapter = self.a
                else:
                    self.a.proc = mock.Mock()
                    self.a.proc.poll.return_value = None
                self.r.feed(self.event(total_cost_usd=2))
                self.assertEqual(before + 2, self.r.session.cost, 'new child spend was lost')
                self.r.feed(self.event(total_cost_usd=1))
                self.assertEqual(before + 2, self.r.session.cost)
                self.r.feed(self.event(total_cost_usd=3))
                self.assertEqual(before + 3, self.r.session.cost)
                self.assertEqual(self.r.session.cost, self.r.daily_cost)

    @requirements('GL-U15-F4')
    def test_host_oversized_event_records_request_failure_once(self):
        self.a.send('A')
        self.a.events.offer('{"type":"_event_too_large"}', self.a._abandon)
        event = self.a.poll(0)
        self.r.sync_records = mock.Mock()
        self.r.feed(event)
        self.r.sync_records.assert_called_once_with(answered=True, failed=True)
        self.assertEqual('transport_lost', self.a.end_reason)
        self.assertFalse(self.a._inflight)
        self.r.feed(event)
        self.r.sync_records.assert_called_once_with(answered=True, failed=True)
        self.assertEqual(0, self.r.daily_cost)

    @requirements('GL-U15-F5')
    def test_fresh_runner_unknown_window_alerts_once(self):
        self.assertIs(False, getattr(self.r, '_window_unknown_alerted', None),
                      'fresh runner must initialise unknown-window alert state')
        self.r.session.provider = 'codex'
        self.r.alert = mock.Mock()
        for _ in range(3):
            self.r.feed(self.event())
        self.r.alert.assert_called_once()
        self.assertEqual('codex_window_unknown', self.r.alert.call_args.args[0])
        self.assertIsNone(self.r.dispatch_block())

    @requirements('GL-U15-G1')
    def test_late_serialized_duplicate_after_next_dispatch_has_no_receipt(self):
        self.a.send('A')
        raw_a = self.wire_result(5)
        sent_a = json.loads(self.a._write.call_args.args[0]['message']['content'])
        self.assertEqual('A', sent_a['prompt'])
        self.assertEqual(sent_a['cocolo_request_id'], json.loads(raw_a)['structured_output']['cocolo_request_id'])
        self.a.events.offer(raw_a, self.a._abandon)
        self.r.feed(self.a.poll(0))
        self.a.send('B')
        sent_b = json.loads(self.a._write.call_args.args[0]['message']['content'])
        self.assertNotEqual(sent_a['cocolo_request_id'], sent_b['cocolo_request_id'])
        self.a.events.offer(raw_a, self.a._abandon)
        self.assertIsNone(self.a.poll(0), 'late serialized A acquired B receipt')
        self.assertTrue(self.a._inflight)
        # Unidentified malformed terminals now end the attempt (Stage A2); the
        # dedicated acceptance test asserts failed recording and queue fencing.
        for output in ({'cocolo_request_id': 'foreign'},):
            self.a.events.offer(self.wire_result(90, structured_output=output), self.a._abandon)
            self.assertIsNone(self.a.poll(0))
            self.assertTrue(self.a._inflight)
        self.a.events.offer(self.wire_result(8), self.a._abandon)
        self.r.feed(self.a.poll(0))
        self.assertFalse(self.a._inflight)
        self.assertEqual((8, 8), (self.r.session.cost, self.r.daily_cost))

    @requirements('GL-U15-G2')
    def test_poll_pump_consume_preserves_accounting_and_records(self):
        self.r.sync_records = mock.Mock()
        pending = self.event(total_cost_usd=5)
        self.a.send('B')
        self.a.pump()
        self.assertEqual(1, self.a._write.call_count, 'B dispatched before A was consumed')
        def record(**kwargs):
            self.a.pump()
            self.assertEqual(1, self.a._write.call_count, 'B dispatched before A was recorded')
        self.r.sync_records.side_effect = record
        self.r.feed(pending)
        self.r.sync_records.assert_called_once_with(answered=True, failed=False)
        self.assertEqual((5, 5), (self.r.session.cost, self.r.daily_cost))
        self.a.pump()
        self.assertEqual(2, self.a._write.call_count)

    @requirements('GL-U15-G3')
    def test_constructor_bypassing_regressions_fail_as_assertions(self):
        from tests.test_ch_touched_files import RoundTwoTests
        from tests.test_golive_channel_fix1 import MergeU10RunnerCommandTests
        for cls, name in ((RoundTwoTests, 'test_a_missing_or_null_codex_status_is_counted_never_claimed'),
                          (MergeU10RunnerCommandTests, 'test_u10_runner_commands_pass_the_provider_grammar')):
            with self.subTest(test=name):
                result = unittest.TestResult()
                cls(name).run(result)
                self.assertTrue(result.wasSuccessful(), str(result.errors + result.failures))

    @requirements('GL-U15-G4')
    def test_nonfinite_restored_weighted_tokens_hold_across_restart_and_rollover(self):
        for wt in (float('nan'), float('inf'), -float('inf'), -1, True, '9', None, 10**400):
            with self.subTest(wt=wt):
                path = self.r.state_dir / 'state.json'
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(json.dumps({'daily': {'date': self.r._today(),
                    'cost_usd': 5, 'codex_wtokens': wt}}))
                self.r = self.case.runner()
                self.r.clock = lambda: 1000
                try:
                    self.r.load_state()
                    self.assertEqual('daily_cap', self.r.dispatch_block(), 'invalid weighted total reopened dispatch')
                    self.r.save_state()
                    self.assertEqual(5, json.loads(path.read_text())['daily']['cost_usd'],
                                     'weighted-token hold must not overwrite valid dollar evidence')
                    self.r = self.case.runner()
                    self.r.clock = lambda: 100000
                    self.r.load_state()
                    self.assertEqual('daily_cap', self.r.dispatch_block())
                except (TypeError, ValueError, OverflowError) as error:
                    self.fail('invalid weighted total escaped validation: ' + str(error))
                self.r.clock = lambda: 1000

    @requirements('GL-U15-G1')
    def test_correlated_structured_answer_preserves_child_exchange(self):
        self.r.open_child_exchange('project-a', 'session-a', 'child-a')
        envelope = {'type': 'child_exchange', 'data': '{}'}
        self.r.sync_records = mock.Mock()
        self.r._refuse_child_exchange = mock.Mock()
        self.a.send('A')
        self.a.events.offer(self.wire_result(5, structured_output={
            'cocolo_request_id': self.a._claude_request_id, 'answer': json.dumps(envelope)}), self.a._abandon)
        event = self.a.poll(0)
        self.assertEqual(envelope, self.a._child_exchange_event(event))
        self.r.feed(event)
        self.r.sync_records.assert_called_once_with(answered=True, failed=False)
        self.assertEqual((5, 5), (self.r.session.cost, self.r.daily_cost))
        self.r._refuse_child_exchange.assert_called_once()  # closed exchange still validates its payload
