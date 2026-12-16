"""GL-CUS-6: real ledger/project stores and U11 custody; synthetic engines only."""
from concurrent.futures import Future
from contextlib import nullcontext
from dataclasses import replace
from pathlib import Path
import time
from types import SimpleNamespace
import unittest
from unittest import mock

import tests.support  # noqa: F401
from test_framework import requirements
from tests import test_account_claim_storage as claims, test_bridge
from tests.login_identity_support import fixture_bind_identity
from tests.test_container_launch_journal import fake_launcher
from tests.test_run_network import FakeNetPodman
from codex_agents import container_launch, container_runtime, launch_journal, run_network, project_driver
from codex_agents.adapters.codex import CodexAdapter
from codex_agents.learning_contracts import canonical_json, keyed_digest, parse_bounded_json
from codex_agents.result_contracts import ResultLeaseBinding
from codex_agents.account_api import AccountRequest, ACCOUNT_PROTOCOL_VERSION, account_request_digest
from codex_agents.history_contracts import HistoryError
from codex_agents.lost_run_contracts import SettleLostInput
from codex_agents import bridge
from codex_agents.learning_store import LearningLedger
from codex_agents.login_store import LoginStore, IdentityLockBusy


def tearDownModule():
    # 109-F guard: no git-less project template may outlive this module's mocked-git fixtures.
    leaked = [str(path) for path in test_bridge._PROJECT_TEMPLATE if not (path / '.git').exists()]
    if leaked:
        raise AssertionError(f'a project template built without git leaked into the process: {leaked}')


@requirements('GL-CUS-6', 'GL-ID-1', why_not_scenario='Real account/project stores and composite journal with synthetic engines; no services or sockets.')
class RealLedgerRecoveryTests(unittest.TestCase):
    def setUp(self, *, launcher_factory=fake_launcher):
        self.fixture = claims.AccountClaimStorageTests(methodName='runTest')
        # Account metadata needs no git history; never run git init/add/commit.
        # 109-F: the process-wide git project template (test_bridge.project_template) is built lazily by the first
        # fixture; built under this mock it has no .git and every later test in the process copies that.
        # Keep only a template that existed before this mock; the next real test builds its own.
        templates = list(test_bridge._PROJECT_TEMPLATE)
        with mock.patch.object(test_bridge, 'git', return_value=''):
            try:
                self.fixture.setUp()
            finally:
                test_bridge._PROJECT_TEMPLATE[:] = templates
        self.addCleanup(self.fixture.doCleanups)
        f = self.fixture
        self.ledger = f.ledger
        self.assertIsInstance(self.ledger, LearningLedger)
        self.lease = f.arm()
        self.launcher = launcher_factory(self)
        self.addCleanup(self.launcher.close)
        old_workspace = Path(self.workspace)
        # Synthetic exported workspace, outside the fake host's protected scratch.
        # The legacy cleanup double has its own isolated base; no control data is mounted.
        shared = old_workspace.parent / 'recovery-exports'
        self.workspace = str(shared / bridge.SCRATCH_CONTAINER / "prepare-recovery")
        Path(self.workspace).mkdir(parents=True, mode=0o700)
        self.enterContext(mock.patch.object(bridge, "scratch_base", return_value=shared))
        old = self.launcher.runtime
        self.launcher.runtime = container_launch.TrustedContainerRuntime(f.project, runner=self.podman,
            platform=old.platform,
            host_files=self.host, workspace_base=Path(self.workspace).parent, state_root=old.state_root,
            monotonic=self.clock.monotonic, sleep=self.clock.sleep)
        self.launcher.config = replace(self.launcher.config, login_names=(('codex', 'reader'),))
        self.token = self.launcher.intent(run_handle=f.scope.run_handle, attempt=f.scope.attempt,
            host_client='codex-host-v1', lease=f.scope.as_data(), identity_digest=f.base.launch.identity_digest,
            claim_request_id=f.scope.claim_request_id, storage_evidence=f.evidence, workspace=self.workspace)
        self.journal.runner_custody(self.token)
        self.intent_before_receipt = self.journal.entry(self.token)
        self.receipt = f.call()
        self.assertEqual('claimed', self.receipt['state'])
        self.journal.admitted(self.token, self.receipt['bridge_run_id'], self.receipt['deadline_at_ms'])
        self.store = LoginStore(self.launcher.runtime.state_root)
        self.admitted = f.base.identity['account_fingerprint']
        fixture_bind_identity(self.store, 'codex', 'reader', self.admitted)
        self.launcher.admit_dispatch(f.scope.run_handle, 'codex', self.admitted)
        self.launcher.bind_observation(f.scope.run_handle, self.admitted)
        self.netpod = FakeNetPodman()
        records = getattr(self, 'network_records', shared / 'records')
        records.mkdir(mode=0o700, parents=True, exist_ok=True)
        self.networks = run_network.RunNetworks(f.project, str(records), self.launcher.config.image,
            runner=self.netpod, state_root=str(self.launcher.runtime.state_root))
        self.launcher.networks_for = lambda runtime: self.networks
        call = type(self.podman).__call__
        def engine(runner, args, timeout):
            if list(args[:2]) == ['network', 'inspect']:
                return self.netpod(args, timeout)
            return call(runner, args, timeout)
        self.enterContext(mock.patch.object(type(self.podman), '__call__', engine))
        self.started = self.launcher.start_dispatch(self.receipt['bridge_run_id'], CodexAdapter(), {'prompt': 'fixture'},
            workspace=self.workspace, run_tag='0' * 32, deadline_ns=time.monotonic_ns() + 60_000_000_000)
        # After-observation consumes the binding while runtime still owns the writer.
        self.dispatch_login = self.launcher._bound[self.started.token][1]
        self.journal.helpers(self.token, 'pending')
        self.capacity_requests = []
        self.replies = []
        self.before_usage = self.usage()

    def usage(self):
        return [tuple(row) for row in self.ledger._connection.execute(
            "SELECT record_id,record_type,content FROM records ORDER BY record_id")]

    def binding(self):
        return tuple(self.ledger._connection.execute(
            'SELECT binding_state,abandoned_reason FROM host_run_bindings WHERE run_id=?',
            (self.fixture.scope.run_id,)).fetchone())

    def slot(self):
        return tuple(self.ledger._connection.execute(
            "SELECT state,release_kind FROM run_holds WHERE kind='run_slot' AND identity=?",
            (keyed_digest(self.fixture.key, self.fixture.scope.run_handle),)).fetchone())

    def client(self, *args, **kwargs):
        # Only the socket transport is replaced: requests use the driver's enrolled
        # custody and the real account views, ledger and signed closure.
        f = self.fixture
        custody = parse_bounded_json(self.driver._call.context)
        binding = ResultLeaseBinding(**custody['lease'])
        options = dict(runtime_digest=binding.runtime_digest, caller_scope='a' * 64,
                       storage_binding=binding, storage_evidence=bytes.fromhex(custody['storage_evidence']))
        def settle(request, *, request_id):
            reply = f.base.views.settle_lost_run(f.project, settle=request, **options)
            if getattr(request, 'capacity_only', False):
                self.capacity_requests.append(request)
            else:
                self.replies.append(reply)
            return reply
        def closure(request, *, request_id):
            wire = AccountRequest(ACCOUNT_PROTOCOL_VERSION, 'account.lost_run_closure', request_id,
                                  f.project, binding.runtime_digest, request.payload())
            return f.base.views.lost_run_closure(f.project, settle=request,
                request_digest=account_request_digest(wire), **options)
        def fence(request, *, request_id):
            return f.base.views.fence_claim(f.project, fence=request, **options)
        return SimpleNamespace(settle_lost_run=settle, lost_run_closure=closure, fence_claim=fence)

    def writer(self, operation, *args, **kwargs):
        # Synchronous transport for the real project writer; no arbitration here.
        self.steps.append(operation)
        try:
            result = getattr(self.fixture.store, operation)(*args, **kwargs)
        except HistoryError as error:
            self.conflicts.append((operation, error.reason_code))
            return SimpleNamespace(state='failed', reason=error.reason_code)
        return SimpleNamespace(state='done', result=result)

    def restart(self):
        self.journal.release()
        self.journal = launch_journal.LaunchJournal(self.journal.directory)
        self.addCleanup(self.journal.release)
        self.launcher = container_launch.ContainerLauncher(self.launcher.runtime, self.journal,
            self.launcher.config, clock=self.clock.monotonic)
        self.launcher.networks_for = lambda runtime: self.networks
        self.addCleanup(self.launcher.close)
        self.live_driver()

    def live_driver(self):
        self.driver = object.__new__(project_driver.RunDriver)
        self.driver._containers, self.driver._journal = self.launcher, self.journal
        self.driver._recovery, self.driver._clock = None, self.clock.monotonic
        self.driver._scope = SimpleNamespace(project_id=self.fixture.project)
        self.driver._account, self.driver._call = None, SimpleNamespace()
        self.driver._exiting = False
        self.driver._settled_checked, self.driver._settled_retry = frozenset(), {}
        self.steps, self.conflicts = [], []
        self.driver._runtime = SimpleNamespace(persistence=SimpleNamespace(
            account_settlement=self.writer,
            arbitrate_publication=lambda *a: self.writer('arbitrate_publication', *a)))
        self.recovery = self.driver._container_recovery()

    def sweep(self):
        with mock.patch.object(project_driver, 'AccountClient', self.client):
            return self.driver._settle_lost(own=False)

    def assert_sweep(self):
        result = self.sweep()
        state = 'released' if (self.journal.entry(self.token) or {}).get('state') == 'settled' else 'held'
        entry = self.journal.entry(self.token) or self.journal.entry(self.receipt['bridge_run_id'])
        if entry is not None and entry.get('state') is None:
            self.assertFalse(result.complete)
        elif entry is not None or result:
            self.assertEqual({self.fixture.scope.run_handle: ('codex-host-v1', state)}, result)
            self.assertEqual(state == 'held', self.fixture.scope.run_handle in result.pending)
        return result

    def finish_helpers(self):
        self.journal.helpers(self.token, 'gone')
        self.clock.now += container_launch.STOP_RETRY_MAX_SECONDS

    def assert_settled(self, *, slot_kind='lost'):
        self.assertIs(project_driver.RunDriver._settle_recovered, getattr(self.recovery._settle, "__func__", None),
                         "recovery must use the production driver callback")
        self.assertEqual(('abandoned', 'service_lost'), self.binding())
        self.assertIn('arbitrate_publication', self.steps)
        self.assertIn('open_account_settlement', self.steps)
        self.assertEqual([], self.conflicts)
        self.assertEqual(('released', slot_kind), self.slot())
        self.assertEqual('settled', self.journal.entry(self.token)['state'])
        self.assertEqual(self.before_usage, self.usage())
        self.assertFalse(Path(self.workspace).exists())
        settlements = self.fixture.store._connection.execute(
            'SELECT run_handle,attempt,release_kind FROM project_account_settlements').fetchall()
        self.assertEqual([(self.fixture.scope.run_handle, self.fixture.scope.attempt, 'lost')],
                         [tuple(row) for row in settlements])

    def test_container_route_crash_settles_once_on_the_real_ledger(self):
        self.launcher.observe_after(self.started, self.admitted)
        self.restart()
        self.assert_sweep()
        self.assertTrue(self.journal.entry(self.token)['container_gone'])
        self.assertEqual(('held', None), self.slot())
        self.assertEqual(('pending', None), self.binding())
        self.assertEqual([], self.replies)
        self.finish_helpers()
        self.sweep()
        self.assert_settled()
        self.assertEqual(1, len(self.replies))
        self.assert_sweep()
        self.assertEqual(1, len(self.replies))
        self.assertEqual(1, len(self.podman.commands('stop')))

    def test_identity_mismatch_recovery_never_settles_against_admitted_account(self):
        other = 'b2' * 32
        self.assertNotEqual(self.admitted, other)
        charged = self.ledger._connection.execute(
            'SELECT account_fingerprint FROM active_run_capacity WHERE run_id=?',
            (self.fixture.scope.run_id,)).fetchone()[0]
        self.assertEqual(self.admitted, charged)
        decision = self.launcher.observe_after(self.started, other)
        self.assertEqual(('identity_mismatch', None), (decision.outcome, decision.account_fingerprint))
        self.restart()
        self.podman.stop_does_nothing = self.podman.rm_fails = True
        self.assert_sweep()
        self.assertFalse(self.journal.entry(self.token)['container_gone'])
        self.assertEqual(('held', None), self.slot())
        self.assertEqual([], self.replies)
        self.podman.stop_does_nothing = self.podman.rm_fails = False
        self.clock.now += container_launch.STOP_RETRY_MAX_SECONDS
        self.sweep()
        self.finish_helpers()
        self.sweep()
        self.assert_settled()
        evidence = self.ledger._connection.execute(
            "SELECT evidence FROM run_holds WHERE kind='binding' AND identity=?",
            (keyed_digest(self.fixture.key, self.fixture.scope.run_handle),)).fetchone()[0]
        self.assertEqual('cocolo_login_identity_mismatch', parse_bounded_json(evidence.encode()).get('outcome'))
        store = LoginStore(self.launcher.runtime.state_root)
        self.assertIsNone(store.bound_identity('codex', 'reader'))
        attention = launch_journal.container_holds(self.journal.directory,
            state_root=self.launcher.runtime.state_root)['attention']
        self.assertTrue(any(self.started.name in text and 'not counted against the admitted account' in text
                            for text in attention), attention)
        with self.assertRaises(container_launch.ContainerLaunchRefused):
            self.launcher.admit_dispatch('hrn_' + '7' * 48, 'codex', self.admitted)
        self.assertEqual(self.before_usage, self.usage())

    def test_replayed_settlement_is_idempotent(self):
        self.launcher.observe_after(self.started, self.admitted)
        self.restart()
        self.sweep()
        self.finish_helpers()
        with mock.patch.object(self.journal, 'settled', side_effect=launch_journal.JournalError('crash before journal')):
            self.sweep()
        self.assertEqual(('abandoned', 'service_lost'), self.binding())
        self.assertEqual('gone', self.journal.entry(self.token)['state'])
        first = self.replies[0]
        self.assertFalse(first['known'])
        before = self.ledger._connection.total_changes
        self.restart()
        self.sweep()
        self.assert_settled()
        self.assertEqual({**first, 'known': True}, self.replies[-1])
        self.assertEqual(before, self.ledger._connection.total_changes)
        self.assertEqual(2, len(self.replies))
        self.assert_sweep()
        self.assertEqual(2, len(self.replies))

    def after_through_driver(self, fingerprint=None, *, failure=None, lost_before=False, path="ready", proven=True, expected_calls=1,
                             between_advances=None, cleanup="cleaned"):
        self.live_driver()
        driver = self.driver
        driver._preparation = None
        driver._memory = None
        run = project_driver._Run((self.fixture.scope.run_handle, self.fixture.scope.attempt),
            driver._scope, 'codex-host-v1', SimpleNamespace(route={'provider': 'codex'}),
            self.fixture.scope.run_id, 'synthetic-inputs', state='ready',
            persistence=object(), receipt=self.receipt, claim_sent=True, launch_token=self.token)
        driver._runs = {run.key: run}
        run.prepared_inputs = SimpleNamespace(worker=object())
        driver._runtime.pool = SimpleNamespace(supervisor=lambda _: SimpleNamespace(
            snapshot=lambda: {'state': cleanup, 'worker_returned': cleanup == 'cleaned'}))
        calls = []
        self.after_calls = calls
        def observe(provider, **options):
            calls.append((provider, options, driver._call.role, driver._call.host_client))
            self.assertEqual('gone', self.journal.entry(self.token)['state'],
                             'after observation requires the complete death proof first')
            self.assertNotIn(self.started.name, self.podman.containers)
            if failure is not None:
                raise failure
            return {'records': [] if fingerprint is None else [
                {'record_type': 'provider_identity', 'account_fingerprint': fingerprint}]}
        def submit(call, *args):
            future = Future()
            try:
                future.set_result(call(*args))
            except Exception as error:
                future.set_exception(error)
            return future
        driver._executor = SimpleNamespace(submit=submit, shutdown=lambda **_: None)
        driver._sweeper = driver._executor
        driver._runtime.persistence.snapshot = lambda _: {'state': 'committed'}
        driver._runtime.persistence.delivery = mock.Mock(side_effect=AssertionError(
            'terminal attempted before the contained after observation'))
        if lost_before:
            self.launcher._bound.clear()  # A restart lost the in-memory before binding.
        def account(*args, **kwargs):
            if driver._call.context is None:
                return SimpleNamespace(observe_provider=observe)
            return self.client(*args, **kwargs)
        with mock.patch.object(project_driver, 'AccountClient', account):
            if path == 'ready':
                if proven:
                    self.finish_helpers()
                    self.launcher.stop(self.started, 'run_ended', now=True)
                driver._advance(run)
                if between_advances is not None:
                    between_advances(run)
                    driver._advance(run)
                driver._advance(run)
            elif path == 'own':
                run.state = 'failed'
                self.launcher.stop(self.started, 'service_lost', now=True)
                self.finish_helpers()
                driver._settle_own_ended()
                self.assertEqual(1, len(calls), 'own settlement must first observe identity')
                if failure is None:
                    run.own_settle.result()
                else:
                    with self.assertRaises(project_driver.IdentityReconciliationPending):
                        run.own_settle.result()
            elif path in {'exit', 'exit-settle'}:
                self.finish_helpers()
                driver._removal_pool = None
                driver._owner_name, driver._preamble = 'u18-fixture', lambda *a: None
                driver._runtime.persistence.arbitrate_after_stop = lambda *a: self.writer(
                    'arbitrate_publication', *a).result
                driver._runtime.persistence.account_settlement_after_stop = lambda *a, **kw: self.writer(
                    *a, **kw).result
                with mock.patch.object(driver, '_stop_usage_executors'), \
                        mock.patch.object(project_driver, 'install_enrollment'):
                    self.exit_result = driver.settle_on_exit(settle=path == 'exit-settle')
            else:
                self.fail('unknown fixture path')
        self.assertEqual(expected_calls, len(calls), 'only a proven end permits the after observation')
        if not expected_calls:
            self.assertIsNone(self.journal.entry(self.token).get('identity_outcome'))
            self.assertEqual('unresolved', self.journal.entry(self.token)['identity_pending'])
            self.assertEqual([], self.replies)
            self.assertEqual(self.before_usage, self.usage())
            driver._runtime.persistence.delivery.assert_not_called()
            return run
        provider, options, role, host = calls[0]
        self.assertEqual(('codex', 'account', 'codex-host-v1'), (provider, role, host))
        self.assertEqual({'phase': 'after', 'run_handle': run.key[0],
                          'request_id': 'after-' + driver._id(run)}, options)
        driver._runtime.persistence.delivery.assert_not_called()
        return run

    def test_F1_driver_matching_after_settles_once_against_admitted(self):
        run = self.after_through_driver(self.admitted)
        self.assertEqual('reporting', run.state)
        self.assertEqual('admitted', self.journal.entry(self.token)['identity_outcome'])
        self.finish_helpers()
        self.restart()
        self.sweep()
        self.assert_settled()
        self.assertEqual(self.admitted, self.ledger._connection.execute(
            'SELECT account_fingerprint FROM active_run_capacity WHERE run_id=?',
            (self.fixture.scope.run_id,)).fetchone()[0])
        self.sweep()
        self.assertEqual(1, len(self.replies))

    def test_F1_driver_mismatch_after_never_charges_admitted(self):
        run = self.after_through_driver('b2' * 32)
        self.assertEqual(('failed', container_launch.IDENTITY_MISMATCH), (run.state, run.reason))
        self.finish_helpers()
        self.restart()
        self.sweep()
        self.assert_settled()
        self.assertIsNone(self.store.bound_identity('codex', 'reader'))
        evidence = self.ledger._connection.execute(
            "SELECT evidence FROM run_holds WHERE kind='binding' AND identity=?",
            (keyed_digest(self.fixture.key, self.fixture.scope.run_handle),)).fetchone()[0]
        self.assertEqual(container_launch.IDENTITY_MISMATCH, parse_bounded_json(evidence.encode())['outcome'])
        self.assertTrue(any('not counted against the admitted account' in text for text in
            launch_journal.container_holds(self.journal.directory,
                state_root=self.launcher.runtime.state_root)['attention']))
        self.assertEqual(1, len(self.replies))

    def assert_after_uncertain(self, **options):
        run = self.after_through_driver(**options)
        self.assertEqual('failed', run.state)
        self.assertIsNone(self.journal.entry(self.token).get('identity_outcome'))
        self.finish_helpers()
        self.restart()
        self.sweep()
        self.assert_identity_settlement_held()
        self.assertEqual([], self.replies)

    def test_F1_driver_failed_after_holds_settlement(self):
        self.assert_after_uncertain(failure=OSError('observation failed'))

    def test_F1_driver_refused_after_holds_settlement(self):
        self.assert_after_uncertain(fingerprint=None)

    def test_F1_driver_lost_before_binding_holds_settlement(self):
        self.assert_after_uncertain(fingerprint=self.admitted, lost_before=True)

    def test_F1_failed_child_observes_before_own_settlement(self):
        self.after_through_driver(self.admitted, path='own')
        self.assertEqual(1, len(self.replies))
        self.assertEqual(('abandoned', 'service_lost'), self.binding())
        self.restart()
        self.sweep()
        self.assert_settled()

    def test_F1_failed_child_observation_failure_only_releases_capacity(self):
        self.after_through_driver(failure=OSError('observation failed'), path='own')
        self.assertEqual([], self.replies)
        self.assertEqual(('pending', None), self.binding())
        self.assertEqual(('released', 'process_gone'), self.slot())
        self.restart()
        self.sweep()
        self.assert_identity_settlement_held()

    def test_F1_shutdown_without_settlement_records_after_for_c4(self):
        self.after_through_driver(self.admitted, path='exit')
        self.assertEqual('admitted', self.journal.entry(self.token)['identity_outcome'])
        self.assertEqual([], self.replies)
        self.assertEqual(('held', None), self.slot())
        self.assertNotIn(self.started.name, self.podman.containers)
        self.restart()
        self.sweep()
        self.assert_settled()

    def test_F1_shutdown_observation_failure_stays_held_after_restart(self):
        self.after_through_driver(failure=OSError('observation failed'), path='exit')
        self.assertIsNone(self.journal.entry(self.token).get('identity_outcome'))
        self.restart()
        self.sweep()
        self.assert_identity_settlement_held()

    def test_H1_shutdown_surviving_stop_never_observes_or_settles(self):
        self.podman.stop_does_nothing = self.podman.rm_fails = True
        self.after_through_driver(self.admitted, path='exit-settle', expected_calls=0)
        self.assertFalse(self.exit_result)
        self.assertIn(self.started.name, self.podman.containers)
        self.assertEqual(('held', None), self.slot())
        self.restart()
        self.sweep()
        self.assertEqual([], self.replies)
        self.assertEqual(('pending', None), self.binding())
        self.assertEqual(self.before_usage, self.usage())

    def test_H1_shutdown_proves_gone_before_observation_and_settles_once(self):
        self.after_through_driver(self.admitted, path='exit-settle')
        self.assertTrue(self.exit_result)
        self.assertEqual(1, len(self.replies))
        self.assertTrue(self.podman.commands('stop'))
        self.assertEqual('settled', self.journal.entry(self.token)['state'])
        self.assertEqual('admitted', self.journal.entry(self.token)['identity_outcome'])
        self.assert_settled()
        self.restart()
        self.sweep()
        self.assertEqual('settled', self.journal.entry(self.token)['state'])
        self.assertEqual(('abandoned', 'service_lost'), self.binding())
        self.assertEqual(self.before_usage, self.usage())
        self.sweep()
        self.assertEqual(1, len(self.replies))

    def test_H2_committed_waits_for_death_proof_then_observes(self):
        def prove(run):
            self.assertEqual([], self.after_calls, 'committed is not death proof')
            self.assertFalse(run.after_identity_checked, 'an early check must stay retryable')
            self.assertEqual('unresolved', self.journal.entry(self.token)['identity_pending'])
            self.finish_helpers()
            self.assertTrue(self.launcher.stop(self.started, 'run_ended', now=True))
        run = self.after_through_driver(self.admitted, proven=False, between_advances=prove)
        self.assertEqual('reporting', run.state)
        self.assertEqual('admitted', self.journal.entry(self.token)['identity_outcome'])

    def test_H2_unavailable_death_proof_keeps_identity_unresolved(self):
        run = self.after_through_driver(self.admitted, proven=False, expected_calls=0)
        self.assertEqual('ready', run.state)
        self.assertEqual(('held', None), self.slot())
        self.assertEqual(('pending', None), self.binding())

    def test_H2_unconfirmed_tracked_cleanup_does_not_observe(self):
        run = self.after_through_driver(self.admitted, cleanup='unknown', expected_calls=0)
        self.assertEqual('ready', run.state)
        self.assertEqual('gone', self.journal.entry(self.token)['state'])
        self.restart()
        self.sweep()
        self.assert_identity_settlement_held()

    def recovery_after(self, *, fingerprint=None, failure=None, survives=False):
        self.podman.stop_does_nothing = self.podman.rm_fails = True
        self.after_through_driver(self.admitted, path='exit-settle', expected_calls=0)
        self.assertEqual('stop_failed', self.journal.entry(self.token)['state'])
        self.restart()
        self.assertEqual({}, self.launcher._bound)
        self.podman.stop_does_nothing = self.podman.rm_fails = survives
        calls = []
        def observe(provider, **options):
            calls.append((provider, options, self.driver._call.role, self.driver._call.host_client))
            self.assertTrue(self.journal.custody_closed(self.token))
            self.assertEqual('gone', self.journal.entry(self.token)['state'])
            self.assertNotIn(self.started.name, self.podman.containers)
            if failure is not None:
                raise failure
            return {'records': [{'record_type': 'provider_identity',
                                 'account_fingerprint': fingerprint or self.admitted}]}
        def account(*args, **kwargs):
            if self.driver._call.context is None:
                return SimpleNamespace(observe_provider=observe)
            return self.client(*args, **kwargs)
        with mock.patch.object(project_driver, 'AccountClient', account):
            result = self.driver._settle_lost(False)
            self.clock.now += container_launch.STOP_RETRY_MAX_SECONDS
            self.driver._settle_lost(False)
        return calls, result

    @requirements('GL-CUS-6', 'GL-ID-1', 'U18-H4')
    def test_H4_next_service_observes_after_proof_and_settles_once(self):
        calls, result = self.recovery_after()
        self.assertEqual(1, len(calls), 'recovery must observe after proving death')
        provider, options, role, host = calls[0]
        self.assertEqual(('codex', 'account', 'codex-host-v1'), (provider, role, host))
        self.assertEqual('after', options['phase'])
        self.assertEqual(self.fixture.scope.run_handle, options['run_handle'])
        self.assertTrue(options['request_id'].startswith('after-recovery-'))
        self.assertNotEqual(self.fixture.scope.claim_request_id, options['request_id'])
        self.assertEqual('admitted', self.journal.entry(self.token)['identity_outcome'])
        self.assertEqual(set(), result.pending)
        self.assert_settled()
        self.assertEqual(1, len(self.replies))
        self.restart()
        self.sweep()
        self.assertEqual(1, len(self.replies))

    @requirements('GL-CUS-6', 'GL-ID-1', 'U18-H4')
    def test_H4_next_service_unproven_death_observes_nothing(self):
        calls, result = self.recovery_after(survives=True)
        self.assertEqual([], calls)
        self.assertIn(self.fixture.scope.run_handle, result.pending)
        self.assertEqual('unresolved', self.journal.entry(self.token)['identity_pending'])
        self.assertEqual(('held', None), self.slot())
        self.assertEqual([], self.replies)

    @requirements('GL-CUS-6', 'GL-ID-1', 'U18-H4')
    def test_H4_next_service_failed_observation_holds_settlement(self):
        calls, _ = self.recovery_after(failure=OSError('observation unavailable'))
        self.assertEqual(1, len(calls), 'death proof must precede the attempted observation')
        self.assertEqual('uncertain', self.journal.entry(self.token)['identity_pending'])
        self.assert_identity_settlement_held()

    @requirements('GL-CUS-6', 'GL-ID-1', 'U18-H4')
    def test_H4_next_service_mismatch_never_charges_admitted(self):
        calls, _ = self.recovery_after(fingerprint='f' * 64)
        self.assertEqual(1, len(calls), 'recovery must observe the mismatched identity')
        self.assertEqual('cocolo_login_identity_mismatch', self.journal.entry(self.token)['identity_outcome'])
        self.assert_settled()
        evidence = self.ledger._connection.execute(
            "SELECT evidence FROM run_holds WHERE kind='binding' AND identity=?",
            (keyed_digest(self.fixture.key, self.fixture.scope.run_handle),)).fetchone()[0]
        self.assertEqual(container_launch.IDENTITY_MISMATCH, parse_bounded_json(evidence.encode())['outcome'])
        self.assertEqual(self.before_usage, self.usage())
        self.assertEqual(1, len(self.replies))
        self.assertIsNone(self.store.bound_identity('codex', 'reader'))

    @requirements('GL-CUS-6', 'GL-ID-1', 'U18-H4')
    def test_H4_before_binding_is_durable_before_container_creation(self):
        entry = self.journal.entry(self.token)
        self.assertEqual({'provider': 'codex', 'login': 'reader', 'fingerprint': self.admitted},
                         entry.get('identity_binding'))
        self.restart()
        self.assertEqual(entry['identity_binding'], self.journal.entry(self.token)['identity_binding'])

    def test_F2_restart_replay_keeps_one_capacity_row_and_register_receipt(self):
        self.finish_helpers()
        self.restart()
        self.sweep()
        def releases():
            capacity = [tuple(row) for row in self.ledger._connection.execute(
                'SELECT released_at_ms,release_digest FROM active_run_capacity WHERE run_id=?',
                (self.fixture.scope.run_id,))]
            register = [tuple(row) for row in self.ledger._connection.execute(
                "SELECT state,receipt,evidence FROM run_holds WHERE kind='run_slot' AND identity=?",
                (keyed_digest(self.fixture.key, self.fixture.scope.run_handle),))]
            self.assertEqual(1, len(capacity))
            self.assertEqual(1, len(register))
            self.assertIsNotNone(capacity[0][0])
            self.assertEqual('released', register[0][0])
            self.assertEqual(capacity[0][1], register[0][1])
            return capacity, register
        before = releases()
        self.restart()
        self.sweep()
        self.assertEqual(before, releases())
        self.assertEqual(2, len(self.capacity_requests))
        self.assertEqual([], self.replies)

    def legacy_record(self):
        f = self.fixture
        self.journal.claimed(self.receipt['bridge_run_id'], run_handle=f.scope.run_handle,
            attempt=f.scope.attempt, host_client='codex-host-v1', lease=f.scope.as_data(),
            identity_digest=f.base.launch.identity_digest, claim_request_id=f.scope.claim_request_id,
            storage_evidence=f.evidence, workspace=self.workspace)
        (self.journal.directory / (self.token + '.json')).unlink()
        return self.journal.directory / (self.receipt['bridge_run_id'] + '.json')

    def test_history_conflict_checks_takeover_and_keeps_the_hold(self):
        self.launcher.observe_after(self.started, self.admitted)
        f = self.fixture
        request = SettleLostInput(f.scope.run_handle, f.base.launch.identity_digest,
            f.scope.claim_request_id, self.receipt['bridge_run_id'], self.lease.lease_digest)
        f.store.open_account_settlement(f.scope.run_handle, f.scope.attempt, 'another-request',
                                       request.payload(), runtime_digest=f.scope.runtime_digest)
        self.restart()
        self.sweep()
        self.finish_helpers()
        self.assert_sweep()
        self.assertEqual([('open_account_settlement', 'history_conflict')], self.conflicts)
        self.assertEqual(['arbitrate_publication', 'open_account_settlement', 'takeover_unverified'], self.steps)
        self.assertEqual((), self.driver._unverified_known)
        self.assertEqual(('held', None), self.slot())
        self.assertTrue(Path(self.workspace).exists())
        self.assertEqual([], self.replies)
        self.assertEqual(self.before_usage, self.usage())

    def test_unmigrated_legacy_custody_is_reported_held(self):
        self.legacy_record()
        self.journal.spawning(self.receipt['bridge_run_id'])
        self.restart()
        with mock.patch.object(project_driver, 'tree_state', return_value='gone'):
            result = self.assert_sweep()
        self.assertEqual({self.fixture.scope.run_handle: ('codex-host-v1', 'held')}, result)
        self.assertIn(self.fixture.scope.run_handle, result.pending)
        self.assertIsNotNone(self.journal.entry(self.receipt['bridge_run_id']))
        self.assertEqual(1, launch_journal.container_holds(self.journal.directory)['recovery']['waiting'])
        self.assertEqual(('held', None), self.slot())
        self.assertEqual([], self.replies)
        self.assertTrue(Path(self.workspace).exists())
        self.assertEqual([], self.podman.commands('stop'))

    def test_incomplete_custody_is_reported_held_without_cleanup(self):
        self.launcher.observe_after(self.started, self.admitted)
        path = self.journal.directory / (self.token + '.json')
        original = path.read_bytes()
        for proof in (b'{unreadable', None, b''):
            with self.subTest(proof=proof):
                path = self.journal.directory / (self.token + '.json')
                raw = parse_bounded_json(original)
                if proof is None:
                    raw.pop('storage_evidence')
                    proof = canonical_json(raw)
                elif proof == b'':
                    raw['storage_evidence'] = ''
                    proof = canonical_json(raw)
                path.write_bytes(proof)
                self.addCleanup(path.write_bytes, original)
                self.restart()
                self.assert_sweep()
                self.assertEqual(1, launch_journal.container_holds(self.journal.directory)['recovery']['waiting'])
                self.assertEqual(('held', None), self.slot())
                self.assertEqual([], self.replies)
                self.assertTrue(Path(self.workspace).exists())
                self.assertEqual([], self.podman.commands('stop'))
                path.write_bytes(original)

    def test_migrated_legacy_record_with_complete_custody_settles_once(self):
        self.launcher.observe_after(self.started, self.admitted)
        # Migration input is archived byte-for-byte; the protected journal receives
        # the complete, independently established v2 custody, not a version flip.
        path = self.journal.directory / (self.token + '.json')
        complete = path.read_bytes()
        legacy_path = self.legacy_record()
        legacy = legacy_path.read_bytes()
        archive = self.journal.directory.parent / 'legacy-custody.archive'
        archive.write_bytes(legacy)
        legacy_path.unlink()
        path.write_bytes(complete)
        path.chmod(0o600)
        self.restart()
        self.sweep()
        self.finish_helpers()
        self.sweep()
        self.assert_settled()
        self.assertEqual(legacy, archive.read_bytes())
        self.assertEqual(1, len(self.replies))
        self.assert_sweep()
        self.assertEqual(1, len(self.replies))

    def test_settled_mismatch_recovery_keeps_the_original_outcome(self):
        self.launcher.observe_after(self.started, 'b2' * 32)
        self.restart()
        self.sweep()
        self.finish_helpers()
        self.sweep()
        self.assert_settled()
        self.driver._settled_checked = frozenset()
        self.driver._settled_retry = {}
        self.assertTrue(self.driver._recover_settled(self.journal.entry(self.token)))

    def assert_refused(self):
        self.assertEqual(('held', None), self.slot())
        self.assertEqual(('pending', None), self.binding())
        self.assertEqual([], self.replies)
        self.assertEqual([], self.steps)
        self.assertTrue(Path(self.workspace).exists())
        self.assertEqual([], self.podman.commands('stop'))
        report = launch_journal.container_holds(self.journal.directory)['recovery']
        self.assertEqual(('unavailable', 1), (report['podman'], report['waiting']))

    def refuse_proof(self, proof):
        self.launcher.observe_after(self.started, self.admitted)
        path = self.journal.directory / (self.token + '.json')
        raw = parse_bounded_json(path.read_bytes())
        raw['storage_evidence'] = proof
        path.write_bytes(canonical_json(raw))
        self.restart()
        with mock.patch.object(type(self.launcher.runtime), 'stop_orphans') as cleanup:
            self.assert_sweep()
            self.assert_refused()
            cleanup.assert_not_called()

    def test_nonhex_proof_is_refused_before_any_cleanup(self):
        self.refuse_proof('not-hex')

    def test_malformed_json_proof_is_refused_before_any_cleanup(self):
        self.refuse_proof(b'{broken'.hex())

    def test_missing_lease_proof_is_refused_before_any_cleanup(self):
        self.refuse_proof(b'{}'.hex())

    def test_missing_lease_digest_proof_is_refused_before_any_cleanup(self):
        proof = parse_bounded_json(self.fixture.evidence)
        del proof['lease']['lease_digest']
        self.refuse_proof(canonical_json(proof).hex())

    def test_oversized_proof_is_refused_before_any_cleanup(self):
        from codex_agents.claim_storage import MAX_STORAGE_EVIDENCE_BYTES
        self.refuse_proof((b' ' * (MAX_STORAGE_EVIDENCE_BYTES + 1)).hex())

    def test_restart_between_identity_hold_and_journal_write_refuses_ordinary_loss(self):
        with mock.patch.object(self.journal, 'identity_mismatch', side_effect=launch_journal.JournalError('crash')):
            with self.assertRaises(launch_journal.JournalError):
                self.launcher.observe_after(self.started, 'b2' * 32)
        self.assertIsNone(self.store.bound_identity('codex', 'reader'))
        fixture_bind_identity(self.store, 'codex', 'reader', self.admitted, selected=self.dispatch_login)
        self.finish_helpers()
        self.restart()
        with mock.patch.object(self.journal, 'identity_mismatch', side_effect=launch_journal.JournalError('retry')), \
                mock.patch.object(type(self.launcher.runtime), 'stop_orphans', return_value=SimpleNamespace(entries=[])) as cleanup:
            self.assert_sweep()
            self.assert_identity_settlement_held()
            cleanup.assert_called_once()
        self.restart()
        self.assert_sweep()  # recovery records the durable pending decision; no settlement this pass
        self.assertEqual('cocolo_login_identity_mismatch', self.journal.entry(self.token).get('identity_outcome'))
        self.assert_identity_settlement_held()
        self.restart()
        self.sweep()
        self.assert_settled(slot_kind='process_gone')
        evidence = self.ledger._connection.execute(
            "SELECT evidence FROM run_holds WHERE kind='binding' AND identity=?",
            (keyed_digest(self.fixture.key, self.fixture.scope.run_handle),)).fetchone()[0]
        self.assertEqual('cocolo_login_identity_mismatch', parse_bounded_json(evidence.encode())['outcome'])

    def test_identity_lock_busy_cannot_be_settled_as_ordinary_loss(self):
        with mock.patch.object(LoginStore, 'bound_identity', side_effect=IdentityLockBusy('busy')):
            with self.assertRaises(container_launch.ContainerLaunchRefused):
                self.launcher.observe_after(self.started, self.admitted)
        self.assertIsNone(self.store.bound_identity('codex', 'reader'))
        self.finish_helpers()
        self.restart()
        self.assert_sweep()
        self.assert_identity_settlement_held()

    def test_older_tombstone_without_evidence_replays_only_ordinary_loss(self):
        self.launcher.observe_after(self.started, self.admitted)
        from codex_agents.account_claim_contracts import ClaimError
        self.restart()
        self.sweep()
        self.finish_helpers()
        self.sweep()
        f = self.fixture
        self.ledger._connection.execute("UPDATE run_holds SET receipt=NULL,evidence=NULL WHERE kind='binding'")
        request = SettleLostInput(f.scope.run_handle, f.base.launch.identity_digest,
            f.scope.claim_request_id, self.receipt['bridge_run_id'], self.lease.lease_digest)
        options = dict(runtime_digest=f.scope.runtime_digest, caller_scope='a' * 64,
                       storage_binding=f.scope, storage_evidence=f.evidence)
        try:
            reply = f.base.views.settle_lost_run(f.project, settle=request, **options)
        except ClaimError as error:
            self.fail(f'older ordinary loss must replay: {error.reason_code}')
        self.assertEqual(('settled', True), (reply['state'], reply['known']))
        with self.assertRaises(ClaimError):
            f.base.views.settle_lost_run(f.project,
                settle=replace(request, outcome='cocolo_login_identity_mismatch'), **options)

    def test_unreadable_entry_reports_orphan_hold_and_owner_recovery_step(self):
        self.launcher.observe_after(self.started, self.admitted)
        path = self.journal.directory / (self.token + '.json')
        path.write_bytes(b'{unreadable')
        self.restart()
        with mock.patch.object(type(self.launcher.runtime), 'stop_orphans') as cleanup:
            self.assert_sweep()
            self.assert_refused()
            cleanup.assert_not_called()
        report = launch_journal.container_holds(self.journal.directory)['recovery']
        self.assertIn('Orphan cleanup is held', report['detail'])
        self.assertIn('stop the project service', report['detail'])
        self.assertIn('restore the affected journal file from a trusted backup', report['detail'])

    def test_fix2_status_identifies_second_mutation_failure_and_native_scope(self):
        status = (Path(__file__).resolve().parents[3] / 'docs/requirements/s26/STATUS-u18.md').read_text()
        self.assertIn('No native batch was run by the fix-round-2 builder.', status)
        for mutation in ('custody', 'identity', 'replay'):
            self.assertIn('mutation-' + mutation + ': second failure = '
                '`tests.test_golive_activation.OrchSubcommandTests.'
                'test_u1k2_each_control_route_succeeds_with_its_effect_and_starts_nothing`', status)

    def test_wrong_run_binding_proof_is_refused_before_any_cleanup(self):
        proof = parse_bounded_json(self.fixture.evidence)
        proof['lease']['binding']['run_handle'] = 'hrn_' + '8' * 48
        self.refuse_proof(canonical_json(proof).hex())

    def test_legacy_empty_sweep_cannot_escape_assertions(self):
        self.legacy_record()
        self.restart()
        with mock.patch.object(self, 'sweep', return_value=project_driver.SweepResult({}, pending=set())):
            with self.assertRaises(AssertionError):
                self.assert_sweep()

    def test_live_or_unproven_legacy_process_keeps_orphan_cleanup(self):
        self.legacy_record()
        self.journal.spawning(self.receipt['bridge_run_id'])
        self.restart()
        for state in ('alive', 'unknown'):
            with self.subTest(state=state), mock.patch.object(project_driver, 'tree_state', return_value=state), \
                    mock.patch.object(self.recovery, 'recover', wraps=self.recovery.recover) as recover, \
                    mock.patch.object(type(self.launcher.runtime), 'stop_orphans', return_value=SimpleNamespace(entries=[])) as cleanup:
                self.recovery._orphans_at = 0
                result = self.sweep()
                self.assertEqual({self.fixture.scope.run_handle: ('codex-host-v1', 'held')}, result)
                self.assertIn(self.fixture.scope.run_handle, result.pending)
                self.assertEqual([], recover.call_args.args[0])
                cleanup.assert_called_once()
                self.assertEqual([], self.replies)
                self.assertEqual(('held', None), self.slot())

    def test_unreadable_login_hold_reports_owner_step_without_takeover(self):
        from codex_agents.login_store import IDENTITY_FOLDER
        held = self.store.root / IDENTITY_FOLDER / 'codex-reader.held'
        held.write_text('unreadable')
        held.chmod(0o600)
        self.finish_helpers()
        self.restart()
        with mock.patch.object(type(self.launcher.runtime), 'stop_orphans', return_value=SimpleNamespace(entries=[])) as cleanup:
            self.assert_sweep()
            self.assert_identity_settlement_held()
            cleanup.assert_called_once()
        report = launch_journal.container_holds(self.journal.directory)['recovery']
        self.assertIn('login hold with unreadable record', report['detail'])
        self.assertIn('stop the project service', report['detail'])
        with self.assertRaises(Exception) as caught:
            self.driver._settle_recovered(self.journal.entry(self.token))
        self.assertNotEqual('history_conflict', getattr(caught.exception, 'reason_code', None))
        self.assertEqual([], self.steps)

    def test_uncertain_identity_survives_resign_in_and_restart(self):
        with mock.patch.object(LoginStore, 'bound_identity', side_effect=IdentityLockBusy('busy')):
            with self.assertRaises(container_launch.ContainerLaunchRefused):
                self.launcher.observe_after(self.started, self.admitted)
        fixture_bind_identity(self.store, 'codex', 'reader', self.admitted, selected=self.dispatch_login)
        self.finish_helpers()
        self.restart()
        self.assert_sweep()
        self.assert_identity_settlement_held()
        self.assertIsNone(self.journal.entry(self.token).get('identity_outcome'))

    def test_acceptance_status_has_no_embedded_raw_log(self):
        status = (Path(__file__).resolve().parents[3] / 'docs/requirements/s26/STATUS-u18.md').read_text()
        self.assertNotIn('AssertionError:', status)
        self.assertNotIn('\\n- **needs native run**', status)
        readme = Path(__file__).resolve().parents[3] / 'docs/requirements/s26/README-u18.md'
        self.assertTrue(readme.exists(), 'U18 verification README must carry the same module inventory as STATUS')
        inventory = readme.read_text()
        modules = [line for line in inventory.splitlines() if line.startswith('- `codex:') or line.startswith('- `root:')]
        self.assertTrue(modules)
        self.assertIn(f'Stage A verification inventory: {len(modules)} named modules.', status)
        self.assertIn(f'Stage A verification inventory: {len(modules)} named modules.', inventory)

    def first_pending_write_failure(self, decision, error):
        observation = 'b2' * 32 if decision == 'mismatch' else self.admitted
        with mock.patch.object(self.journal, 'identity_pending', side_effect=error):
            with mock.patch.object(LoginStore, 'bound_identity', side_effect=IdentityLockBusy('busy')) if decision == 'uncertain' else nullcontext():
                with self.assertRaises(type(error)):
                    self.launcher.observe_after(self.started, observation)
        self.finish_helpers()
        self.restart()
        with mock.patch.object(type(self.launcher.runtime), 'stop_orphans', return_value=SimpleNamespace(entries=[])) as cleanup:
            self.assert_sweep()
            self.assert_identity_settlement_held()
            cleanup.assert_called_once()
        self.assertIsNone(self.store.bound_identity('codex', 'reader'))
        # A real production re-binding must not erase the fallback refusal.
        fixture_bind_identity(self.store, 'codex', 'reader', self.admitted, selected=self.dispatch_login)
        self.restart()
        with mock.patch.object(type(self.launcher.runtime), 'stop_orphans', return_value=SimpleNamespace(entries=[])) as cleanup:
            self.assert_sweep()
            self.assert_identity_settlement_held()
            cleanup.assert_called_once()
        self.assertIsNone(self.store.bound_identity('codex', 'reader'))
        self.assertIsNone(self.journal.entry(self.token).get('identity_outcome'))
        self.assertEqual(self.before_usage, self.usage())

    def test_first_pending_journal_failure_mismatch_refuses_after_restart_and_resign_in(self):
        self.first_pending_write_failure('mismatch', launch_journal.JournalError('first write'))

    def test_first_pending_oserror_mismatch_refuses_after_restart_and_resign_in(self):
        self.first_pending_write_failure('mismatch', OSError('first write'))

    def test_first_pending_journal_failure_uncertain_refuses_after_restart_and_resign_in(self):
        self.first_pending_write_failure('uncertain', launch_journal.JournalError('first write'))

    def test_first_pending_oserror_uncertain_refuses_after_restart_and_resign_in(self):
        self.first_pending_write_failure('uncertain', OSError('first write'))

    def test_known_mismatch_is_not_downgraded_when_hold_lock_times_out(self):
        with mock.patch.object(LoginStore, 'hold_identity_mismatch', side_effect=IdentityLockBusy('busy')):
            with self.assertRaises(container_launch.ContainerLaunchRefused):
                self.launcher.observe_after(self.started, 'b2' * 32)
        self.assertEqual('mismatch', self.journal.entry(self.token).get('identity_pending'))
        fixture_bind_identity(self.store, 'codex', 'reader', self.admitted, selected=self.dispatch_login)
        self.finish_helpers()
        self.restart()
        self.assert_sweep()
        self.assert_identity_settlement_held()
        self.assertEqual('cocolo_login_identity_mismatch', self.journal.entry(self.token).get('identity_outcome'))
        self.restart()
        self.sweep()
        self.assert_settled(slot_kind='process_gone')

    def test_uncertain_refusal_names_manual_owner_reconciliation(self):
        with mock.patch.object(LoginStore, 'bound_identity', side_effect=IdentityLockBusy('busy')):
            with self.assertRaises(container_launch.ContainerLaunchRefused):
                self.launcher.observe_after(self.started, self.admitted)
        self.finish_helpers()
        self.restart()
        self.assert_sweep()
        self.assert_identity_settlement_held()
        detail = launch_journal.container_holds(self.journal.directory)['recovery']['detail']
        self.assertIn('stop the project service', detail)
        self.assertIn('trusted run identity evidence', detail)
        self.assertIn('identity_outcome', detail)
        self.assertIn('login-identities', detail)
        self.assertIn('.pending', detail)

    def test_busy_login_hold_read_reports_retry_not_damage(self):
        self.store.hold_identity_uncertain('codex', 'reader', container=self.started.name)
        self.finish_helpers()
        self.restart()
        with mock.patch('codex_agents.login_store._read_private', side_effect=IdentityLockBusy('busy')):
            self.assert_sweep()
            self.assert_identity_settlement_held()
        detail = launch_journal.container_holds(self.journal.directory)['recovery']['detail']
        self.assertIn('busy, retry', detail)
        self.assertNotIn('unreadable', detail)

    def test_failed_hold_write_keeps_pending_refusal_through_resign_in(self):
        with mock.patch.object(LoginStore, 'hold_identity_uncertain', side_effect=OSError('hold write')), \
                mock.patch.object(LoginStore, 'bound_identity', side_effect=IdentityLockBusy('busy')):
            with self.assertRaises(OSError):
                self.launcher.observe_after(self.started, self.admitted)
        self.assertEqual('uncertain', self.journal.entry(self.token).get('identity_pending'))
        fixture_bind_identity(self.store, 'codex', 'reader', self.admitted, selected=self.dispatch_login)
        self.finish_helpers()
        self.restart()
        self.assert_sweep()
        self.assert_identity_settlement_held()

    def both_identity_writes_fail(self, decision):
        observation = 'b2' * 32 if decision == 'mismatch' else self.admitted
        with mock.patch.object(self.journal, 'identity_pending', side_effect=launch_journal.JournalError('pending')), \
                mock.patch.object(LoginStore, 'hold_identity_uncertain', side_effect=OSError('fallback')):
            with mock.patch.object(LoginStore, 'bound_identity', side_effect=IdentityLockBusy('busy')) if decision == 'uncertain' else nullcontext():
                with self.assertRaises(OSError):
                    self.launcher.observe_after(self.started, observation)
        self.finish_helpers()
        for resign in (False, True):
            if resign:
                fixture_bind_identity(self.store, 'codex', 'reader', self.admitted, selected=self.dispatch_login)
            self.restart()
            with mock.patch.object(type(self.launcher.runtime), 'stop_orphans', return_value=SimpleNamespace(entries=[])) as cleanup:
                self.assert_sweep()
                self.assert_identity_settlement_held()
                cleanup.assert_called_once()
            self.assertEqual('unresolved', self.journal.entry(self.token).get('identity_pending'))
            self.assertEqual(self.before_usage, self.usage())

    def test_C1_both_writes_fail_mismatch_stays_held_through_restart_and_signin(self):
        self.both_identity_writes_fail('mismatch')

    def test_C1_both_writes_fail_uncertain_stays_held_through_restart_and_signin(self):
        self.both_identity_writes_fail('uncertain')

    def test_C1_initial_custody_is_unresolved_before_any_observation(self):
        self.assertEqual('unresolved', self.journal.entry(self.token).get('identity_pending'))
        self.finish_helpers()
        self.restart()
        self.assert_sweep()
        self.assert_identity_settlement_held()

    def test_C1_guard_write_failure_prevents_claim_and_container(self):
        driver = object.__new__(project_driver.RunDriver)
        driver._containers = self.launcher
        driver._preparation = None
        driver._runtime = SimpleNamespace(persistence=SimpleNamespace(snapshot=lambda _: {'state': 'claim_pending'}))
        driver._usage_cancelled = lambda _: False
        driver._fail = mock.Mock()
        driver._account_call = mock.Mock()
        driver._custody = mock.Mock()
        run = SimpleNamespace(state='recording_open', future=None, persistence=None, launch_token=None,
            key=(self.fixture.scope.run_handle, self.fixture.scope.attempt), lease=self.fixture.scope,
            host_client='codex-host-v1', identity_digest=self.fixture.base.launch.identity_digest,
            claim_request_id=self.fixture.scope.claim_request_id, evidence=self.fixture.evidence,
            prepared_inputs=SimpleNamespace(workspace=self.workspace), claim_sent=False)
        original = self.journal._write
        def fail_guard(token, value):
            if value.get('identity_pending') == 'unresolved':
                raise OSError('cannot persist admission guard')
            return original(token, value)
        before = list(self.podman.calls)
        with mock.patch.object(self.journal, '_write', side_effect=fail_guard):
            driver._advance(run)
        driver._fail.assert_called_once_with(run, 'run_unavailable')
        driver._account_call.assert_not_called()
        self.assertFalse(run.claim_sent)
        self.assertIsNone(run.launch_token)
        self.assertEqual(before, self.podman.calls)
        self.assertEqual(self.before_usage, self.usage())

    def test_C1_matching_observation_durably_allows_ordinary_settlement(self):
        self.assertEqual('admitted', self.launcher.observe_after(self.started, self.admitted).outcome)
        self.assertEqual('admitted', self.journal.entry(self.token).get('identity_outcome'))
        self.assertNotIn('identity_pending', self.journal.entry(self.token))
        self.finish_helpers()
        self.restart()
        self.sweep()
        self.assert_settled()

    def test_C2_fallback_only_unreadable_directory_refuses(self):
        # Archived entries may predate the run-local guard: only the fallback protects this one.
        path = self.journal.directory / (self.token + '.json')
        value = parse_bounded_json(path.read_bytes())
        value.pop('identity_pending', None)
        path.write_bytes(canonical_json(value))
        self.store.hold_identity_uncertain('codex', 'reader', container=self.started.name, reconciliation=True)
        folder = self.launcher.runtime.state_root / 'login-identities'
        folder.chmod(0o755)
        self.addCleanup(folder.chmod, 0o700)
        self.finish_helpers()
        self.restart()
        self.assert_sweep()
        self.assert_identity_settlement_held()
        detail = launch_journal.container_holds(self.journal.directory)['recovery']['detail']
        self.assertIn('cannot inspect login-identities', detail)
        self.assertIn('stop the project service', detail)

    def test_C2_failed_directory_inspection_is_not_absence(self):
        from codex_agents import login_store
        for operation in ('lstat', 'listdir'):
            with self.subTest(operation=operation), mock.patch.object(login_store.os, operation, side_effect=OSError('unreadable')):
                self.assertTrue(login_store.identity_holds(self.launcher.runtime.state_root),
                                'failed inspection must retain a refusal')

    def owner_reconciles(self, decision):
        from codex_agents import container_recovery
        reconcile = getattr(container_recovery, 'reconcile_identity', None)
        self.assertTrue(callable(reconcile), 'supported trusted-outcome reconciliation must exist')
        with mock.patch.object(LoginStore, 'bound_identity', side_effect=IdentityLockBusy('busy')):
            with self.assertRaises(container_launch.ContainerLaunchRefused):
                self.launcher.observe_after(self.started, self.admitted)
        self.finish_helpers()
        with self.assertRaises(launch_journal.JournalError):
            reconcile(self.journal.directory, self.token, decision)
        self.journal.release()
        reconcile(self.journal.directory, self.token, decision)
        self.restart()
        self.sweep()
        self.assert_settled()
        self.assertEqual(decision, self.journal.entry(self.token).get('identity_outcome'))

    def test_C3_owner_records_trusted_admitted_outcome(self):
        self.owner_reconciles('admitted')

    def test_C3_owner_records_trusted_mismatch_outcome(self):
        self.owner_reconciles('cocolo_login_identity_mismatch')

    def test_C4_real_identity_directory_lock_reports_busy(self):
        self.store.hold_identity_uncertain('codex', 'reader', container=self.started.name)
        self.finish_helpers()
        self.restart()
        with self.store._identity_paths('codex', 'reader', create=True):
            self.assert_sweep()
            self.assert_identity_settlement_held()
            detail = launch_journal.container_holds(self.journal.directory)['recovery']['detail']
            self.assertIn('busy, retry', detail)
            self.assertNotIn('unreadable', detail)

    def assert_identity_settlement_held(self):
        self.assertEqual(('pending', None), self.binding())
        self.assertEqual(self.before_usage, self.usage())
        self.assertEqual([], self.steps)
        self.assertTrue(Path(self.workspace).exists())
        self.assertEqual('gone', self.journal.entry(self.token)['state'])
        self.assertNotIn(self.started.name, self.podman.containers)
        self.assertEqual(('released', 'process_gone'), self.slot())
        self.assertTrue(all(getattr(reply, 'capacity_only', False) for reply in self.capacity_requests))
        report = launch_journal.container_holds(self.journal.directory)['recovery']
        self.assertIn('Settlement is held', report['detail'])
        self.assertIn('trusted run identity evidence', report['detail'])

    @requirements('U18-I4', 'GL-CUS-6', 'GL-ID-1', why_not_scenario='Real ledger proves capacity-only release never writes a settlement or asks for closure.')
    def test_D1_crash_before_observation_stops_frees_slot_and_holds_settlement(self):
        self.capacity_requests = []
        self.finish_helpers()
        self.restart()
        original_client = self.client
        closures = []

        def capacity_client(*args, **kwargs):
            client = original_client(*args, **kwargs)
            client.lost_run_closure = mock.Mock(side_effect=AssertionError('capacity release requested closure'))
            closures.append(client.lost_run_closure)
            return client

        self.client = capacity_client
        settlement = self.enterContext(mock.patch.object(self.driver, '_settlement_step',
            side_effect=AssertionError('capacity release opened project settlement')))
        journal_settled = self.enterContext(mock.patch.object(self.journal, 'settled', wraps=self.journal.settled))
        with mock.patch.object(type(self.launcher.runtime), 'stop_orphans', return_value=SimpleNamespace(entries=[])) as cleanup:
            self.sweep()
            self.assert_identity_settlement_held()
            cleanup.assert_called_once()
        self.assertEqual(1, len(self.capacity_requests))
        settlement.assert_not_called()
        journal_settled.assert_not_called()
        for closure in closures:
            closure.assert_not_called()
        self.restart()
        self.sweep()
        self.assert_identity_settlement_held()
        self.assertEqual(1, len(self.podman.commands('stop')))

    def test_D2_upgrade_without_identity_or_fallback_still_holds_settlement(self):
        self.capacity_requests = []
        path = self.journal.directory / (self.token + '.json')
        value = parse_bounded_json(path.read_bytes())
        value.pop('identity_pending')
        path.write_bytes(canonical_json(value))
        self.store.hold_identity_uncertain('codex', 'reader', container=self.started.name)
        fixture_bind_identity(self.store, 'codex', 'reader', self.admitted, selected=self.dispatch_login)
        self.assertEqual((), __import__('codex_agents.login_store', fromlist=['identity_holds']).identity_holds(self.launcher.runtime.state_root))
        self.finish_helpers()
        self.restart()
        self.sweep()
        self.assert_identity_settlement_held()

    def test_D3_owner_cannot_replace_pending_mismatch_with_admitted(self):
        from codex_agents.container_recovery import reconcile_identity
        with mock.patch.object(self.journal, 'identity_mismatch', side_effect=launch_journal.JournalError('crash')):
            with self.assertRaises(launch_journal.JournalError):
                self.launcher.observe_after(self.started, 'b2' * 32)
        self.journal.release()
        with self.assertRaises(launch_journal.JournalError):
            reconcile_identity(self.journal.directory, self.token, 'admitted')
        self.assertEqual('mismatch', self.journal.entry(self.token)['identity_pending'])

    def test_D4_recovery_adoption_writes_legacy_guard_with_custody(self):
        path = self.journal.directory / (self.token + '.json')
        raw = parse_bounded_json(path.read_bytes())
        raw.pop('identity_pending')
        path.write_bytes(canonical_json(raw))
        self.finish_helpers()
        self.restart()
        writes = []
        original = self.journal._write
        def write(token, value):
            writes.append(dict(value))
            return original(token, value)
        with mock.patch.object(self.journal, '_write', side_effect=write):
            self.sweep()
        self.assertTrue(writes)
        self.assertEqual(self.journal.instance, writes[0]['instance'])
        self.assertEqual('unresolved', writes[0].get('identity_pending'))

    def test_D1_reconciliation_after_capacity_release_settles_once(self):
        from codex_agents.container_recovery import reconcile_identity
        self.finish_helpers()
        self.restart()
        self.sweep()
        self.assert_identity_settlement_held()
        self.journal.release()
        reconcile_identity(self.journal.directory, self.token, 'admitted')
        self.restart()
        self.sweep()
        self.assert_settled(slot_kind='process_gone')
        self.restart()
        self.sweep()
        self.assertEqual(1, len(self.replies))

    def test_E1_c4_fixture_records_matching_observation_through_production(self):
        self.after_through_driver(self.admitted)
        self.assertEqual('admitted', self.journal.entry(self.token).get('identity_outcome'))
        self.assertIsNone(self.journal.entry(self.token).get('identity_pending'))

    def lost_claim_receipt(self):
        # Crash image before the admission write; account receipt remains real.
        # Retain the fake engine's container too, exercising conservative cleanup
        # even if engine state is ahead of this older journal image.
        path = self.journal.directory / (self.token + '.json')
        path.write_bytes(canonical_json(self.intent_before_receipt))
        self.finish_helpers()
        self.restart()

    def test_E2_unjournalled_claim_frees_capacity_and_holds_settlement(self):
        from codex_agents.container_recovery import reconcile_identity
        self.lost_claim_receipt()
        with mock.patch.object(type(self.launcher.runtime), 'stop_orphans', return_value=SimpleNamespace(entries=[])) as cleanup:
            self.assert_sweep()
            self.assert_identity_settlement_held()
            cleanup.assert_called_once()
        self.assertEqual(1, len(self.capacity_requests))
        self.assertEqual([], self.replies)
        self.restart()
        self.assert_sweep()
        self.assert_identity_settlement_held()
        self.assertEqual(1, len(self.podman.commands('stop')))
        self.journal.release()
        reconcile_identity(self.journal.directory, self.token, 'admitted')
        self.restart()
        self.sweep()
        self.assert_settled(slot_kind='process_gone')
        self.restart()
        self.sweep()
        self.assertEqual(1, len(self.replies))

    def test_E2_unjournalled_claim_with_incomplete_custody_holds_everything(self):
        self.lost_claim_receipt()
        path = self.journal.directory / (self.token + '.json')
        value = parse_bounded_json(path.read_bytes())
        value['storage_evidence'] = 'not-hex'
        path.write_bytes(canonical_json(value))
        with mock.patch.object(self.recovery, '_fence') as fence, \
                mock.patch.object(type(self.launcher.runtime), 'stop_orphans') as cleanup:
            self.assert_sweep()
            self.assert_refused()
            fence.assert_not_called()
            cleanup.assert_not_called()
        self.assertEqual([], self.capacity_requests)

@requirements('GL-CUS-3', 'GL-CUS-6', why_not_scenario='Real ledger and journal, simulated container and network engines.')
class OverlappingRecoveryTests(unittest.TestCase):
    """H-N25: the monitor can stop a run, but only the project driver settles it."""

    def setUp(self):
        self.case = RealLedgerRecoveryTests('runTest')
        self.addCleanup(self.case.doCleanups)
        self.case.setUp(launcher_factory=self.monitored_launcher)

    @staticmethod
    def monitored_launcher(case):
        from tests.test_container_launch_journal import private_folder

        case.root = Path(private_folder(case))
        project = case.root / 'state' / 'projects' / case.fixture.project
        for folder in (project.parent.parent, project.parent, project):
            folder.mkdir(mode=0o700)
        case.network_records = case.root / 'public-records'
        journal = launch_journal.LaunchJournal(project / 'launches')
        case.addCleanup(journal.release)
        return fake_launcher(case, journal=journal)

    def assert_retained(self):
        c = self.case
        self.assertTrue(c.dispatch_login.writer.active)
        self.assertIn(c.networks.network_name(c.token), c.netpod.networks)
        self.assertEqual(('held', None), c.slot())
        self.assertEqual(('pending', None), c.binding())
        self.assertEqual([], c.replies)
        self.assertEqual(0, c.fixture.store._connection.execute(
            'SELECT COUNT(*) FROM project_account_settlements').fetchone()[0])

    def competing_recovery(self):
        c = self.case
        owner = c.journal.instance
        peer = launch_journal.LaunchJournal(c.journal.directory)
        self.addCleanup(peer.release)
        other = container_launch.ContainerLauncher(c.launcher.runtime, peer, c.launcher.config, clock=c.clock.monotonic)
        self.addCleanup(other.close)
        other.networks_for = lambda runtime: c.networks
        with mock.patch.object(c, 'journal', peer), mock.patch.object(c, 'launcher', other):
            c.live_driver()
            c.sweep()
            self.assertEqual([], c.steps)
        self.assertEqual(owner, c.journal.entry(c.token)['instance'])
        self.assertEqual([], c.capacity_requests)
        self.assert_retained()
        peer.release()

    def overlap(self, state, *, monitor_wins=False, owner_exit=False):
        from concurrent.futures import ThreadPoolExecutor
        from threading import Event
        from tests.test_health_containers import context
        from codex_agents import health_containers

        c = self.case
        # Track each removal request, even if an engine would simply keep a busy network.
        releases = []
        release = c.networks.release_run

        def record_release(token):
            entry = c.journal.entry(token)
            releases.append((token, entry is None or c.journal.custody_closed(token)))
            return release(token)

        self.enterContext(mock.patch.object(c.networks, 'release_run', side_effect=record_release))
        runtime = c.launcher.runtime
        self.assertEqual(runtime.state_root / 'projects' / c.fixture.project / 'launches', c.journal.directory)
        c.launcher.observe_after(c.started, c.admitted)
        c.podman.stop_does_nothing = c.podman.rm_fails = True
        if state == 'started':
            # Vary only the monitor's clock, never the stored admission or launcher.
            deadline = c.receipt['deadline_at_ms']
            owner = c.journal.instance
            classified, observations = Event(), []

            def at_boundary(directory, **kwargs):
                intents = launch_journal.container_intents(directory, now_ms=deadline, **kwargs)
                observations.append((directory, intents[c.token][0]))
                classified.set()
                return intents

            self.enterContext(mock.patch.object(health_containers, 'container_intents', at_boundary))
        elif state == 'expired':
            # Simulate a deadline that passed while the service was still alive.
            entry = c.journal.entry(c.token)
            c.journal._write(c.token, {**entry, 'deadline_at_ms': int(time.time() * 1000) - 1000})
        elif state == 'stop_failed':
            self.assertFalse(c.launcher.stop(c.started))
        else:
            c.journal.stopping(c.token)
        if state != 'expired':
            self.assertEqual(state, c.journal.entry(c.token)['state'])
        self.assert_retained()

        monitor = health_containers.ContainerCheck(runtime.state_root, settings=lambda: c.launcher.config,
            runner=c.podman, host_files=c.host, monotonic=c.clock.monotonic, sleep=c.clock.sleep)
        entered, resume = Event(), Event()
        original = container_runtime.ContainerRuntime.stop
        def pause_monitor(engine, ref, **kwargs):
            if engine is not runtime and kwargs.get('labels', {}).get('cocolo.run') == c.token:
                entered.set()
                if not resume.wait(20):
                    raise TimeoutError('monitor did not resume')
            return original(engine, ref, **kwargs)

        with mock.patch.object(container_runtime.ContainerRuntime, 'stop', pause_monitor), \
                mock.patch.object(container_launch, 'networks_for_runtime', return_value=c.networks), \
                ThreadPoolExecutor(max_workers=1) as pool:
            check = pool.submit(monitor.run, context(30))
            try:
                if state == 'started':
                    self.assertTrue(classified.wait(5), 'monitor did not classify the started container')
                    self.assertEqual([(c.journal.directory, container_runtime.INTENT_ENDED)], observations)
                self.assertTrue(entered.wait(5), check.result() if check.done() else 'monitor did not reach stop')
                if state == 'started':
                    entry = c.journal.entry(c.token)
                    self.assertEqual(('started', owner, deadline),
                                     (entry['state'], entry['instance'], entry['deadline_at_ms']))
                    self.assertLess(time.time_ns() // 1_000_000, deadline)
                    live = launch_journal.container_intents(c.journal.directory)
                    self.assertEqual(container_runtime.INTENT_LIVE, live[c.token][0])
                    self.assertFalse(c.journal.custody_closed(c.token))
                    self.assert_retained()
                    self.assertEqual([], releases)
                self.assertFalse(c.launcher.stop(c.started, now=True))
                self.assertEqual('stop_failed', c.journal.entry(c.token)['state'])
                self.assert_retained()
                self.competing_recovery()
                if monitor_wins:
                    # The engine recovers only after the owner and competing service have both yielded.
                    c.podman.stop_does_nothing = c.podman.rm_fails = False
            finally:
                resume.set()
            findings = check.result(timeout=25)
        if monitor_wins:
            self.assertIn('orphan_removed', [item.reason_code for item in findings])
            self.assertNotIn(c.started.name, c.podman.containers)
            self.assertFalse(c.journal.custody_closed(c.token))
        else:
            self.assertIn('orphan_stop_failed', [item.reason_code for item in findings])
        self.assert_retained()
        c.podman.stop_does_nothing = c.podman.rm_fails = False
        if owner_exit:
            return self.recover_after_exit(monitor, context, releases)
        # A live launcher still owns the writer. Container death alone does not end helper custody.
        self.assertFalse(c.launcher.stop(c.started, now=True))
        self.assertTrue(c.journal.entry(c.token)['container_gone'])
        self.assertFalse(c.journal.custody_closed(c.token))
        self.assert_retained()
        if state == 'started':
            self.assertEqual([], releases)
        c.finish_helpers()
        self.assertTrue(c.launcher.stop(c.started, now=True))
        self.assertTrue(c.journal.custody_closed(c.token))
        self.assertFalse(c.dispatch_login.writer.active)
        self.assertNotIn(c.networks.network_name(c.token), c.netpod.networks)
        self.assertEqual([], c.replies)
        c.restart()
        c.sweep()
        c.assert_settled()
        self.assertFalse(c.dispatch_login.writer.active)
        self.assertNotIn(c.networks.network_name(c.token), c.netpod.networks)
        c.restart()
        c.sweep()
        self.assertEqual(1, len(c.replies))
        self.assertEqual(1, c.fixture.store._connection.execute(
            'SELECT COUNT(*) FROM project_account_settlements').fetchone()[0])

        if state == 'started':
            self.assertTrue(releases)
            self.assertTrue(all(item == (c.token, True) for item in releases), releases)

    def test_monitor_reaches_deadline_while_launcher_is_live(self):
        self.overlap('started', monitor_wins=True)

    def test_stop_pending_during_monitor_sweep(self):
        self.overlap('stopping')

    def test_stop_retry_during_monitor_sweep(self):
        self.overlap('stop_failed')

    def test_expired_container_during_monitor_sweep(self):
        self.overlap('expired')

    def test_monitor_removes_while_owner_stop_pending(self):
        self.overlap('stopping', monitor_wins=True)

    def test_monitor_removes_during_failed_stop_retry(self):
        self.overlap('stop_failed', monitor_wins=True)

    def test_monitor_removes_after_expiry(self):
        self.overlap('expired', monitor_wins=True)

    def recover_after_exit(self, monitor, context, releases):
        from codex_agents.login_store import LoginBusy

        c = self.case
        owner = c.journal.instance
        old = c.launcher.runtime
        # Only the disposable two lock descriptors survive in this helper. No launcher
        # cleanup, explicit unlock or clearing of the durable writer marker on exit.
        import os
        import subprocess
        import sys

        writer = c.dispatch_login.writer
        locks = (c.journal._lock_fd, writer._fd)
        child = ('import os, sys, select\n'
                 'for fd in sys.argv[1:]: os.fstat(int(fd))\n'
                 'ready = select.select([0], [], [], 20)[0]\n'
                 'os._exit(73 if ready and os.read(0, 1) == b"x" else 74)\n')
        with subprocess.Popen([sys.executable, '-I', '-B', '-S', '-c', child, *map(str, locks)],
                              pass_fds=locks, stdin=subprocess.PIPE) as holder:
            try:
                os.close(writer._fd)
                writer._fd = None
                c.restart()
                self.assertFalse(c.journal.instance_stopped(owner))
                self.assertIsNone(holder.poll())
                with self.assertRaisesRegex(LoginBusy, 'already has a writer'):
                    c.store.reserve('codex', 'reader')
                c.sweep()
                self.assertEqual(owner, c.journal.entry(c.token)['instance'])
                self.assertEqual([], c.steps)
                self.assertEqual([], c.replies)
                self.assertIn(c.networks.network_name(c.token), c.netpod.networks)
            finally:
                holder.communicate(b'x', timeout=25)
            self.assertEqual(73, holder.returncode)
        self.assertTrue(c.journal.instance_stopped(owner))
        c.launcher.runtime = container_runtime.ContainerRuntime(c.fixture.project, runner=c.podman,
            platform=old.platform,
            host_files=c.host, workspace_base=Path(c.workspace).parent, state_root=old.state_root,
            monotonic=c.clock.monotonic, sleep=c.clock.sleep)
        c.live_driver()

        def held():
            with self.assertRaisesRegex(LoginBusy, 'unsettled writer'):
                selected = c.store.reserve('codex', 'reader')
                selected.writer.finish(gone=True)
            self.assertIn(c.networks.network_name(c.token), c.netpod.networks)
            self.assertEqual(('held', None), c.slot())
            self.assertEqual(('pending', None), c.binding())
            self.assertEqual([], c.capacity_requests)
            self.assertEqual([], c.replies)
            self.assertEqual(0, c.fixture.store._connection.execute(
                'SELECT COUNT(*) FROM project_account_settlements').fetchone()[0])

        held()
        c.sweep()
        self.assertEqual(c.journal.instance, c.journal.entry(c.token)['instance'])
        self.assertTrue(c.journal.entry(c.token)['container_gone'])
        self.assertFalse(c.journal.custody_closed(c.token))
        held()
        self.assertEqual([], releases)
        c.finish_helpers()
        c.sweep()
        c.assert_settled()
        self.assertTrue(c.journal.custody_closed(c.token))
        selected = c.store.reserve('codex', 'reader')
        selected.writer.finish(gone=True)
        # A settled journal entry can outlive its network. Only the journal has a retention deadline.
        # Exercise actual project inspection and pruning with only the prune clock advanced.
        from functools import partial
        expiry = c.journal.entry(c.token)['settled_at_ms'] + launch_journal.TOMBSTONE_MS
        c.restart()
        with mock.patch.object(container_launch, 'networks_for_runtime', return_value=c.networks):
            for offset in (0, 1):
                with mock.patch.object(c.journal, 'prune', partial(c.journal.prune, now_ms=expiry + offset)):
                    c.sweep()
                self.assertEqual(offset == 1, c.journal.entry(c.token) is None)
                findings = monitor.run(context(30))
                self.assertNotIn('container_check_failed', [item.reason_code for item in findings])
                if offset == 0:
                    self.assertTrue(c.journal.custody_closed(c.token))
                    self.assertIn(c.token, launch_journal.container_tokens(c.journal.directory))
        self.assertTrue(releases)
        self.assertTrue(all(item == (c.token, True) for item in releases), releases)
        self.assertNotIn(c.networks.network_name(c.token), c.netpod.networks)
        c.restart()
        c.sweep()
        self.assertEqual(1, len(c.replies))
        self.assertEqual(1, c.fixture.store._connection.execute(
            'SELECT COUNT(*) FROM project_account_settlements').fetchone()[0])

    def test_exit_after_both_stops_fail(self):
        self.overlap('stop_failed', owner_exit=True)

    def test_exit_after_monitor_removal(self):
        self.overlap('expired', monitor_wins=True, owner_exit=True)
