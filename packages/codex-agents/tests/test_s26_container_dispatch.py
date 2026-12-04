"""S26: real launch, network and custody code with injected engines only."""
from dataclasses import replace
import contextlib
import importlib.util
import io
import os
from pathlib import Path
from types import SimpleNamespace
import time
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
        # Simulate Linux's unbound engine answer; every command still goes to the injected fake.
        self.enterContext(mock.patch.object(container_launch, 'machine_for', return_value=None))
        self.launcher = container_launch.launcher_for(project, self.journal, runtime_options={
            'runner': self.podman, 'host_files': self.host, 'monotonic': self.clock.monotonic,
            'sleep': self.clock.sleep})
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

        def lost_reply(launcher, *args, **kwargs):
            original(launcher, *args, **kwargs)
            raise RuntimeError('lost start reply after engine effect')
        options = SimpleNamespace(machine=None, image=self.launcher.config.image)
        with mock.patch.object(self.launcher.runtime, 'state_root', root / 'state'), \
                mock.patch.object(self.networks, 'state_root', root / 'state'), \
                mock.patch.object(probe.cr, 'ContainerRuntime', return_value=self.launcher.runtime), \
                mock.patch.object(container_launch, 'networks_for_runtime', return_value=self.networks), \
                mock.patch.object(container_launch.ContainerLauncher, 'start_provider', lost_reply), \
                contextlib.redirect_stdout(io.StringIO()):
            with self.assertRaisesRegex(RuntimeError, 'lost start reply'):
                probe.run(options, root)
        self.assertEqual({}, self.podman.containers)
        self.assertEqual({}, self.netpod.containers)
        self.assertEqual(['podman'], list(self.netpod.networks))


class DefaultTests(unittest.TestCase):
    __why_not_scenario__ = 'The shipped switch is a source constant, independent of child environment.'

    @requirements('S26-OFF')
    def test_default_stays_off_even_with_child_environment_switches(self):
        with mock.patch.dict(os.environ, {'COCOLO_CONTAINERS': '1', 'COCOLO_CONTAINER_IMAGE': 'evil'}):
            importlib.reload(container_launch)
            self.assertIsNone(container_launch.SETTINGS)
            self.assertIsNone(container_launch.launcher_for('project', None))

    @requirements('S26-REFUSAL')
    def test_read_only_configuration_refuses_writable_workspace(self):
        config = container_launch.ContainerLaunchConfig('image', 'profile', workspace_writable=True)
        with self.assertRaises(ValueError):
            container_launch.read_only_config(config)
