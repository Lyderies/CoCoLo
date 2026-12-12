"""S26: real launch, network and custody code with injected engines only."""
from dataclasses import replace
import contextlib
import fcntl
import importlib.util
import io
import json
import os
from pathlib import Path
import sys
from types import SimpleNamespace
import time
import threading
import unittest
from unittest import mock

import tests.support  # noqa: F401
from test_framework import requirements
from tests.test_container_launch_journal import deadline_ms, fake_launcher, write_intent
from tests.test_run_network import FakeNetPodman
from codex_agents import bridge, container_launch, health_containers, run_network
from codex_agents import container_runtime as cr
from codex_agents.adapters.codex import CodexAdapter
from codex_agents.adapters.claude import ClaudeAdapter
from codex_agents.login_store import LoginStore
from codex_agents.launch_journal import LaunchJournal
from codex_agents.owned_execution import OwnedExecutionKey, OwnedExecutionRegistry


class DispatchTests(unittest.TestCase):
    __why_not_scenario__ = 'Injected engines and process factory exercise actual journal, launch, network and HM-1 code.'

    def setUp(self):
        fixture = fake_launcher(self)
        state = fixture.runtime.state_root
        project = 'prj_' + 'a' * 32
        for directory in (state, state / 'projects', state / 'projects' / project):
            directory.mkdir(mode=0o700, exist_ok=True)
        self.journal = LaunchJournal(state / 'projects' / project / 'launches')
        self.addCleanup(self.journal.release)
        config = replace(fixture.config, login_names=(('codex', 'reader'), ('claude', 'reader')),
                         workspace_base=str(Path(self.workspace).parent))
        self.enterContext(mock.patch.object(container_launch, 'SETTINGS', config))
        # Injected engines close activation gates ONLY inside this fixture; shipped gates stay open.
        self.enterContext(mock.patch.object(container_launch, 'ACTIVATION_BLOCKERS', ()))
        # Simulate Linux's unbound engine answer; every command still goes to the injected fake.
        self.enterContext(mock.patch.object(container_launch, 'machine_for', return_value=None))
        self.launcher = container_launch.launcher_for(project, self.journal, runtime_options={
            'runner': self.podman, 'host_files': self.host, 'monotonic': self.clock.monotonic,
            'sleep': self.clock.sleep})
        self.addCleanup(self.launcher.close)
        self.netpod = FakeNetPodman()
        records = Path(self.workspace).parent / 'records'
        records.mkdir(mode=0o700)
        self.networks = run_network.RunNetworks(self.launcher.runtime.project_id, str(records),
            self.launcher.config.image, runner=self.netpod, state_root=str(self.launcher.runtime.state_root))
        self.launcher.networks_for = lambda runtime: self.networks
        self.store = LoginStore(self.launcher.runtime.state_root)
        self.admit()
        original = type(self.podman).__call__

        def call(runner, args, timeout):
            if list(args[:2]) == ['network', 'inspect']:
                return self.netpod(args, timeout)
            return original(runner, args, timeout)
        self.enterContext(mock.patch.object(type(self.podman), '__call__', call))

    def admit(self):
        self.token = write_intent(self.launcher)
        self.bridge_id = 'brg_' + self.token[4:]
        self.journal.admitted(self.token, self.bridge_id, deadline_ms())

    def start(self, adapter):
        return self.launcher.start_provider(self.bridge_id, adapter, self.store, 'reader',
            request={'prompt': 'S26_TASK_ONLY_ON_STDIN'}, workspace=self.workspace, networked=True,
            run_tag='a' * 32, deadline_ns=time.monotonic_ns() + 60_000_000_000).handle

    def ticket(self):
        registry = OwnedExecutionRegistry()
        registry.container_launch = self.launcher
        ticket = registry.issue(OwnedExecutionKey('prj_' + 'a' * 32, 'b' * 64,
            'run:' + 'c' * 64, self.bridge_id), deadline_ns=time.monotonic_ns() + 60_000_000_000)
        return registry, ticket

    @requirements('S26-REFUSAL')
    def test_login_unavailable_refuses_registration_before_any_slot(self):
        from codex_agents import client_runtime, project_driver, refusal_steps
        from codex_agents.history_contracts import HistoryError
        driver = project_driver.RunDriver.__new__(project_driver.RunDriver)
        driver._containers, driver._runs = self.launcher, {}
        driver._dispatch = SimpleNamespace(_jobs={})
        driver._scope = object()
        prospective = SimpleNamespace(route={'provider': 'codex'}, snapshot=lambda: None)
        values = dict.fromkeys(project_driver._REGISTER_FIELDS)
        values.update(purpose='register', host_client='codex-host-v1', assignment={'attempt': 1}, run_id='run-1')
        with mock.patch.object(project_driver, 'open_inputs_digest', return_value='digest'), \
                mock.patch.object(project_driver, 'OpenScopeContext', return_value=prospective), \
                mock.patch.object(self.launcher, 'config', replace(self.launcher.config, login_names=())), \
                mock.patch.object(driver, '_submit_registration') as submit:
            with self.assertRaises(HistoryError) as caught:
                driver._register(('hrn_' + '1' * 48, 1), 'digest', values, 'codex-host-v1')
        self.assertEqual('cocolo_login_unavailable', caught.exception.reason_code)
        self.assertIn('selected CoCoLo login is unavailable', str(caught.exception))
        self.assertIn('selected CoCoLo login', refusal_steps.next_step(caught.exception.reason_code))
        self.assertEqual({}, driver._runs)
        self.assertEqual({}, driver._dispatch._jobs)
        self.assertEqual({}, self.launcher._admissions)
        submit.assert_not_called()
        self.assertEqual([], self.podman.commands('create'))
        reply = {'protocol': 1, 'state': 'refused', 'reason_code': caught.exception.reason_code,
                 'message': str(caught.exception)}
        with mock.patch.object(client_runtime, 'exchange_frame', return_value=json.dumps(reply).encode()):
            self.assertEqual(reply, client_runtime._run_driver({}, '/tmp/control.sock', 'run.register',
                'hrn_' + '1' * 48, 1, 'digest', {}, timeout=1))

    @requirements('S26-REFUSAL')
    def test_login_reasons_survive_stored_result_read_validation(self):
        from tests.test_project_history import binding
        from codex_agents import refusal_steps, result_read_api
        from codex_agents.history_contracts import HistoryError
        request = result_read_api.result_read_request(binding(), 'a' * 64)
        for code in ('cocolo_login_unavailable', 'cocolo_login_busy'):
            with self.subTest(code=code):
                reply = {'protocol_version': 1, 'request_id': request.request_id,
                         'request_digest': result_read_api.result_read_request_digest(request),
                         'binding': request.binding.as_data(), 'ready': False, 'result': None, 'reason_code': code}
                with self.assertRaises(HistoryError) as caught:
                    result_read_api.decode_result_read_response(json.dumps(reply).encode(), request)
                self.assertEqual(code, caught.exception.reason_code)
                self.assertNotEqual(refusal_steps.DEFAULT, refusal_steps.next_step(code))
        self.assertIn('writer', refusal_steps.next_step('cocolo_login_busy'))

    @requirements('S26-REFUSAL')
    def test_med1_precreate_errors_release_owned_custody_without_host_spawn(self):
        for stage in ('lookup', 'lock', 'stdin'):
            with self.subTest(stage=stage):
                registry, ticket = self.ticket()
                adapter = CodexAdapter()
                ticket.prepare_container(adapter, {'prompt': 'task'}, self.workspace)
                if stage == 'lookup':
                    patch = mock.patch.object(LoginStore, 'login', side_effect=ValueError('unsafe login'))
                elif stage == 'lock':
                    from codex_agents.login_store import LoginBusy
                    patch = mock.patch.object(LoginStore, 'start', side_effect=LoginBusy('login already has a writer'))
                else:
                    patch = mock.patch.object(adapter, 'container_stdin', side_effect=ValueError('stdin too large'))
                with patch, mock.patch.object(registry, '_create') as create, \
                        mock.patch.object(bridge, 'tracking_available', return_value=True):
                    outcome = bridge.run_child(['/host/forbidden'], environment={}, cwd=Path(self.workspace),
                        deadline_seconds=1, on_frame=lambda frame: None, _execution=ticket)
                self.assertEqual('launch_failed', outcome['abort'])
                self.assertIn('no child was started', outcome.get('launch_refusal', ''))
                self.assertTrue(registry.ticket_ended(ticket))
                self.assertTrue(registry.children_ended())
                self.assertFalse(registry._entry(ticket).child_possible)
                create.assert_not_called()
        self.assertEqual([], self.podman.commands('create'))
        self.assertEqual(['podman'], list(self.netpod.networks))

    @requirements('S26-REFUSAL')
    def test_med1_concurrent_same_login_refused_before_registration_or_any_slot(self):
        from codex_agents.project_driver import RunDriver
        from codex_agents.history_contracts import HistoryError
        # Two independent launchers share the OS writer lock, as two projects/services do.
        other = container_launch.ContainerLauncher(self.launcher.runtime, self.journal, self.launcher.config)
        outcomes = []
        reasons = []
        barrier = threading.Barrier(2)
        release = threading.Event()

        def admit(launcher, handle):
            barrier.wait(timeout=2)
            try:
                launcher.admit_dispatch(handle, 'codex')
                outcomes.append('admitted')
                release.wait(timeout=2)
            except container_launch.ContainerLaunchRefused as error:
                outcomes.append(str(error))
                reasons.append(error.reason)
                release.set()

        threads = [threading.Thread(target=admit, args=(launcher, 'hrn_' + digit * 48))
                   for launcher, digit in ((self.launcher, '1'), (other, '2'))]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=3)
            self.assertFalse(thread.is_alive())
        self.addCleanup(other.close)
        self.assertEqual(1, outcomes.count('admitted'))
        self.assertTrue(any('login already has a writer' in value for value in outcomes))
        self.assertEqual(['cocolo_login_busy'], reasons)
        # The driver checks admission before it inserts a run or submits any preparation.
        driver = RunDriver.__new__(RunDriver)
        driver._containers = self.launcher
        with mock.patch.object(self.launcher, 'admit_dispatch', side_effect=container_launch.ContainerLaunchRefused(
                'cocolo_login_busy', 'CoCoLo login already has a writer; retry when it finishes.')):
            with self.assertRaises(HistoryError) as caught:
                driver._admit_container('hrn_' + '3' * 48, 'codex')
        self.assertIn('login already has a writer', str(caught.exception))
        self.assertEqual('cocolo_login_busy', caught.exception.reason_code)
        self.assertEqual([], self.podman.commands('create'))

    @requirements('S26-REFUSAL')
    def test_med1_busy_registration_takes_no_host_slot_and_client_accepts_plain_reason(self):
        from codex_agents import client_runtime, project_driver
        from codex_agents.history_contracts import HistoryError
        driver = project_driver.RunDriver.__new__(project_driver.RunDriver)
        driver._containers, driver._runs = self.launcher, {}
        driver._dispatch = SimpleNamespace(_jobs={})
        driver._scope = object()
        prospective = SimpleNamespace(route={'provider': 'codex'}, snapshot=lambda: None)
        values = dict.fromkeys(project_driver._REGISTER_FIELDS)
        values.update(purpose='register', host_client='codex-host-v1', assignment={'attempt': 1}, run_id='run-1')
        reason = 'CoCoLo login already has a writer; retry when it finishes.'
        with mock.patch.object(project_driver, 'open_inputs_digest', return_value='digest'), \
                mock.patch.object(project_driver, 'OpenScopeContext', return_value=prospective), \
                mock.patch.object(self.launcher, 'admit_dispatch', side_effect=container_launch.ContainerLaunchRefused(
                    'cocolo_login_busy', reason)), mock.patch.object(driver, '_submit_registration') as submit:
            with self.assertRaises(HistoryError):
                driver._register(('hrn_' + '1' * 48, 1), 'digest', values, 'codex-host-v1')
        self.assertEqual({}, driver._runs)
        self.assertEqual({}, driver._dispatch._jobs)
        submit.assert_not_called()
        reply = {'protocol': 1, 'state': 'refused', 'reason_code': 'cocolo_login_busy', 'message': reason}
        with mock.patch.object(client_runtime, 'exchange_frame', return_value=json.dumps(reply).encode()):
            self.assertEqual(reply, client_runtime._run_driver({}, '/tmp/control.sock', 'run.register',
                'hrn_' + '1' * 48, 1, 'digest', {}, timeout=1))

    @requirements('S26-REFUSAL')
    def test_med1_open_refuses_plainly_when_container_registration_is_busy(self):
        from codex_agents import client_runtime as client
        reason = 'CoCoLo login already has a writer; retry when it finishes.'
        scope = SimpleNamespace(project_id='project', runtime_digest='a' * 64)
        route = {'provider': 'codex', 'dispatch': 'bridge', 'sandbox_mode': 'read-only'}
        assigned = {'attempt': 1, 'permissions': {'network': False, 'filesystem': []}}
        opened = {'state': 'opened', 'run_handle': 'hrn_' + '1' * 48, 'run_id': 'run-1', 'recorded_at_ms': 1}
        patches = {
            'CollectorPaths': mock.Mock(return_value=SimpleNamespace(root=Path(self.workspace))),
            '_hint_cause': mock.Mock(return_value=None),
            '_read_runtime_endpoints': mock.Mock(return_value=(scope, ('/tmp/control', '/tmp/history', '/tmp/account'))),
            '_check_new_run': mock.Mock(), 'enroll_clients': mock.Mock(return_value={}),
            'OrchestrationScope': mock.Mock(return_value=SimpleNamespace(as_data=lambda: {})),
            'open_inputs_digest': mock.Mock(return_value='a' * 64),
            'api_keys_present': mock.Mock(return_value=False),
            'HistoryClient': mock.Mock(return_value=SimpleNamespace(
                original_open_scope=lambda *args: {'facts': {'client_version': 'codex-host-v1'}})),
            'AccountClient': mock.Mock(return_value=SimpleNamespace(open_host_run=lambda *args, **kwargs: opened)),
            'AccountOpenInput': mock.Mock(return_value=SimpleNamespace(payload=lambda: {})),
            '_run_driver': mock.Mock(return_value={'state': 'refused', 'reason_code': 'cocolo_login_busy',
                                                  'message': reason}),
        }
        with mock.patch.multiple(client, **patches), \
                mock.patch.object(client.user_settings, 'load', return_value=SimpleNamespace(warning=None)):
            with self.assertRaises(client.RuntimeOpenError) as caught:
                client.open_codex_client('/tmp/state', '/tmp/project', 'orchestration', {}, route, assigned, {},
                                         host_client='codex-host-v1')
        self.assertEqual(reason, caught.exception.message)
        self.assertEqual('cocolo_login_busy', caught.exception.reason_code)

    @requirements('S26-GONE')
    def test_med2_restart_active_login_unlocks_only_after_recorded_container_gone(self):
        from codex_agents.container_recovery import ContainerRecovery
        (self.launcher.runtime.state_root / 'projects' / self.launcher.runtime.project_id / 'egress').mkdir(mode=0o700)
        started = self.start(CodexAdapter())
        lease = next(iter(self.launcher._runtimes.values()))._login_leases[started.name]
        # Model OS fd closure on process death, retaining the durable active marker.
        os.close(lease._fd)
        lease._fd = None
        self.journal.release()
        journal = LaunchJournal(self.journal.directory)
        self.addCleanup(journal.release)
        runtime = cr.ContainerRuntime(self.launcher.runtime.project_id, runner=self.podman,
            host_files=self.host, state_root=self.launcher.runtime.state_root,
            monotonic=self.clock.monotonic, sleep=self.clock.sleep)
        launcher = container_launch.ContainerLauncher(runtime, journal, self.launcher.config,
                                                       clock=self.clock.monotonic)
        launcher.networks_for = lambda runtime: self.networks
        recovery = ContainerRecovery(launcher, journal, fence=lambda entry: None,
            settle=lambda entry: {'state': 'settled'}, remove_workspace=lambda path: True,
            clock=self.clock.monotonic)
        self.podman.stop_does_nothing = self.podman.rm_fails = True
        self.assertEqual({}, recovery.recover(journal.entries(), orphans=False))
        with self.assertRaisesRegex(RuntimeError, 'unsettled writer'):
            self.store.start(CodexAdapter(), 'reader', request={'prompt': 'x'}, run=lambda plan: None)
        self.podman.stop_does_nothing = self.podman.rm_fails = False
        self.clock.sleep(10)
        self.assertEqual({self.token: 'settled'}, recovery.recover(journal.entries(), orphans=False))
        next_lease = self.store.start(CodexAdapter(), 'reader', request={'prompt': 'x'}, run=lambda plan: None)
        next_lease.finish(gone=True)
        self.assertNotIn(self.networks.network_name(self.token), self.netpod.networks)

    @requirements('S26-GONE')
    def test_low2_no_effect_custody_transition_holds_registry_lock(self):
        registry, ticket = self.ticket()
        ticket.prepare_container(CodexAdapter(), {'prompt': 'task'}, self.workspace)
        entry = registry._entry(ticket)
        original = type(entry).__setattr__
        writes = []

        def observed(value, name, data):
            if value is entry and name == 'child_possible' and data is False:
                writes.append(registry._lock._is_owned())
            original(value, name, data)

        self.netpod.missing = True
        with mock.patch.object(type(entry), '__setattr__', observed):
            with self.assertRaises(RuntimeError):
                ticket.spawn(['/host/forbidden'], start_new_session=True, cwd=self.workspace,
                             env={'COCOLO_RUN_TAG': 'a' * 32})
        self.assertEqual([True], writes)

    @requirements('S26-GONE')
    def test_networked_dispatch_cancel_and_deadline_keep_login_and_network_until_os_gone(self):
        for reason in ('cancel_requested', 'absolute_deadline'):
            with self.subTest(reason=reason):
                registry, ticket = self.ticket()
                ticket.prepare_container(CodexAdapter(), {'prompt': 'task'}, self.workspace)
                self.launcher.attach_arguments = lambda started: ['fake-attach']
                process = SimpleNamespace(pid=os.getpid())
                with mock.patch.object(registry, '_create', return_value=process), \
                        mock.patch('codex_agents.owned_execution.ProcessTree'):
                    ticket.spawn(['/host/forbidden'], start_new_session=True, cwd=self.workspace,
                                 env={'COCOLO_RUN_TAG': 'a' * 32})
                entry = registry._entry(ticket)
                self.podman.cgroup_stays_populated = True
                # Synchronous injected helper uses exactly the registry's normal stop request.
                def stop(started, why, *, on_gone):
                    return self.launcher.stop(started, why, on_gone=on_gone)
                with mock.patch.object(self.launcher, 'request_stop', side_effect=stop):
                    registry._request_stop(entry, reason)
                self.assertFalse(entry.container_gone)
                self.assertIn(self.networks.network_name(self.token), self.netpod.networks)
                self.assertEqual(reason, self.journal.entry(self.token)['stop_reason'])
                self.host.files.pop('/sys/fs/cgroup' + entry.container.cgroup_path + '/cgroup.events')
                self.assertTrue(self.launcher.stop(entry.container, reason, now=True))
                self.assertTrue(entry.container_gone)
                self.assertNotIn(self.networks.network_name(self.token), self.netpod.networks)
                lease = self.store.start(CodexAdapter(), 'reader', request={'prompt': 'x'}, run=lambda plan: None)
                lease.finish(gone=True)
                self.podman.cgroup_stays_populated = False
                self.admit()

    @requirements('S26-DISPATCH')
    def test_low3_health_and_launch_share_network_policy_lock(self):
        runtime = self.launcher.runtime
        self.assertIs(self.launcher._network_lock, container_launch.NETWORK_LOCK)
        seen = []
        manager = mock.Mock()
        manager.sweep_networks.side_effect = lambda live: seen.append(container_launch.NETWORK_LOCK._is_owned()) or \
            SimpleNamespace(refusal=None, kept=1, entries=[])
        manager.ensure_proxy.side_effect = lambda: seen.append(container_launch.NETWORK_LOCK._is_owned())
        path = runtime.state_root / 'projects' / runtime.project_id / 'egress'
        path.mkdir(mode=0o700)
        manager.records_dir = str(path)
        check = health_containers.ContainerCheck(runtime.state_root, runner=self.podman, host_files=self.host)
        with mock.patch.object(container_launch, 'networks_for_runtime', return_value=manager):
            check._network_maintenance(self.launcher.config, self.podman, None)
        self.assertEqual([True, True], seen)

    @requirements('S26-DISPATCH')
    def test_low3_network_policy_lock_excludes_other_process_descriptors(self):
        # flock on an independent open file description has the same exclusion as another process.
        with container_launch.network_policy(self.networks):
            fd = os.open(Path(self.networks.records_dir) / 'policy.lock', os.O_RDWR)
            try:
                with self.assertRaises(BlockingIOError):
                    fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            finally:
                os.close(fd)

    @requirements('S26-DISPATCH')
    def test_low4_stdin_maps_json_escaped_unicode_paths(self):
        root = '/scratch/quote"and\\slash/é'
        raw = json.dumps({'path': root + '/export/context.json'}).encode()
        mapped = ClaudeAdapter().container_stdin({'bridge_argv': (), 'workspace': root, 'bridge_stdin': raw})
        self.assertEqual({'path': '/workspace/export/context.json'}, json.loads(mapped))

    @requirements('S26-REFUSAL')
    def test_low4_refusal_summary_does_not_publish_podman_host_paths(self):
        from tests.learning_support import assignment
        result, *_ = bridge.prepare_dispatch_result(assignment(), None, {'outcome': 'launch_failed',
            'launch_refusal': 'podman cannot mount /Users/x/project or /var/private/login'})
        self.assertNotIn('/Users/x', result['summary'])
        self.assertNotIn('/var/private', result['summary'])

    def probe(self):
        source = Path(__file__).resolve().parents[3] / 'scripts/probe_s26_container.py'
        spec = importlib.util.spec_from_file_location('s26_fix_probe', source)
        probe = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(probe)
        return probe

    @requirements('S26-DISPATCH')
    def test_med3_probe_binds_real_bridge_plan_through_owned_dispatch(self):
        probe = self.probe()
        root = Path(self.workspace).parent / 'probe'
        root.mkdir(mode=0o700)
        observed = []

        def dispatch(launcher, bridge_id, adapter, request, **kwargs):
            command = adapter.container_command(request)
            actual = CodexAdapter().container_command(request)
            self.assertEqual(actual[:4], command[:4])
            self.assertEqual(actual[4:], command[-len(actual[4:]):])
            command = actual
            self.assertIn('cd /workspace/export', command[2])
            self.assertIn('/workspace/control/result.schema.json', command)
            self.assertIn('-s', command)
            self.assertIn('read-only', command)
            self.assertNotIn(str(root), ' '.join(command))
            self.assertIn(b'/workspace/export/context.json', adapter.container_stdin(request))
            observed.append(adapter.provider_id)
            raise container_launch.ContainerLaunchRefused('invalid_spec', 'dispatch reached')

        options = SimpleNamespace(machine=None, image=self.launcher.config.image)
        with mock.patch.object(probe.cr, 'ContainerRuntime', return_value=self.launcher.runtime), \
                mock.patch.object(container_launch, 'networks_for_runtime', return_value=self.networks), \
                mock.patch.object(container_launch.ContainerLauncher, 'start_dispatch', dispatch), \
                mock.patch.object(container_launch.ContainerLauncher, 'start_provider',
                                  side_effect=RuntimeError('old path reached')), \
                contextlib.redirect_stdout(io.StringIO()):
            with self.assertRaisesRegex(RuntimeError, 'dispatch reached'):
                probe.run(options, root)
        self.assertEqual(['codex'], observed)

    @requirements('S26-ORPHAN')
    def test_low1_probe_attempts_all_cleanup_steps_even_when_each_raises(self):
        probe = self.probe()
        root = Path(self.workspace).parent / 'cleanup-probe'
        root.mkdir(mode=0o700)
        options = SimpleNamespace(machine=None, image=self.launcher.config.image)
        with mock.patch.object(probe.cr, 'ContainerRuntime', return_value=self.launcher.runtime), \
                mock.patch.object(container_launch, 'networks_for_runtime', return_value=self.networks), \
                mock.patch.object(container_launch.ContainerLauncher, 'start_provider', side_effect=RuntimeError('start')), \
                mock.patch.object(self.launcher.runtime, 'stop', side_effect=RuntimeError('stop')) as stop, \
                mock.patch.object(self.networks, 'release_run', side_effect=RuntimeError('release')) as release, \
                mock.patch.object(self.networks, 'stop_proxy', side_effect=RuntimeError('proxy')) as proxy, \
                mock.patch.object(container_launch.ContainerLauncher, 'close') as close, \
                mock.patch.object(probe.LaunchJournal, 'release') as journal_release:
            with self.assertRaisesRegex(RuntimeError, 'cleanup incomplete:'):
                probe.run(options, root)
        stop.assert_called_once()
        release.assert_called_once()
        proxy.assert_called_once()
        close.assert_called_once()
        journal_release.assert_called_once()

    @requirements('S26-DISPATCH')
    def test_both_providers_use_labelled_read_only_containers_and_distinct_networks(self):
        names = []
        for adapter in (CodexAdapter(), ClaudeAdapter()):
            started = self.start(adapter)
            create = self.podman.commands('create')[-1]
            network = self.networks.network_name(self.token)
            names.append(network)
            self.assertIn('--network=' + network, create)
            self.assertIn('--volume=' + self.workspace + ':/workspace:ro', create)
            self.assertIn('--label=cocolo.run=' + self.token, create)
            self.assertIn('--label=cocolo.kind=run', create)
            self.assertIn('--env=HTTPS_PROXY=', '\n'.join(create))
            self.assertNotIn('S26_TASK_ONLY_ON_STDIN', ' '.join(create))
            self.assertIn(b'S26_TASK_ONLY_ON_STDIN', self.podman.find(started.name).stdin_data)
            self.assertEqual(adapter.provider_id, self.netpod.networks[network]['labels']['cocolo.provider'])
            self.assertTrue(self.launcher.stop(started))
            self.assertNotIn(network, self.netpod.networks)
            self.admit()
        self.assertNotEqual(*names)

    @requirements('S26-GONE')
    def test_populated_os_cgroup_keeps_custody_and_network_until_proven_gone(self):
        started = self.start(CodexAdapter())
        self.podman.cgroup_stays_populated = True
        self.assertFalse(self.launcher.stop(started))
        self.assertEqual('stop_failed', self.journal.entry(self.token)['state'])
        self.assertIn(self.networks.network_name(self.token), self.netpod.networks)
        self.host.files.pop('/sys/fs/cgroup' + started.cgroup_path + '/cgroup.events')
        self.assertTrue(self.launcher.stop(started, now=True))
        self.assertEqual('gone', self.journal.entry(self.token)['state'])
        self.assertNotIn(self.networks.network_name(self.token), self.netpod.networks)

    @requirements('S26-ORPHAN')
    def test_hm1_removes_engine_orphan_and_leaves_live_container(self):
        started = self.start(ClaudeAdapter())
        project = 'prj_' + 'a' * 32
        directory = self.launcher.runtime.state_root / 'projects' / project / 'launches'
        directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        runtime = cr.ContainerRuntime(project, runner=self.podman, host_files=self.host)
        orphan = runtime.identity('lnc_' + 'd' * 32)
        self.podman.add_container(orphan.name, orphan.labels)
        check = health_containers.ContainerCheck(self.launcher.runtime.state_root,
            runner=self.podman, host_files=self.host)
        findings = check._sweep(self.launcher.config)
        self.assertIn('orphan_removed', [item.reason_code for item in findings])
        self.assertIsNone(self.podman.find(orphan.name))
        self.assertIsNotNone(self.podman.find(started.name))
        self.launcher.stop(started)

    @requirements('S26-REFUSAL')
    def test_missing_podman_refuses_plainly_without_process_fallback(self):
        self.netpod.missing = True
        with self.assertRaises(container_launch.ContainerLaunchRefused) as caught:
            self.start(CodexAdapter())
        self.assertEqual('podman_missing', caught.exception.reason)
        self.assertIn('podman is not installed', str(caught.exception))
        self.assertEqual([], self.podman.commands('create'))

    @requirements('S26-REFUSAL')
    def test_plain_refusal_survives_fixed_worker_result_fencing(self):
        from tests.learning_support import assignment
        assigned = assignment()
        result, report, *_ = bridge.prepare_dispatch_result(assigned, None, {
            'outcome': 'launch_failed', 'launch_refusal': 'podman is not installed; no child was started'})
        self.assertIn('podman is not installed', result['summary'])
        self.assertEqual('failed', result['execution_state'])
        self.assertEqual('launch_failed', report['outcome'])

    @requirements('S26-REFUSAL')
    def test_owned_bridge_missing_podman_returns_reason_and_never_spawns_host_client(self):
        registry = OwnedExecutionRegistry()
        registry.container_launch = self.launcher
        ticket = registry.issue(OwnedExecutionKey('prj_' + 'a' * 32, 'b' * 64,
            'run:' + 'c' * 64, self.bridge_id), deadline_ns=time.monotonic_ns() + 60_000_000_000)
        ticket.prepare_container(CodexAdapter(), {'prompt': 'stdin only'}, self.workspace)
        self.netpod.missing = True
        with mock.patch.object(bridge, 'tracking_available', return_value=True), \
                mock.patch.object(registry, '_create') as create:
            outcome = bridge.run_child(['/forbidden/host/client'], environment={}, cwd=Path(self.workspace),
                deadline_seconds=10, on_frame=lambda frame: None, _execution=ticket)
        self.assertEqual('launch_failed', outcome['abort'])
        self.assertIn('podman is not installed', outcome['launch_refusal'])
        create.assert_not_called()
        self.assertTrue(registry.ticket_ended(ticket))
        self.assertFalse(registry._entry(ticket).child_possible)

    @requirements('S26-DISPATCH')
    def test_owned_spawn_uses_adapter_command_instead_of_host_command(self):
        registry = OwnedExecutionRegistry()
        registry.container_launch = self.launcher
        ticket = registry.issue(OwnedExecutionKey('prj_' + 'a' * 32, 'b' * 64, 'run:' + 'c' * 64, self.bridge_id),
                                deadline_ns=time.monotonic_ns() + 60_000_000_000)
        self.assertTrue(ticket.container_enabled())
        ticket.prepare_container(CodexAdapter(), {'prompt': 'S26_TASK_ONLY_ON_STDIN'}, self.workspace)
        self.launcher.attach_arguments = lambda started: ['fake-attach']
        process = SimpleNamespace(pid=os.getpid())
        with mock.patch.object(registry, '_create', return_value=process) as create:
            with mock.patch('codex_agents.owned_execution.ProcessTree'):
                ticket.spawn(['/forbidden/host/client'], start_new_session=True, cwd=self.workspace,
                             env={'COCOLO_RUN_TAG': 'a' * 32})
        self.assertEqual(['fake-attach'], create.call_args.args[1])
        self.assertNotIn('/forbidden/host/client', ' '.join(self.podman.commands('create')[0]))

    @requirements('S26-DISPATCH')
    def test_actual_bridge_adapters_bind_plans_and_codex_reads_stdout_result(self):
        from tests.learning_support import assignment
        root = Path(self.workspace)
        for folder in ('control', 'export'):
            (root / folder).mkdir(mode=0o700)
        for adapter in (CodexAdapter(), ClaudeAdapter()):
            registry = OwnedExecutionRegistry()
            registry.container_launch = self.launcher
            ticket = registry.issue(OwnedExecutionKey('prj_' + 'a' * 32, 'b' * 64,
                'run:' + 'c' * 64, self.bridge_id), deadline_ns=time.monotonic_ns() + 60_000_000_000)

            def run(arguments, **kwargs):
                owner, request, workspace = registry._entry(ticket).provider_container
                self.assertIs(owner, adapter)
                self.assertEqual(root, workspace)
                command = adapter.container_command(request)
                self.assertIn('/usr/local/bin/' + adapter.provider_id, command)
                self.assertNotIn(str(root), ' '.join(command))
                if adapter.provider_id == 'codex':
                    kwargs['on_frame']({'type': 'item.completed', 'item': {
                        'id': 'final', 'type': 'agent_message', 'text': '{"summary":"contained"}'}})
                return {'returncode': 0, 'abort': None}

            options = dict(ledger=object(), project_id='probe', route={'model': 'fixture', 'effort': 'high'},
                assignment=assignment(), role_prompt='verified role', export=root / 'export',
                control=root / 'control', environ={}, deadline_seconds=5, executable='/host/client',
                worker_result_path=None, schema=b'{"type":"object","properties":{"summary":{"type":"string"}},"required":["summary"],"additionalProperties":false}',
                _execution=ticket, raw_answer={})
            if adapter.provider_id == 'claude':
                options.update(run_handle='probe', max_turns=1)
            with mock.patch.object(bridge, 'run_child', side_effect=run):
                result, report = getattr(adapter, 'bridge_run_' + adapter.provider_id)(bridge, **options)
            if adapter.provider_id == 'codex':
                self.assertEqual({'summary': 'contained'}, result)
                self.assertEqual('result', report['outcome'])
                self.assertFalse((root / 'control/last-message.json').exists())

    @requirements('S26-DISPATCH')
    def test_adapter_maps_bridge_control_files_and_stdin_to_read_only_mount(self):
        root = Path(self.workspace)
        for adapter in (CodexAdapter(), ClaudeAdapter()):
            request = {'prompt': 'S26_TASK_ONLY_ON_STDIN', 'bridge_argv': ('/host/client', '--settings',
                str(root / 'control/settings.json'), '-o', str(root / 'control/last-message.json')),
                'bridge_stdin': b'read ' + str(root / 'export/context.json').encode(), 'workspace': str(root)}
            command = adapter.container_command(request)
            self.assertIn('/usr/local/bin/' + adapter.provider_id, command)
            self.assertIn('/workspace/control/settings.json', command)
            self.assertIn('/tmp/cocolo-last-message.json', command)
            self.assertNotIn(str(root), ' '.join(command))
            self.assertEqual(b'read /workspace/export/context.json', adapter.container_stdin(request))

    @requirements('S26-DISPATCH')
    def test_bridge_stdin_cap_rejects_oversize_before_and_after_path_mapping(self):
        adapter = CodexAdapter()
        request = {'bridge_argv': (), 'workspace': '/r', 'bridge_stdin': b'abcd'}
        with mock.patch.object(bridge, 'MAX_STDIN_BYTES', 4):
            self.assertEqual(b'abcd', adapter.container_stdin(request))
            with self.assertRaises(ValueError):
                adapter.container_stdin({**request, 'bridge_stdin': b'abcde'})
            with self.assertRaises(ValueError):
                adapter.container_stdin({**request, 'bridge_stdin': b'/r/a'})

    @requirements('S26-REFUSAL')
    def test_failed_launch_releases_network_after_cleanup_proves_gone(self):
        self.podman.start_fails = True
        with self.assertRaises(container_launch.ContainerLaunchRefused):
            self.start(ClaudeAdapter())
        self.assertNotIn(self.networks.network_name(self.token), self.netpod.networks)

    @requirements('S26-GONE')
    def test_timeout_after_engine_create_retains_network_and_login_until_stop_proof(self):
        launch = self.launcher.runtime.launch

        def uncertain(spec, record):
            launched = launch(spec, record)
            self.assertIsInstance(launched, cr.Launched)
            return cr.Refusal('podman_timeout', 'podman stopped answering after create')
        self.podman.stop_does_nothing = self.podman.rm_fails = True
        with mock.patch.object(self.launcher, 'current_runtime', return_value=self.launcher.runtime), \
                mock.patch.object(self.launcher.runtime, 'launch', side_effect=uncertain):
            with self.assertRaises(container_launch.ContainerLaunchRefused) as caught:
                self.start(CodexAdapter())
        self.assertTrue(caught.exception.may_exist)
        self.assertFalse(caught.exception.refusal.cleanup.gone)
        self.assertTrue(caught.exception.login_lease.active)
        self.assertIn(self.networks.network_name(self.token), self.netpod.networks)
        self.assertEqual('stop_failed', self.journal.entry(self.token)['state'])

    @requirements('S26-DISPATCH')
    def test_network_sweep_reads_live_intents_after_listing(self):
        network = self.networks.prepare_run(self.token, 'codex')
        observed = []

        def live():
            observed.append(self.netpod.calls[-1][:2])
            return {self.token}
        report = self.networks.sweep_networks(live)
        self.assertEqual([('network', 'ls')], observed)
        self.assertEqual(1, report.kept)
        self.assertIn(network.name, self.netpod.networks)

    @requirements('S26-DISPATCH')
    def test_health_repairs_proxy_and_sweeps_network_without_a_container(self):
        # HM-1 only adopts canonical project ids, so use its real project shape here.
        project = 'prj_' + 'a' * 32
        directory = self.launcher.runtime.state_root / 'projects' / project / 'launches'
        directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        (directory.parent / 'egress').mkdir(mode=0o700)
        self.journal.remove(self.token)
        self.networks.project_id = project
        network = self.networks.prepare_run(self.token, 'codex')
        check = health_containers.ContainerCheck(self.launcher.runtime.state_root,
            runner=self.podman, host_files=self.host)
        with mock.patch.object(container_launch, 'networks_for_runtime', return_value=self.networks):
            check._sweep(self.launcher.config)
        self.assertNotIn(network.name, self.netpod.networks)
        # A live intent keeps its network and HM-1 restores a stopped shared proxy.
        network = self.networks.prepare_run(self.token, 'codex')
        (directory / (self.token + '.json')).write_text('{}')
        self.netpod.containers[self.networks.proxy_name]['status'] = 'exited'
        with mock.patch.object(container_launch, 'networks_for_runtime', return_value=self.networks):
            check._sweep(self.launcher.config)
        proxy = self.netpod.containers[self.networks.proxy_name]
        self.assertEqual('running', proxy['status'])
        self.assertIn(network.name, proxy['networks'])

    @requirements('S26-ORPHAN')
    def test_primary_probe_cleans_effects_when_start_reply_is_lost(self):
        source = Path(__file__).resolve().parents[3] / 'scripts/probe_s26_container.py'
        spec = importlib.util.spec_from_file_location('s26_primary_probe', source)
        probe = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(probe)
        root = Path(self.workspace).parent / 'probe'
        root.mkdir(mode=0o700)
        original = container_launch.ContainerLauncher.start_provider
        created = []

        def lost_reply(launcher, *args, **kwargs):
            created.append(original(launcher, *args, **kwargs).handle)
            raise RuntimeError('lost start reply after engine effect')
        options = SimpleNamespace(machine=None, image=self.launcher.config.image)
        with mock.patch.object(self.launcher.runtime, 'state_root', root / 'state'), \
                mock.patch.object(self.networks, 'state_root', root / 'state'), \
                mock.patch.object(probe.cr, 'ContainerRuntime', return_value=self.launcher.runtime), \
                mock.patch.object(container_launch, 'networks_for_runtime', return_value=self.networks), \
                mock.patch.object(container_launch.ContainerLauncher, 'start_provider', lost_reply), \
                contextlib.redirect_stdout(io.StringIO()):
            with self.assertRaisesRegex(RuntimeError, 'cleanup still needs OS death proof'):
                probe.run(options, root)
        self.assertEqual(1, len(created))
        self.assertEqual({}, self.podman.containers)
        self.assertEqual({}, self.netpod.containers)
        self.assertEqual(['podman'], list(self.netpod.networks))

    # -- S26 fix round 1 (review 040-s26-review-run-20261205-093608: worker and verifier MEDIUMs, native-adjacent LOWs)
    @contextlib.contextmanager
    def held_policy(self):
        """Another process holding the shared policy flock (an independent open file description)."""
        fd = os.open(Path(self.networks.records_dir) / 'policy.lock', os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX)
            yield
        finally:
            os.close(fd)

    def bounded(self, action, seconds=5.0):
        """Run `action` on a thread for at most `seconds`: (finished, {'value'|'error'}, thread)."""
        box = {}

        def target():
            try:
                box['value'] = action()
            except BaseException as error:
                box['error'] = error
        thread = threading.Thread(target=target, daemon=True)
        thread.start()
        thread.join(seconds)
        return not thread.is_alive(), box, thread

    @requirements('S26-DISPATCH')
    def test_r1_network_policy_wait_is_bounded_when_another_process_holds_it(self):
        def enter():
            with container_launch.network_policy(self.networks):
                return 'entered'
        with mock.patch.object(container_launch, 'NETWORK_POLICY_WAIT_SECONDS', 0.2, create=True), \
                self.held_policy():
            started = time.monotonic()
            finished, box, thread = self.bounded(enter)
            self.assertTrue(finished, 'network_policy blocked past its bound')
            self.assertLess(time.monotonic() - started, 3.0)
        thread.join(5)
        self.assertIsInstance(box.get('error'), container_launch.NetworkPolicyBusy)
        self.assertFalse(container_launch.NETWORK_LOCK._is_owned())

    @requirements('S26-REFUSAL')
    def test_r1_busy_network_policy_refuses_launch_without_create_or_held_network(self):
        with mock.patch.object(container_launch, 'NETWORK_POLICY_WAIT_SECONDS', 0.2, create=True), \
                self.held_policy():
            finished, box, thread = self.bounded(lambda: self.start(CodexAdapter()))
            self.assertTrue(finished, 'a launch waited unbounded on the network policy lock')
        thread.join(5)
        self.assertIsInstance(box.get('error'), container_launch.ContainerLaunchRefused)
        self.assertEqual([], self.podman.commands('create'))
        self.assertEqual({}, self.launcher._network_runs)
        self.assertNotIn(self.networks.network_name(self.token), self.netpod.networks)
        self.assertEqual('intent', self.journal.entry(self.token)['state'])
        # Nothing was held: the same run launches once the policy is free, and stops clean.
        started = self.start(CodexAdapter())
        self.assertTrue(self.launcher.stop(started))

    @requirements('S26-GONE')
    def test_r1_gone_stop_is_recorded_promptly_and_hm1_keeps_network_retry_when_policy_busy(self):
        project = self.launcher.runtime.project_id
        started = self.start(CodexAdapter())
        network = self.networks.network_name(self.token)
        with mock.patch.object(container_launch, 'NETWORK_RELEASE_WAIT_SECONDS', 0.2, create=True), \
                self.held_policy():
            finished, box, thread = self.bounded(lambda: self.launcher.stop(started))
            self.assertTrue(finished, 'a proven-gone stop waited unbounded on the network policy lock')
        thread.join(5)
        self.assertIs(True, box.get('value'))
        self.assertEqual('gone', self.journal.entry(self.token)['state'])
        self.assertIn(network, self.netpod.networks)  # durable retry work kept for HM-1
        self.assertTrue(self.launcher.stop(started))  # proven gone: never stopped again
        self.journal.remove(self.token)
        (self.launcher.runtime.state_root / 'projects' / project / 'egress').mkdir(mode=0o700, exist_ok=True)
        check = health_containers.ContainerCheck(self.launcher.runtime.state_root, runner=self.podman,
                                                 host_files=self.host)
        with mock.patch.object(container_launch, 'networks_for_runtime', return_value=self.networks):
            check._network_maintenance(self.launcher.config, self.podman, None)
        self.assertNotIn(network, self.netpod.networks)

    @requirements('S26-GONE')
    def test_r1_unsafe_login_lock_never_turns_proven_gone_into_stop_failed(self):
        started = self.start(CodexAdapter())
        unsafe = self.launcher.runtime.state_root / 'login-locks' / 'claude-other.lock'
        unsafe.write_text('container:someone-else\n')
        os.chmod(unsafe, 0o644)
        self.assertTrue(self.launcher.stop(started))
        self.assertEqual('gone', self.journal.entry(self.token)['state'])
        self.assertNotIn(self.networks.network_name(self.token), self.netpod.networks)
        self.assertEqual('container:someone-else\n', unsafe.read_text())  # skipped, never cleared
        lease = self.store.start(CodexAdapter(), 'reader', request={'prompt': 'x'}, run=lambda plan: None)
        lease.finish(gone=True)

    @requirements('S26-GONE')
    def test_r1_login_marker_recovery_failure_never_blocks_c4_settlement(self):
        from codex_agents.container_recovery import ContainerRecovery
        (self.launcher.runtime.state_root / 'projects' / self.launcher.runtime.project_id / 'egress').mkdir(mode=0o700)
        self.start(CodexAdapter())
        self.journal.release()
        journal = LaunchJournal(self.journal.directory)
        self.addCleanup(journal.release)
        runtime = cr.ContainerRuntime(self.launcher.runtime.project_id, runner=self.podman,
            host_files=self.host, state_root=self.launcher.runtime.state_root,
            monotonic=self.clock.monotonic, sleep=self.clock.sleep)
        launcher = container_launch.ContainerLauncher(runtime, journal, self.launcher.config,
                                                       clock=self.clock.monotonic)
        launcher.networks_for = lambda runtime: self.networks
        settled = []
        recovery = ContainerRecovery(launcher, journal, fence=lambda entry: None,
            settle=lambda entry: settled.append(entry['token']) or {'state': 'settled'},
            remove_workspace=lambda path: True, clock=self.clock.monotonic)
        with mock.patch.object(cr.ContainerRuntime, 'recover_login', side_effect=OSError('racing lock file')):
            self.assertEqual({self.token: 'settled'}, recovery.recover(journal.entries(), orphans=False))
        self.assertEqual([self.token], settled)
        self.assertNotIn(self.networks.network_name(self.token), self.netpod.networks)

    @requirements('S26-OFF', 'S26-ORPHAN')
    def test_r1_hm1_switched_off_orphan_stop_never_touches_login_locks(self):
        project = 'prj_' + 'a' * 32
        directory = self.launcher.runtime.state_root / 'projects' / project / 'launches'
        directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        (self.launcher.runtime.state_root / 'login-locks').mkdir(mode=0o700, exist_ok=True)
        orphan = cr.ContainerRuntime(project, runner=self.podman, host_files=self.host).identity('lnc_' + 'd' * 32)
        self.podman.add_container(orphan.name, orphan.labels)
        check = health_containers.ContainerCheck(self.launcher.runtime.state_root, settings=lambda: None,
                                                 runner=self.podman, host_files=self.host)
        with mock.patch.object(LoginStore, 'recover_container',
                               side_effect=AssertionError('login-locks touched while switched off')) as recover:
            findings = check._sweep(None)
        self.assertIn('orphan_removed', [item.reason_code for item in findings])
        self.assertIsNone(self.podman.find(orphan.name))
        recover.assert_not_called()

    def probe_main(self, probe, base):
        argv = ['probe_s26_container.py', '--workspace-base', str(base), '--machine', 'cocolo',
                '--image', self.launcher.config.image]
        environment = {key: value for key, value in os.environ.items() if key != 'COCOLO_SKIP_REAL_PODMAN'}
        errors = io.StringIO()
        with mock.patch.object(sys, 'argv', argv), mock.patch.dict(os.environ, environment, clear=True), \
                mock.patch.object(probe.cr, 'reviewed_image_problems', return_value=[]), \
                contextlib.redirect_stderr(errors), contextlib.redirect_stdout(io.StringIO()):
            code = probe.main()
        return code, errors.getvalue()

    @requirements('S26-ORPHAN')
    def test_r1_probe_main_keeps_recovery_root_when_cleanup_is_incomplete(self):
        probe = self.probe()
        base = Path(self.workspace).parent / 'probe-base'
        base.mkdir(mode=0o700)
        with mock.patch.object(probe.cr, 'ContainerRuntime', return_value=self.launcher.runtime), \
                mock.patch.object(container_launch, 'networks_for_runtime', return_value=self.networks), \
                mock.patch.object(container_launch.ContainerLauncher, 'start_provider', side_effect=RuntimeError('start')), \
                mock.patch.object(self.launcher.runtime, 'stop', side_effect=RuntimeError('stop')), \
                mock.patch.object(self.networks, 'release_run', side_effect=RuntimeError('release')), \
                mock.patch.object(self.networks, 'stop_proxy', side_effect=RuntimeError('proxy')), \
                mock.patch.object(container_launch.ContainerLauncher, 'close'), \
                mock.patch.object(probe.LaunchJournal, 'release'):
            code, errors = self.probe_main(probe, base)
        self.assertEqual(1, code)
        kept = list(base.iterdir())
        self.assertEqual(1, len(kept), 'the recovery root was deleted with effects possibly alive')
        self.assertTrue(any((kept[0] / 'state' / 'projects').iterdir()))  # journal records survive
        self.assertIn('cleanup incomplete', errors)
        self.assertIn(str(kept[0]), errors)

    @requirements('S26-ORPHAN')
    def test_r1_probe_main_removes_root_only_after_cleanup_is_proven(self):
        probe = self.probe()
        for name, outcome in (('success', 0), ('refused', RuntimeError('ordinary refusal after clean cleanup'))):
            with self.subTest(outcome=name):
                base = Path(self.workspace).parent / ('probe-' + name)
                base.mkdir(mode=0o700)

                def run(args, root, outcome=outcome):
                    (root / 'state').mkdir(mode=0o700)
                    if isinstance(outcome, Exception):
                        raise outcome
                    return outcome
                with mock.patch.object(probe, 'run', run):
                    code, _ = self.probe_main(probe, base)
                self.assertEqual(0 if outcome == 0 else 1, code)
                self.assertEqual([], list(base.iterdir()))


class DefaultTests(unittest.TestCase):
    __why_not_scenario__ = 'The shipped switch is a source constant, independent of child environment.'

    @requirements('S26-OFF')
    def test_default_stays_off_even_with_child_environment_switches(self):
        # A fresh copy of the shipped source, never importlib.reload: a reload would replace the module's classes
        # and NETWORK_LOCK for every later test in the process (review r1, verifier LOW).
        name = 'codex_agents._s26_fresh_container_launch'
        spec = importlib.util.spec_from_file_location(name, container_launch.__file__)
        fresh = importlib.util.module_from_spec(spec)
        with mock.patch.dict(os.environ, {'COCOLO_CONTAINERS': '1', 'COCOLO_CONTAINER_IMAGE': 'evil'}), \
                mock.patch.dict(sys.modules, {name: fresh}):
            spec.loader.exec_module(fresh)
            self.assertIsNone(fresh.SETTINGS)
            self.assertIsNone(fresh.launcher_for('project', None))
        self.assertIs(sys.modules['codex_agents.container_launch'], container_launch)

    @requirements('S26-REFUSAL')
    def test_read_only_configuration_refuses_writable_workspace(self):
        config = container_launch.ContainerLaunchConfig('image', 'profile', workspace_writable=True)
        with self.assertRaises(ValueError):
            container_launch.read_only_config(config)

    @requirements('S26-OFF', 'S26-REFUSAL')
    def test_each_open_ipc_blocker_refuses_activation_before_state_or_engine_access(self):
        config = container_launch.ContainerLaunchConfig('image', 'profile')
        self.assertEqual({'vm_share_layout', 'identity_login_binding', 's20_low_d', 's20_low_b', 's20_low_c',
                          'choice6_seccomp_review', 'reviewed_image', 's29a'},
                         {key for key, _ in container_launch.ACTIVATION_BLOCKERS})
        for blocker, reason in (
                ('vm_share_layout', 'VM share layout'),
                ('identity_login_binding', 'identity to login binding'),
                ('s20_low_d', 'S20 LOW-D')):
            with self.subTest(blocker=blocker), \
                    mock.patch.object(container_launch, 'SETTINGS', config), \
                    mock.patch.object(container_launch, 'ACTIVATION_BLOCKERS', ((blocker, reason),), create=True), \
                    mock.patch.object(container_launch, 'machine_for') as machine, \
                    mock.patch.object(container_launch, 'runtime_for') as runtime:
                with self.assertRaisesRegex(container_launch.ContainerLaunchRefused, reason):
                    container_launch.launcher_for('project', None)
                machine.assert_not_called()
                runtime.assert_not_called()

    @requirements('S26-OFF', 'S26-REFUSAL')
    def test_r1_review_gates_are_activation_blockers_in_code(self):
        """Review r1 (verifier): S20 LOW-B/C, the Choice 6 seccomp review, the reviewed image, S29a and the
        admitted-identity binding are refused in code, not only by SETTINGS staying None."""
        blockers = dict(container_launch.ACTIVATION_BLOCKERS)
        for key in ('identity_login_binding', 's20_low_b', 's20_low_c', 'choice6_seccomp_review', 'reviewed_image',
                    's29a'):
            self.assertIn(key, blockers)
            self.assertTrue(blockers[key].strip())
        config = container_launch.ContainerLaunchConfig('image', 'profile')
        with mock.patch.object(container_launch, 'SETTINGS', config), \
                mock.patch.object(container_launch, 'machine_for') as machine, \
                mock.patch.object(container_launch, 'runtime_for') as runtime:
            with self.assertRaises(container_launch.ContainerLaunchRefused) as caught:
                container_launch.launcher_for('project', None)
        for reason in blockers.values():
            self.assertIn(reason, str(caught.exception))
        machine.assert_not_called()
        runtime.assert_not_called()

    @requirements('S26-OFF')
    def test_r1_production_launcher_call_never_passes_explicit_settings(self):
        """Review r1 (verifier LOW): explicit `settings` skips the activation gates (tests and the primary probe
        only). Every product call of launcher_for passes no settings, so the gates always apply in production."""
        import ast
        package = Path(container_launch.__file__).parent
        calls = []
        for path in sorted(package.rglob('*.py')):
            for node in ast.walk(ast.parse(path.read_text(encoding='utf-8'))):
                if isinstance(node, ast.Call) and getattr(node.func, 'attr', getattr(node.func, 'id', None)) == 'launcher_for':
                    calls.append((path.name, len(node.args), [keyword.arg for keyword in node.keywords]))
        self.assertEqual([('project_driver.py', 2, [])], calls)
