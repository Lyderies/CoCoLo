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


class _SyncExecutor:
    """Runs a submitted call at once and returns its finished future (no thread)."""

    def __init__(self):
        self.calls = []

    def submit(self, function, *args, **options):
        from concurrent.futures import Future
        self.calls.append((function, args, options))
        future = Future()
        try:
            future.set_result(function(*args, **options))
        except BaseException as error:  # noqa: BLE001 - the future carries it, as a pool's would
            future.set_exception(error)
        return future


def _review_driver(clock):
    driver = object.__new__(project_driver.RunDriver)
    driver._usage, driver._runs = {}, {}
    driver._wall_clock = lambda: clock[0]
    driver._usage_executor = _SyncExecutor()
    driver._usage_enrolled = lambda function, *args, **options: function(*args, **options)
    driver._executor = mock.Mock()
    return driver


def _waiting_entry(handle, reset_at_ms, **extra):
    recovery = project_driver.UsageRecovery(handle, {'id': handle, 'routing_evidence_refs': []}, owner='owner-1')
    recovery.refused(reset_at_ms=reset_at_ms)
    return {'recovery': recovery, 'future': None, 'originals': {
        'orchestration_handle': 'orc_' + 'b' * 48, 'assignment': {'assignment_id': 'a', 'attempt': 1},
        'parent_grant': {}, 'task': {'id': handle}, 'route': {'provider': 'provider-a'}}, **extra}


def _resend_patches(stack, *, snapshot, route=None, opened=None, dispatched=None):
    """The production `_send_usage` with fake installed policy and enrolled clients (no socket, no provider)."""
    from types import SimpleNamespace
    from codex_agents import client_runtime, contracts, installed_catalogue, learning_adapters, learning_engine, routing
    route = route or {'provider': 'provider-a', 'availability': {}, 'model': 'model-a', 'effort': 'high',
                      'role': 'worker', 'verification_required': False, 'dispatch': 'bridge'}
    stack.enter_context(mock.patch.object(routing, 'load_effective_policy', return_value={}))
    stack.enter_context(mock.patch.object(routing, 'route_task', side_effect=lambda *a, **k: deepcopy(route)))
    stack.enter_context(mock.patch.object(installed_catalogue, 'host_provider', return_value='provider-a'))
    stack.enter_context(mock.patch.object(contracts, 'validate_assignment'))
    stack.enter_context(mock.patch.object(learning_adapters, 'load_client_capabilities', return_value={'bridge-v1': {}}))
    stack.enter_context(mock.patch.object(learning_engine, 'installed_execution_configuration', return_value={}))
    stack.enter_context(mock.patch.object(client_runtime, 'routing_evidence_client', return_value=frozenset()))
    stack.enter_context(mock.patch.object(client_runtime, 'provider_state_snapshot_client', side_effect=snapshot))
    open_mock = stack.enter_context(mock.patch.object(client_runtime, 'open_codex_client',
        **({'side_effect': opened} if callable(opened) else
           {'return_value': opened or {'state': 'opened', 'run_handle': 'hrn_' + 'c' * 48}})))
    dispatch_mock = stack.enter_context(mock.patch.object(client_runtime, 'dispatch_codex_client',
        **({'side_effect': dispatched} if callable(dispatched) or isinstance(dispatched, BaseException) else
           {'return_value': dispatched or {'bridge_report': {'terminal_state': None}}})))
    return SimpleNamespace(open=open_mock, dispatch=dispatch_mock)


def _install_paths(driver):
    from pathlib import Path
    from types import SimpleNamespace
    driver._state = SimpleNamespace(root=Path('/unused/state'))
    driver._root = driver._bundle = Path('/unused/project')
    driver._scope = SimpleNamespace(project_id='project')


class ResendNeverStuckTests(unittest.TestCase):
    """Decision 691 H1: a resend never stays resending."""

    @requirements('S38-6', 'S38-3', why_not_scenario='The production host step and resend run on an in-memory driver with fake clients; the account is simply unavailable.')
    def test_a_resend_that_cannot_start_waits_again_within_the_two_chances_then_stops_plainly(self):
        from contextlib import ExitStack
        clock = [10_000_000]
        driver = _review_driver(clock)
        _install_paths(driver)
        driver._usage['hrn_' + 'a' * 48] = entry = _waiting_entry('hrn_' + 'a' * 48, clock[0])
        entry['reset_source'] = 'account'
        recovery = entry['recovery']
        with ExitStack() as stack:
            fakes = _resend_patches(stack, snapshot=lambda *a, **k: None)  # the account is briefly unavailable
            driver._step_usage()  # begins the resend; its future has already failed
            driver._step_usage()  # collects it
            self.assertEqual(('waiting_for_usage', 1, None, None),
                             (recovery.state, recovery.resets, recovery.reset_at_ms, entry['future']))
            self.assertTrue(recovery.message.isprintable())
            fakes.open.assert_not_called()
            # Its next chance needs a measured reset again; the second failure before any open stops it plainly.
            recovery.reset_at_ms, entry['reset_source'] = clock[0], 'account'
            clock[0] += project_driver.USAGE_RETRY_MIN_MS
            driver._step_usage()
            driver._step_usage()
            fakes.open.assert_not_called()
        self.assertEqual(('failed', 2), (recovery.state, recovery.resets))
        self.assertTrue(recovery.message.isprintable())
        self.assertIn('stopped', recovery.message)
        self.assertFalse(driver.busy())

    @requirements('S38-6', 'S38-4', why_not_scenario='The production resend fails after its account open on fake clients; no socket or provider process.')
    def test_a_resend_that_fails_after_its_open_stops_plainly_stops_its_replacement_and_frees_its_slot(self):
        from contextlib import ExitStack
        clock = [10_000_000]
        driver = _review_driver(clock)
        _install_paths(driver)
        driver._usage['hrn_' + 'a' * 48] = entry = _waiting_entry('hrn_' + 'a' * 48, clock[0], reset_source='account')
        recovery = entry['recovery']
        with ExitStack() as stack:
            fakes = _resend_patches(stack, snapshot=lambda *a, **k: __import__('types').SimpleNamespace(project_id='project'),
                                    dispatched=RuntimeError('result poll lost'))
            for _ in range(4):
                driver._step_usage()
                clock[0] += project_driver.USAGE_RETRY_MIN_MS
            self.assertEqual(1, fakes.open.call_count)  # never sent twice
        self.assertEqual('failed', recovery.state)
        self.assertTrue(recovery.message.isprintable())
        self.assertEqual('hrn_' + 'c' * 48, driver._usage_view('hrn_' + 'a' * 48)['replacement_run_handle'])
        stop = driver._executor.submit.call_args.args
        self.assertEqual(('project.cancel', 'hrn_' + 'c' * 48, 1), (stop[4], stop[6], stop[7]))
        self.assertFalse(driver.busy())
        for index in range(project_driver.MAX_RUNS - 1):
            driver._usage[f'live-{index}'] = _waiting_entry(f'live-{index}', 1000)
        self.assertTrue(driver._room_for_usage())
        self.assertNotIn('hrn_' + 'a' * 48, driver._usage)

    @requirements('S38-6', why_not_scenario='A real temporary recovery journal is reloaded by a new driver object, as after a host restart; no service or provider process.')
    def test_a_restart_during_a_resend_ends_it_plainly_without_sending_it_again(self):
        import os
        import tempfile
        from pathlib import Path
        from types import SimpleNamespace
        with tempfile.TemporaryDirectory() as temporary:
            driver = object.__new__(project_driver.RunDriver)
            driver._usage_path = Path(temporary) / 'usage-recovery.json'
            driver._scope = SimpleNamespace(project_id='project')
            opened = _waiting_entry('hrn_' + 'a' * 48, 1000)
            unknown = _waiting_entry('hrn_' + 'd' * 48, 1000)
            for entry in (opened, unknown):
                entry['recovery'].begin_resend(now_ms=1000, actor='cocolo')
            opened['active'] = ('hrn_' + 'c' * 48, 1)
            driver._usage = {'hrn_' + 'a' * 48: opened, 'hrn_' + 'd' * 48: unknown}
            driver._persist_usage()
            # A crash during an earlier write left its temporary file behind (decision 691 L5).
            stale = Path(temporary) / ('.usage-' + 'f' * 32 + '.tmp')
            stale.write_bytes(b'{}')
            os.chmod(stale, 0o600)
            clock = [2_000_000]
            restarted = _review_driver(clock)
            restarted._scope, restarted._usage_path = driver._scope, driver._usage_path
            restarted._load_usage()
            self.assertFalse(stale.exists())
            for handle in ('hrn_' + 'a' * 48, 'hrn_' + 'd' * 48):
                recovery = restarted._usage[handle]['recovery']
                self.assertEqual('failed', recovery.state, handle)
                self.assertTrue(recovery.message.isprintable())
            self.assertEqual('hrn_' + 'c' * 48, restarted._usage_view('hrn_' + 'a' * 48)['replacement_run_handle'])
            self.assertFalse(restarted.busy())
            restarted._step_usage()
            self.assertEqual([], restarted._usage_executor.calls)


class TrustedResetTests(unittest.TestCase):
    """Decision 691 M1: a past, near or caller-given reset cannot use up a chance."""

    @requirements('S38-7', 'S38-3', why_not_scenario='The production queue and host step run on an in-memory driver with a fake clock and fake send.')
    def test_a_caller_given_reset_is_checked_against_the_account_before_any_resend(self):
        clock = [10_000_000]
        driver = _review_driver(clock)
        driver._scope = mock.Mock()
        value = {'purpose': 'usage_wait', 'orchestration_handle': 'orc_' + 'b' * 48, 'assignment': {},
                 'task': {'id': 'task'}, 'route': {}, 'parent_grant': {}, 'reset_at_ms': 0}  # a past reset
        request = {'operation': 'run.wait', 'run_handle': 'hrn_' + 'a' * 48, 'attempt': 1, 'inputs_digest': 'digest'}
        with mock.patch.object(project_driver, 'OpenScopeContext'), \
                mock.patch.object(project_driver, 'open_inputs_digest', return_value='digest'):
            driver._queue_usage(request, value, 'owner-1')
        driver._send_usage = mock.Mock(return_value={'ready': True})
        driver._usage_reset = mock.Mock(return_value=None)  # the account knows no reset yet
        for _ in range(5):
            driver._step_usage()
        driver._send_usage.assert_not_called()
        driver._usage_reset.assert_called_once()
        self.assertEqual(0, driver._usage['hrn_' + 'a' * 48]['recovery'].resets)

    @requirements('S38-7', 'S38-3', why_not_scenario='The production host step runs with a fake clock, fake account reset reads and fake sends.')
    def test_two_resends_are_at_least_the_minimum_wait_apart(self):
        clock = [10_000_000]
        driver = _review_driver(clock)
        driver._usage['r'] = entry = _waiting_entry('r', clock[0], reset_source='account')
        recovery = entry['recovery']
        driver._send_usage = mock.Mock(return_value={'ready': False, 'reason_code': 'provider_exhausted', 'reset_at_ms': None})
        driver._usage_reset = mock.Mock(side_effect=lambda entry: clock[0])  # the account says usage is back
        start = clock[0]
        while clock[0] < start + project_driver.USAGE_RETRY_MIN_MS - 60_000:
            driver._step_usage()
            clock[0] += 60_000
        self.assertEqual((1, 'waiting_for_usage'), (driver._send_usage.call_count, recovery.state))
        clock[0] = start + project_driver.USAGE_RETRY_MIN_MS
        for _ in range(3):
            driver._step_usage()
        self.assertEqual(2, driver._send_usage.call_count)
        self.assertEqual('failed', recovery.state)

    @requirements('S38-7', why_not_scenario='The production reset read uses a fake account snapshot and fake routing; no socket.')
    def test_a_past_measured_reset_is_unknown_not_due(self):
        from contextlib import ExitStack
        clock = [10_000_000]
        driver = _review_driver(clock)
        _install_paths(driver)
        entry = _waiting_entry('r', None)
        from codex_agents.admission_metadata import ProviderStateSnapshot
        current = ProviderStateSnapshot(project_id='project', evaluated_at_ms=clock[0], providers={
            'provider-a': {'known': True, 'state': 'exhausted', 'next_reset_ms': clock[0] - 5}})
        unsatisfied = {'status': 'unsatisfied', 'reason_code': 'no_eligible_provider', 'availability': {
            'providers': current.providers, 'candidates': [{'provider': 'provider-a', 'skip': 'usage'}]}}
        with ExitStack() as stack:
            _resend_patches(stack, snapshot=lambda *a, **k: current, route=unsatisfied)
            self.assertIsNone(driver._usage_reset(entry))


def _routing_row(eligible):
    """A fake route_task: the first eligible provider whose usage is not exhausted, as the routing row allows."""
    def route_task(task, policy, *, provider_snapshot, **_):
        providers = provider_snapshot.providers
        for provider in eligible:
            if providers.get(provider, {}).get('state') != 'exhausted':
                return {'provider': provider, 'availability': {}, 'model': 'm', 'effort': 'high', 'role': 'worker',
                        'verification_required': False, 'dispatch': 'bridge'}
        return {'status': 'unsatisfied', 'reason_code': 'no_eligible_provider', 'availability': {
            'providers': deepcopy(providers), 'candidates': [{'provider': p, 'skip': 'usage'} for p in eligible]}}
    return route_task


class WakeEveryProviderTests(unittest.TestCase):
    """Decision 691 M2: the wake-up routes over every eligible provider; a cut-off provider waits for its reset."""

    def read(self, entry, providers, eligible, now):
        from contextlib import ExitStack
        from codex_agents import routing
        driver = _review_driver([now])
        _install_paths(driver)
        from codex_agents.admission_metadata import ProviderStateSnapshot
        current = ProviderStateSnapshot(project_id='project', evaluated_at_ms=now, providers=deepcopy(providers))
        with ExitStack() as stack:
            _resend_patches(stack, snapshot=lambda *a, **k: current)
            stack.enter_context(mock.patch.object(routing, 'route_task', side_effect=_routing_row(eligible)))
            return driver._usage_reset(entry)

    @requirements('S38-8', 'S38-2', 'S38-5', why_not_scenario='The production reset read with a fake account snapshot and a fake routing row; no provider process.')
    def test_a_cutoff_does_not_wake_on_the_provider_that_just_ran_out(self):
        now = 10_000_000
        run_type = __import__('types').SimpleNamespace
        driver = _review_driver([now])
        driver._queue_usage_cutoff(run_type(key=('hrn_' + 'a' * 48, 1), host_client='owner-1', prospective=run_type(
            task={'id': 't', 'routing_evidence_refs': []}, assignment={'assignment_id': 'a', 'attempt': 1},
            route={'provider': 'provider-a'}, parent_grant={}, orchestration_handle='orc_' + 'b' * 48)))
        entry = driver._usage['hrn_' + 'a' * 48]
        # The account has not yet seen the cutoff: provider-a still reads ample.
        ample = {'provider-a': {'known': True, 'state': 'ample', 'next_reset_ms': None}}
        self.assertIsNone(self.read(entry, ample, ['provider-a'], now + 60_000))
        # A measured reset of that provider after the cutoff is waited for.
        measured = {'provider-a': {'known': True, 'state': 'ample', 'next_reset_ms': now + 3_600_000}}
        self.assertEqual(now + 3_600_000, self.read(entry, measured, ['provider-a'], now + 60_000))
        # Another provider the routing row allows wakes it at once.
        both = {**ample, 'provider-b': {'known': True, 'state': 'ample', 'next_reset_ms': None}}
        self.assertEqual(now + 60_000, self.read(entry, both, ['provider-a', 'provider-b'], now + 60_000))

    @requirements('S38-8', 'S38-5', why_not_scenario='The production reset read with a fake account snapshot and a fake routing row; no provider process.')
    def test_a_refused_request_wakes_on_any_eligible_provider_not_only_its_first_one(self):
        now = 10_000_000
        entry = _waiting_entry('r', None)  # first refused on provider-a
        providers = {'provider-a': {'known': True, 'state': 'exhausted', 'next_reset_ms': now + 7_200_000},
                     'provider-b': {'known': True, 'state': 'ample', 'next_reset_ms': None}}
        self.assertEqual(now, self.read(entry, providers, ['provider-a', 'provider-b'], now))
        # Not eligible for provider-b: only provider-a's own measured reset can wake it.
        self.assertEqual(now + 7_200_000, self.read(entry, providers, ['provider-a'], now))


class ResendPoolTests(unittest.TestCase):
    """Decision 691 M3: one long resent run does not hold up the other recoveries."""

    @requirements('S38-9', why_not_scenario='The production host executors and step, with recording fakes for the pools (unit tests never block on a thread).')
    def test_a_long_resend_does_not_block_other_resends_or_reset_reads(self):
        from concurrent.futures import Future
        clock = [10_000_000]
        driver = _review_driver(clock)
        driver._start_usage_executors()
        self.addCleanup(driver._stop_usage_executors)
        # One send per recovery can run at once, and reset reads have their own helper thread.
        self.assertGreaterEqual(driver._usage_executor._max_workers, project_driver.MAX_RUNS)
        self.assertIsNot(driver._usage_reader, driver._usage_executor)
        sends, reads = mock.Mock(), mock.Mock()
        running = Future()  # the long resent run, still polling for its result

        def submit(function, *args, **options):
            future = running if args[1]['recovery'].request_id == 'long' else Future()
            if future is not running:
                future.set_result({'ready': True} if args[0] == driver._send_usage else clock[0])
            return future

        sends.submit.side_effect = reads.submit.side_effect = submit
        driver._usage_executor, driver._usage_reader = sends, reads
        driver._usage['long'] = _waiting_entry('long', clock[0], reset_source='account')
        driver._usage['short'] = _waiting_entry('short', clock[0], reset_source='account')
        driver._usage['reading'] = _waiting_entry('reading', None)
        driver._step_usage()
        driver._step_usage()
        self.assertEqual(2, sends.submit.call_count)
        self.assertEqual(1, reads.submit.call_count)
        self.assertEqual('resending', driver._usage['long']['recovery'].state)
        self.assertEqual('running', driver._usage['short']['recovery'].state)
        self.assertEqual(clock[0], driver._usage['reading']['recovery'].reset_at_ms)


class HostDrivenOnlyTests(unittest.TestCase):
    """Decision 691 M4: only a route the host runs is handed to it."""

    @requirements('S38-10', why_not_scenario='The CLI decision both wait paths use, checked directly on route data.')
    def test_the_cli_hands_only_host_driven_refusals_to_the_host(self):
        from tests.test_bridge import cli
        bridged = {'provider': 'claude', 'dispatch': 'bridge'}
        for reason in ('provider_exhausted', 'no_provider_allowance', 'no_eligible_provider'):
            self.assertTrue(cli._waits_for_usage(bridged, reason))
            self.assertFalse(cli._waits_for_usage({'provider': 'claude', 'dispatch': 'native'}, reason))
        self.assertFalse(cli._waits_for_usage(bridged, 'provider_api_key_present'))

    @requirements('S38-10', 'S38-6', why_not_scenario='The production resend with a fresh route the host cannot run, on fake clients; nothing is opened.')
    def test_a_fresh_route_the_host_cannot_run_ends_plainly_before_any_open(self):
        from contextlib import ExitStack
        clock = [10_000_000]
        driver = _review_driver(clock)
        _install_paths(driver)
        driver._usage['r'] = entry = _waiting_entry('r', clock[0], reset_source='account')
        native = {'provider': 'provider-a', 'availability': {}, 'model': 'm', 'effort': 'high', 'role': 'worker',
                  'verification_required': False, 'dispatch': 'native'}
        with ExitStack() as stack:
            fakes = _resend_patches(stack, snapshot=lambda *a, **k: __import__('types').SimpleNamespace(project_id='project'), route=native)
            driver._step_usage()
            driver._step_usage()
            fakes.open.assert_not_called()
        self.assertEqual('failed', entry['recovery'].state)
        self.assertTrue(entry['recovery'].message.isprintable())
        self.assertFalse(driver.busy())


class CutoffControlTests(unittest.TestCase):
    """Decision 691 M5: status and cancel reach a cut-off run's recovery first."""

    @requirements('S38-11', 'S38-4', why_not_scenario='The production control client with fake runtime hint, enrollment and frames; no socket.')
    def test_cancel_of_a_cut_off_run_cancels_its_recovery_while_the_control_service_still_answers(self):
        from codex_agents import client_runtime
        view = {'protocol': 1, 'state': 'usage_exhausted', 'reason_code': 'usage_exhausted', 'run_handle': 'hrn_' + 'a' * 48,
                'reset_at_ms': None, 'message': 'Waiting for usage; reset time is unknown.', 'resets': 0,
                'orchestration_handle': 'orc_' + 'b' * 48, 'replacement_run_handle': None}
        asked = []

        def driver(contexts, control, operation, *args, **options):
            asked.append(operation)
            return {**view, 'state': 'cancelled', 'reason_code': None} if operation == 'run.usage_cancel' else view

        control = mock.Mock()
        control.return_value.cancel.return_value = mock.Mock(observed_at_ns=1, result={'state': 'usage_exhausted'})
        control.return_value.status.return_value = mock.Mock(observed_at_ns=1, result={'state': 'usage_exhausted'})
        with mock.patch.object(client_runtime, 'read_runtime_hint', return_value=(object(), '/unused/c.sock', '/unused/r.sock')), \
                mock.patch.object(client_runtime, 'enroll_clients', return_value={}), \
                mock.patch.object(client_runtime, 'CollectorPaths'), \
                mock.patch.object(client_runtime, 'ControlClient', control), \
                mock.patch.object(client_runtime, '_run_driver', side_effect=driver):
            cancelled = client_runtime.run_control_client('/unused', '/unused', 'project.cancel', 'orc_' + 'b' * 48,
                                                          'hrn_' + 'a' * 48, 1, host_client='owner-1')
            status = client_runtime.run_control_client('/unused', '/unused', 'project.status', 'orc_' + 'b' * 48,
                                                       'hrn_' + 'a' * 48, 1, host_client='owner-1')
        self.assertEqual('cancelled', cancelled['state'])
        self.assertIn('run.usage_cancel', asked)
        self.assertEqual('usage_exhausted', status['state'])
        self.assertIn('reset_at_ms', status)


class ReadableResetTests(unittest.TestCase):
    """Decision 691 M6: people read the reset in local time with how long remains."""

    @requirements('S38-12', 'S38-1', why_not_scenario='The production client wait with a fake runtime hint and frame; the line is rendered for the local clock.')
    def test_the_wait_reply_shows_the_reset_in_local_time_and_how_long_remains(self):
        import time
        from codex_agents import client_runtime
        now = int(time.time() * 1000)
        reset = now + 2 * 3_600_000 + 60_000
        view = {'protocol': 1, 'state': 'waiting_for_usage', 'reason_code': 'waiting_for_usage',
                'run_handle': 'hrn_' + 'a' * 48, 'reset_at_ms': reset, 'resets': 0,
                'message': f'Waiting for usage; reset at {reset} milliseconds since the Unix epoch.',
                'orchestration_handle': 'orc_' + 'b' * 48, 'replacement_run_handle': None}
        with mock.patch.object(client_runtime, 'read_runtime_hint', return_value=(object(), '/unused/c.sock', '/unused/r.sock')), \
                mock.patch.object(client_runtime, 'enroll_clients', return_value={}), \
                mock.patch.object(client_runtime, 'CollectorPaths'), \
                mock.patch.object(client_runtime, '_run_driver', return_value=view):
            reply = client_runtime.wait_usage_client('/unused', '/unused', 'orc_' + 'b' * 48, {'id': 't'}, {}, {'attempt': 1},
                                                     {}, host_client='owner-1', reset_at_ms=reset)
        self.assertEqual(reset, reply['reset_at_ms'])
        self.assertNotIn('Unix epoch', reply['message'])
        self.assertIn(time.strftime('%H:%M', time.localtime(reset / 1000)), reply['message'])
        self.assertIn('about 2 hours', reply['message'])
        self.assertTrue(reply['message'].isprintable())
        passed = client_runtime.usage_message({**view, 'reset_at_ms': now - 1}, now_ms=now)
        self.assertIn('checking', passed['message'])


class ShortRateLimitTests(unittest.TestCase):
    @requirements('S38-2', why_not_scenario='Decision 691 L4: the structured adapter classifier, on frames only.')
    def test_a_short_rate_limit_is_not_a_usage_cutoff(self):
        from codex_agents.adapters.codex import usage_cutoff_event
        self.assertFalse(usage_cutoff_event({'type': 'turn.failed', 'error': {'code': 'rate_limit_exceeded'}}))
        self.assertTrue(usage_cutoff_event({'type': 'error', 'error': {'code': 'usage_limit_reached'}}))


class CutoffHoldDeadlineTests(unittest.TestCase):
    """Decision 696 (1): a cutoff's hold ends at the reset it was waiting for; a later window never extends it."""

    @requirements('S38-8', 'S38-3', why_not_scenario='The production hold over fake account snapshots and a fake clock; no socket.')
    def test_the_hold_ends_at_its_own_reset_even_when_the_snapshot_names_the_next_window(self):
        from codex_agents.admission_metadata import ProviderStateSnapshot
        cutoff_at, first, second = 10_000_000, 13_600_000, 31_600_000
        entry = {'cutoff': {'provider': 'provider-a', 'at': cutoff_at}}

        def view(reset, state='ample'):
            return ProviderStateSnapshot(project_id='project', evaluated_at_ms=0, providers={
                'provider-a': {'known': True, 'state': state, 'next_reset_ms': reset}})

        held = project_driver.RunDriver._held_snapshot(entry, view(first), cutoff_at + 60_000)
        self.assertEqual(('exhausted', first), (held.providers['provider-a']['state'],
                                                held.providers['provider-a']['next_reset_ms']))
        # After the awaited reset the account reads ample and names the next window: the hold is over.
        after = view(second)
        self.assertIs(after, project_driver.RunDriver._held_snapshot(entry, after, first + 1))
        self.assertEqual(first, entry['cutoff']['until'])


class UnconfirmedCancelTests(unittest.TestCase):
    """Decision 696 (2): once a recovery is found, a failed cancel is reported plainly, never the original run."""

    @requirements('S38-11', 'S38-4', why_not_scenario='The production control client with fake hint, enrollment and frames; no socket.')
    def test_a_failed_recovery_cancel_is_reported_unconfirmed_not_as_the_original_run(self):
        from codex_agents import client_runtime
        view = {'protocol': 1, 'state': 'usage_exhausted', 'reason_code': 'usage_exhausted', 'run_handle': 'hrn_' + 'a' * 48,
                'reset_at_ms': None, 'message': 'Waiting for usage; reset time is unknown.', 'resets': 0,
                'orchestration_handle': 'orc_' + 'b' * 48, 'replacement_run_handle': None}
        asked = []

        def driver(contexts, control, operation, *args, **options):
            asked.append(operation)
            if operation == 'run.usage_cancel':
                raise OSError('connection reset')
            return view

        control = mock.Mock()
        control.return_value.cancel.return_value = mock.Mock(observed_at_ns=1, result={'state': 'usage_exhausted'})
        with mock.patch.object(client_runtime, 'read_runtime_hint', return_value=(object(), '/unused/c.sock', '/unused/r.sock')), \
                mock.patch.object(client_runtime, 'enroll_clients', return_value={}), \
                mock.patch.object(client_runtime, 'CollectorPaths'), \
                mock.patch.object(client_runtime, 'ControlClient', control), \
                mock.patch.object(client_runtime, '_run_driver', side_effect=driver):
            reply = client_runtime.run_control_client('/unused', '/unused', 'project.cancel', 'orc_' + 'b' * 48,
                                                      'hrn_' + 'a' * 48, 1, host_client='owner-1')
        self.assertFalse(reply['ready'])
        self.assertIn('not confirmed', reply['error'])
        self.assertTrue(reply['error'].isprintable())
        control.return_value.cancel.assert_not_called()
        self.assertGreaterEqual(asked.count('run.usage_cancel'), 2)  # retried before reporting


class CandidateFollowupTests(unittest.TestCase):
    @requirements('CAND2-1', why_not_scenario='Real private journal and released host lock; collector identity and CLI trust checks are mocked without sockets or service starts.')
    def test_stopped_service_status_and_cancel_print_exact_line_without_starting(self):
        import contextlib
        import io
        import os
        from pathlib import Path
        import sys
        import tempfile
        from codex_agents import client_runtime, project_host_client
        from tests.test_bridge import cli
        line = "CoCoLo's service is stopped; the waiting request resumes when it starts"
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary).resolve()
            state_root, project = root / 'state', root / 'project'
            state_root.mkdir(mode=0o700)
            project.mkdir()
            (state_root / 'digest.key').write_bytes(b'k' * 32)
            os.chmod(state_root / 'digest.key', 0o600)
            state = client_runtime.CollectorPaths(state_root)
            runtime = client_runtime.runtime_directory(state, project)
            runtime.mkdir(parents=True, mode=0o700)
            (runtime / 'host.lock').touch(mode=0o600)
            directory = state_root / 'projects' / 'project-1'
            directory.mkdir(parents=True, mode=0o700)
            journal = directory / 'usage-recovery.json'
            entry = _waiting_entry('hrn_' + 'a' * 48, 1000)
            entry['recovery'].owner = cli._host_client()
            from codex_agents.learning_contracts import canonical_json
            journal.write_bytes(canonical_json({'version': 1, 'project_id': 'project-1', 'requests': {
                'hrn_' + 'a' * 48: {'recovery': entry['recovery'].snapshot(), 'originals': entry['originals']}}}))
            os.chmod(journal, 0o600)
            before = journal.read_bytes()
            for command in ('learning-run-status', 'learning-cancel-run'):
                output = io.StringIO()
                with self.subTest(command=command), \
                        mock.patch.object(sys, 'argv', ['cli', command, '--state-root', str(state_root),
                            '--project-root', str(project), '--orchestration-handle', 'orc_' + 'b' * 48,
                            '--run-handle', 'hrn_' + 'a' * 48]), \
                        mock.patch.object(cli, '_require_protected_runtime'), \
                        mock.patch.object(cli, '_require_own_roots'), \
                        mock.patch.object(cli, '_start_project_host') as start, \
                        mock.patch.object(project_host_client, 'ensure_project_host') as ensure, \
                        mock.patch.object(client_runtime, '_usage_recovery', return_value=None), \
                        mock.patch.object(client_runtime, 'CollectorClient') as collector, \
                        mock.patch.object(client_runtime, 'read_runtime_hint', side_effect=ValueError()), \
                        mock.patch.object(client_runtime, '_lost_run', return_value=None), \
                        contextlib.redirect_stdout(output):
                    collector.return_value.project.return_value = 'project-1'
                    self.assertEqual(2, cli.main())
                    self.assertEqual(line + '\n', output.getvalue())
                    start.assert_not_called()
                    ensure.assert_not_called()
                    self.assertEqual(before, journal.read_bytes())

    @requirements('CAND2-2', why_not_scenario='The real queue, journal reload and client rendering use synthetic scope validation and no sockets or provider work.')
    def test_identical_rerun_after_giveup_or_cancel_is_fresh_and_names_past_recovery(self):
        from pathlib import Path
        import tempfile
        from types import SimpleNamespace
        from codex_agents import client_runtime
        note = 'An earlier recovery for this request ended; this is a new request.'
        value = {'purpose': 'usage_wait', 'orchestration_handle': 'orchestration',
                 'assignment': {}, 'task': {'id': 'PRIVATE INPUT'}, 'route': {},
                 'parent_grant': {}, 'reset_at_ms': 1000}
        request = {'run_handle': 'request', 'inputs_digest': 'digest'}
        for terminal in ('failed', 'cancelled'):
            with self.subTest(terminal=terminal), tempfile.TemporaryDirectory() as temporary:
                driver = object.__new__(project_driver.RunDriver)
                driver._scope = SimpleNamespace(project_id='project')
                driver._usage_path = Path(temporary) / 'usage-recovery.json'
                driver._usage, driver._runs = {}, {}
                with mock.patch.object(project_driver, 'OpenScopeContext'), \
                        mock.patch.object(project_driver, 'open_inputs_digest', return_value='digest'):
                    driver._queue_usage(request, value, 'owner')
                    old = driver._usage['request']['recovery']
                    old.refused(reset_at_ms=1000)
                    old.resume(now_ms=1000, actor='cocolo', resend=lambda task: {
                        'ready': False, 'reason_code': 'provider_exhausted', 'reset_at_ms': 2000})
                    old.resume(now_ms=2000, actor='cocolo', resend=lambda task: {
                        'ready': False, 'reason_code': 'provider_exhausted', 'reset_at_ms': 3000})
                    if terminal == 'cancelled':
                        old.cancel(actor='owner')
                    driver._persist_usage()
                    driver._load_usage()
                    with self.assertRaisesRegex(project_driver.HistoryError, 'history_not_authorized'):
                        driver._queue_usage(request, value, 'foreign')
                    driver._queue_usage(request, value, 'owner')
                    fresh = driver._usage['request']['recovery']
                    self.assertEqual(('waiting_for_usage', 0, 0, False),
                        (fresh.state, fresh.resets, fresh.fresh_resends, fresh.mid_run))
                    reply = client_runtime.usage_message(driver._usage_view('request'), now_ms=0)
                    self.assertEqual(note + ' Waiting for usage; it resets at ' ,
                                     reply['message'][:len(note + ' Waiting for usage; it resets at ')])
                    self.assertNotIn('PRIVATE INPUT', reply['message'])
                    first = fresh.snapshot()
                    driver._queue_usage(request, value, 'owner')
                    self.assertEqual(first, driver._usage['request']['recovery'].snapshot())
                    driver._load_usage()
                    self.assertEqual(first, driver._usage['request']['recovery'].snapshot())

    @requirements('CAND2-2', why_not_scenario='Synthetic queue entries preserve ongoing recovery and cleanup authority without sockets or provider work.')
    def test_rerun_never_replaces_live_recovery_or_pending_cleanup(self):
        value = {'purpose': 'usage_wait', 'orchestration_handle': 'orchestration',
                 'assignment': {}, 'task': {'id': 'task'}, 'route': {},
                 'parent_grant': {}, 'reset_at_ms': 1000}
        request = {'run_handle': 'request', 'inputs_digest': 'digest'}
        for state, pending in [('waiting_for_usage', None), ('usage_exhausted', None),
                               ('resending', None), ('running', None), ('cancelled', 'future'),
                               ('failed', 'future'), ('cancelled', 'active'), ('failed', 'active')]:
            with self.subTest(state=state, pending=pending):
                driver = object.__new__(project_driver.RunDriver)
                driver._scope = mock.Mock()
                driver._runs = {('old-run', 1): object()} if pending == 'active' else {}
                recovery = project_driver.UsageRecovery('request', value['task'], owner='owner')
                recovery.state, recovery.resets = state, 1
                entry = {'recovery': recovery, 'originals': value,
                         'future': mock.Mock() if pending == 'future' else None,
                         'active': ('old-run', 1) if pending == 'active' else None}
                driver._usage = {'request': entry}
                with mock.patch.object(project_driver, 'OpenScopeContext'), \
                        mock.patch.object(project_driver, 'open_inputs_digest', return_value='digest'):
                    driver._queue_usage(request, value, 'owner')
                self.assertIs(entry, driver._usage['request'])
                self.assertEqual((state, 1), (recovery.state, recovery.resets))

    @requirements('CAND2-2', why_not_scenario='The queue resets cutoff counters and accepts a newly measured reset on an otherwise identical finished request, using synthetic scope checks.')
    def test_cutoff_rerun_resets_fresh_resend_budget_with_updated_reset_metadata(self):
        value = {'purpose': 'usage_wait', 'orchestration_handle': 'orchestration',
                 'assignment': {}, 'task': {'id': 'task'}, 'route': {},
                 'parent_grant': {}, 'reset_at_ms': 1000}
        request = {'run_handle': 'request', 'inputs_digest': 'digest'}
        for terminal in ('failed', 'cancelled'):
            with self.subTest(terminal=terminal):
                driver = object.__new__(project_driver.RunDriver)
                driver._scope, driver._runs = mock.Mock(), {}
                old = project_driver.UsageRecovery('request', value['task'], owner='owner')
                old.exhausted(reset_at_ms=1000, discard=lambda _: None, partial=None)
                old.resume(now_ms=1000, actor='cocolo', resend=lambda task: {'ready': True})
                old.exhausted(reset_at_ms=2000, discard=lambda _: None, partial=None)
                if terminal == 'cancelled':
                    old.cancel(actor='owner')
                self.assertEqual((terminal, 1, 1, True),
                                 (old.state, old.resets, old.fresh_resends, old.mid_run))
                driver._usage = {'request': {'recovery': old, 'originals': deepcopy(value), 'future': None}}
                with mock.patch.object(project_driver, 'OpenScopeContext'), \
                        mock.patch.object(project_driver, 'open_inputs_digest', return_value='digest'):
                    with self.assertRaisesRegex(project_driver.HistoryError, 'history_not_authorized'):
                        driver._queue_usage(request, {**value, 'task': {'id': 'changed'}}, 'owner')
                    driver._queue_usage(request, {**value, 'reset_at_ms': 5000}, 'owner')
                fresh = driver._usage['request']['recovery']
                self.assertEqual(('waiting_for_usage', 5000, 0, 0, False),
                                 (fresh.state, fresh.reset_at_ms, fresh.resets, fresh.fresh_resends, fresh.mid_run))
                self.assertEqual('caller', driver._usage['request']['reset_source'])


class CandidateCorrectionTests(unittest.TestCase):
    def control_case(self, command, entries, *, starting=False, collector_down=False):
        import contextlib
        import fcntl
        import io
        import os
        from pathlib import Path
        import sys
        import tempfile
        from codex_agents import client_runtime, project_host_client
        from codex_agents.learning_contracts import canonical_json
        from tests.test_bridge import cli
        with tempfile.TemporaryDirectory() as temporary, contextlib.ExitStack() as stack:
            root = Path(temporary).resolve()
            state_root, project = root / 'state', root / 'project'
            state_root.mkdir(mode=0o700)
            project.mkdir()
            (state_root / 'digest.key').write_bytes(b'k' * 32)
            os.chmod(state_root / 'digest.key', 0o600)
            state = client_runtime.CollectorPaths(state_root)
            runtime = client_runtime.runtime_directory(state, project)
            runtime.mkdir(parents=True, mode=0o700)
            (runtime / 'host.lock').touch(mode=0o600)
            (runtime / 'hint.lock').touch(mode=0o600)
            if starting:
                lock = stack.enter_context((runtime / 'hint.lock').open('rb'))
                fcntl.flock(lock, fcntl.LOCK_EX)
            directory = state_root / 'projects' / 'project-1'
            directory.mkdir(parents=True, mode=0o700)
            journal = directory / 'usage-recovery.json'
            requests = {}
            for handle, status in entries:
                entry = _waiting_entry(handle, 1000)
                entry['recovery'].state = status
                entry['recovery'].owner = cli._host_client()
                requests[handle] = {'recovery': entry['recovery'].snapshot(), 'originals': entry['originals']}
            journal.write_bytes(canonical_json({'version': 1, 'project_id': 'project-1', 'requests': requests}))
            os.chmod(journal, 0o600)
            before = journal.read_bytes()
            output = io.StringIO()
            with mock.patch.object(sys, 'argv', ['cli', command, '--state-root', str(state_root),
                    '--project-root', str(project), '--orchestration-handle', 'orc_' + 'b' * 48,
                    '--run-handle', 'hrn_' + 'a' * 48]), \
                    mock.patch.object(cli, '_require_protected_runtime'), \
                    mock.patch.object(cli, '_require_own_roots'), \
                    mock.patch.object(cli, '_start_project_host') as start, \
                    mock.patch.object(project_host_client, 'ensure_project_host') as ensure, \
                    mock.patch.object(client_runtime, '_usage_recovery', return_value=None), \
                    mock.patch.object(client_runtime, 'CollectorClient') as collector, \
                    mock.patch.object(client_runtime, 'read_runtime_hint', side_effect=ValueError()), \
                    mock.patch.object(client_runtime, '_lost_run', return_value=None), \
                    contextlib.redirect_stdout(output):
                collector.return_value.project.return_value = 'project-1'
                if collector_down:
                    collector.return_value.project.side_effect = OSError('collector down')
                self.assertEqual(2, cli.main())
                start.assert_not_called()
                ensure.assert_not_called()
                self.assertEqual(before, journal.read_bytes())
            return output.getvalue()

    @requirements('CAND2-1', why_not_scenario='CLI over real private journals and released locks, with transport mocked; no services or sockets.')
    def test_finished_only_or_another_waiting_handle_keeps_existing_refusal(self):
        import json
        handle, other = 'hrn_' + 'a' * 48, 'hrn_' + 'c' * 48
        for command in ('learning-run-status', 'learning-cancel-run'):
            for entries in ([(handle, 'failed')], [(handle, 'cancelled')], [(handle, 'running')],
                            [(other, 'waiting_for_usage')], [(handle, 'failed'), (other, 'waiting_for_usage')]):
                with self.subTest(command=command, entries=entries):
                    output = self.control_case(command, entries)
                    self.assertNotIn('resumes', output)
                    self.assertEqual('run control refused', json.loads(output)['error'])

    @requirements('CAND2-1', why_not_scenario='Real read-only journal metadata for each pending state; transport mocked without service starts.')
    def test_requested_waiting_handle_gets_stopped_line(self):
        for command in ('learning-run-status', 'learning-cancel-run'):
            for state in ('waiting_for_usage', 'usage_exhausted', 'resending'):
                with self.subTest(command=command, state=state):
                    self.assertEqual("CoCoLo's service is stopped; the waiting request resumes when it starts\n",
                        self.control_case(command, [('hrn_' + 'a' * 48, state)]))

    @requirements('CAND2-1', why_not_scenario='A real exclusively held hint lock simulates the startup interval before the host takes host.lock; no process or socket.')
    def test_starting_host_says_starting_without_claiming_stopped(self):
        for command in ('learning-run-status', 'learning-cancel-run'):
            with self.subTest(command=command):
                output = self.control_case(command, [('hrn_' + 'a' * 48, 'waiting_for_usage')], starting=True)
                self.assertIn('service is starting', output)
                self.assertNotIn('stopped', output)
                self.assertNotIn('resumes', output)

    @requirements('CAND2-1', why_not_scenario='Collector transport failure with a real waiting journal and released lock pins the existing fallback answer.')
    def test_collector_also_down_keeps_existing_refusal(self):
        import json
        for command in ('learning-run-status', 'learning-cancel-run'):
            with self.subTest(command=command):
                output = self.control_case(command, [('hrn_' + 'a' * 48, 'waiting_for_usage')], collector_down=True)
                self.assertNotIn('resumes', output)
                self.assertEqual('run control refused', json.loads(output)['error'])

    @requirements('CAND2-2', 'S38-6', why_not_scenario='Real queue persistence and reload after an ambiguous resend, with scope checks mocked; no sends or sockets.')
    def test_uncertain_resend_cannot_be_reopened_fresh_after_reload(self):
        from pathlib import Path
        import tempfile
        from types import SimpleNamespace
        value = {'purpose': 'usage_wait', 'orchestration_handle': 'orchestration',
                 'assignment': {}, 'task': {'id': 'task'}, 'route': {},
                 'parent_grant': {}, 'reset_at_ms': 1000}
        request = {'run_handle': 'request', 'inputs_digest': 'digest'}
        for failed_before_reload in (True, False):
            with self.subTest(failed_before_reload=failed_before_reload), tempfile.TemporaryDirectory() as temporary:
                driver = object.__new__(project_driver.RunDriver)
                driver._scope = SimpleNamespace(project_id='project')
                driver._usage_path = Path(temporary) / 'usage-recovery.json'
                driver._usage, driver._runs = {}, {}
                with mock.patch.object(project_driver, 'OpenScopeContext'), \
                        mock.patch.object(project_driver, 'open_inputs_digest', return_value='digest'):
                    driver._queue_usage(request, value, 'owner')
                    recovery = driver._usage['request']['recovery']
                    recovery.begin_resend(now_ms=1000, actor='cocolo')
                    if failed_before_reload:
                        recovery.interrupted()
                    driver._persist_usage()
                    driver._load_usage()
                    before = driver._usage['request']['recovery'].snapshot()
                    self.assertEqual(('failed', 1), (before['state'], before['resets']))
                    driver._queue_usage(request, value, 'owner')
                    self.assertEqual(before, driver._usage['request']['recovery'].snapshot())
                    self.assertNotIn('new request', driver._usage_view('request')['message'])
                    driver._load_usage()
                    self.assertEqual(before, driver._usage['request']['recovery'].snapshot())
