"""S38 owner-decided recovery, using fake clocks, account snapshots and launch callbacks."""
from copy import deepcopy
import unittest
from unittest import mock

import tests.support  # noqa: F401
from codex_agents import project_driver
from test_framework import requirements


class UsageRecoveryTests(unittest.TestCase):
    def recovery(self):
        return project_driver.UsageRecovery('request-1', {'id': 'task-1'}, owner='owner-1')

    @requirements('S38-1', why_not_scenario='Fake clock and authoritative callbacks exercise the recovery state machine without opening sockets or launching provider processes.')
    def test_refused_waits_shows_reset_and_resends_only_after_it(self):
        recovery = self.recovery()
        recovery.refused(reset_at_ms=1000)
        self.assertEqual(('waiting_for_usage', 1000), (recovery.state, recovery.reset_at_ms))
        self.assertIn('1000', recovery.message)
        resend = mock.Mock(return_value={'ready': True, 'run_handle': 'fresh'})
        self.assertIsNone(recovery.resume(now_ms=999, actor='cocolo', resend=resend))
        resend.assert_not_called()
        self.assertEqual('fresh', recovery.resume(now_ms=1000, actor='cocolo', resend=resend)['run_handle'])
        self.assertEqual('running', recovery.state)
        self.assertEqual(1, resend.call_count)
        recovery.resume(now_ms=1001, actor='cocolo', resend=resend)
        self.assertEqual(1, resend.call_count)

    @requirements('S38-2', why_not_scenario='Fake cleanup and fresh-send callbacks prove ordering, content discard and the resend bound without a provider process.')
    def test_mid_run_discards_partial_and_resends_fresh_once_after_cleanup(self):
        recovery = self.recovery()
        partial = {'summary': 'unfinished work'}
        discard = mock.Mock()
        recovery.exhausted(reset_at_ms=1000, discard=discard, partial=partial)
        discard.assert_called_once_with(partial)
        self.assertEqual('usage_exhausted', recovery.state)
        self.assertNotIn('unfinished work', repr(recovery.snapshot()))
        resend = mock.Mock(return_value={'ready': True})
        recovery.resume(now_ms=1000, actor='cocolo', resend=resend, cleanup_confirmed=False)
        resend.assert_not_called()
        recovery.resume(now_ms=1000, actor='cocolo', resend=resend, cleanup_confirmed=True)
        self.assertEqual(1, resend.call_count)
        recovery.exhausted(reset_at_ms=2000, discard=discard, partial={})
        self.assertEqual('failed', recovery.state)
        recovery.resume(now_ms=2000, actor='cocolo', resend=resend)
        self.assertEqual(1, resend.call_count)

    @requirements('S38-3', why_not_scenario='Deterministic reset clock distinguishes reset opportunities from repeated polling.')
    def test_two_resets_give_up_with_plain_line(self):
        recovery = self.recovery()
        recovery.refused(reset_at_ms=1000)
        resend = mock.Mock(return_value={'ready': False, 'reason_code': 'provider_exhausted', 'reset_at_ms': 2000})
        recovery.resume(now_ms=1000, actor='cocolo', resend=resend)
        for _ in range(10):
            recovery.resume(now_ms=1500, actor='cocolo', resend=resend)
        self.assertEqual(1, resend.call_count)
        recovery.resume(now_ms=2000, actor='cocolo', resend=resend)
        self.assertEqual((2, 'failed'), (resend.call_count, recovery.state))
        self.assertTrue(recovery.message.isprintable())
        self.assertIn('two resets', recovery.message)

    @requirements('S38-4', why_not_scenario='Authorization and cancellation are tested before any fake launch callback can execute.')
    def test_only_owner_or_cocolo_resumes_and_owner_can_cancel(self):
        recovery = self.recovery()
        recovery.refused(reset_at_ms=1000)
        resend = mock.Mock(return_value={'ready': True})
        with self.assertRaises(PermissionError):
            recovery.resume(now_ms=1000, actor='child', resend=resend)
        with self.assertRaises(PermissionError):
            recovery.cancel(actor='child')
        resend.assert_not_called()
        recovery.cancel(actor='owner-1')
        recovery.resume(now_ms=2000, actor='cocolo', resend=resend)
        self.assertEqual('cancelled', recovery.state)
        resend.assert_not_called()

    @requirements('S38-1', 'S38-3', why_not_scenario='State round trips preserve the reset and retry counters and retain no result content.')
    def test_round_trip_preserves_reset_budget_and_original_task(self):
        recovery = self.recovery()
        recovery.refused(reset_at_ms=1000)
        recovery.resume(now_ms=1000, actor='cocolo', resend=lambda task: {
            'ready': False, 'reason_code': 'provider_exhausted', 'reset_at_ms': 2000})
        restored = project_driver.UsageRecovery.restore(deepcopy(recovery.snapshot()))
        self.assertEqual(recovery.snapshot(), restored.snapshot())
        restored.resume(now_ms=2000, actor='owner-1', resend=lambda task: {
            'ready': False, 'reason_code': 'provider_exhausted', 'reset_at_ms': 3000})
        self.assertEqual('failed', restored.state)

    @requirements('S38-1', why_not_scenario='A reset-less refusal cannot invent an allowance or immediately retry model work.')
    def test_unknown_reset_never_spins_or_invents_a_reset(self):
        recovery = self.recovery()
        recovery.refused(reset_at_ms=None)
        resend = mock.Mock()
        recovery.resume(now_ms=100000, actor='cocolo', resend=resend)
        self.assertEqual('waiting_for_usage', recovery.state)
        self.assertIn('unknown', recovery.message)
        resend.assert_not_called()


class RecoveryRoutingTests(unittest.TestCase):
    @requirements('S38-5', why_not_scenario='The production routing entry uses fake snapshot, resolver and authoritative admission callbacks without provider processes.')
    def test_resend_uses_fresh_routing_and_only_the_routing_rows_candidate(self):
        from codex_agents import routing
        for permitted in (True, False):
            with self.subTest(other_allowed=permitted):
                current = {'providers': {'provider-a': {'state': 'exhausted', 'next_reset_ms': 1000},
                                         'provider-b': {'state': 'ample', 'next_reset_ms': None}}}
                snapshot = mock.Mock(return_value=current)
                opened = mock.Mock(return_value={'run_handle': 'new-claim'})

                def resolve(reading):
                    self.assertIs(current, reading)
                    if permitted:
                        return {'provider': 'provider-b', 'availability': {}}
                    return {'status': 'unsatisfied', 'reason_code': 'no_eligible_provider', 'availability': {
                        'providers': current['providers'], 'candidates': [
                            {'provider': 'provider-a', 'skip': 'usage'}]}}

                reply = routing.resend_usage_task({'id': 'task-1'}, {}, project_id=None,
                    snapshot=snapshot, resolve_route=resolve, open_route=opened, primary_provider='provider-a')
                snapshot.assert_called_once_with()
                if permitted:
                    self.assertEqual('provider-b', opened.call_args.args[0]['provider'])
                    self.assertTrue(reply['ready'])
                else:
                    opened.assert_not_called()
                    self.assertEqual(1000, reply['reset_at_ms'])

    @requirements('S38-5', why_not_scenario='An unrelated provider reset cannot advance this request, and missing reset data cannot authorize a retry.')
    def test_reset_comes_only_from_usage_blocked_candidates(self):
        from codex_agents.account_service import usage_reset_at
        route = {'availability': {'providers': {'provider-a': {'next_reset_ms': 2000},
                                               'provider-b': {'next_reset_ms': 1000}},
            'candidates': [{'provider': 'provider-a', 'skip': 'usage'},
                           {'provider': 'provider-b', 'skip': 'configuration'}]}}
        self.assertEqual(2000, usage_reset_at(route))
        route['availability']['providers']['provider-a']['next_reset_ms'] = None
        self.assertIsNone(usage_reset_at(route))


class UsageQueueTests(unittest.TestCase):
    @requirements('S38-1', 'S38-4', why_not_scenario='The host scheduler uses fake resend and clock callbacks to cover queue/cancel paths without sockets.')
    def test_host_sweep_resumes_due_requests_once_and_cancellation_stops_waiting(self):
        driver = object.__new__(project_driver.RunDriver)
        driver._usage = {}
        driver._wall_clock = lambda: 1000
        recovery = project_driver.UsageRecovery('request-1', {'id': 'task-1'}, owner='owner-1')
        recovery.refused(reset_at_ms=1000)
        driver._usage['request-1'] = {'recovery': recovery, 'future': None, 'originals': {}}
        driver._usage_executor = mock.Mock()
        future = mock.Mock()
        future.done.return_value = True
        future.result.return_value = {'ready': True, 'run_handle': 'new'}
        driver._usage_executor.submit.return_value = future
        driver._step_usage()
        driver._step_usage()
        self.assertEqual('running', recovery.state)
        driver._usage_executor.submit.assert_called_once()
        cancelled = project_driver.UsageRecovery('request-2', {}, owner='owner-1')
        cancelled.refused(reset_at_ms=1000)
        cancelled.cancel(actor='owner-1')
        driver._usage['request-2'] = {'recovery': cancelled, 'future': None, 'originals': {}}
        driver._step_usage()
        driver._usage_executor.submit.assert_called_once()


class UsageProductBoundaryTests(unittest.TestCase):
    @requirements('S38-2', why_not_scenario='Pure production result fencing proves partial content cannot cross the persistence boundary.')
    def test_usage_terminal_fences_and_discards_even_a_partial_result(self):
        from codex_agents import bridge, contracts, learning_contracts
        assignment = {'assignment_id': 'a', 'attempt': 1}
        partial = {'summary': 'PRIVATE PARTIAL CONTENT', 'artifacts': ['partial.txt']}
        fenced, report, is_fenced, _, terminal, _ = bridge.prepare_dispatch_result(
            assignment, partial, {'outcome': 'provider_rejected'})
        self.assertEqual('usage_exhausted', terminal)
        self.assertEqual('usage_exhausted', fenced['execution_state'])
        self.assertEqual([], fenced['artifacts'])
        self.assertNotIn('PRIVATE PARTIAL CONTENT', repr(fenced))
        self.assertTrue(is_fenced)
        self.assertIn('usage_exhausted', contracts.EXECUTION_STATES)
        self.assertIn('usage_exhausted', learning_contracts.EXECUTION_STATES)
        self.assertEqual('failed', contracts.legacy_result_status('usage_exhausted', 'not-applicable'))

    @requirements('S38-1', 'S38-4', why_not_scenario='The actual driver request handler runs over in-memory connections with validation boundaries mocked, never sockets.')
    def test_wait_register_describe_cancel_and_foreign_caller(self):
        from types import SimpleNamespace
        driver = object.__new__(project_driver.RunDriver)
        driver._usage, driver._runs = {}, {}
        driver._reply = mock.Mock()
        driver._scope = mock.Mock()
        value = {'purpose': 'usage_wait', 'orchestration_handle': 'orchestration',
                 'assignment': {}, 'task': {'id': 'task-1'}, 'route': {}, 'parent_grant': {}, 'reset_at_ms': 1000}
        request = {'operation': 'run.wait', 'run_handle': 'request', 'attempt': 1, 'inputs_digest': 'digest'}
        enrolled = SimpleNamespace(host_client='owner-1')
        with mock.patch.object(project_driver, 'OpenScopeContext'), \
                mock.patch.object(project_driver, 'open_inputs_digest', return_value='digest'):
            driver._answer('connection', enrolled, request, value)
        self.assertEqual('waiting_for_usage', driver._reply.call_args.args[1]['state'])
        driver._answer('connection', enrolled, {**request, 'operation': 'run.describe'}, {})
        self.assertEqual(1000, driver._reply.call_args.args[1]['reset_at_ms'])
        driver._answer('connection', SimpleNamespace(host_client='child'),
                       {**request, 'operation': 'run.usage_cancel'}, {})
        self.assertEqual('history_not_authorized', driver._reply.call_args.args[1]['reason_code'])
        driver._answer('connection', enrolled, {**request, 'operation': 'run.usage_cancel'}, {})
        self.assertEqual('cancelled', driver._reply.call_args.args[1]['state'])


class CutoffQueueTests(unittest.TestCase):
    @requirements('S38-2', why_not_scenario='The release hook uses a fake completed run; it cannot queue partial work or a second resend of the same active request.')
    def test_released_cutoff_is_queued_without_partial_work(self):
        from types import SimpleNamespace
        driver = object.__new__(project_driver.RunDriver)
        driver._usage = {}
        run = SimpleNamespace(key=('original-run', 1), host_client='owner-1',
            prospective=SimpleNamespace(task={'id': 'task-1'}, assignment={}, route={'provider': 'provider-a'},
                                        parent_grant={}, orchestration_handle='orchestration'))
        driver._queue_usage_cutoff(run)
        recovery = driver._usage['original-run']['recovery']
        self.assertEqual('usage_exhausted', recovery.state)
        self.assertTrue(recovery.mid_run)
        self.assertIsNone(recovery.reset_at_ms)
        driver._usage['original-run']['active'] = ('replacement', 1)
        run.key = ('replacement', 1)
        driver._queue_usage_cutoff(run)
        self.assertEqual(1, len(driver._usage))


class UsagePersistenceTests(unittest.TestCase):
    @requirements('S38-1', 'S38-3', 'S38-4', why_not_scenario='A real temporary recovery journal is read by a new driver object; no service, socket or provider process is used.')
    def test_wait_cancel_and_reset_budget_survive_a_new_driver(self):
        import tempfile
        from pathlib import Path
        from types import SimpleNamespace
        with tempfile.TemporaryDirectory() as temporary:
            driver = object.__new__(project_driver.RunDriver)
            driver._usage_path = Path(temporary) / 'usage-recovery.json'
            driver._scope = SimpleNamespace(project_id='project')
            recovery = project_driver.UsageRecovery('request', {'id': 'task'}, owner='owner')
            recovery.refused(reset_at_ms=1000)
            recovery.resume(now_ms=1000, actor='cocolo', resend=lambda task: {
                'ready': False, 'reason_code': 'provider_exhausted', 'reset_at_ms': 2000})
            driver._usage = {'request': {'recovery': recovery, 'future': None, 'originals': {}}}
            driver._persist_usage()
            restored = object.__new__(project_driver.RunDriver)
            restored._scope, restored._usage_path = driver._scope, driver._usage_path
            restored._load_usage()
            self.assertEqual(recovery.snapshot(), restored._usage['request']['recovery'].snapshot())
            restored._usage['request']['recovery'].cancel(actor='owner')
            restored._persist_usage()
            driver._load_usage()
            self.assertEqual('cancelled', driver._usage['request']['recovery'].state)


class AdapterUsageCutoffTests(unittest.TestCase):
    @requirements('S38-2', why_not_scenario='Exact structured client error codes identify usage exhaustion; prose and unrelated errors cannot request a resend.')
    def test_usage_errors_require_structured_error_code(self):
        from codex_agents.adapters.codex import usage_cutoff_event
        self.assertTrue(usage_cutoff_event({'type': 'turn.failed', 'error': {'code': 'usage_limit_reached'}}))
        self.assertFalse(usage_cutoff_event({'type': 'turn.failed', 'error': {'message': 'usage limit reached'}}))
        self.assertFalse(usage_cutoff_event({'type': 'turn.failed', 'error': {'code': 'unknown'}}))
        self.assertFalse(usage_cutoff_event({'type': 'item.completed', 'error': {'code': 'usage_limit_reached'}}))


class UsageAuthorityTests(unittest.TestCase):
    @requirements('S38-2', 'S38-4', why_not_scenario='Pure result/schema checks prove a child cannot invent the host usage-cutoff fact to trigger a resend.')
    def test_a_child_cannot_self_report_an_authoritative_usage_cutoff(self):
        import json
        from tests.support import ORCHESTRATION_ROOT
        from tests.test_result_diagnostics import assignment, result
        from codex_agents import bridge
        candidate = {**result(), 'status': 'failed', 'execution_state': 'usage_exhausted',
                     'semantic_verdict': 'not-applicable', 'admission_state': 'unverified'}
        self.assertEqual('invalid_result', bridge._unrecordable(candidate, assignment())[0])
        original = json.loads((ORCHESTRATION_ROOT / 'schemas/result.schema.json').read_text())
        self.assertNotIn('usage_exhausted', bridge.narrow_verifier_schema(original)['properties']['execution_state']['enum'])


class CancelBeforeLaunchTests(unittest.TestCase):
    @requirements('S38-4', why_not_scenario='The production prepare boundary is exercised after cancellation raced with a completed account open, before any claim or child launch.')
    def test_cancelled_recovery_cannot_prepare_its_newly_opened_run(self):
        from types import SimpleNamespace
        driver = object.__new__(project_driver.RunDriver)
        recovery = project_driver.UsageRecovery('request', {}, owner='owner')
        recovery.cancel(actor='owner')
        driver._usage = {'request': {'recovery': recovery, 'active': ('new-run', 1)}}
        run = SimpleNamespace(host_client='owner', inputs_digest='digest', state='registered', withdraw_reason=None)
        driver._runs = {('new-run', 1): run}
        driver._fail = mock.Mock()
        driver._after_registration = mock.Mock()
        driver._prepare(('new-run', 1), 'digest', {'purpose': 'prepare', 'expected_export_commit': None}, 'owner')
        driver._fail.assert_called_once_with(run, 'run_abandoned')
        driver._after_registration.assert_not_called()


class UsageReplyShapeTests(unittest.TestCase):
    @requirements('S38-1', 'S38-4', why_not_scenario='The actual client decoder receives closed metadata frames through a fake exchange; no socket is opened.')
    def test_wait_reply_is_closed_and_has_scoped_handles(self):
        from pathlib import Path
        from codex_agents import client_runtime
        from codex_agents.learning_contracts import canonical_json
        value = {'protocol': 1, 'state': 'waiting_for_usage', 'reason_code': 'waiting_for_usage',
                 'run_handle': 'hrn_' + 'a' * 48, 'orchestration_handle': 'orc_' + 'b' * 48,
                 'replacement_run_handle': None, 'reset_at_ms': 1000, 'resets': 0, 'message': 'Waiting for usage.'}
        with mock.patch.object(client_runtime, 'exchange_frame', return_value=canonical_json(value)):
            self.assertEqual(value, client_runtime._run_driver({}, Path('/unused/control.sock'),
                'run.describe', value['run_handle'], 1, '0' * 64, {}, timeout=1))
        for changes in ({'run_handle': False}, {'orchestration_handle': 1}, {'replacement_run_handle': {}},
                        {'message': 'not\nplain'}, {'reset_at_ms': -1}, {'extra': 'untrusted'}):
            with self.subTest(changes=changes), mock.patch.object(client_runtime, 'exchange_frame',
                    return_value=canonical_json({**value, **changes})), self.assertRaises(ValueError):
                client_runtime._run_driver({}, Path('/unused/control.sock'), 'run.describe',
                    value['run_handle'], 1, '0' * 64, {}, timeout=1)


class ServiceResendEnrollmentTests(unittest.TestCase):
    @requirements('S38-1', 'S38-4', 'S38-5', why_not_scenario='The production service resend path uses fake installed policy and enrolled account/dispatch clients; no host environment markers or sockets are needed.')
    def test_service_resend_binds_dispatch_to_the_original_enrolled_owner(self):
        from contextlib import ExitStack
        from pathlib import Path
        from types import SimpleNamespace
        from codex_agents import client_runtime, contracts, installed_catalogue, learning_adapters, learning_engine, routing
        driver = object.__new__(project_driver.RunDriver)
        driver._state = SimpleNamespace(root=Path('/unused/state'))
        driver._root = driver._bundle = Path('/unused/project')
        driver._scope = SimpleNamespace(project_id='project')
        recovery = project_driver.UsageRecovery('request', {'id': 'task', 'routing_evidence_refs': []}, owner='owner')
        recovery.state, recovery.resets = 'resending', 1
        entry = {'recovery': recovery, 'originals': {'assignment': {'assignment_id': 'a', 'attempt': 1},
                 'parent_grant': {}, 'orchestration_handle': 'orchestration'}}
        route = {'provider': 'provider-a', 'availability': {}, 'model': 'model-a', 'effort': 'high',
                 'role': 'worker', 'verification_required': False, 'dispatch': 'bridge'}
        with ExitStack() as stack:
            stack.enter_context(mock.patch.object(routing, 'load_effective_policy', return_value={}))
            stack.enter_context(mock.patch.object(routing, 'route_task', return_value=route))
            stack.enter_context(mock.patch.object(installed_catalogue, 'host_provider', return_value='provider-a'))
            stack.enter_context(mock.patch.object(contracts, 'validate_assignment'))
            stack.enter_context(mock.patch.object(learning_adapters, 'load_client_capabilities', return_value={'bridge-v1': {}}))
            stack.enter_context(mock.patch.object(learning_engine, 'installed_execution_configuration', return_value={}))
            stack.enter_context(mock.patch.object(client_runtime, 'routing_evidence_client', return_value=frozenset()))
            stack.enter_context(mock.patch.object(client_runtime, 'provider_state_snapshot_client',
                                                  return_value=SimpleNamespace(project_id='project')))
            opened = stack.enter_context(mock.patch.object(client_runtime, 'open_codex_client',
                return_value={'state': 'opened', 'run_handle': 'new'}))
            dispatched = stack.enter_context(mock.patch.object(client_runtime, 'dispatch_codex_client',
                return_value={'bridge_report': {'terminal_state': None}}))
            self.assertTrue(driver._send_usage(entry)['ready'])
            self.assertEqual('owner', opened.call_args.kwargs['host_client'])
            self.assertEqual('owner', dispatched.call_args.kwargs['host_client'])
            from codex_agents.dispatch_api import DispatchError
            dispatched.side_effect = DispatchError('provider_exhausted', known={'provider_exhausted'})
            denied = driver._send_usage(entry)
            self.assertFalse(denied['ready'])
            self.assertEqual('provider_exhausted', denied['reason_code'])



class HostThreadEnrollmentTests(unittest.TestCase):
    @requirements('S38-1', why_not_scenario='Process-wide enrollment providers are read directly with fake keys and proofs; no socket, thread or service is used.')
    def test_a_host_resend_thread_neither_replaces_nor_uses_another_callers_client_enrollment(self):
        # P6 integration fix: the host's resend read its result with no enrollment once the same process's
        # CLI (the service harness) enrolled again under the shared "client" owner (service_refused_enrollment).
        from pathlib import Path
        from types import SimpleNamespace
        from codex_agents import client_runtime, service_transport
        scope, socket, seen = SimpleNamespace(supervisor_generation=1), Path('/unused/p.sock'), {}
        with mock.patch.object(client_runtime, 'read_capability', return_value=b'key'), \
                mock.patch.object(client_runtime, 'enrollment_preamble', side_effect=lambda key, role, label, *a, **k: label), \
                mock.patch.object(client_runtime, 'proof_directory', return_value=Path('/unused')), \
                mock.patch.object(client_runtime, 'withdraw_proof'), \
                mock.patch.dict(service_transport._ENROLLMENTS, clear=True):
            client_runtime.enroll_clients('state', '/unused', scope, (socket,), host_client='cli-host')
            with client_runtime.thread_enrollment('host-usage'):
                seen['before'] = service_transport._preamble(socket, b'request')[0]
                client_runtime.enroll_clients('state', '/unused', scope, (socket,), host_client='helper-host')
                seen['own'] = service_transport._preamble(socket, b'request')[0]
                # What any other thread (no thread owner) sees meanwhile: the CLI's own enrollment, unreplaced.
                client_runtime._THREAD_ENROLLMENT.owner = None
                try:
                    seen['other thread'] = service_transport._preamble(socket, b'request')[0]
                finally:
                    client_runtime._THREAD_ENROLLMENT.owner = 'host-usage'
            seen['after'] = sorted(service_transport._ENROLLMENTS)
        self.assertEqual({'before': None, 'own': 'helper-host', 'other thread': 'cli-host', 'after': ['client']}, seen)
        with self.assertRaises(ValueError):
            client_runtime.thread_enrollment('client')


class UsageBoundTests(unittest.TestCase):
    """lifetime_caps.json: S38 recoveries are bounded by MAX_RUNS, and finished ones end, so the bound is never a lifetime cap."""

    def driver(self):
        driver = object.__new__(project_driver.RunDriver)
        driver._usage, driver._runs = {}, {}
        driver._scope = mock.Mock()
        return driver

    @staticmethod
    def entry(handle, state, **extra):
        recovery = project_driver.UsageRecovery(handle, {'id': handle}, owner='owner-1')
        recovery.refused(reset_at_ms=1000)
        if state == 'cancelled':
            recovery.cancel(actor='owner-1')
        elif state != 'waiting_for_usage':
            recovery.state = state
        return {'recovery': recovery, 'future': None, 'originals': {}, **extra}

    def wait(self, driver, handle):
        value = {'purpose': 'usage_wait', 'orchestration_handle': 'orchestration', 'assignment': {},
                 'task': {'id': handle}, 'route': {}, 'parent_grant': {}, 'reset_at_ms': 1000}
        request = {'operation': 'run.wait', 'run_handle': handle, 'attempt': 1, 'inputs_digest': 'digest'}
        with mock.patch.object(project_driver, 'OpenScopeContext'), \
                mock.patch.object(project_driver, 'open_inputs_digest', return_value='digest'):
            driver._queue_usage(request, value, 'owner-1')

    @requirements('S38-1', 'S38-4', why_not_scenario='The production queue runs past its bound on an in-memory driver; no socket, service or provider process is used.')
    def test_S38_usage_waits_past_the_bound_forget_finished_recoveries_and_wait_only_on_live_ones(self):
        driver, bound = self.driver(), project_driver.MAX_RUNS
        # Every kind of finished recovery, more than the bound in all, each forgotten in turn to make room.
        finished = ['failed', 'cancelled', 'running'] * bound
        for index in range(bound):
            driver._usage[f'old-{index}'] = self.entry(f'old-{index}', finished[index])
        for index in range(bound):
            self.wait(driver, f'new-{index}')
            self.assertEqual(bound, len(driver._usage))
            self.assertNotIn(f'old-{index}', driver._usage)
        self.assertEqual({f'new-{index}' for index in range(bound)}, set(driver._usage))
        # Only live recoveries fill it: the next waits are refused plainly, never stored.
        with self.assertRaises(project_driver.HistoryError) as refused:
            self.wait(driver, 'past-the-bound')
        self.assertEqual('history_service_unavailable', refused.exception.reason_code)
        self.assertNotIn('past-the-bound', driver._usage)
        # A resent run still running here keeps its recovery (its one-resend budget), as does a send in flight.
        driver._usage['new-0']['recovery'].state, driver._usage['new-0']['active'] = 'running', ('replacement', 1)
        driver._runs[('replacement', 1)] = object()
        driver._usage['new-1']['recovery'].state, driver._usage['new-1']['future'] = 'cancelled', mock.Mock()
        with self.assertRaises(project_driver.HistoryError):
            self.wait(driver, 'past-the-bound')
        # Once one ends (the owner cancels it), the next wait is taken in its place.
        driver._usage['new-5']['recovery'].cancel(actor='owner-1')
        self.wait(driver, 'past-the-bound')
        self.assertEqual('waiting_for_usage', driver._usage['past-the-bound']['recovery'].state)
        self.assertNotIn('new-5', driver._usage)
        self.assertIn('new-0', driver._usage)
        self.assertIn('new-1', driver._usage)
        self.assertEqual(bound, len(driver._usage))

    @requirements('S38-2', why_not_scenario='The release hook runs past its bound with fake completed runs; no socket, service or provider process is used.')
    def test_S38_usage_cutoffs_past_the_bound_take_a_finished_recoverys_place_and_never_exceed_it(self):
        from types import SimpleNamespace
        driver, bound = self.driver(), project_driver.MAX_RUNS

        def cutoff(handle):
            driver._queue_usage_cutoff(SimpleNamespace(key=(handle, 1), host_client='owner-1', prospective=SimpleNamespace(
                task={'id': handle}, assignment={}, route={}, parent_grant={}, orchestration_handle='orchestration')))

        for index in range(bound):
            driver._usage[f'live-{index}'] = self.entry(f'live-{index}', 'waiting_for_usage')
        cutoff('past-the-bound')
        self.assertNotIn('past-the-bound', driver._usage)
        self.assertEqual(bound, len(driver._usage))
        driver._usage['live-3']['recovery'].state = 'failed'
        cutoff('past-the-bound')
        self.assertEqual('usage_exhausted', driver._usage['past-the-bound']['recovery'].state)
        self.assertNotIn('live-3', driver._usage)
        self.assertEqual(bound, len(driver._usage))
