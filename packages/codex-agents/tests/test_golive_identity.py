"""S26 go-live U2 (GL-ID-1, GL-ID-5): the selected CoCoLo login is bound to the admitted account identity, before and
after the run, and a sent-then-denied claim gives its login reservation back at once.

Nothing here switches anything on: the shipped gates stay in place (`identity_login_binding` among them) and SETTINGS
stays None. The injected fixture launcher runs the real launch, login-store and driver code over a fake podman and a
fake account; no provider, sign-in or engine is used.

The trusted identity of a CoCoLo login is the record the login store keeps outside every mounted login folder
(`LoginStore.bind_identity`, written by the owner-side sign-in observation; never a file the child can reach). The
admitted identity reaches the project host through the account's stored provider-state snapshot before registration.
The account also binds the later before observation to the run and checks it at the claim; the host checks it against
both the registration identity and the reserved login before any claim is sent.
"""
from dataclasses import replace
import os
from pathlib import Path
import time
from types import SimpleNamespace
import unittest
from unittest import mock

import tests.support  # noqa: F401
from test_framework import requirements
from tests.test_container_launch_journal import HANDLE, deadline_ms, fake_launcher, write_intent
from tests.test_run_network import FakeNetPodman
from codex_agents import login_proxy, container_launch, launch_journal, project_driver, refusal_steps, run_network
from codex_agents.adapters.codex import CodexAdapter
from codex_agents.history_contracts import HistoryError
from codex_agents.launch_journal import LaunchJournal
from codex_agents.login_store import LoginBusy, LoginStore
from codex_agents.owned_execution import ExecutionCustodyError, OwnedExecutionKey, OwnedExecutionRegistry

ADMITTED = 'a1' * 32
OTHER = 'b2' * 32
MISMATCH = 'cocolo_login_identity_mismatch'
PROJECT = 'prj_' + 'a' * 32
CLIENT = ('/fixed/codex', 'c' * 64)


class FakeListenerProcess(login_proxy.ListenerProcess):
    """Only the trusted OS process boundary is doubled; owner/TLS/mount checks run."""
    active = set()

    def start(self):
        self.owner.transport.address = (self.owner.gateway, 9443)
        self.active.add(self.marker)

    @property
    def ready(self):
        return self.marker in self.active and self.owner.transport.ready

    def stop(self, deadline, *, join=True):
        self.active.discard(self.marker)
        return True


class ContainedCase(unittest.TestCase):
    """The S26 dispatch fixture (injected engines; the shipped gates are closed only inside it)."""

    def setUp(self):
        fixture = fake_launcher(self, trusted_tls=getattr(self, 'trusted_tls', False))
        state = fixture.runtime.state_root
        for directory in (state, state / 'projects', state / 'projects' / PROJECT):
            directory.mkdir(mode=0o700, exist_ok=True)
        self.journal = LaunchJournal(state / 'projects' / PROJECT / 'launches')
        self.addCleanup(self.journal.release)
        config = replace(fixture.config, login_names=(('codex', 'reader'), ('claude', 'reader')),
                         workspace_base=str(Path(self.workspace).parent))
        self.enterContext(mock.patch.object(container_launch, 'SETTINGS', config))
        self.enterContext(mock.patch.object(container_launch, 'ACTIVATION_BLOCKERS', ()))
        self.enterContext(mock.patch.object(container_launch, 'machine_for', return_value=None))
        self.launcher = container_launch.launcher_for(PROJECT, self.journal, runtime_options={
            'runner': self.podman, 'host_files': self.host, 'monotonic': self.clock.monotonic,
            'sleep': self.clock.sleep, 'platform': 'linux'})
        self.addCleanup(self.launcher.close)
        self.netpod = FakeNetPodman()
        records = Path(self.workspace).parent / 'records'
        records.mkdir(mode=0o700)
        self.networks = run_network.RunNetworks(self.launcher.runtime.project_id, str(records),
            self.launcher.config.image, runner=self.netpod, state_root=str(self.launcher.runtime.state_root))
        self.launcher.networks_for = lambda runtime: self.networks
        self.state = self.launcher.runtime.state_root
        self.store = LoginStore(self.state)
        self.token = write_intent(self.launcher)
        self.bridge_id = 'brg_' + self.token[4:]
        self.journal.admitted(self.token, self.bridge_id, deadline_ms())
        original = type(self.podman).__call__

        def call(runner, args, timeout):
            if list(args[:2]) == ['network', 'inspect']:
                return self.netpod(args, timeout)
            return original(runner, args, timeout)
        self.enterContext(mock.patch.object(type(self.podman), '__call__', call))

        self.enterContext(mock.patch.object(login_proxy, 'ListenerProcess', FakeListenerProcess))
        inspect = type(self.podman).inspect_json
        def inspected(engine, container):
            info = inspect(engine, container)
            for name, row in info['NetworkSettings']['Networks'].items():
                network = self.netpod.networks.get(name)
                if network is not None:
                    row['IPAddress'] = network['subnets'][0]['subnet'].rsplit('.', 1)[0] + '.3'
            return info
        self.enterContext(mock.patch.object(type(self.podman), 'inspect_json', inspected))

    def bind_identity(self, provider, name, fingerprint, *, selected=None):
        from tests.login_identity_support import fixture_bind_identity
        # Identity-change fault injection must use the actual admitted/run writer, never bypass custody.
        selections = [a.selected for a in self.launcher._admissions.values()]
        selections += [row[1] for row in self.launcher._bound.values()]
        selected = selected or next((s for s in selections if (s.provider, s.name) == (provider, name)
                         and s.writer.active), None)
        fixture_bind_identity(self.store, provider, name, fingerprint, selected=selected)

    def writer_free(self, provider='codex', name='reader'):
        """True when the login's OS writer lock can be taken now (and gives it straight back)."""
        try:
            selected = self.store.reserve(provider, name)
        except LoginBusy:
            return False
        selected.writer.finish(gone=True)
        return True

    def driver(self):
        driver = project_driver.RunDriver.__new__(project_driver.RunDriver)
        driver._containers, driver._runs = self.launcher, {}
        driver._dispatch = SimpleNamespace(_jobs={})
        driver._scope = object()
        driver._clock = time.monotonic
        return driver

    def register(self, driver, handle=HANDLE):
        prospective = SimpleNamespace(route={'provider': 'codex'}, snapshot=lambda: None)
        values = dict.fromkeys(project_driver._REGISTER_FIELDS)
        values.update(purpose='register', host_client='codex-host-v1', assignment={'attempt': 1}, run_id='run-1')
        with mock.patch.object(project_driver, 'open_inputs_digest', return_value='digest'), \
                mock.patch.object(project_driver, 'OpenScopeContext', return_value=prospective), \
                mock.patch.object(driver, '_submit_registration') as submit:
            driver._register((handle, 1), 'digest', values, 'codex-host-v1',
                             account_identity={'codex': {'identity_available': True, 'account_fingerprint': ADMITTED}})
        return submit

    def run_in(self, driver, state, handle=HANDLE):
        """A registered run of `driver` in `state`, holding its login admission (as `_register` leaves it)."""
        prospective = SimpleNamespace(route={'provider': 'codex'}, orchestration_handle='orchestration-1',
                                      assignment={'assignment_id': 'assignment-1'}, task={})
        run = project_driver._Run((handle, 1), SimpleNamespace(project_id=PROJECT, as_data=lambda: {}),
                                  'codex-host-v1', prospective, 'run-1', 'digest', state=state)
        run.prepared_inputs = SimpleNamespace(client_identity=CLIENT, workspace=None, worker=None)
        driver._runs[run.key] = run
        driver._runtime = SimpleNamespace(persistence=mock.Mock())
        driver._preparation = mock.Mock()
        driver._usage_cancelled = lambda key: False
        driver._account_call = mock.Mock()
        return run

    def observe(self, driver, run, fingerprint):
        """The driver's `observing` step with the account's before observation of `fingerprint`."""
        reply = {'records': [{'record_type': 'provider_identity', 'client_path': CLIENT[0],
                              'client_sha256': CLIENT[1], 'account_fingerprint': fingerprint}]}
        with mock.patch.object(driver, '_result', return_value=reply), \
                mock.patch.object(project_driver, 'ResultLeaseBinding', return_value=SimpleNamespace()), \
                mock.patch.object(project_driver, 'AccountRequest'), \
                mock.patch.object(project_driver, 'account_request_digest', return_value='d' * 64), \
                mock.patch.object(project_driver, 'LaunchClaimInput'), \
                mock.patch.object(project_driver.RunDriver, '_record_inputs', return_value=b'{}'):
            driver._advance(run)

    def ticket(self):
        registry = OwnedExecutionRegistry()
        registry.container_launch = self.launcher
        ticket = registry.issue(OwnedExecutionKey(PROJECT, 'b' * 64, 'run:' + 'c' * 64, self.bridge_id),
                                deadline_ns=time.monotonic_ns() + 60_000_000_000)
        ticket.prepare_container(CodexAdapter(), {'prompt': 'task'}, self.workspace)
        self.launcher.attach_arguments = lambda started: ['fake-attach']
        return registry, ticket

    def spawn(self, registry, ticket):
        process = SimpleNamespace(pid=os.getpid())
        with mock.patch.object(registry, '_create', return_value=process), \
                mock.patch('codex_agents.owned_execution.ProcessTree'):
            ticket.spawn(['/host/forbidden'], start_new_session=True, cwd=self.workspace,
                         env={'COCOLO_RUN_TAG': 'a' * 32})
        return registry._entry(ticket).container


class IdentityBindingTests(ContainedCase):
    __why_not_scenario__ = ('Injected engines and a fake account exercise the actual launcher, login store and run '
                            'driver steps; the real provider identity is the owner-live step identity-binding-both-providers.')

    def started_identity_run(self):
        self.bind_identity('codex', 'reader', ADMITTED)
        self.launcher.admit_dispatch(HANDLE, 'codex', ADMITTED)
        self.launcher.bind_observation(HANDLE, ADMITTED)
        registry, ticket = self.ticket()
        return self.spawn(registry, ticket)

    @requirements('GL-CUS-6', 'GL-ID-1', 'U18-H4')
    def test_H4_binding_write_failure_prevents_container_creation(self):
        from codex_agents.owned_execution import ExecutionCustodyError
        write = self.journal._write
        def fail(token, value):
            if 'identity_binding' in value:
                raise OSError('binding durability failed')
            return write(token, value)
        before = list(self.podman.calls)
        with mock.patch.object(self.journal, '_write', side_effect=fail):
            with self.assertRaises(ExecutionCustodyError):
                self.started_identity_run()
        self.assertEqual(before, self.podman.calls)
        self.assertEqual({}, self.podman.containers)
        self.assertTrue(self.writer_free())
        self.assertEqual('intent', self.journal.entry(self.token)['state'])

    @requirements('GL-ID-1', 'GL-ID-1-FINAL')
    def test_concurrent_after_observations_make_exactly_one_decision(self):
        import threading
        from tests.support import settle
        started = self.started_identity_run()
        barrier = threading.Barrier(2)
        decisions, refused = [], []

        def observe(fingerprint):
            barrier.wait(timeout=2)
            try:
                decisions.append(self.launcher.observe_after(started, fingerprint))
            except ValueError:
                refused.append(fingerprint)

        threads = [threading.Thread(target=observe, args=(fingerprint,)) for fingerprint in (ADMITTED, OTHER)]
        for thread in threads:
            thread.start()
        for thread in threads:
            settle(thread, seconds=3)
            self.assertFalse(thread.is_alive())
        self.assertEqual(1, len(decisions))
        self.assertEqual(1, len(refused))
        self.assertNotIn(started.token, self.launcher._bound)
        expected = None if decisions[0].outcome == 'identity_mismatch' else ADMITTED
        self.assertEqual(expected, decisions[0].account_fingerprint)
        self.assertEqual(expected, self.store.bound_identity('codex', 'reader'))

    @requirements('GL-ID-1', 'GL-ID-1-FINAL')
    def test_after_hold_write_failure_cannot_promote_the_token(self):
        started = self.started_identity_run()
        with mock.patch.object(LoginStore, 'hold_identity_mismatch', side_effect=OSError('disk unavailable')):
            with self.assertRaises(OSError):
                self.launcher.observe_after(started, OTHER)
        with self.assertRaises(ValueError):
            self.launcher.observe_after(started, ADMITTED)

    @requirements('GL-ID-1', 'GL-ID-1-FIXTURE')
    def test_fixture_setup_cannot_clear_an_existing_hold(self):
        from tests.login_identity_support import observed_sign_in
        observed_sign_in(self.launcher, placeholder=ADMITTED)
        self.store.hold_identity_mismatch('codex', 'reader', container='cocolo-test')
        observed_sign_in(self.launcher, placeholder=ADMITTED)
        self.assertIsNone(self.store.bound_identity('codex', 'reader'))

    @requirements('GL-ID-1', 'GL-ID-1-FINAL')
    def test_after_mismatch_then_admitted_is_refused(self):
        started = self.started_identity_run()
        decision = self.launcher.observe_after(started, OTHER)
        self.assertEqual(('identity_mismatch', None), (decision.outcome, decision.account_fingerprint))
        # Even a later trusted-writer identity change cannot reopen this token's settlement.
        selected = replace(self.store.login('codex', 'reader'),
                           writer=self.launcher.runtime_of(started)._login_leases[started.name])
        self.bind_identity('codex', 'reader', ADMITTED, selected=selected)
        with self.assertRaises(ValueError):
            self.launcher.observe_after(started, ADMITTED)

    @requirements('GL-ID-1', 'GL-ID-1-FINAL')
    def test_after_admitted_then_mismatch_is_refused(self):
        started = self.started_identity_run()
        decision = self.launcher.observe_after(started, ADMITTED)
        self.assertEqual(('admitted', ADMITTED), (decision.outcome, decision.account_fingerprint))
        with self.assertRaises(ValueError):
            self.launcher.observe_after(started, OTHER)
        self.assertEqual(ADMITTED, self.store.bound_identity('codex', 'reader'))
        self.assertEqual([], launch_journal.container_holds(self.journal.directory, state_root=self.state)['attention'])

    @requirements('GL-ID-1', 'GL-ID-1-FINAL')
    def test_after_repeat_is_refused_and_decided_token_is_cleared(self):
        started = self.started_identity_run()
        self.launcher.observe_after(started, ADMITTED)
        self.assertNotIn(started.token, self.launcher._bound)
        with self.assertRaises(ValueError):
            self.launcher.observe_after(started, ADMITTED)

    @requirements('GL-ID-1', 'GL-ID-1-FINAL')
    def test_after_matching_observation_cannot_admit_a_held_login(self):
        started = self.started_identity_run()
        self.store.hold_identity_mismatch('codex', 'reader', container=started.name)
        decision = self.launcher.observe_after(started, ADMITTED)
        self.assertEqual(('identity_mismatch', None), (decision.outcome, decision.account_fingerprint))

    @requirements('GL-ID-1', 'GL-ID-1-STORE')
    def test_bound_identity_read_creates_nothing(self):
        before = sorted(str(p.relative_to(self.state)) for p in self.state.rglob('*'))
        self.assertIsNone(self.store.bound_identity('codex', 'unseen'))
        self.assertEqual(before, sorted(str(p.relative_to(self.state)) for p in self.state.rglob('*')))

    @requirements('GL-ID-1', 'GL-ID-1-STORE')
    def test_bind_and_hold_share_an_os_lock(self):
        import fcntl
        from codex_agents import login_store
        original = login_store._write_private

        def checked_write(path, value):
            # A separate open (as in a second store/process) cannot enter either mutation.
            fd = os.open(path.parent, os.O_RDONLY)
            try:
                with self.assertRaises(BlockingIOError):
                    fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            finally:
                os.close(fd)
            return original(path, value)

        with mock.patch.object(login_store, '_write_private', side_effect=checked_write):
            self.bind_identity('codex', 'reader', ADMITTED)
            LoginStore(self.state).hold_identity_mismatch('codex', 'reader', container='cocolo-test')
        self.assertIsNone(self.store.bound_identity('codex', 'reader'))
        self.bind_identity('codex', 'reader', ADMITTED)
        self.assertEqual(ADMITTED, self.store.bound_identity('codex', 'reader'))

    @requirements('GL-ID-1', 'GL-ID-1-LOCK-BOUNDED')
    def test_exclusive_identity_lock_refuses_promptly_then_registration_recovers(self):
        import fcntl
        import threading
        self.bind_identity('codex', 'reader', ADMITTED)
        fd = os.open(self.state / 'login-identities', os.O_RDONLY)
        fcntl.flock(fd, fcntl.LOCK_EX)
        outcome = []

        def register():
            try:
                self.register(self.driver())
            except HistoryError as error:
                outcome.append(error.reason_code)

        thread = threading.Thread(target=register, daemon=True)
        try:
            thread.start()
            thread.join(0.5)
            self.assertFalse(thread.is_alive(), 'registration blocked behind the identity writer')
            self.assertEqual(['cocolo_login_identity_lock_busy'], outcome)
        finally:
            fcntl.flock(fd, fcntl.LOCK_UN)
            os.close(fd)
        thread.join(1)
        self.register(self.driver()).assert_called_once()

    @requirements('GL-ID-1', 'GL-ID-1-LOCK-BOUNDED')
    def test_driver_observation_step_reports_identity_lock_contention(self):
        import fcntl
        import threading
        self.bind_identity('codex', 'reader', ADMITTED)
        driver = self.driver()
        self.register(driver)
        run = self.run_in(driver, 'observing')
        fd = os.open(self.state / 'login-identities', os.O_RDONLY)
        fcntl.flock(fd, fcntl.LOCK_EX)
        thread = threading.Thread(target=self.observe, args=(driver, run, ADMITTED), daemon=True)
        try:
            thread.start()
            thread.join(0.5)
            self.assertFalse(thread.is_alive(), 'driver observation blocked behind the identity writer')
            self.assertEqual(container_launch.IDENTITY_LOCK_BUSY, run.reason)
            self.assertFalse(run.claim_sent)
        finally:
            fcntl.flock(fd, fcntl.LOCK_UN)
            os.close(fd)
        thread.join(1)
        self.assertTrue(self.writer_free())
        fresh = self.driver()
        self.register(fresh).assert_called_once()
        self.observe(fresh, self.run_in(fresh, 'observing'), ADMITTED)
        self.assertEqual(ADMITTED, self.launcher._admissions[HANDLE].observed)

    @requirements('GL-ID-1', 'GL-ID-1-LOCK-BOUNDED')
    def test_bind_observation_lock_busy_releases_admission(self):
        from codex_agents.login_store import IdentityLockBusy
        self.bind_identity('codex', 'reader', ADMITTED)
        self.launcher.admit_dispatch(HANDLE, 'codex', ADMITTED)
        with mock.patch.object(LoginStore, 'bound_identity', side_effect=IdentityLockBusy('busy')):
            with self.assertRaises(container_launch.ContainerLaunchRefused) as caught:
                self.launcher.bind_observation(HANDLE, ADMITTED)
        self.assertEqual(container_launch.IDENTITY_LOCK_BUSY, caught.exception.reason)
        self.assertNotIn(HANDLE, self.launcher._admissions)
        self.assertTrue(self.writer_free())

    @requirements('GL-ID-1', 'GL-ID-1-LOCK-BOUNDED')
    def test_start_dispatch_lock_busy_releases_admission(self):
        from codex_agents.login_store import IdentityLockBusy
        self.bind_identity('codex', 'reader', ADMITTED)
        self.launcher.admit_dispatch(HANDLE, 'codex', ADMITTED)
        self.launcher.bind_observation(HANDLE, ADMITTED)
        registry, ticket = self.ticket()
        with mock.patch.object(LoginStore, 'bound_identity', side_effect=IdentityLockBusy('busy')):
            with self.assertRaises(ExecutionCustodyError) as caught:
                self.spawn(registry, ticket)
        self.assertIn('being updated', caught.exception.container_refusal)
        self.assertNotIn(HANDLE, self.launcher._admissions)
        self.assertTrue(self.writer_free())

    @requirements('GL-ID-1', 'GL-ID-1-FINAL')
    def test_after_observation_retries_busy_lock_then_writes_durable_hold(self):
        from codex_agents.login_store import IdentityLockBusy
        started = self.started_identity_run()
        original = LoginStore.hold_identity_mismatch
        attempts = []

        def busy_then_hold(store, *args, **kwargs):
            attempts.append(1)
            if len(attempts) == 1:
                raise IdentityLockBusy('busy')
            return original(store, *args, **kwargs)

        with mock.patch.object(LoginStore, 'hold_identity_mismatch', busy_then_hold):
            try:
                decision = self.launcher.observe_after(started, OTHER)
            except IdentityLockBusy:
                decision = None
        self.assertIsNotNone(decision, 'a transient busy lock left settlement uncertain')
        if decision is not None:
            self.assertEqual(('identity_mismatch', None), (decision.outcome, decision.account_fingerprint))
        self.assertEqual(2, len(attempts))
        self.assertIsNone(self.store.bound_identity('codex', 'reader'))
        self.assertIn(started.name, str(launch_journal.container_holds(
            self.journal.directory, state_root=self.state)['attention']))

    @requirements('GL-ID-1', 'GL-ID-1-FINAL')
    def test_after_observation_exhausted_lock_budget_records_hold_and_alert(self):
        from codex_agents.login_store import IdentityLockBusy
        started = self.started_identity_run()
        with mock.patch.object(LoginStore, 'hold_identity_mismatch', side_effect=IdentityLockBusy('busy')):
            try:
                self.launcher.observe_after(started, OTHER)
            except container_launch.ContainerLaunchRefused:
                pass
        self.assertIsNone(self.store.bound_identity('codex', 'reader'))
        self.assertIn(started.name, str(launch_journal.container_holds(
            self.journal.directory, state_root=self.state)['attention']))
        with self.assertRaises(container_launch.ContainerLaunchRefused):
            self.launcher.admit_dispatch('hrn_' + '7' * 48, 'codex', ADMITTED)

    @requirements('GL-ID-1', 'GL-ID-1-LOCK-BOUNDED')
    def test_identity_status_lock_busy_returns_plain_retry(self):
        from codex_agents.login_store import IdentityLockBusy, identity_holds
        self.bind_identity('codex', 'reader', ADMITTED)
        self.store.hold_identity_mismatch('codex', 'reader', container='cocolo-test')
        with mock.patch('codex_agents.login_store._read_private', side_effect=IdentityLockBusy('busy')):
            try:
                status = identity_holds(self.state)
            except IdentityLockBusy:
                status = 'raw exception'
            self.assertIn('busy, retry', str(status).lower())
        with mock.patch('codex_agents.login_store.identity_holds', side_effect=IdentityLockBusy('busy')):
            try:
                status = launch_journal.container_holds(self.journal.directory, state_root=self.state)
            except IdentityLockBusy:
                status = {'attention': ['raw exception']}
            self.assertIn('busy, retry', str(status['attention']).lower())

    @requirements('GL-ID-1', 'GL-ID-1-FINAL')
    def test_hold_write_runs_outside_launcher_stops_lock(self):
        started = self.started_identity_run()
        original = LoginStore.hold_identity_mismatch

        def checked_hold(store, *args, **kwargs):
            acquired = self.launcher._stops_lock.acquire(blocking=False)
            self.assertTrue(acquired, 'hold I/O ran under the launcher stop lock')
            if acquired:
                self.launcher._stops_lock.release()
            return original(store, *args, **kwargs)

        with mock.patch.object(LoginStore, 'hold_identity_mismatch', checked_hold):
            decision = self.launcher.observe_after(started, OTHER)
        self.assertEqual(('identity_mismatch', None), (decision.outcome, decision.account_fingerprint))

    @requirements('GL-ID-1', 'GL-ID-1-FIXTURE')
    def test_fixture_never_rebinds_an_observation_or_clears_a_hold(self):
        from tests.login_identity_support import observed_sign_in
        observed_sign_in(self.launcher, placeholder=ADMITTED)
        self.launcher.admit_dispatch(HANDLE, 'codex', ADMITTED)
        with self.assertRaises(container_launch.ContainerLaunchRefused):
            self.launcher.bind_observation(HANDLE, OTHER)
        self.assertEqual(ADMITTED, self.store.bound_identity('codex', 'reader'))
        self.launcher.admit_dispatch(HANDLE, 'codex', ADMITTED)
        self.store.hold_identity_mismatch('codex', 'reader', container='cocolo-test')
        with self.assertRaises(container_launch.ContainerLaunchRefused):
            self.launcher.bind_observation(HANDLE, ADMITTED)
        self.assertIsNone(self.store.bound_identity('codex', 'reader'))

    @requirements('GL-ID-1', 'GL-ID-1-FIXTURE')
    def test_fixture_admit_wrapper_keeps_real_identity_check(self):
        from tests.login_identity_support import observed_sign_in
        observed_sign_in(self.launcher, placeholder=ADMITTED, observe_on_admit=ADMITTED)
        self.launcher.admit_dispatch(HANDLE, 'codex', ADMITTED)
        self.bind_identity('codex', 'reader', OTHER)
        with self.assertRaises(container_launch.ContainerLaunchRefused):
            self.launcher.admit_dispatch(HANDLE, 'codex', ADMITTED)
        self.assertEqual(OTHER, self.store.bound_identity('codex', 'reader'))

    @requirements('GL-ID-1', 'GL-ID-1-PREFLIGHT')
    def test_mismatched_login_identity_is_refused_before_registration(self):
        """A login with no trusted identity, or one held after an identity mismatch, cannot be the admitted
        account: the host refuses it at registration, before it inserts the run or takes any slot, and the plain
        reason (with its own owner step) survives to the client."""
        from codex_agents import client_runtime
        import json
        cases = {'unbound': lambda: None,
                 'bound to another account': lambda: self.bind_identity('codex', 'reader', OTHER),
                 'held after a mismatch': lambda: (self.bind_identity('codex', 'reader', ADMITTED),
                                                   self.store.hold_identity_mismatch('codex', 'reader',
                                                                                     container='cocolo-' + '1' * 32))}
        for case, prepare in cases.items():
            with self.subTest(case=case):
                prepare()
                driver = self.driver()
                with mock.patch.object(LoginStore, 'reserve') as reserve:
                    with self.assertRaises(HistoryError) as caught:
                        self.register(driver)
                reserve.assert_not_called()
                self.assertEqual(MISMATCH, caught.exception.reason_code)
                self.assertIn('not bound to the admitted account', str(caught.exception))
                self.assertIn('no dispatch slot was taken', str(caught.exception))
                self.assertEqual({}, driver._runs)
                self.assertEqual({}, driver._dispatch._jobs)
                self.assertEqual({}, self.launcher._admissions)
                self.assertTrue(self.writer_free())  # the reservation was given back
                self.assertEqual([], self.podman.commands('create'))
                step = refusal_steps.next_step(MISMATCH)
                self.assertNotEqual(refusal_steps.DEFAULT, step)
                self.assertIn('sign in', step)
                reply = {'protocol': 1, 'state': 'refused', 'reason_code': MISMATCH,
                         'message': str(caught.exception)}
                with mock.patch.object(client_runtime, 'exchange_frame', return_value=json.dumps(reply).encode()):
                    self.assertEqual(reply, client_runtime._run_driver({}, '/tmp/control.sock', 'run.register',
                        HANDLE, 1, 'digest', {}, timeout=1))
        # A login bound to an account registers (the identity is then bound to the run's before observation).
        self.bind_identity('codex', 'reader', ADMITTED)
        driver = self.driver()
        self.register(driver).assert_called_once()
        self.assertIn(HANDLE, self.launcher._admissions)
        self.assertFalse(self.writer_free())

    @requirements('GL-ID-1')
    def test_before_observation_bound_to_admitted_identity(self):
        """The run's before observation (the identity the account checks against the admission at the claim) must be
        the reserved login's trusted identity. A different account fails the run before its lease or claim: no
        result or account capacity is taken and the login reservation is given back. The container start refuses,
        before any create, a dispatch whose admission has no bound before observation, or whose login was bound to
        another account since."""
        self.bind_identity('codex', 'reader', ADMITTED)
        # Different account: refused before the lease and the claim.
        driver = self.driver()
        self.register(driver)
        run = self.run_in(driver, 'observing')
        self.observe(driver, run, OTHER)
        self.assertEqual('failed', run.state)
        self.assertEqual(MISMATCH, run.reason)
        self.assertFalse(run.claim_sent)
        driver._runtime.persistence.prepare_lease.assert_not_called()
        driver._account_call.assert_not_called()
        self.assertNotIn(HANDLE, self.launcher._admissions)
        self.assertTrue(self.writer_free())
        self.assertIn(MISMATCH, project_driver.REASON_CODES)
        # The admitted account: the run goes on to its lease and the observation is bound to the admission.
        driver = self.driver()
        self.register(driver)
        run = self.run_in(driver, 'observing')
        self.observe(driver, run, ADMITTED)
        self.assertEqual('leasing', run.state)
        self.assertEqual(ADMITTED, self.launcher._admissions[HANDLE].observed)
        driver._runtime.persistence.prepare_lease.assert_called_once()
        # A malformed or missing account in the observation is never a match.
        for value in (None, 'A1' * 32, ADMITTED[:-1]):
            with self.subTest(observed=value):
                with self.assertRaises(container_launch.ContainerLaunchRefused) as caught:
                    self.launcher.bind_observation(HANDLE, value)
                self.assertEqual(MISMATCH, caught.exception.reason)
                self.assertTrue(self.writer_free())
                self.launcher.admit_dispatch(HANDLE, 'codex', ADMITTED)
        self.launcher.release_admission(HANDLE)
        # The container start: no bound before observation -> refused before create, writer given back.
        registry, ticket = self.ticket()
        with self.assertRaises(ExecutionCustodyError) as caught:
            self.spawn(registry, ticket)
        self.assertIn('not bound to the admitted account', caught.exception.container_refusal)
        self.assertEqual([], self.podman.commands('create'))
        self.assertTrue(self.writer_free())
        self.assertNotIn(HANDLE, self.launcher._admissions)
        # Bound to the admitted account at the observation, then signed in as another account: refused before create.
        self.launcher.admit_dispatch(HANDLE, 'codex', ADMITTED)
        self.launcher.bind_observation(HANDLE, ADMITTED)
        self.bind_identity('codex', 'reader', OTHER)
        registry, ticket = self.ticket()
        with self.assertRaises(ExecutionCustodyError):
            self.spawn(registry, ticket)
        self.assertEqual([], self.podman.commands('create'))
        self.assertTrue(self.writer_free())
        # Bound and unchanged: the container starts on that login.
        self.bind_identity('codex', 'reader', ADMITTED)
        self.launcher.admit_dispatch(HANDLE, 'codex', ADMITTED)
        self.launcher.bind_observation(HANDLE, ADMITTED)
        registry, ticket = self.ticket()
        started = self.spawn(registry, ticket)
        self.assertIsNotNone(started)
        self.assertEqual(1, len(self.podman.commands('create')))

    @requirements('GL-ID-1', 'GL-ID-1-FINAL')
    def test_after_observation_mismatch_settles_as_identity_mismatch(self):
        """After the run the login's identity is observed again (from the trusted side). The admitted account: the
        run settles against it. Another account: the run settles as identity_mismatch, never against the admitted
        account; the login is held (later admissions refuse) and status alerts the owner with the step to take."""
        self.bind_identity('codex', 'reader', ADMITTED)
        self.launcher.admit_dispatch(HANDLE, 'codex', ADMITTED)
        self.launcher.bind_observation(HANDLE, ADMITTED)
        registry, ticket = self.ticket()
        started = self.spawn(registry, ticket)
        launches = self.journal.directory
        # Unknown runs and malformed observations decide nothing.
        with self.assertRaises(ValueError):
            self.launcher.observe_after(replace(started, token='lnc_' + '9' * 32), ADMITTED)
        for value in (None, 'zz', ADMITTED.upper()):
            with self.subTest(observed=value), self.assertRaises(ValueError):
                self.launcher.observe_after(started, value)
        self.assertEqual(ADMITTED, self.store.bound_identity('codex', 'reader'))
        # Another account on the first (and only) settlement decision.
        settled = self.launcher.observe_after(started, OTHER)
        self.assertEqual('identity_mismatch', settled.outcome)
        self.assertIsNone(settled.account_fingerprint)  # never counted against the admitted account
        self.assertIsNone(self.store.bound_identity('codex', 'reader'))
        attention = launch_journal.container_holds(launches, state_root=self.state)['attention']
        self.assertEqual(1, len(attention))
        self.assertIn('codex/reader', attention[0])
        self.assertIn(started.name, attention[0])
        self.assertIn('not counted against the admitted account', attention[0])
        self.assertIn('sign in', attention[0])
        # Held: the next registration on that login refuses until the owner signs it in again.
        self.launcher.release_admission(HANDLE)
        with self.assertRaises(container_launch.ContainerLaunchRefused) as caught:
            self.launcher.admit_dispatch('hrn_' + '7' * 48, 'codex', ADMITTED)
        self.assertEqual(MISMATCH, caught.exception.reason)
        # Synthetic trusted-writer mutation ends the hold and its alert while keeping S20-6 custody.
        # A real owner sign-in cannot reserve this busy writer; controller contention is tested in U21-B2.
        selected = replace(self.store.login('codex', 'reader'),
                           writer=self.launcher.runtime_of(started)._login_leases[started.name])
        self.bind_identity('codex', 'reader', ADMITTED, selected=selected)
        self.assertEqual([], launch_journal.container_holds(launches, state_root=self.state)['attention'])
        with self.assertRaises(container_launch.ContainerLaunchRefused) as caught:
            self.launcher.admit_dispatch('hrn_' + '7' * 48, 'codex', ADMITTED)
        self.assertEqual('cocolo_login_busy', caught.exception.reason)
        self.host.files.pop('/sys/fs/cgroup' + started.cgroup_path + '/cgroup.events', None)
        self.assertTrue(self.launcher.stop(started, 'run_ended', now=True))
        self.launcher.admit_dispatch('hrn_' + '7' * 48, 'codex', ADMITTED)
        self.assertIn('hrn_' + '7' * 48, self.launcher._admissions)

    @requirements('GL-ID-1')
    def test_identity_records_live_outside_every_mounted_login_folder_and_refuse_unsafe_files(self):
        """The trusted identity and the mismatch hold sit beside `logins/`, never inside a folder a child is given;
        an unsafe or malformed record is never read as an identity."""
        from codex_agents.login_store import login_mount
        self.bind_identity('codex', 'reader', ADMITTED)
        mounted = Path(login_mount(self.store.login('codex', 'reader'))[0])
        records = sorted(p for p in (self.state / 'login-identities').iterdir())
        self.assertTrue(records)
        for path in records:
            self.assertFalse(path.is_relative_to(self.state / 'logins'))
            self.assertFalse(path.is_relative_to(mounted))
            self.assertEqual(0o600, path.stat().st_mode & 0o777)
        record = self.state / 'login-identities' / 'codex-reader.identity'
        for case, change in {
            'malformed': lambda: record.write_text('not-a-fingerprint\n'),
            'group readable': lambda: os.chmod(record, 0o640),
            'symlink': lambda: (record.unlink(), record.symlink_to(self.state / 'elsewhere')),
            'hard link': lambda: os.link(record, self.state / 'second-name'),
        }.items():
            with self.subTest(case=case):
                self.bind_identity('codex', 'reader', ADMITTED)
                for extra in (self.state / 'second-name', self.state / 'elsewhere'):
                    if extra.exists() or extra.is_symlink():
                        extra.unlink()
                (self.state / 'elsewhere').write_text(ADMITTED + '\n')
                change()
                self.assertIsNone(self.store.bound_identity('codex', 'reader'))
        with self.assertRaises(ValueError):
            self.bind_identity('codex', 'reader', 'A1' * 32)
        with self.assertRaises(ValueError):
            self.bind_identity('codex', '../reader', ADMITTED)


class RegistrationIdentityTests(ContainedCase):
    __why_not_scenario__ = 'Real registration and launcher checks with a deferred read-only account API reply.'

    def queued_registration(self):
        from concurrent.futures import Future
        driver = self.driver()
        driver._identity_waiting, driver._usage = [], {}
        driver._scope = SimpleNamespace(project_id=PROJECT)
        driver._call = project_driver._Call()
        driver._account = Path('/unused/account.sock')
        driver._executor = mock.Mock()
        future = Future()
        driver._executor.submit.return_value = future
        driver._reply = mock.Mock()
        driver._resource_preflight = mock.Mock()
        driver._submit_registration = mock.Mock()
        prospective = SimpleNamespace(route={'provider': 'codex'}, snapshot=lambda: None)
        self.enterContext(mock.patch.object(project_driver, 'OpenScopeContext', return_value=prospective))
        self.enterContext(mock.patch.object(project_driver, 'open_inputs_digest', return_value='digest'))
        values = dict.fromkeys(project_driver._REGISTER_FIELDS)
        values.update(purpose='register', host_client='codex-host-v1', assignment={'attempt': 1}, run_id='run-1')
        request = {'operation': 'run.register', 'run_handle': HANDLE, 'attempt': 1, 'inputs_digest': 'digest'}
        driver._answer(object(), SimpleNamespace(host_client='codex-host-v1'), request, values)
        self.assertEqual({}, driver._runs)
        self.assertEqual({}, self.launcher._admissions)
        driver._submit_registration.assert_not_called()
        driver._reply.assert_not_called()
        driver._release_identity_registers()
        driver._reply.assert_not_called()  # unfinished account reads do not block the owner's step
        return driver, future

    def account_reply(self, driver, future, fingerprint):
        snapshot = SimpleNamespace(project_id=PROJECT, providers={
            'codex': {'identity_available': fingerprint is not None, 'account_fingerprint': fingerprint}})
        with mock.patch.object(project_driver, 'AccountClient') as client:
            client.return_value.provider_state_snapshot.return_value = snapshot
            method, host = driver._executor.submit.call_args.args
            future.set_result(method(host))
            client.return_value.provider_state_snapshot.assert_called_once_with()
            client.return_value.observe_provider.assert_not_called()
            client.return_value.claim_launch.assert_not_called()
        self.assertIsNone(driver._call.role)
        driver._release_identity_registers()
        self.assertEqual([], driver._identity_waiting)

    @requirements('GL-ID-1', 'GL-ID-1-PREFLIGHT')
    def test_unexpected_registration_exception_keeps_queued_entry(self):
        self.bind_identity('codex', 'reader', ADMITTED)
        driver, future = self.queued_registration()
        future.set_result({'codex': {'identity_available': True, 'account_fingerprint': ADMITTED}})
        with mock.patch.object(driver, '_answer', side_effect=RuntimeError('unexpected')):
            with self.assertRaisesRegex(RuntimeError, 'unexpected'):
                driver._release_identity_registers()
        self.assertEqual(1, len(driver._identity_waiting))
        driver._release_identity_registers()
        driver._submit_registration.assert_called_once()

    @requirements('GL-ID-1', 'GL-ID-1-PREFLIGHT')
    def test_identity_read_queue_admits_again_after_passing_its_limit(self):
        from concurrent.futures import Future
        self.bind_identity('codex', 'reader', ADMITTED)
        driver, _ = self.queued_registration()
        connection, enrolled, request, context, _, _ = driver._identity_waiting[0]
        driver._executor.submit.side_effect = lambda *args: Future()
        for _ in range(project_driver.MAX_INTAKE - 1):
            driver._answer(connection, enrolled, request, context)
        self.assertEqual(project_driver.MAX_INTAKE, len(driver._identity_waiting))
        driver._answer(connection, enrolled, request, context)
        self.assertEqual(project_driver.MAX_INTAKE, driver._executor.submit.call_count)
        self.assertEqual('history_service_unavailable', driver._reply.call_args.args[1]['reason_code'])
        self.assertEqual({}, driver._runs)
        self.assertEqual({}, self.launcher._admissions)
        for *_, future in driver._identity_waiting:
            future.set_exception(project_driver.AccountError('account_unavailable'))
        driver._release_identity_registers()
        self.assertEqual([], driver._identity_waiting)
        driver._answer(connection, enrolled, request, context)
        self.assertEqual(project_driver.MAX_INTAKE + 1, driver._executor.submit.call_count)
        future = driver._identity_waiting[0][-1]
        self.account_reply(driver, future, ADMITTED)
        driver._submit_registration.assert_called_once()
        self.assertIn((HANDLE, 1), driver._runs)

    @requirements('GL-ID-1', 'GL-ID-1-PREFLIGHT')
    def test_stored_account_identity_is_checked_before_any_registration_or_reservation(self):
        self.bind_identity('codex', 'reader', ADMITTED)
        driver, future = self.queued_registration()
        with mock.patch.object(LoginStore, 'reserve') as reserve:
            self.account_reply(driver, future, OTHER)
        reserve.assert_not_called()
        driver._submit_registration.assert_not_called()
        self.assertEqual(MISMATCH, driver._reply.call_args.args[1]['reason_code'])
        self.assertEqual({}, driver._runs)
        self.assertEqual({}, driver._dispatch._jobs)
        self.assertEqual({}, self.launcher._admissions)
        self.assertTrue(self.writer_free())
        self.assertEqual([], self.podman.commands('create'))

    @requirements('GL-ID-1', 'GL-ID-1-PREFLIGHT')
    def test_matching_stored_identity_registers_and_keeps_before_observation_check(self):
        self.bind_identity('codex', 'reader', ADMITTED)
        driver, future = self.queued_registration()
        self.account_reply(driver, future, ADMITTED)
        driver._submit_registration.assert_called_once()
        self.assertIn((HANDLE, 1), driver._runs)
        self.assertFalse(self.writer_free())
        # A fresh observation cannot silently switch the identity admitted at registration.
        self.bind_identity('codex', 'reader', OTHER)
        with self.assertRaises(container_launch.ContainerLaunchRefused):
            self.launcher.bind_observation(HANDLE, OTHER)
        self.assertTrue(self.writer_free())

    @requirements('GL-ID-1', 'GL-ID-1-PREFLIGHT')
    def test_unavailable_account_identity_refuses_without_registering(self):
        self.bind_identity('codex', 'reader', ADMITTED)
        driver, future = self.queued_registration()
        self.account_reply(driver, future, None)
        self.assertEqual(MISMATCH, driver._reply.call_args.args[1]['reason_code'])
        driver._submit_registration.assert_not_called()
        self.assertEqual({}, driver._runs)
        self.assertTrue(self.writer_free())

    @requirements('GL-ID-1', 'GL-ID-1-PREFLIGHT')
    def test_account_read_error_and_timeout_leave_no_registration(self):
        self.bind_identity('codex', 'reader', ADMITTED)
        for expired in (False, True):
            with self.subTest(expired=expired):
                driver, future = self.queued_registration()
                if expired:
                    driver._clock = lambda: time.monotonic() + project_driver.WAIT_SECONDS + 1
                else:
                    future.set_exception(project_driver.AccountError('account_unavailable'))
                driver._release_identity_registers()
                self.assertEqual('history_service_unavailable', driver._reply.call_args.args[1]['reason_code'])
                self.assertEqual([], driver._identity_waiting)
                self.assertEqual({}, driver._runs)
                driver._submit_registration.assert_not_called()
                self.assertTrue(self.writer_free())


class DeniedClaimReleaseTests(ContainedCase):
    __why_not_scenario__ = 'The actual run-driver steps over a fake account and the real launcher admission.'

    def claim_sent(self):
        self.bind_identity('codex', 'reader', ADMITTED)
        driver = self.driver()
        driver._custody = mock.Mock(return_value='{}')  # the account calls are mocked
        self.register(driver)
        self.launcher.bind_observation(HANDLE, ADMITTED)
        run = self.run_in(driver, 'claiming')
        run.claim_sent, run.claim_request_id, run.identity_digest = True, 'claim-1', 'e' * 64
        run.persistence = 'persistence'
        self.assertFalse(self.writer_free())
        return driver, run

    def deny_claim(self, driver, run):
        reason = sorted(project_driver.CLAIM_DENIAL_CODES)[0]
        with mock.patch.object(driver, '_result', return_value={'state': 'denied', 'reason_code': reason,
                                                                  'receipt_digest': 'f' * 64}), \
                mock.patch.object(project_driver, 'CloseDeniedInput'):
            driver._advance(run)
        self.assertEqual('closing', run.state)
        self.assertTrue(run.denied)

    @requirements('GL-ID-5')
    def test_denied_claim_without_dispatch_releases_the_login_reservation(self):
        driver, run = self.claim_sent()
        self.deny_claim(driver, run)
        self.assertNotIn(HANDLE, self.launcher._admissions)
        self.assertTrue(self.writer_free())

    @requirements('GL-ID-5')
    def test_fencing_denied_claim_releases_the_login_reservation(self):
        driver, run = self.claim_sent()
        # A lost/invalid claim reply takes the production failure -> fence transition.
        with mock.patch.object(driver, '_result', return_value={'state': 'unknown'}), \
                mock.patch.object(project_driver, 'FenceClaimInput'):
            driver._advance(run)
        self.assertEqual('fencing', run.state)
        self.assertFalse(run.denied)
        self.assertIn(HANDLE, self.launcher._admissions)
        with mock.patch.object(driver, '_result', return_value={'receipt': {'state': 'denied'}, 'closure': {}}):
            driver._advance(run)
        self.assertEqual('settling', run.state)
        self.assertTrue(run.denied)
        self.assertNotIn(HANDLE, self.launcher._admissions)
        self.assertTrue(self.writer_free())

    @requirements('GL-ID-5')
    def test_failed_denial_settlement_releases_a_remaining_login_reservation(self):
        driver, run = self.claim_sent()
        # Model an incomplete earlier release so that _fail's independent cleanup
        # cannot be masked by the direct-denial release. The real claim transition
        # still establishes run.denied and enters closing; no flag is assigned here.
        with mock.patch.object(self.launcher, 'release_admission') as earlier_release:
            self.deny_claim(driver, run)
        earlier_release.assert_called_once_with(HANDLE)
        self.assertIn(HANDLE, self.launcher._admissions)
        self.assertFalse(self.writer_free())
        with mock.patch.object(driver, '_result', return_value={'closure': 'denied'}):
            driver._advance(run)
        self.assertEqual('settling', run.state)
        driver._runtime.persistence.snapshot.return_value = {'state': 'failed'}
        driver._advance(run)  # settling -> _fail, using the real failure caller
        self.assertEqual('failed', run.state)
        self.assertTrue(run.denied)
        self.assertNotIn(HANDLE, self.launcher._admissions)
        self.assertTrue(self.writer_free())

    @requirements('GL-ID-5')
    def test_undecided_claim_keeps_the_login_reservation_after_claim_failure(self):
        driver, run = self.claim_sent()
        with mock.patch.object(driver, '_result', return_value={'state': 'unknown'}), \
                mock.patch.object(project_driver, 'FenceClaimInput'):
            driver._advance(run)
        self.assertEqual('fencing', run.state)
        self.assertFalse(run.denied)
        # The failed claim has not established denial; an unanswered fence
        # leaves the account free to admit it, so both steps retain the writer.
        self.assertIn(HANDLE, self.launcher._admissions)
        self.assertFalse(self.writer_free())
        with mock.patch.object(driver, '_result', return_value=None):
            driver._advance(run)
        self.assertEqual('fencing', run.state)
        self.assertFalse(run.denied)
        self.assertIn(HANDLE, self.launcher._admissions)
        self.assertFalse(self.writer_free())


if __name__ == '__main__':
    unittest.main()


class WriterMountTests(unittest.TestCase):
    __why_not_scenario__ = 'Real writer lock plus filesystem aliases and the real launch preflight; fake engine only.'

    @requirements('GL-ID-2')
    def test_child_mounts_never_include_writer_markers(self):
        from codex_agents import container_runtime as cr
        launcher = fake_launcher(self)
        from codex_agents.git_admission import admission_authority
        self.enterContext(admission_authority(launcher.runtime.state_root))
        store = LoginStore(launcher.runtime.state_root)
        selected = store.reserve('codex', 'primary')
        self.addCleanup(selected.writer.finish, gone=True)
        marker = store.root / 'login-locks/codex-primary.lock'
        alias = Path(self.workspace) / 'innocent-file'
        os.link(marker, alias)
        spec = cr.ContainerSpec(run_id='lnc_' + 'a' * 32, image=launcher.config.image, command=('true',), workspace=self.workspace,
                                seccomp_profile=self.seccomp, login=selected, workspace_writable=True)
        self.assertTrue(launcher.runtime._spec_problems(spec),
                        'a writable hardlink to a login writer marker must refuse before create')
        alias.unlink()
        self.assertEqual([], launcher.runtime._spec_problems(spec))
        args = launcher.runtime.create_arguments(spec, launcher.runtime.identity('lnc_' + 'a' * 32))
        self.assertFalse(any(str(store.root) in value for value in args))
        for workspace in (store.root, marker.parent, selected.path):
            self.assertTrue(launcher.runtime._spec_problems(replace(spec, workspace=str(workspace))))
        alias.symlink_to(marker)
        self.assertTrue(launcher.runtime._spec_problems(spec))
        self.assertEqual([], self.podman.commands('create'))

    @requirements('GL-ID-2')
    def test_only_hardlinks_to_protected_login_files_refuse(self):
        # U17a acceptance (D1229): a hardlink refuses only when it aliases a protected login or marker file. Ordinary
        # hardlinked files (a local git clone's objects, a pnpm store) keep the workspace usable. Workspaces at,
        # inside or above the state root refuse.
        from codex_agents import container_runtime as cr
        launcher = fake_launcher(self)
        from codex_agents.git_admission import admission_authority
        self.enterContext(admission_authority(launcher.runtime.state_root))
        store = LoginStore(launcher.runtime.state_root)
        selected = store.reserve('codex', 'primary')
        self.addCleanup(selected.writer.finish, gone=True)
        spec = cr.ContainerSpec(run_id='lnc_' + 'b' * 32, image=launcher.config.image, command=('true',), workspace=self.workspace,
                                seccomp_profile=self.seccomp, login=selected, workspace_writable=True)
        ordinary = Path(self.workspace) / 'pack-a.idx'
        ordinary.write_text('ordinary content')
        os.link(ordinary, Path(self.workspace) / 'pack-b.idx')
        self.assertEqual([], launcher.runtime._spec_problems(spec), 'an ordinary hardlinked pair must not refuse')
        credential = selected.path / 'auth.json'
        credential.write_text('{}')
        alias = Path(self.workspace) / 'notes.txt'
        os.link(credential, alias)
        self.assertTrue(launcher.runtime._spec_problems(spec), 'a hardlink to a login file must refuse')
        alias.unlink()
        self.assertEqual([], launcher.runtime._spec_problems(spec))
        nested = store.root / 'nested-workspace'
        nested.mkdir(mode=0o700)
        for workspace in (store.root.parent, nested):
            self.assertTrue(launcher.runtime._spec_problems(replace(spec, workspace=str(workspace))), str(workspace))
        self.assertEqual([], self.podman.commands('create'))


class NetworkDiscoveryTests(unittest.TestCase):
    @requirements('TF-10', why_not_scenario='A component must import its fake network without probing an engine.')
    def test_importing_the_fake_network_defers_engine_selection_to_the_real_class(self):
        import runpy
        import subprocess
        from tests import real_probe

        path = Path(__file__).with_name('test_run_network.py')
        with mock.patch.object(os.environ, 'get', wraps=os.environ.get) as reads, \
                mock.patch.object(subprocess, 'run', side_effect=AssertionError('process during discovery')):
            module = runpy.run_path(str(path))
            self.assertIn('FakeNetPodman', module)
            self.assertFalse(any(call.args and call.args[0] == 'COCOLO_SKIP_REAL_PODMAN'
                                 for call in reads.call_args_list))
            with mock.patch.object(real_probe, 'process_free_worker', return_value='component'):
                with self.assertRaises(unittest.SkipTest):
                    module['RealNetworkTests'].setUpClass()
