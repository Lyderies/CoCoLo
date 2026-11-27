"""S19 (C-VM, M3-32): CoCoLo's own podman machine on a Mac: its plan, its checks, and the launch refusal.

Every test uses a fake of the podman client (`MachineFake`); no real podman machine is created, started, changed
or removed, and none is read.
"""
from __future__ import annotations

import json
import unittest

import tests.support  # noqa: F401
from tests.test_container_runtime import FakeHostFiles, FakePodman, RuntimeCase
from codex_agents import container_runtime as cr
from test_framework import requirements

ROOT_DIR = '/mnt/cocolo-workspaces'
MIB = 1024 * 1024
GIB = 1024 ** 3
FORBIDDEN_VERBS = ('init', 'rm', 'stop', 'reset', 'set')


class MachineFake(FakePodman):
    """The `podman machine ...` commands a CoCoLo check may issue, over a table of machines."""

    def __init__(self, host=None):
        super().__init__(host or FakeHostFiles())
        self.machines = {}
        self.start_fails = False
        self.machine_fails_to_start = False
        self.disk = (100 * GIB, 10 * GIB)  # (total, free) of the VM's disk
        self.disk_unreadable = False

    def add_machine(self, name='cocolo', *, state='running', memory=4096, cpus=2, disk=30, shares=(ROOT_DIR,)):
        self.machines[name] = {'State': state, 'Memory': memory, 'CPUs': cpus, 'DiskSize': disk, 'shares': list(shares)}
        self._sync_mounts(name)

    def _sync_mounts(self, name):
        info = self.machines[name]
        lines = ['overlay / overlay rw 0 0', 'tmpfs /run tmpfs rw 0 0']
        lines += [f'a{index} {path} virtiofs rw,relatime 0 0' for index, path in enumerate(info['shares'])]
        self.host.files['/proc/mounts'] = '\n'.join(lines) + '\n'

    def machine_calls(self):
        return [call for call in self.calls if call[0] == 'machine']

    def verbs(self):
        return {call[1] for call in self.machine_calls()}

    def __call__(self, args, timeout):
        args = tuple(args)
        if args[0] != 'machine':
            return super().__call__(args, timeout)
        self.calls.append(args)
        if self.missing:
            raise FileNotFoundError('podman')
        if self.unreachable:
            return cr.PodmanResult(125, '', 'Cannot connect to Podman. Error: unable to connect to Podman socket')
        verb, name = args[1], args[2] if len(args) > 2 else ''
        if verb == 'inspect':
            info = self.machines.get(name)
            if info is None:
                return cr.PodmanResult(125, '[]\n', f'Error: {name}: VM does not exist')
            if name == 'cocolo-guard':
                raise AssertionError('a machine that is not CoCoLo\'s was inspected')
            return cr.PodmanResult(0, json.dumps([{'Name': name, 'State': info['State'], 'Resources': {
                'CPUs': info['CPUs'], 'DiskSize': info['DiskSize'], 'Memory': info['Memory'], 'USBs': []}}]), '')
        if verb == 'start':
            info = self.machines.get(name)
            if info is None or self.machine_fails_to_start:
                return cr.PodmanResult(125, '', 'Error: cannot start: another machine is already running')
            info['State'] = 'running'
            return cr.PodmanResult(0, f'Machine "{name}" started successfully\n', '')
        if verb == 'ssh':
            script = args[3]
            if script.startswith('df '):
                if self.disk_unreadable:
                    return cr.PodmanResult(255, '', 'ssh: connect to host failed')
                total, free = self.disk
                return cr.PodmanResult(0, 'Filesystem 1-blocks Used Available Capacity Mounted on\n'
                                          f'/dev/vda4 {total} {total - free} {free} 10% /var\n', '')
            return cr.PodmanResult(0, self.host.files.get('/proc/mounts', ''), '')
        return cr.PodmanResult(125, '', 'Error: unknown machine command ' + verb)


def spec(**changes):
    values = dict(name='cocolo', workspace_root=ROOT_DIR, memory_mib=4096, cpus=2, disk_gib=30)
    values.update(changes)
    return cr.MachineSpec(**values)


class MachineInitTests(unittest.TestCase):
    __why_not_scenario__ = 'A fake podman client; no real machine.'

    @requirements('S19-1')
    def test_the_plan_mounts_exactly_the_workspace_root(self):
        plan = cr.machine_init_args(spec())
        self.assertNotIsInstance(plan, cr.Refusal)
        volumes = [plan[i + 1] for i, value in enumerate(plan) if value == '--volume']
        self.assertEqual([f'{ROOT_DIR}:{ROOT_DIR}'], volumes)
        self.assertEqual(['machine', 'init'], list(plan[:2]))
        self.assertEqual('cocolo', plan[-1])

    @requirements('S19-1')
    def test_a_root_that_is_the_home_or_unsafe_is_refused(self):
        for bad in ('/', '/Users', 'relative/path', ROOT_DIR + '/../..', ''):
            result = cr.machine_init_args(spec(workspace_root=bad))
            self.assertIsInstance(result, cr.Refusal, bad)
            self.assertEqual('machine_spec', result.reason, bad)

    @requirements('S19-2')
    def test_the_plan_carries_the_memory_as_set(self):
        plan = cr.machine_init_args(spec(memory_mib=6144, cpus=3, disk_gib=40))
        pairs = {plan[i]: plan[i + 1] for i, value in enumerate(plan) if value.startswith('--') and i + 1 < len(plan)}
        self.assertEqual('6144', pairs['--memory'])
        self.assertEqual('3', pairs['--cpus'])
        self.assertEqual('40', pairs['--disk-size'])

    @requirements('S19-3')
    def test_the_default_machine_and_other_names_are_refused(self):
        for name in ('podman-machine-default', 'default', 'mine', 'Cocolo', 'cocolo ', 'cocolo/../x', ''):
            result = cr.machine_init_args(spec(name=name))
            self.assertIsInstance(result, cr.Refusal, name)
            self.assertEqual('machine_not_cocolo', result.reason, name)
            self.assertIn('own machine', result.message)
        self.assertNotIsInstance(cr.machine_init_args(spec(name='cocolo-two')), cr.Refusal)

    @requirements('S19-4')
    def test_a_size_below_the_minimum_is_refused_with_a_plain_reason(self):
        cases = {'memory': dict(memory_mib=cr.MIN_MACHINE_MEMORY_MIB - 1), 'CPUs': dict(cpus=cr.MIN_MACHINE_CPUS - 1),
                 'disk': dict(disk_gib=cr.MIN_MACHINE_DISK_GIB - 1)}
        for word, change in cases.items():
            result = cr.machine_init_args(spec(**change))
            self.assertIsInstance(result, cr.Refusal, word)
            self.assertEqual('machine_below_minimum', result.reason)
            self.assertIn(word, result.message)
            self.assertNotIn('Traceback', result.message)
        floor = dict(memory_mib=cr.MIN_MACHINE_MEMORY_MIB, cpus=cr.MIN_MACHINE_CPUS, disk_gib=cr.MIN_MACHINE_DISK_GIB)
        self.assertNotIsInstance(cr.machine_init_args(spec(**floor)), cr.Refusal)

    @requirements('S19-4')
    def test_the_minimum_is_the_smallest_working_tier(self):
        self.assertEqual((3072, 2, 20), (cr.MIN_MACHINE_MEMORY_MIB, cr.MIN_MACHINE_CPUS, cr.MIN_MACHINE_DISK_GIB))


class MachineCheckTests(RuntimeCase):
    __why_not_scenario__ = 'A fake podman client; no real machine.'

    def setUp(self):
        super().setUp()
        self.podman = MachineFake(self.host)
        self.podman.add_machine()
        self.machine = spec()

    def machine_runtime(self, **changes):
        return cr.ContainerRuntime(self.project, runner=self.podman, host_files=self.host,
                                   monotonic=self.clock.monotonic, sleep=self.clock.sleep,
                                   machine_spec=changes.get('machine_spec', self.machine))

    def inspect(self):
        return cr.inspect_machine(self.podman, self.machine, self.host)

    @requirements('S19-1')
    def test_a_machine_with_exactly_the_root_mounted_is_accepted(self):
        state = self.inspect()
        self.assertNotIsInstance(state, cr.Refusal)
        self.assertTrue(state.running)
        self.assertEqual((ROOT_DIR,), state.shares)
        self.assertIsNone(cr.machine_refusal(self.machine, state))

    @requirements('S19-1')
    def test_an_extra_or_missing_share_refuses_runs_and_creates_no_container(self):
        for shares in ((ROOT_DIR, '/mnt/owner-home'), ('/mnt/owner-home',), (), (ROOT_DIR, '/private')):
            self.podman.machines['cocolo']['shares'] = list(shares)
            self.podman._sync_mounts('cocolo')
            result = self.launch(runtime=self.machine_runtime())
            self.assert_refused(result, 'machine_mounts')
            self.assertEqual({}, self.podman.containers)
            self.assertEqual([], self.recorded)
            self.assertIn('mounts', result.message)

    @requirements('S19-2')
    def test_a_machine_with_another_memory_size_refuses_runs(self):
        self.podman.machines['cocolo']['Memory'] = 8192
        result = self.launch(runtime=self.machine_runtime())
        self.assert_refused(result, 'machine_memory')
        self.assertEqual({}, self.podman.containers)
        self.assertIn('4096', result.message)
        self.assertIn('8192', result.message)

    @requirements('S19-2')
    def test_a_machine_that_is_as_set_lets_the_launch_go_on(self):
        result = self.launch(runtime=self.machine_runtime())
        self.assertTrue(result.ok, result)
        self.assertIn('inspect', self.podman.verbs())
        self.assertLessEqual(self.podman.verbs(), {'inspect', 'ssh'})

    @requirements('S19-3')
    def test_a_launch_against_the_default_machine_is_refused_before_anything_is_read(self):
        self.podman.add_machine('podman-machine-default')
        runtime = self.machine_runtime(machine_spec=spec(name='podman-machine-default'))
        self.assert_refused(self.launch(runtime=runtime), 'machine_not_cocolo')
        self.assertEqual([], self.podman.machine_calls())
        self.assertEqual({}, self.podman.containers)

    @requirements('S19-3')
    def test_inspect_never_trusts_a_machine_answer_for_another_name(self):
        original = self.podman.__call__

        def other(args, timeout):
            result = original(args, timeout)
            if args[:2] == ['machine', 'inspect']:
                return cr.PodmanResult(0, result.stdout.replace('"cocolo"', '"podman-machine-default"'), '')
            return result
        refusal = cr.inspect_machine(other, self.machine, self.host)
        self.assertIsInstance(refusal, cr.Refusal)
        self.assertEqual('machine_not_cocolo', refusal.reason)

    @requirements('S19-4')
    def test_an_existing_machine_below_the_minimum_refuses_runs(self):
        for key, value, word in (('Memory', 2048, 'memory'), ('CPUs', 1, 'CPUs'), ('DiskSize', 10, 'disk')):
            self.podman.add_machine(**{{'Memory': 'memory', 'CPUs': 'cpus', 'DiskSize': 'disk'}[key]: value})
            result = cr.machine_refusal(self.machine, self.inspect())
            self.assertEqual('machine_below_minimum', result.reason, word)
            self.assertIn(word, result.message)

    @requirements('S19-8')
    def test_a_missing_machine_and_a_stopped_machine_are_plain_refusals(self):
        del self.podman.machines['cocolo']
        missing = self.inspect()
        self.assertIsInstance(missing, cr.Refusal)
        self.assertEqual('machine_missing', missing.reason)
        self.assertIn('setup', missing.message)
        self.podman.add_machine(state='stopped')
        state = self.inspect()
        self.assertFalse(state.running)
        self.assertIsNone(state.shares)  # a stopped machine's shares cannot be read
        self.assertEqual('machine_stopped', cr.machine_refusal(self.machine, state).reason)

    @requirements('S19-8')
    def test_podman_not_answering_is_a_refusal_not_an_exception(self):
        self.podman.unreachable = True
        self.assertIsInstance(self.inspect(), cr.Refusal)
        self.podman.unreachable = False
        self.podman.missing = True
        self.assertEqual('podman_missing', self.inspect().reason)

    @requirements('S19-9')
    def test_no_destructive_machine_command_is_ever_issued(self):
        self.launch(runtime=self.machine_runtime())
        self.podman.machines['cocolo']['shares'] = ['/x']
        self.podman._sync_mounts('cocolo')
        self.launch(runtime=self.machine_runtime())
        self.assertFalse(self.podman.verbs() & set(FORBIDDEN_VERBS), self.podman.machine_calls())

    @requirements('S19-10')
    def test_the_vm_disk_probe_reads_total_used_and_free(self):
        total, used, free = cr.machine_disk_usage(self.podman, 'cocolo')
        self.assertEqual((100 * GIB, 90 * GIB, 10 * GIB), (total, used, free))
        self.podman.disk_unreadable = True
        with self.assertRaises(OSError):
            cr.machine_disk_usage(self.podman, 'cocolo')
        with self.assertRaises(OSError):
            cr.machine_disk_usage(self.podman, 'podman-machine-default')


if __name__ == '__main__':
    unittest.main()
