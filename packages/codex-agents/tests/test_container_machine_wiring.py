"""S19b: the production wiring of the S19 machine checks (docs/requirements/s19b.md).

The stored machine setting (user-settings.json), the one resolver every container path uses, the launch factory,
the collector's HM-1 sweep, HM-5 and VM-disk rows, and the driver's new-run refusal. Every podman answer comes from
`MachineFake`; the guarded process runner is replaced wherever a test proves that no podman command is issued. No
podman machine is created, started, changed or read.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import stat
import tempfile
from types import SimpleNamespace
import unittest
from unittest import mock
from tests.helper_pins import pin_engine

import tests.support  # noqa: F401
from tests.support import SHORT_TMP
from tests.test_container_machine import GIB, MachineFake
from tests.test_container_runtime import FakeHostFiles
from tests import test_learning_store as store_tests
from codex_agents import container_launch, health_containers, health_resources, health_vm, learning_store
from codex_agents import container_runtime as cr
from codex_agents import health_workspaces, project_driver, user_settings, codex_preparation, contained_custody, host_paths
from codex_agents.history_contracts import HistoryError
from test_framework import requirements

PROJECT = 'prj_' + 'a' * 32
CONFIG = container_launch.ContainerLaunchConfig(image='python@sha256:aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa', seccomp_profile='/x/seccomp.json')


def no_podman(*args, **kwargs):
    raise AssertionError('a podman command was issued')


class StateCase(unittest.TestCase):
    __why_not_scenario__ = 'A temporary state folder and a fake podman client; no real machine.'

    def setUp(self):
        folder = tempfile.TemporaryDirectory(dir=SHORT_TMP)
        self.addCleanup(folder.cleanup)
        self.tmp = Path(os.path.realpath(folder.name))
        self.state = self.tmp / 'state'
        self.state.mkdir(mode=0o700)
        self.base = self.tmp / 'base'
        self.root = self.base / 'ws'
        self.root.mkdir(parents=True)
        self.enterContext(mock.patch.object(cr, 'reviewed_recipe', return_value={
            'output_image': 'python@sha256:' + 'a' * 64, 'environment': {'PATH': '/usr/bin:/bin'}}))
        # The resolver now inspects a stored machine on Darwin. Supply its fake
        # read-back while preserving the runtime engines and watchdog type checks.
        inspect_machine = cr.inspect_machine
        machine_for = container_launch.machine_for
        def resolve_stored(*args, **kwargs):
            settings = kwargs.get('settings')
            if settings is None and args and args[0] is not None:
                settings = user_settings.load(args[0])
            expected = settings.machine.spec() if settings is not None and settings.machine is not None else None

            def inspect_stored(runner, machine, *inspect_args, **inspect_kwargs):
                if isinstance(runner, cr.SubprocessPodman) and runner.podman_path is None:
                    self.assertEqual(1, inspection.call_count, 'duplicate resolver inspection')
                    self.assertEqual(expected, machine)
                    self.assertEqual((), inspect_args)
                    self.assertEqual({}, inspect_kwargs)
                    fake = MachineFake(FakeHostFiles())
                    fake.add_machine(machine.name, shares=(machine.workspace_root,),
                                     memory=machine.memory_mib, cpus=machine.cpus, disk=machine.disk_gib)
                    return inspect_machine(fake, machine, *inspect_args, **inspect_kwargs)
                return inspect_machine(runner, machine, *inspect_args, **inspect_kwargs)

            with mock.patch.object(cr, 'inspect_machine', side_effect=inspect_stored) as inspection:
                self.resolver_inspection = inspection
                return machine_for(*args, **kwargs)
        self.enterContext(mock.patch.object(container_launch, 'machine_for', resolve_stored))

    def machine(self, **changes):
        value = {'name': 'cocolo', 'memory_mib': 4096, 'cpus': 2, 'disk_gib': 30,
                 'workspace_root': str(self.root), 'workspace_base': str(self.base)}
        value.update(changes)
        return value

    def write(self, data):
        path = self.state / user_settings.FILENAME
        path.write_text(data if isinstance(data, str) else json.dumps(data))
        return path

    def journal(self):
        return SimpleNamespace(directory=self.state / 'projects' / PROJECT / 'launches')


class StoredSettingTests(StateCase):
    @requirements('S19b-1')
    def test_a_stored_machine_setting_loads_and_gives_the_runtimes_spec(self):
        self.write({'disk_free_percent': 7, 'machine': self.machine()})
        loaded = user_settings.load(self.state)
        self.assertIsNone(loaded.warning)
        self.assertEqual(7, loaded.disk_free_percent)
        self.assertEqual(user_settings.MachineSetting(**self.machine()), loaded.machine)
        self.assertEqual(cr.MachineSpec(name='cocolo', workspace_root=str(self.root), memory_mib=4096, cpus=2,
                                        disk_gib=30, workspace_base=str(self.base)), loaded.machine.spec())
        self.assertIsNone(cr.machine_spec_refusal(loaded.machine.spec()))

    @requirements('S19b-1')
    def test_a_file_without_the_machine_key_loads_as_before(self):
        self.assertIsNone(user_settings.load(self.state).machine)  # no file
        self.write({'disk_free_bytes': 3 * GIB})
        loaded = user_settings.load(self.state)
        self.assertEqual((None, None, 3 * GIB), (loaded.warning, loaded.machine, loaded.disk_free_bytes))

    @requirements('S19b-1')
    def test_any_other_machine_shape_makes_the_whole_file_invalid(self):
        good = self.machine()
        missing = dict(good)
        del missing['workspace_base']
        bad = [missing, {**good, 'extra': 1}, [good], 'cocolo', None,
               {**good, 'name': 'podman-machine-default'}, {**good, 'name': 'Cocolo'}, {**good, 'name': 'cocolo-'},
               {**good, 'name': 5}, {**good, 'memory_mib': True}, {**good, 'cpus': 0}, {**good, 'disk_gib': -1},
               {**good, 'memory_mib': 2 ** 63}, {**good, 'memory_mib': '4096'}, {**good, 'cpus': 2.0},
               {**good, 'workspace_root': 'relative'}, {**good, 'workspace_root': ''},
               {**good, 'workspace_root': '/x\0y'}, {**good, 'workspace_base': '/' + 'a' * 1024},
               {**good, 'workspace_base': None}]
        for value in bad:
            self.write({'disk_free_bytes': 3 * GIB, 'machine': value})
            loaded = user_settings.load(self.state)
            self.assertEqual(user_settings.WARNING, loaded.warning, value)
            self.assertIsNone(loaded.machine, value)
            self.assertEqual(user_settings.UserSettings().disk_free_bytes, loaded.disk_free_bytes, value)

    @requirements('S19b-1')
    def test_the_name_rule_is_the_runtimes_own(self):
        for name in ('cocolo', 'cocolo-a', 'cocolo-two2', 'cocolo-' + 'a' * 24, 'cocolo-' + 'a' * 25, 'cocolo_x',
                     'Cocolo', 'cocolo-A', 'podman-machine-default', 'cocolo ', ''):
            self.write({'machine': self.machine(name=name)})
            accepted = user_settings.load(self.state).machine is not None
            self.assertEqual(cr._MACHINE_NAME.fullmatch(name) is not None, accepted, name)

    @requirements('S19b-1a')
    def test_store_keeps_every_other_key_and_writes_an_owner_only_file(self):
        self.write({'disk_free_percent': 9, 'no_merge_warning_ms': 120_000})
        stored = user_settings.store_machine(self.state, self.machine(memory_mib=8192))
        loaded = user_settings.load(self.state)
        self.assertEqual(stored, loaded.machine)
        self.assertEqual((9, 120_000, 8192), (loaded.disk_free_percent, loaded.no_merge_warning_ms,
                                              loaded.machine.memory_mib))
        path = self.state / user_settings.FILENAME
        self.assertEqual(0o600, stat.S_IMODE(path.stat().st_mode))
        self.assertEqual([user_settings.FILENAME], sorted(os.listdir(self.state)))  # no temporary file is left
        user_settings.store_machine(self.state, user_settings.MachineSetting(**self.machine(name='cocolo-b')))
        self.assertEqual('cocolo-b', user_settings.load(self.state).machine.name)
        self.assertEqual(9, user_settings.load(self.state).disk_free_percent)

    @requirements('S19b-1a')
    def test_store_creates_a_missing_file(self):
        user_settings.store_machine(self.state, self.machine())
        self.assertEqual(self.machine(), json.loads((self.state / user_settings.FILENAME).read_text())['machine'])

    @requirements('S19b-1a')
    def test_store_refuses_and_leaves_the_file_as_it_was(self):
        for content in ('not json', json.dumps({'disk_free_percent': 0}), json.dumps({'unknown': 1})):
            path = self.write(content)
            with self.assertRaises(user_settings.StoreRefused) as caught:
                user_settings.store_machine(self.state, self.machine())
            self.assertIn('user-settings.json', str(caught.exception))
            self.assertEqual(content, path.read_text())
        path = self.write({'disk_free_percent': 6})
        before = path.read_bytes()
        for value in (self.machine(name='podman-machine-default'), self.machine(cpus=0), {'name': 'cocolo'}):
            with self.assertRaises(user_settings.StoreRefused):
                user_settings.store_machine(self.state, value)
            self.assertEqual(before, path.read_bytes())
        path.unlink()
        elsewhere = self.tmp / 'elsewhere.json'
        elsewhere.write_text('{}')
        path.symlink_to(elsewhere)
        with self.assertRaises(user_settings.StoreRefused):
            user_settings.store_machine(self.state, self.machine())
        self.assertEqual('{}', elsewhere.read_text())
        self.assertTrue(path.is_symlink())


    @requirements('S19b-1a')
    def test_store_refuses_a_file_past_the_size_limit(self):
        size = len((json.dumps({'machine': self.machine()}, indent=2, sort_keys=True) + '\n').encode())
        with mock.patch.object(user_settings, 'SETTINGS_BYTES', size - 1):
            with self.assertRaises(user_settings.StoreRefused):
                user_settings.store_machine(self.state, self.machine())
            self.assertFalse((self.state / user_settings.FILENAME).exists())
        with mock.patch.object(user_settings, 'SETTINGS_BYTES', size):  # exactly at the limit is stored
            user_settings.store_machine(self.state, self.machine())
        self.assertEqual(size, (self.state / user_settings.FILENAME).stat().st_size)


class ResolverTests(StateCase):
    @requirements('S19b-2')
    def test_the_configured_machine_is_used_on_any_system(self):
        self.write({'machine': self.machine(name='cocolo-two')})
        for system in ('darwin', 'linux'):
            found = container_launch.machine_for(self.state, system=system)
            self.assertIsInstance(found, cr.MachineSpec, system)
            self.assertEqual('cocolo-two', found.name)

    @requirements('G4A0-AB1', why_not_scenario='The running-machine stand-in is scoped to resolver inspection; all other engine commands are forbidden.')
    def test_running_machine_fixture_never_masks_extra_inspect_or_direct_run(self):
        self.write({'machine': self.machine()})
        expected = cr.MachineSpec(**self.machine())
        runner = cr.SubprocessPodman()
        with mock.patch.object(cr.SubprocessPodman, '__call__', side_effect=no_podman):
            with mock.patch.object(container_launch, 'SubprocessPodman', return_value=runner):
                self.assertEqual(expected, container_launch.machine_for(self.state, system='darwin'))
            self.assertEqual('cocolo', expected.name)
            self.assertEqual(1, self.resolver_inspection.call_count)
            self.resolver_inspection.assert_called_once_with(runner, expected)
            with self.assertRaisesRegex(AssertionError, 'a podman command was issued'):
                cr.inspect_machine(runner, user_settings.load(self.state).machine.spec())
            with self.assertRaisesRegex(AssertionError, 'a podman command was issued'):
                runner(['run', 'image'], 1)

    @requirements('S19b-2')
    def test_no_machine_on_a_mac_refuses_and_elsewhere_runs_podman_directly(self):
        refused = container_launch.machine_for(self.state, system='darwin')
        self.assertIsInstance(refused, cr.Refusal)
        self.assertEqual('machine_not_set', refused.reason)
        for part in ('setup', 'own podman machine is never used'):
            self.assertIn(part, refused.message)
        self.assertIsNone(container_launch.machine_for(self.state, system='linux'))

    @requirements('S19b-2')
    def test_an_unreadable_setting_or_an_unknown_state_folder_refuses(self):
        self.write('{"machine": ')
        for system in ('darwin', 'linux'):
            found = container_launch.machine_for(self.state, system=system)
            self.assertEqual('machine_setting_unreadable', found.reason, system)
            self.assertIn('user-settings.json', found.message)
        self.assertEqual('machine_setting_unreadable', container_launch.machine_for(None).reason)


class LauncherTests(StateCase):
    def setUp(self):
        super().setUp()
        # launcher_for refuses explicit settings too while a go-live gate is open (0.8.108 M1): these tests build one.
        self.enterContext(mock.patch.object(container_launch, 'ACTIVATION_BLOCKERS', ()))
        self.podman = self.tmp / 'podman'
        self.podman.write_text('#!/bin/sh\nexit 99\n')  # never run
        self.podman.chmod(0o755)
        pin_engine(self, self.podman)
        self.seccomp = self.tmp / 'seccomp.json'
        self.seccomp.write_bytes((Path(cr.__file__).parent / 'child-seccomp.json').read_bytes())

    def container_spec(self):
        return cr.ContainerSpec(run_id='lnc_' + '1' * 32, image='python@sha256:aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa', command=('true',),
                                workspace=str(self.root), seccomp_profile=str(self.seccomp))

    @requirements('S19b-2a')
    def test_the_factory_binds_the_runtime_and_the_watchdog_to_the_stored_machine(self):
        self.write({'machine': self.machine()})
        launcher = container_launch.launcher_for(PROJECT, self.journal(), CONFIG)
        runtime = launcher.runtime
        self.assertEqual('cocolo', runtime.machine)
        self.assertEqual(container_launch.machine_for(self.state), runtime.machine_spec)
        self.assertEqual(('--connection', 'cocolo'), runtime.runner.global_args[-2:])
        self.assertEqual('cocolo', runtime.host_files.machine)
        started = container_launch.StartedContainer('lnc_' + '1' * 32, 'cocolo-run-' + '2' * 32, '3' * 64, '/x',
                                                    machine=runtime.machine)  # round 2: started on that machine
        argument = json.loads(launcher.watchdog_config(started)['argument'])
        self.assertEqual('cocolo', argument['machine'])
        self.assertNotIn('--connection', argument['global'])

    @requirements('S19b-2a')
    def test_a_launch_through_the_factory_checks_the_named_machine_first(self):
        self.write({'machine': self.machine()})
        fake = MachineFake(FakeHostFiles())
        fake.add_machine(memory=2048 * 3)  # the machine does not have the memory the setting says
        machine = container_launch.machine_for(self.state)
        runtime = container_launch.runtime_for(PROJECT, machine, runner=fake)
        recorded = []
        spec = self.container_spec()
        result = runtime.launch(spec, recorded.append)
        self.assertEqual('machine_memory', result.reason)
        self.assertEqual([], recorded)
        self.assertEqual([('machine', 'inspect', 'cocolo')], [call[:3] for call in fake.raw_calls[:1]])
        self.assertFalse([call for call in fake.raw_calls if call[0] not in ('machine', '--connection')])

    @requirements('S19b-2a')
    def test_with_no_usable_machine_a_launch_refuses_before_any_podman_command(self):
        spec = self.container_spec()
        cases = {'machine_not_set': (self.journal(), 'darwin'),
                 'machine_setting_unreadable': (object(), 'linux')}
        for reason, (journal, system) in cases.items():
            with mock.patch.object(container_launch, 'sys', SimpleNamespace(platform=system)), \
                    mock.patch.object(cr, 'run_guarded', no_podman):
                launcher = container_launch.launcher_for(PROJECT, journal, CONFIG)
                recorded = []
                result = launcher.runtime.launch(spec, recorded.append)
                stopped = launcher.runtime.stop('cocolo-run-' + '2' * 32)
            self.assertIsInstance(result, cr.Refusal, reason)
            self.assertEqual(reason, result.reason)
            self.assertEqual(getattr(container_launch, reason.upper()).message, result.message)
            self.assertEqual([], recorded)
            self.assertFalse(stopped.gone, reason)  # nothing is ever proven gone without a machine
            self.assertIsNone(launcher.runtime.machine)
            # Test isolation (CI 0.8.78): a container started with no machine is unbound off a Mac, so the answer
            # depends on the real platform; the Mac rule is what is pinned here, on any host.
            with mock.patch.object(container_launch, 'sys', SimpleNamespace(platform='darwin')):
                self.assertIsNone(launcher.watchdog_config(container_launch.StartedContainer('t', 'n', 'i', '')))

    @requirements('S19b-2a')
    def test_off_a_mac_with_no_machine_the_runtime_is_unbound_and_the_switch_off_gives_none(self):
        with mock.patch.object(container_launch, 'sys', SimpleNamespace(platform='linux')):
            launcher = container_launch.launcher_for(PROJECT, self.journal(), CONFIG)
        self.assertIsNone(launcher.runtime.machine)
        self.assertIsNone(launcher.runtime.unavailable)
        self.write({'machine': self.machine()})
        self.assertIsNone(container_launch.SETTINGS)
        self.assertIsNone(container_launch.launcher_for(PROJECT, self.journal()))


class CollectorWiringTests(StateCase):
    def collector(self):
        store = store_tests.LearningStoreTests(methodName='runTest')
        store.setUp()
        self.addCleanup(store.tearDown)
        self.enterContext(mock.patch.object(health_workspaces.WorkspaceCheck, '_container_path', lambda check: None))
        server = learning_store.CollectorServer(store.ledger)
        checks = {check.name: check for check in server.health_monitor._checks}
        return store, server, checks

    @requirements('S19b-2b', 'GL-CUS-3')
    def test_the_sweep_resolves_the_machine_at_each_pass(self):
        projects = self.state / 'projects' / PROJECT / 'launches'
        projects.mkdir(parents=True, mode=0o700)
        fake = MachineFake(FakeHostFiles())
        check = health_containers.ContainerCheck(self.state, runner=fake, machine=lambda: container_launch.machine_for(
            self.state, system='darwin'))
        found = check._sweep(None)
        self.assertEqual(['container_machine_unavailable'], [item.reason_code for item in found])
        self.assertIn('No machine is set', found[0].text)
        self.assertEqual([], fake.raw_calls)
        self.write({'machine': self.machine()})  # stored while the collector runs: used from the next pass
        self.assertEqual([], check._sweep(None))
        # S26 go-live U4 (GL-CUS-3): one listing per container kind (run, then runner), each on the machine; U4 fix
        # round 1 L2: the kind filter is pinned too, so a duplicated run listing fails here
        self.assertEqual([('--connection', 'cocolo', 'ps', '--all', f'--filter=label=cocolo.kind={kind}')
                          for kind in ('run', 'runner')], [call[:5] for call in fake.raw_calls])

    @requirements('S19b-2b', 'S19b-3', 'S19b-3a')
    def test_the_collector_wires_its_checks_to_the_stored_machine(self):
        store, server, checks = self.collector()
        root = store.ledger.state.root
        # S53g fix round 2 (R2-M2): the enforcement check is always registered (quiet: setup never installed it here)
        self.assertEqual(['self_check', 'containers', 'workspaces', 'resources', 'vm', 'enforcement'],
                         [check.name for check in server.health_monitor._checks])
        self.assertIsInstance(checks['vm'], health_vm.VmCheck)
        with mock.patch.object(container_launch, 'sys', SimpleNamespace(platform='darwin')):
            self.assertEqual('machine_not_set', checks['containers']._machine().reason)
        (root / user_settings.FILENAME).write_text(json.dumps({'machine': self.machine()}))
        self.assertEqual('cocolo', checks['containers']._machine().name)
        # The switch off (as shipped): HM-5 has no machine and the resources check no VM row.
        self.assertIsNone(container_launch.SETTINGS)
        self.assertIsNone(checks['vm']._spec())
        self.assertIsNone(checks['resources']._vm())
        with mock.patch.object(container_launch, 'SETTINGS', CONFIG):
            self.assertEqual(container_launch.machine_for(root), checks['vm']._spec())
            name, probe = checks['resources']._vm()
        self.assertEqual('cocolo', name)

    @requirements('S19b-3')
    def test_a_collector_pass_with_the_switch_off_asks_nothing_of_podman(self):
        store, server, checks = self.collector()
        (store.ledger.state.root / user_settings.FILENAME).write_text(json.dumps({'machine': self.machine()}))
        with mock.patch.object(cr, 'run_guarded', no_podman):
            server._run_health_pass()
        view = server.health_monitor.view(store.project_a_id)
        self.assertEqual('ok', {c['check']: c['state'] for c in view['checks']}['vm'])
        self.assertEqual([], [f for f in view['findings'] if f['check'] in ('vm', 'containers')])

    @requirements('S19b-3')
    def test_with_the_switch_on_hm5_inspects_the_named_machine(self):
        self.write({'machine': self.machine()})
        fake = MachineFake(FakeHostFiles())
        fake.add_machine(state='stopped')
        check = health_vm.VmCheck(self.state, runner=fake, runs_live=lambda: False,
                                  spec=lambda: container_launch.vm_spec(self.state, switch=lambda: CONFIG))
        found = check._check(check._spec())
        self.assertEqual(['vm_started'], [item.reason_code for item in found])
        self.assertEqual([('machine', 'inspect', 'cocolo'), ('machine', 'start', 'cocolo')],
                         [call[:3] for call in fake.machine_calls()])
        self.assertIsNone(container_launch.vm_spec(self.state, switch=lambda: None))


class VmDiskTests(StateCase):
    def setUp(self):
        super().setUp()
        self.write({'machine': self.machine()})
        self.fake = MachineFake(FakeHostFiles())
        self.fake.add_machine()
        self.usage = lambda path: (100 * GIB, 10 * GIB, 90 * GIB)  # the host's folders are fine

    @requirements('S19b-3a')
    def test_the_vm_row_reads_the_named_machines_disk(self):
        name, probe = container_launch.vm_disk(self.state, switch=lambda: CONFIG, runner=self.fake)
        self.assertEqual(('cocolo', (100 * GIB, 90 * GIB, 10 * GIB)), (name, probe()))
        self.assertEqual(('machine', 'ssh', 'cocolo'), self.fake.machine_calls()[-1][:3])
        self.assertIsNone(container_launch.vm_disk(self.state, switch=lambda: None, runner=self.fake))
        self.fake.disk = (100 * GIB, GIB)
        settings = user_settings.load(self.state)
        refused = health_resources.refusal(self.root, self.state, settings, usage=self.usage, vm=(name, probe))
        self.assertIn('podman VM', refused.text)

    @requirements('S19b-3a')
    def test_the_collectors_row_reports_a_low_or_unreadable_vm_disk(self):
        check = health_resources.ResourceCheck(None, self.state, usage=self.usage, memory=lambda: None,
                                               vm=lambda: container_launch.vm_disk(self.state, switch=lambda: CONFIG,
                                                                                   runner=self.fake))
        context = SimpleNamespace(deadline=float('inf'))
        self.assertEqual([], check.run(context))
        self.fake.disk = (100 * GIB, GIB)
        self.assertEqual(['disk_low_vm'], [item.reason_code for item in check.run(context)])
        self.fake.disk_unreadable = True
        self.assertEqual(['disk_unreadable_vm'], [item.reason_code for item in check.run(context)])

        def broken():
            raise RuntimeError('the resolver failed')
        failing = health_resources.ResourceCheck(None, self.state, usage=self.usage, memory=lambda: None, vm=broken)
        self.assertEqual(['disk_unreadable_vm'], [item.reason_code for item in failing.run(context)])

    @requirements('S19b-3a')
    def test_the_driver_refuses_a_new_run_on_a_low_vm_disk(self):
        driver = SimpleNamespace(_runs={}, _root=self.root, _state=SimpleNamespace(root=self.state))
        self.fake.disk = (100 * GIB, GIB)
        with mock.patch.object(health_resources, 'disk_usage', self.usage), \
                mock.patch.object(container_launch, 'SETTINGS', CONFIG), \
                mock.patch.object(container_launch, 'SubprocessPodman', lambda: self.fake):
            checked = project_driver.RunDriver._check_new_run(driver, 'orc', 1, 'd' * 64, 'codex')
            with self.assertRaises(HistoryError) as caught:
                project_driver.RunDriver._resource_preflight(driver, ('run', 1))
        self.assertEqual(('refused', 'resource_low'), (checked['state'], checked['reason_code']))
        self.assertIn('podman VM', checked['message'])
        self.assertEqual('resource_low', caught.exception.reason_code)
        self.assertIn('podman VM', str(caught.exception))
        # The switch off (as shipped): no VM row and no podman command.
        with mock.patch.object(health_resources, 'disk_usage', self.usage), \
                mock.patch.object(cr, 'run_guarded', no_podman):
            self.assertEqual('ready', project_driver.RunDriver._check_new_run(driver, 'orc', 1, 'd' * 64,
                                                                              'codex')['state'])


class MachineLaunchCase(StateCase):
    """A project service's launcher over a real launch journal and a fake podman with two CoCoLo machines."""

    def setUp(self):
        from tests.test_container_launch import isolate_preparation_registry

        isolate_preparation_registry(self)
        super().setUp()
        from tests.test_container_launch_journal import BRIDGE, write_intent, TimeoutPodman
        from tests.test_container_runtime import FakeClock
        from codex_agents.launch_journal import LaunchJournal
        self.bridge, self.write_intent = BRIDGE, write_intent
        # Private preparation custody is outside the machine's shared export tree.
        self.root.chmod(0o700)
        self.private = self.tmp / 'private'
        self.private.mkdir(mode=0o700)
        self.workspace = self.private / 'unregistered'
        self.enterContext(mock.patch.object(host_paths, 'host_scratch_base', return_value=str(self.private)))
        self.seccomp = self.tmp / 'seccomp.json'
        self.seccomp.write_bytes((Path(cr.__file__).parent / 'child-seccomp.json').read_bytes())
        self.config = container_launch.ContainerLaunchConfig(image='python@sha256:aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa',
                                                             seccomp_profile=str(self.seccomp), grace_seconds=1,
                                                             # S26: the launcher checks run workspaces against the
                                                             # config's base, else the host scratch base (which this
                                                             # fixture's run folder is not in); name it explicitly.
                                                             workspace_base=str(self.base))
        class Fake(MachineFake, TimeoutPodman):  # TimeoutPodman: inspect reports the configured --timeout
            reported_timeout = None
            down = set()  # machines whose podman service does not answer
            malformed = {}  # machine -> the `ps` answer it gives instead of its real listing

            def __call__(self, args, timeout):
                args = tuple(args)
                if args[:1] == ('--connection',) and args[1] in self.down:
                    self.raw_calls.append(args)
                    return cr.PodmanResult(125, '', 'Cannot connect to Podman. Error: unable to connect to Podman')
                if args[:1] == ('--connection',) and args[2:3] == ('ps',) and args[1] in self.malformed:
                    self.raw_calls.append(args)
                    return cr.PodmanResult(0, self.malformed[args[1]], '')
                return super().__call__(args, timeout)
        self.fake = Fake(FakeHostFiles())
        for name in ('cocolo', 'cocolo-b'):
            self.fake.add_machine(name, shares=(str(self.root),))
        self.clock = FakeClock()
        self.options = {'runner': self.fake, 'monotonic': self.clock.monotonic, 'sleep': self.clock.sleep}
        self.journal_folder = self.state / 'projects' / 'cocolo-test-project' / 'launches'
        self.journal_folder.parent.mkdir(parents=True, mode=0o700)
        self.launch_journal = LaunchJournal(self.journal_folder)
        self.addCleanup(self.launch_journal.release)
        self.enterContext(mock.patch.object(container_launch, 'sys', SimpleNamespace(platform='darwin')))
        self.enterContext(mock.patch.object(container_launch, 'ACTIVATION_BLOCKERS', ()))  # fixture only
        self.enterContext(mock.patch.object(container_launch, 'SETTINGS', self.config))

    def launcher(self):
        launcher = container_launch.launcher_for('cocolo-test-project', self.launch_journal, self.config,
                                                 runtime_options=self.options)
        self.addCleanup(launcher.close)
        # Use the same binder as ProjectRuntime.bind_preparation, never fake owner fields.
        container_launch.bind_preparation_launcher(launcher, launcher.runtime)
        if launcher.runtime.unavailable is None:
            self.fresh_preparation(launcher, launcher.runtime)
        return launcher

    def fresh_preparation(self, launcher, runtime=None):
        runtime = runtime if runtime is not None else launcher.preparation_runtime()
        private = Path(tempfile.mkdtemp(dir=self.private))
        (private / 'export').mkdir(mode=0o700)
        export = contained_custody.contained_export(private, runtime)
        prepared = codex_preparation.PreparedCodexInputs(None, private, (), '', (), export)
        launcher.register_preparation(prepared, runtime)
        self.workspace = export
        return prepared

    def prepared(self, launcher, bridge=None):
        token = self.write_intent(launcher)
        from tests.test_container_launch_journal import deadline_ms
        self.launch_journal.admitted(token, bridge or self.bridge, deadline_ms())
        return token

    def start(self, launcher, bridge=None):
        import time
        return launcher.start(bridge or self.bridge, ('python3', '-c', 'print(1)'), workspace=str(self.workspace),
                              run_tag='0' * 32, deadline_ns=time.monotonic_ns() + 30 * 10 ** 9)

    def machines_used(self, calls):
        used = set()
        for call in calls:
            if call[:1] == ('--connection',):
                used.add(call[1])
            elif call[:2] in (('machine', 'ssh'), ('machine', 'inspect'), ('machine', 'start')):
                used.add(call[2])
            else:
                used.add(None)  # a container command with no connection: the default machine
        return used

class TransitionTests(MachineLaunchCase):
    """S19b-2c (round 2, review HIGH): the machine is resolved again before every new launch; a started container
    keeps the machine it was started on for its stops, watchdog and recovery."""

    @requirements('S19b-2c')
    def test_a_setting_removed_or_corrupted_after_the_service_started_refuses_with_no_podman_call(self):
        for reason, change in (('machine_not_set', lambda path: path.unlink()),
                               ('machine_setting_unreadable', lambda path: path.write_text('{"machine": '))):
            path = self.write({'machine': self.machine()})
            launcher = self.launcher()
            self.assertEqual('cocolo', launcher.runtime.machine)  # the service started with a machine set
            self.prepared(launcher)
            change(path)
            before = len(self.fake.raw_calls)
            with self.assertRaises(container_launch.ContainerLaunchRefused) as caught:
                self.start(launcher)
            self.assertEqual(reason, caught.exception.reason)
            self.assertEqual(before, len(self.fake.raw_calls))  # zero podman calls
            self.assertEqual({}, self.fake.containers)
            for entry in self.launch_journal.entries():
                self.launch_journal._path(entry['token']).unlink()

    @requirements('S19b-2c')
    def test_a_machine_set_after_the_service_started_is_used_without_a_restart(self):
        launcher = self.launcher()
        self.assertEqual('machine_not_set', launcher.runtime.unavailable.reason)  # setup stores it later
        self.write({'machine': self.machine()})
        token = self.prepared(launcher)
        self.assertEqual('cocolo', self.launch_journal.entry(token)['machine'])
        self.fresh_preparation(launcher)
        started = self.start(launcher)
        self.assertEqual('cocolo', started.machine)
        self.assertEqual('started', self.launch_journal.entry(token)['state'])
        self.assertEqual('cocolo', self.launch_journal.entry(token)['machine'])
        self.assertEqual({'cocolo'}, self.machines_used(self.fake.raw_calls))

    @requirements('S19b-2c', 'G4C-1')
    def test_new_machine_still_refuses_an_unregistered_workspace(self):
        launcher = self.launcher()
        self.write({'machine': self.machine()})
        token = self.prepared(launcher)
        before = len(self.fake.raw_calls)
        with self.assertRaisesRegex(codex_preparation.PreparationError, 'preparation_not_authorized'):
            self.start(launcher)
        self.assertEqual(before, len(self.fake.raw_calls))
        self.assertEqual({}, self.fake.containers)
        self.assertEqual('cocolo', self.launch_journal.entry(token)['machine'])
        self.assertEqual('intent', self.launch_journal.entry(token)['state'])

    @requirements('S19b-2c', 'G4C-1')
    def test_ordinary_launch_accepts_unregistered_shared_workspace(self):
        self.write({'machine': self.machine()})
        launcher = container_launch.launcher_for('cocolo-test-project', self.launch_journal,
            self.config, runtime_options=self.options)
        self.addCleanup(launcher.close)
        self.workspace = self.root / 'bridge-inputs' / 'ordinary'
        self.workspace.mkdir(parents=True, mode=0o700)
        token = self.prepared(launcher)
        started = self.start(launcher)
        self.assertEqual({}, launcher._preparations)
        self.assertIsNone(codex_preparation.preparation_at(os.path.realpath(self.workspace)))
        self.assertEqual('cocolo', started.machine)
        self.assertEqual('cocolo', self.launch_journal.entry(token)['machine'])
        self.assertEqual('started', self.launch_journal.entry(token)['state'])
        self.assertEqual({'cocolo'}, self.machines_used(self.fake.raw_calls))

    @requirements('S19b-2c', 'G4C-1', 'G4C-2')
    def test_fresh_preparation_moves_machine_but_old_exports_and_children_do_not(self):
        self.write({'machine': self.machine()})
        launcher = self.launcher()
        self.prepared(launcher)
        old_export = self.workspace
        old = self.start(launcher)
        self.write({'machine': self.machine(name='cocolo-b')})
        second_bridge = 'brg_' + 'e'*32
        # MachineFake otherwise deliberately exposes process files only on cocolo.
        # This second available machine has fake child/monitor facts too.
        ssh_files = self.fake._ssh_files
        self.enterContext(mock.patch.object(self.fake, '_ssh_files', side_effect=lambda name, script:
            ssh_files('cocolo' if name == 'cocolo-b' else name, script)))
        self.prepared(launcher, second_bridge)
        before = len(self.fake.raw_calls)
        with self.assertRaises(codex_preparation.PreparationError):
            self.start(launcher, second_bridge)
        self.assertEqual(before, len(self.fake.raw_calls))
        self.fresh_preparation(launcher)
        self.assertNotEqual(old_export, self.workspace)
        new = self.start(launcher, second_bridge)
        self.assertEqual('cocolo-b', new.machine)
        for child, machine in ((old, 'cocolo'), (new, 'cocolo-b')):
            before = len(self.fake.raw_calls)
            self.assertTrue(launcher.stop(child, now=True))
            self.assertEqual({machine}, self.machines_used(self.fake.raw_calls[before:]))

    @requirements('S19b-2c')
    def test_a_setting_changed_between_intent_and_start_refuses_before_podman(self):
        self.write({'machine': self.machine()})
        launcher = self.launcher()
        self.prepared(launcher)
        self.write({'machine': self.machine(name='cocolo-b')})
        before = len(self.fake.raw_calls)
        with self.assertRaises(container_launch.ContainerLaunchRefused) as caught:
            self.start(launcher)
        self.assertEqual('machine_changed', caught.exception.reason)
        self.assertEqual(before, len(self.fake.raw_calls))

    @requirements('S19b-2c')
    def test_a_container_started_on_one_machine_is_stopped_there_after_the_setting_changes(self):
        self.write({'machine': self.machine()})
        launcher = self.launcher()
        token = self.prepared(launcher)
        started = self.start(launcher)
        self.write({'machine': self.machine(name='cocolo-b')})
        before = len(self.fake.raw_calls)
        self.assertTrue(launcher.stop(started, 'run_ended'))
        self.assertEqual({'cocolo'}, self.machines_used(self.fake.raw_calls[before:]))
        self.assertEqual('gone', self.launch_journal.entry(token)['state'])

    @requirements('S19b-2c')
    def test_after_a_restart_the_recorded_machine_is_stopped_even_with_the_setting_removed(self):
        self.write({'machine': self.machine()})
        launcher = self.launcher()
        token = self.prepared(launcher)
        self.start(launcher)
        (self.state / user_settings.FILENAME).unlink()
        entry = self.launch_journal.entry(token)
        later = self.launcher()  # the restarted service: no machine set now
        self.assertEqual('machine_not_set', later.runtime.unavailable.reason)
        started = container_launch.StartedContainer(token, entry['container_name'], entry['container_id'],
                                                    entry['cgroup_path'] or '', machine=entry['machine'])
        before = len(self.fake.raw_calls)
        self.assertTrue(later.stop(started, 'service_lost'))
        self.assertEqual({'cocolo'}, self.machines_used(self.fake.raw_calls[before:]))
        self.assertTrue(self.fake.raw_calls[before:])
        # An entry with no machine on a Mac is never asked of the default machine.
        unbound = container_launch.StartedContainer('lnc_' + '9' * 32, 'cocolo-run-x', '', '', machine=None)
        before = len(self.fake.raw_calls)
        self.assertFalse(later.stop(unbound, 'service_lost'))
        self.assertEqual(before, len(self.fake.raw_calls))

    @requirements('S19b-2c')
    def test_the_watchdog_of_a_started_container_keeps_its_machine(self):
        podman = self.tmp / 'podman'
        podman.write_text('#!/bin/sh\nexit 99\n')
        podman.chmod(0o755)
        pin_engine(self, podman)
        self.write({'machine': self.machine()})
        self.options['runner'] = cr.SubprocessPodman(str(podman))
        launcher = self.launcher()
        started = container_launch.StartedContainer('lnc_' + '1' * 32, 'cocolo-run-' + '2' * 32, '3' * 64, '/x',
                                                    machine='cocolo')
        self.write({'machine': self.machine(name='cocolo-b')})
        self.assertEqual('cocolo', json.loads(launcher.watchdog_config(started)['argument'])['machine'])

    @requirements('S19b-2c')
    def test_the_launch_record_keeps_a_valid_machine_only(self):
        from codex_agents import launch_journal
        self.write({'machine': self.machine()})
        token = self.prepared(self.launcher())
        entry = self.launch_journal.entry(token)
        self.assertIsNotNone(launch_journal.checked_entry(dict(entry)))
        without = {key: value for key, value in entry.items() if key != 'machine'}
        self.assertIsNotNone(launch_journal.checked_entry(without))  # an entry written before S19b
        for bad in ('podman-machine-default', None, 5, 'Cocolo'):
            self.assertIsNone(launch_journal.checked_entry({**entry, 'machine': bad}), bad)


class RecoveryCase(MachineLaunchCase):
    """A ContainerRecovery over the launcher's journal; the account's answers are stand-ins."""

    def prepared(self, launcher, bridge=None):
        from tests.test_container_recovery import complete_recovery_intent
        from tests.test_container_launch_journal import deadline_ms
        token = complete_recovery_intent(launcher)
        self.launch_journal.admitted(token, bridge or self.bridge, deadline_ms())
        return token

    def recovery(self, launcher):
        from codex_agents.container_recovery import ContainerRecovery
        self.settled = []
        return ContainerRecovery(launcher, self.launch_journal, fence=mock.Mock(side_effect=AssertionError),
                                 settle=lambda entry: self.settled.append(entry['token']) or {'state': 'settled'},
                                 remove_workspace=lambda path: True, clock=self.clock.monotonic)

    def started_on_a(self):
        self.write({'machine': self.machine()})
        launcher = self.launcher()
        token = self.prepared(launcher)
        self.start(launcher)
        return launcher, token

    def podman_report(self):
        from codex_agents import launch_journal
        return launch_journal.container_holds(self.journal_folder)['recovery']


class RecoveryIsolationTests(RecoveryCase):
    """S19b-2d (round 3, confirm review HIGH): recovery lists each machine on its own; one that cannot be listed
    never holds up a machine that can."""

    @requirements('S19b-2d')
    def test_a_container_on_a_recovers_while_the_current_machine_b_is_unreachable(self):
        launcher, token = self.started_on_a()
        self.write({'machine': self.machine(name='cocolo-b')})
        self.fake.down = {'cocolo-b'}
        recovery = self.recovery(launcher)
        settled = recovery.recover(self.launch_journal.entries())
        self.assertEqual({token: 'settled'}, settled)
        self.assertEqual('settled', self.launch_journal.entry(token)['state'])
        self.assertEqual([token], self.settled)
        self.assertEqual('unavailable', self.podman_report()['podman'])  # B is reported, on its own
        # B backs off on its own (no call while it waits); once it answers, its orphan sweep runs and all is ok.
        calls = len(self.fake.raw_calls)
        recovery.recover(self.launch_journal.entries())
        self.assertEqual(calls, len(self.fake.raw_calls))
        self.fake.down = set()
        self.clock.now += container_launch.STOP_RETRY_MAX_SECONDS
        recovery.recover([], orphans=True)
        self.assertIn(('--connection', 'cocolo-b', 'ps'), [call[:3] for call in self.fake.raw_calls[calls:]])
        self.assertEqual('ok', self.podman_report()['podman'])

    @requirements('S19b-2d')
    def test_a_legacy_record_with_no_machine_is_held_and_never_blocks_machine_a(self):
        launcher, token = self.started_on_a()
        legacy = self.prepared(launcher)
        entry = self.launch_journal.entry(legacy)
        unbound = {key: value for key, value in entry.items() if key != 'machine'}
        self.launch_journal._write(legacy, {**unbound, 'state': 'started', 'container_id': 'f' * 64,
                                            'cgroup_path': '/legacy'})
        self.assertNotIn('machine', self.launch_journal.entry(legacy))
        before = len(self.fake.raw_calls)
        settled = self.recovery(launcher).recover(self.launch_journal.entries())
        self.assertEqual({token: 'settled'}, settled)
        self.assertEqual('started', self.launch_journal.entry(legacy)['state'])  # held, not settled
        report = self.podman_report()
        self.assertEqual('unavailable', report['podman'])
        self.assertIn('recorded with no machine', report['detail'])
        calls = self.fake.raw_calls[before:]
        self.assertTrue(calls)
        self.assertNotIn(None, self.machines_used(calls))  # nothing asked of the default machine
        self.assertEqual({'cocolo'}, self.machines_used(calls))


class RecoveryFaultTests(RecoveryCase):
    """S19b-2e (round 4, confirm review r3 HIGH): a malformed listing or a program error on one machine is that
    machine's recorded refusal and back-off; every other machine is recovered in the same pass."""

    def started_on_b_then_a(self):
        self.write({'machine': self.machine()})
        launcher = self.launcher()
        on_b = self.prepared(launcher)
        self.start(launcher)
        on_a = self.prepared(launcher, 'brg_' + 'd' * 32)
        self.start(launcher, 'brg_' + 'd' * 32)
        # The first run's record names machine B (the fake serves cgroup reads for one machine only).
        self.launch_journal._write(on_b, {**self.launch_journal.entry(on_b), 'machine': 'cocolo-b'})
        entries = sorted(self.launch_journal.entries(), key=lambda entry: entry['token'] != on_b)  # B first
        self.assertEqual(['cocolo-b', 'cocolo'], [entry['machine'] for entry in entries])
        return launcher, on_b, on_a, entries

    def assert_a_recovered_and_b_held(self, recovery, on_b, on_a, settled, words):
        self.assertEqual({on_a: 'settled'}, settled)
        self.assertEqual('settled', self.launch_journal.entry(on_a)['state'])
        self.assertEqual('started', self.launch_journal.entry(on_b)['state'])
        report = self.podman_report()
        self.assertEqual('unavailable', report['podman'])
        self.assertIn(words, report['detail'])
        self.assertIn('cocolo-b', recovery._machine_later)  # B backed off on its own
        calls = len(self.fake.raw_calls)
        recovery.recover(self.launch_journal.entries())  # B waits for its back-off: no call
        self.assertEqual(calls, len(self.fake.raw_calls))

    @requirements('S19b-2e')
    def test_the_reviewers_malformed_listing_on_b_first_never_blocks_a(self):
        launcher, on_b, on_a, entries = self.started_on_b_then_a()
        self.fake.malformed['cocolo-b'] = json.dumps(
            [{'Labels': {'cocolo.project': 'cocolo-test-project', 'cocolo.run': []}}])
        recovery = self.recovery(launcher)
        settled = recovery.recover(entries)
        self.assert_a_recovered_and_b_held(recovery, on_b, on_a, settled, 'not readable')

    @requirements('S19b-2e')
    def test_other_malformed_listings_are_that_machines_refusal(self):
        shapes = (['row'], [{'Labels': None}], [{'Labels': {'cocolo.project': 5}}],
                  [{'Labels': {'cocolo.project': 'cocolo-test-project', 'cocolo.run': {'a': 1}}}],
                  [{'Labels': {'cocolo.project': 'cocolo-test-project', 'cocolo.run': 'lnc_x'}, 'Names': [3]}],
                  [{'Labels': {'cocolo.project': 'cocolo-test-project'}, 'Id': 7}], {'Labels': {}})
        for shape in shapes:
            listing = cr._listing(lambda args, timeout: cr.PodmanResult(0, json.dumps(shape), ''), 'x=y', 5)
            self.assertIsInstance(listing, cr.Refusal, shape)
            self.assertEqual('podman_failed', listing.reason)
        good = [{'Labels': {'cocolo.project': 'p', 'cocolo.run': 'r'}, 'Names': ['n'], 'Id': 'abc'}, {'Labels': {}}]
        self.assertEqual(good, cr._listing(lambda args, timeout: cr.PodmanResult(0, json.dumps(good), ''), 'x=y', 5))
        launcher, on_b, on_a, entries = self.started_on_b_then_a()
        self.fake.malformed['cocolo-b'] = json.dumps(
            [{'Labels': {'cocolo.project': 'cocolo-test-project', 'cocolo.run': 'lnc_x'}, 'Names': [3]}])
        recovery = self.recovery(launcher)
        self.assert_a_recovered_and_b_held(recovery, on_b, on_a, recovery.recover(entries), 'not readable')

    @requirements('S19b-2e')
    def test_a_program_error_while_recovering_b_holds_only_b_and_names_its_type(self):
        launcher, on_b, on_a, entries = self.started_on_b_then_a()
        recovery = self.recovery(launcher)
        real = recovery._recover_one

        def recover_one(entry, listed):
            if entry['token'] == on_b:
                raise RuntimeError('injected')
            return real(entry, listed)
        recovery._recover_one = recover_one
        settled = recovery.recover(entries)
        self.assert_a_recovered_and_b_held(recovery, on_b, on_a, settled, 'RuntimeError')
        self.assertIn('program error', self.podman_report()['detail'])
        self.assertNotIn('injected', self.podman_report()['detail'])  # the type only, never the message

    @requirements('S19b-2e')
    def test_a_program_error_in_bs_listing_holds_only_b(self):
        launcher, on_b, on_a, entries = self.started_on_b_then_a()
        recovery = self.recovery(launcher)
        real = recovery._runtime_on

        def runtime_on(machine):
            if machine == 'cocolo-b':
                raise KeyError('injected')
            return real(machine)
        recovery._runtime_on = runtime_on
        self.assert_a_recovered_and_b_held(recovery, on_b, on_a, recovery.recover(entries), 'KeyError')


class InitPlanTests(StateCase):
    @requirements('S19b-5')
    def test_the_plan_shares_only_the_root_and_never_moves_the_default_connection(self):
        spec = cr.MachineSpec(name='cocolo', workspace_root=str(self.root), memory_mib=4096, cpus=2, disk_gib=30,
                              workspace_base=str(self.base))
        plan = cr.machine_init_args(spec)
        self.assertEqual(1, plan.count('--volume'))
        self.assertFalse([value for value in plan if value in ('-v',) or value.startswith('--volume=')])
        self.assertEqual(f'{self.root}:{self.root}', plan[plan.index('--volume') + 1])
        self.assertIn('--update-connection=false', plan)
        self.assertNotIn('--now', plan)
        self.assertEqual('cocolo', plan[-1])
        self.assertFalse([value for value in plan if 'etc/containers' in value or '.config' in value])


if __name__ == '__main__':
    unittest.main()
