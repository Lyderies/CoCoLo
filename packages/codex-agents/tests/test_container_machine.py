"""S19 (C-VM, M3-32): CoCoLo's own podman machine on a Mac: its plan, its checks, and the launch refusal.

Every test uses a fake of the podman client (`MachineFake`); no real podman machine is created, started, changed
or removed, and none is read.
"""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import shlex
import sys
import tempfile
import time
import unittest
from unittest import mock
from tests.helper_pins import pin_engine

import tests.support  # noqa: F401
from tests.support import SHORT_TMP
from tests.test_container_runtime import FakeHostFiles, FakePodman, RuntimeCase
from codex_agents import container_launch, health_containers, process_tree, run_network
from codex_agents import container_runtime as cr
from test_framework import requirements

BASE_DIR = '/mnt'  # the workspace base (S19-1a); /mnt does not exist on a Mac, so nothing resolves
ROOT_DIR = '/mnt/cocolo-workspaces'
MIB = 1024 * 1024
GIB = 1024 ** 3
FORBIDDEN_VERBS = ('init', 'rm', 'stop', 'reset', 'set')


# Podman 6.1 shapes (S19-1c): `podman machine inspect` (read only on a real 6.1.0 client; paths replaced) and a
# Fedora CoreOS machine's /proc/mounts, whose virtiofs share is named by podman's tag of the host folder.
OWNER_HOME = '/Users/example'
FCOS_MOUNTS = (
    '/dev/vda4 /sysroot xfs ro,seclabel,relatime,attr2,inode64,logbufs=8,logbsize=32k,prjquota 0 0',
    'composefs / overlay ro,seclabel,relatime,lowerdir+=/run/ostree/.private/cfsroot-lower,redirect_dir=on 0 0',
    'devtmpfs /dev devtmpfs rw,seclabel,nosuid,size=4096k,nr_inodes=1048576,mode=755 0 0',
    'tmpfs /dev/shm tmpfs rw,seclabel,nosuid,nodev,inode64 0 0',
    'devpts /dev/pts devpts rw,seclabel,nosuid,noexec,relatime,gid=5,mode=620,ptmxmode=000 0 0',
    'sysfs /sys sysfs rw,seclabel,nosuid,nodev,noexec,relatime 0 0',
    'securityfs /sys/kernel/security securityfs rw,nosuid,nodev,noexec,relatime 0 0',
    'cgroup2 /sys/fs/cgroup cgroup2 rw,seclabel,nosuid,nodev,noexec,relatime,nsdelegate,memory_recursiveprot 0 0',
    'pstore /sys/fs/pstore pstore rw,seclabel,nosuid,nodev,noexec,relatime 0 0',
    'bpf /sys/fs/bpf bpf rw,nosuid,nodev,noexec,relatime,mode=700 0 0',
    'proc /proc proc rw,nosuid,nodev,noexec,relatime 0 0',
    'tmpfs /run tmpfs rw,seclabel,nosuid,nodev,size=1597440k,nr_inodes=819200,mode=755,inode64 0 0',
    'selinuxfs /sys/fs/selinux selinuxfs rw,nosuid,noexec,relatime 0 0',
    '/dev/vda4 /etc xfs rw,seclabel,relatime,attr2,inode64,logbufs=8,logbsize=32k,prjquota 0 0',
    '/dev/vda4 /var xfs rw,seclabel,relatime,attr2,inode64,logbufs=8,logbsize=32k,prjquota 0 0',
    'systemd-1 /proc/sys/fs/binfmt_misc autofs rw,relatime,fd=36,pgrp=1,timeout=0,minproto=5,maxproto=5 0 0',
    'mqueue /dev/mqueue mqueue rw,seclabel,nosuid,nodev,noexec,relatime 0 0',
    'hugetlbfs /dev/hugepages hugetlbfs rw,seclabel,nosuid,nodev,relatime,pagesize=2M 0 0',
    'debugfs /sys/kernel/debug debugfs rw,seclabel,nosuid,nodev,noexec,relatime 0 0',
    'tracefs /sys/kernel/tracing tracefs rw,seclabel,nosuid,nodev,noexec,relatime 0 0',
    'fusectl /sys/fs/fuse/connections fusectl rw,nosuid,nodev,noexec,relatime 0 0',
    'configfs /sys/kernel/config configfs rw,nosuid,nodev,noexec,relatime 0 0',
    'tmpfs /tmp tmpfs rw,seclabel,nosuid,nodev,size=4096000k,nr_inodes=1048576,inode64 0 0',
    '/dev/vda3 /boot ext4 ro,seclabel,nosuid,nodev,relatime 0 0',
    '/dev/vda2 /boot/efi vfat ro,relatime,fmask=0077,dmask=0077,codepage=437,iocharset=ascii,errors=remount-ro 0 0',
    'tmpfs /run/user/501 tmpfs rw,seclabel,nosuid,nodev,relatime,size=798720k,nr_inodes=199680,mode=700,uid=501 0 0',
)


def podman_tag(host_path):
    """podman 6's virtiofs tag for a host folder (seen on a real 6.1 machine: /Users -> a2a0ee2c7174...)."""
    return hashlib.sha256(host_path.encode()).hexdigest()[:36]


def share_line(host, target=None, fstype='virtiofs'):
    escaped = (target or host).replace(' ', '\\040')
    return f'{podman_tag(host)} {escaped} {fstype} rw,relatime 0 0'


class MachineFake(FakePodman):
    """The `podman machine ...` commands a CoCoLo check may issue, over a table of machines; container commands
    as FakePodman. `raw_calls` keeps every argv as given (with a `--connection` prefix); `calls` has it removed."""

    def __init__(self, host=None):
        super().__init__(host or FakeHostFiles())
        self.machines = {}
        self.start_fails = False
        self.machine_fails_to_start = False
        self.disk = (100 * GIB, 10 * GIB)  # (total, free) of the VM's disk
        self.disk_unreadable = False
        self.raw_calls = []
        self.default_name = 'podman-machine-default'
        self.add_machine(self.default_name, memory=8192, cpus=6, disk=100, shares=('/Users', '/private', '/var/folders'))
        self.machines[self.default_name]['listed'] = False  # the owner's machine: present, not in a test's tables

    def add_machine(self, name='cocolo', *, state='running', memory=4096, cpus=2, disk=30, shares=(ROOT_DIR,),
                    extra=()):
        self.machines[name] = {'State': state, 'Memory': memory, 'CPUs': cpus, 'DiskSize': disk,
                               'shares': list(shares), 'extra': list(extra), 'listed': True}
        self._sync_mounts(name)

    def mounts_text(self, name):
        info = self.machines[name]
        lines = list(FCOS_MOUNTS) + [share_line(path) for path in info['shares']] + list(info['extra'])
        return '\n'.join(lines) + '\n'

    def _sync_mounts(self, name):
        info = self.machines[name]
        info['mounts'] = self.mounts_text(name)
        if name == 'cocolo':
            self.host.files['/proc/mounts'] = info['mounts']

    def machine_calls(self):
        return [call for call in self.calls if call[0] == 'machine']

    def verbs(self):
        return {call[1] for call in self.machine_calls()}

    def machine_inspect_json(self, name):
        info = self.machines[name]
        return json.dumps([{
            'ConfigDir': {'Path': f'{OWNER_HOME}/.config/containers/podman/machine/libkrun'},
            'ConnectionInfo': {'PodmanSocket': {'Path': f'/var/folders/xx/T/podman/{name}-api.sock'},
                               'PodmanPipe': None},
            'Created': '2026-11-15T13:06:29.554175+13:00', 'LastUp': '2026-11-20T09:48:23.260831+13:00',
            'Name': name,
            'Resources': {'CPUs': info['CPUs'], 'DiskSize': info['DiskSize'], 'Memory': info['Memory'], 'USBs': []},
            'SSHConfig': {'IdentityPath': f'{OWNER_HOME}/.local/share/containers/podman/machine/machine',
                          'Port': 61870, 'RemoteUsername': 'core'},
            'State': info['State'], 'UserModeNetworking': True, 'Rootful': False, 'Rosetta': False}], indent=5)

    def _ssh_files(self, name, script):
        """What MachineHostFiles' read script prints inside machine `name` (framed records)."""
        head = script[len('for p in '):script.index('; do ')]
        out = []
        for path in shlex.split(head):
            if path == '/proc/mounts':
                content = self.machines[name].get('mounts')
            else:
                content = self.host.files.get(path) if name == 'cocolo' else None
            out.append('\x1e' + path + '\n' + ('\x18' if content is None else content))
        return ''.join(out)

    def __call__(self, args, timeout):
        args = tuple(args)
        self.raw_calls.append(args)
        if args[:1] == ('--connection',):
            args = args[2:]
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
            return cr.PodmanResult(0, self.machine_inspect_json(name) + '\n', '')
        if verb == 'start':
            info = self.machines.get(name)
            if info is None or self.machine_fails_to_start:
                return cr.PodmanResult(125, '', 'Error: cannot start: another machine is already running')
            info['State'] = 'running'
            return cr.PodmanResult(0, f'Machine "{name}" started successfully\n', '')
        if verb == 'ssh':
            # `podman machine ssh [name] command`: with no name it is the DEFAULT machine (podman-machine-ssh(1)).
            target, script = (args[2], args[3]) if len(args) == 4 else (self.default_name, args[2])
            if target not in self.machines or self.machines[target]['State'] != 'running':
                return cr.PodmanResult(125, '', f'Error: vm "{target}" is not running')
            if script == 'date +%s.%N':
                return cr.PodmanResult(0, f'{self.host.time_ms() / 1000:.9f}\n', '')
            if script.startswith('df '):
                if self.disk_unreadable:
                    return cr.PodmanResult(255, '', 'ssh: connect to host failed')
                total, free = self.disk
                return cr.PodmanResult(0, 'Filesystem 1-blocks Used Available Capacity Mounted on\n'
                                          f'/dev/vda4 {total} {total - free} {free} 10% /var\n', '')
            if script.startswith('for p in '):
                return cr.PodmanResult(0, self._ssh_files(target, script), '')
            return cr.PodmanResult(127, '', 'sh: command not found')
        return cr.PodmanResult(125, '', 'Error: unknown machine command ' + verb)


def isolated_share(case):
    """H-N09 B4: a machine launch's mounts must lie in a child role of the share layout, so these launch cases use a
    temporary share strictly inside the case's workspace base and a fresh 0700 run folder under <share>/workspaces/.
    Returns the share; the case's `workspace` is the run folder."""
    share = os.path.join(case.root, 'share')
    os.mkdir(share, 0o700)
    os.mkdir(os.path.join(share, 'workspaces'), 0o700)
    case.workspace = tempfile.mkdtemp(dir=os.path.join(share, 'workspaces'))
    return share


def spec(**changes):
    values = dict(name='cocolo', workspace_root=ROOT_DIR, memory_mib=4096, cpus=2, disk_gib=30,
                  workspace_base=BASE_DIR)
    values.update(changes)
    return cr.MachineSpec(**values)


class StoredMachineResolutionTests(unittest.TestCase):
    __why_not_scenario__ = 'Production stored-setting resolver with fake machine inspect; no engine starts.'

    def setUp(self):
        from codex_agents import user_settings
        self.fake = MachineFake()
        self.setting = user_settings.UserSettings(machine=user_settings.MachineSetting(
            name='cocolo', workspace_root=ROOT_DIR, workspace_base=BASE_DIR,
            memory_mib=4096, cpus=2, disk_gib=30))
        self.enterContext(mock.patch.object(container_launch.user_settings, 'load', return_value=self.setting))
        self.enterContext(mock.patch.object(container_launch, 'SubprocessPodman', return_value=self.fake))

    @requirements('G4A0-AB1')
    def test_darwin_missing_machine_refuses_without_default_or_direct_run(self):
        result = container_launch.machine_for('/state', system='darwin')
        self.assertIsInstance(result, cr.Refusal)
        self.assertEqual('machine_missing', result.reason)
        self.assertIn('does not exist', result.message)
        runtime = container_launch.runtime_for('project', result, runner=self.fake, login_recovery=False)
        with mock.patch.object(cr, 'reviewed_image_problems', return_value=[]):
            self.assertEqual(result, runtime.launch(mock.Mock(image='image'), lambda _: self.fail('container created')))
        self.assertEqual([('machine', 'inspect', 'cocolo')], self.fake.raw_calls)

    @requirements('G4A0-AB1')
    def test_darwin_stopped_machine_refuses_without_default_or_direct_run(self):
        self.fake.add_machine(state='stopped')
        result = container_launch.machine_for('/state', system='darwin')
        self.assertIsInstance(result, cr.Refusal)
        self.assertEqual('machine_stopped', result.reason)
        self.assertIn('not running', result.message)
        runtime = container_launch.runtime_for('project', result, runner=self.fake, login_recovery=False)
        with mock.patch.object(cr, 'reviewed_image_problems', return_value=[]):
            self.assertEqual(result, runtime.launch(mock.Mock(image='image'), lambda _: self.fail('container created')))
        self.assertEqual([('machine', 'inspect', 'cocolo')], self.fake.raw_calls)

    @requirements('G4A0-AB1')
    def test_unreadable_settings_refuse_before_any_machine_command(self):
        from dataclasses import replace
        with mock.patch.object(container_launch.user_settings, 'load',
                               return_value=replace(self.setting, warning='unreadable')):
            result = container_launch.machine_for('/state', system='darwin')
        self.assertIsInstance(result, cr.Refusal)
        self.assertEqual('machine_setting_unreadable', result.reason)
        self.assertIn('could not be read', result.message)
        self.assertEqual([], self.fake.raw_calls)

    @requirements('G4A0-AB1')
    def test_linux_keeps_stored_spec_without_machine_inspection(self):
        self.assertEqual(self.setting.machine.spec(), container_launch.machine_for('/state', system='linux'))
        self.assertEqual([], self.fake.raw_calls)

    @requirements('G4A0-AB1')
    def test_darwin_running_stored_machine_returns_its_spec(self):
        self.fake.add_machine()
        self.assertEqual(self.setting.machine.spec(), container_launch.machine_for('/state', system='darwin'))
        self.assertTrue(self.fake.raw_calls, 'Darwin must inspect the stored machine')
        self.assertEqual(('machine', 'inspect', 'cocolo'), self.fake.raw_calls[0])
        self.assertTrue(all('podman-machine-default' not in call for call in self.fake.raw_calls))

    @requirements('G4A0-AB1')
    def test_missing_podman_with_empty_path_returns_plain_refusal(self):
        with mock.patch.object(container_launch, 'SubprocessPodman', cr.SubprocessPodman), \
                mock.patch.dict(os.environ, {'PATH': ''}), \
                mock.patch.object(cr, 'PODMAN_PATHS', ('/nonexistent/cocolo/podman',)), \
                mock.patch.object(cr, 'run_guarded', side_effect=AssertionError('no engine may run')) as run:
            result = container_launch.machine_for('/state', system='darwin')
            self.assertIsInstance(result, cr.Refusal)
            self.assertEqual('podman_missing', result.reason)
            self.assertIn('podman is not installed', result.message)
            self.assertNotIn('Traceback', result.message)
            runtime = container_launch.runtime_for('project', result, login_recovery=False)
            with mock.patch.object(cr, 'reviewed_image_problems', return_value=[]):
                self.assertEqual(result, runtime.launch(mock.Mock(image='image'),
                                                       lambda _: self.fail('container created')))
            run.assert_not_called()
        self.assertEqual([], self.fake.raw_calls)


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
                                   workspace_base=self.root, state_root=os.path.join(self.root, 'state'),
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
        share = isolated_share(self)
        self.podman.add_machine(shares=(share,))
        self.machine = spec(workspace_root=share, workspace_base=self.root)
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



class MachineBindingTests(RuntimeCase):
    """S19-3a (round 2, review HIGH-2): every operation goes to the checked machine, never the default one."""

    __why_not_scenario__ = 'A fake podman client; no real machine.'

    def setUp(self):
        super().setUp()
        self.podman = MachineFake(self.host)
        self.podman.add_machine()

    def bound(self, **options):
        values = dict(runner=self.podman, monotonic=self.clock.monotonic, sleep=self.clock.sleep, machine_spec=spec(),
                      workspace_base=self.root, state_root=os.path.join(self.root, 'state'))
        values.update(options)
        return cr.ContainerRuntime(self.project, **values)

    def machine_argv(self):
        return [call for call in self.podman.raw_calls if call[:1] == ('machine',)]

    def container_argv(self):
        return [call for call in self.podman.raw_calls if call[:1] != ('machine',)]

    @requirements('S19-3a')
    def test_a_runtime_given_only_the_machine_spec_reads_and_runs_in_the_named_machine(self):
        share = isolated_share(self)
        self.podman.add_machine(shares=(share,))
        result = self.launch(runtime=self.bound(machine_spec=spec(workspace_root=share, workspace_base=self.root)))  # no host_files, no machine: the spec alone binds everything
        self.assertTrue(result.ok, result)
        self.assertIn(('machine', 'inspect', 'cocolo'), self.machine_argv())
        ssh = [call for call in self.machine_argv() if call[1] == 'ssh']
        self.assertTrue(ssh)
        for call in ssh:
            self.assertEqual(4, len(call), call)  # `machine ssh <name> <script>`: never an unnamed ssh
            self.assertEqual(('machine', 'ssh', 'cocolo'), call[:3])
        self.assertTrue(self.container_argv())
        for call in self.container_argv():
            self.assertEqual(('--connection', 'cocolo'), call[:2], call)

    @requirements('S19-3a')
    def test_the_exact_commands_of_a_checked_launch(self):
        share = isolated_share(self)
        self.podman.add_machine(shares=(share,))
        machine = spec(workspace_root=share, workspace_base=self.root)
        self.assertTrue(self.launch(runtime=self.bound(host_files=self.host, machine_spec=machine)).ok)
        self.assertEqual(('machine', 'inspect', 'cocolo'), self.machine_argv()[0])
        reads = [call for call in self.machine_argv() if call[1] == 'ssh']
        self.assertEqual(('machine', 'ssh', 'cocolo'), reads[0][:3])
        self.assertIn("'\\036%s\\n'", reads[0][3])  # MachineHostFiles' framed read of /proc/mounts
        self.assertIn('/proc/mounts', reads[0][3])
        plain = [call[2:] for call in self.container_argv()]
        self.assertEqual([('--connection', 'cocolo', *call) for call in plain], self.container_argv())
        self.assertIn('create', {call[0] for call in plain})

    @requirements('S19-3a')
    def test_inspect_reads_the_shares_only_inside_the_named_machine(self):
        for reader in (None, cr.LocalHostFiles(), cr.MachineHostFiles(self.podman, None),
                       cr.MachineHostFiles(self.podman, 'podman-machine-default')):
            self.podman.raw_calls.clear()
            state = cr.inspect_machine(self.podman, spec(), reader)
            self.assertNotIsInstance(state, cr.Refusal, reader)
            self.assertEqual((ROOT_DIR,), state.shares, reader)
            ssh = [call for call in self.machine_argv() if call[1] == 'ssh']
            self.assertEqual([('machine', 'ssh', 'cocolo')], [call[:3] for call in ssh], reader)

    @requirements('S19-3a')
    def test_a_reader_machine_or_connection_for_another_machine_is_refused_at_construction(self):
        wrong = (dict(machine='podman-machine-default'), dict(host_files=cr.MachineHostFiles(self.podman, None)),
                 dict(host_files=cr.MachineHostFiles(self.podman, 'podman-machine-default')),
                 dict(host_files=cr.LocalHostFiles()),
                 dict(runner=cr.SubprocessPodman('/nonexistent/podman', global_args=('--connection', 'other'))),
                 dict(runner=cr.SubprocessPodman('/nonexistent/podman', global_args=('--connection=other',))),
                 dict(runner=cr.SubprocessPodman('/nonexistent/podman', global_args=('--url', 'unix:///x.sock'))),
                 dict(runner=cr.SubprocessPodman('/nonexistent/podman', global_args=('-c', 'other'))))
        for options in wrong:
            with self.assertRaises(ValueError, msg=options):
                self.bound(**options)
        self.assertEqual([], self.podman.raw_calls)

    @requirements('S19-3a')
    def test_the_attach_and_watchdog_client_carries_the_machines_connection(self):
        engine = pin_engine(self)
        runtime = self.bound(runner=cr.SubprocessPodman(engine, global_args=('--log-level=error',)),
                             host_files=self.host)
        self.assertIsInstance(runtime.runner, cr.SubprocessPodman)
        self.assertEqual(('--log-level=error', '--connection', 'cocolo'), runtime.runner.global_args)
        argv = runtime.attach_arguments('cocolo-run-x')
        self.assertEqual([engine, 'cocolo-run-x', '--log-level=error', '--connection', 'cocolo'],
                         argv[4:])


class ExistingMinimumTests(RuntimeCase):
    """S19-4a (round 2, review MED): an existing machine's refusal names the numeric minimum."""

    __why_not_scenario__ = 'A fake podman client; no real machine.'

    @requirements('S19-4a')
    def test_an_existing_machine_below_the_minimum_names_its_value_and_the_minimum(self):
        podman = MachineFake(self.host)
        cases = (('memory', 2048, f'memory 2048 MiB is below the minimum {cr.MIN_MACHINE_MEMORY_MIB} MiB'),
                 ('cpus', 1, f'CPUs 1 is below the minimum {cr.MIN_MACHINE_CPUS}'),
                 ('disk', 10, f'disk 10 GiB is below the minimum {cr.MIN_MACHINE_DISK_GIB} GiB'))
        for key, value, words in cases:
            podman.add_machine(**{key: value})
            result = cr.machine_refusal(spec(), cr.inspect_machine(podman, spec(), self.host))
            self.assertEqual('machine_below_minimum', result.reason, key)
            self.assertIn(words, result.message)


def case_insensitive(folder):
    """Whether this filesystem treats letter case as the same name (a Mac's default APFS does)."""
    other = folder.swapcase()
    return other != folder and os.path.exists(other) and os.path.samefile(folder, other)


class WorkspaceRootTests(unittest.TestCase):
    """S19-1a (round 2, review HIGH-3): the root is resolved and refused when it is the home, above it, / or outside
    the workspace base. The REAL home is used, as a path, as ~ and through a symlink."""

    __why_not_scenario__ = 'Real folders under a temporary directory; no podman.'

    def setUp(self):
        folder = tempfile.TemporaryDirectory(dir=SHORT_TMP)
        self.addCleanup(folder.cleanup)
        self.tmp = os.path.realpath(folder.name)
        self.base = os.path.join(self.tmp, 'base')
        self.root = os.path.join(self.base, 'ws')
        os.makedirs(self.root)
        self.home = str(Path.home())

    def refused(self, root, base=None, *, word=None):
        result = cr.machine_init_args(spec(workspace_root=root, workspace_base=self.base if base is None else base))
        self.assertIsInstance(result, cr.Refusal, root)
        self.assertEqual('machine_spec', result.reason, root)
        if word is not None:
            self.assertIn(word, result.message, root)
        self.assertNotIn(self.home, result.message)  # the owner's paths are not repeated
        return result

    def volume(self, root, base=None):
        plan = cr.machine_init_args(spec(workspace_root=root, workspace_base=self.base if base is None else base))
        self.assertNotIsInstance(plan, cr.Refusal, root)
        return [plan[i + 1] for i, value in enumerate(plan) if value == '--volume']

    @requirements('S19-1a')
    def test_the_real_home_as_a_path_as_tilde_and_through_a_symlink_is_refused(self):
        link = os.path.join(self.base, 'home-link')
        os.symlink(self.home, link)
        for root in (self.home, self.home + '/', '~', '~/', link):
            self.refused(root, word='home')
        # Even with the home's own parent as the base (itself refused), the home is never a workspace root.
        self.refused(self.home, os.path.dirname(self.home), word='home')

    @requirements('S19-1a')
    def test_the_homes_parents_and_the_top_folder_are_refused(self):
        parent = os.path.dirname(self.home)
        for root in (parent, parent + '/', '/', os.path.join(self.root, '..', '..', '..', '..', '..', '..')):
            self.refused(root)

    @requirements('S19-1a')
    def test_the_home_in_another_letter_case_is_refused(self):
        if not case_insensitive(self.home):
            self.skipTest('this filesystem is case-sensitive, so another case is another folder')
        self.refused(self.home.swapcase(), word='home')
        self.refused(self.home.upper(), word='home')

    @requirements('S19-1a')
    def test_a_root_must_be_strictly_inside_the_workspace_base(self):
        outside = os.path.join(self.tmp, 'outside')
        os.mkdir(outside)
        escape = os.path.join(self.base, 'escape')
        os.symlink(outside, escape)
        for root in (self.base, self.base + '/', outside, escape, os.path.join(escape, 'deeper'), self.tmp):
            self.refused(root, word='workspace base')
        self.assertEqual([f'{self.root}:{self.root}'], self.volume(self.root))

    @requirements('S19-1a')
    def test_no_base_or_an_unsafe_base_is_refused(self):
        for base in (None, '', '/', self.home, '~', os.path.dirname(self.home), 'relative'):
            result = cr.machine_init_args(cr.MachineSpec(name='cocolo', workspace_root=self.root, memory_mib=4096,
                                                         cpus=2, disk_gib=30, workspace_base=base))
            self.assertIsInstance(result, cr.Refusal, base)
            self.assertEqual('machine_spec', result.reason, base)
        missing = cr.machine_init_args(cr.MachineSpec(name='cocolo', workspace_root=self.root, memory_mib=4096,
                                                      cpus=2, disk_gib=30))
        self.assertEqual('machine_spec', missing.reason)

    @requirements('S19-1a')
    def test_the_plan_carries_the_resolved_root(self):
        alias = os.path.join(self.base, 'alias')
        os.symlink(self.root, alias)
        self.assertEqual([f'{self.root}:{self.root}'], self.volume(self.root + '/'))  # trailing slash dropped
        self.assertEqual([f'{self.root}:{self.root}'], self.volume(alias))  # symlink followed
        # The base given through a symlink is resolved too.
        base_link = os.path.join(self.tmp, 'base-link')
        os.symlink(self.base, base_link)
        self.assertEqual([f'{self.root}:{self.root}'], self.volume(os.path.join(base_link, 'ws'), base_link))
        if case_insensitive(self.root):
            self.assertEqual([f'{self.root}:{self.root}'], self.volume(os.path.join(self.base, 'WS')))


class MountCompareTests(RuntimeCase):
    """S19-1b (round 2, review HIGH-4): host source AND guest target, every mount of any filesystem type."""

    __why_not_scenario__ = 'A fake podman client; no real machine.'

    def setUp(self):
        super().setUp()
        self.podman = MachineFake(self.host)
        self.machine = spec()

    def runtime_for(self, machine_spec):
        return cr.ContainerRuntime(self.project, runner=self.podman, host_files=self.host,
                                   workspace_base=self.root, state_root=os.path.join(self.root, 'state'),
                                   monotonic=self.clock.monotonic, sleep=self.clock.sleep, machine_spec=machine_spec)

    def assert_mounts_refused(self, label):
        result = self.launch(runtime=self.runtime_for(self.machine))
        self.assert_refused(result, 'machine_mounts')
        self.assertEqual({}, self.podman.containers, label)
        self.assertEqual([], self.recorded, label)

    @requirements('S19-1b')
    def test_a_realistic_machine_with_only_the_root_is_accepted(self):
        share = isolated_share(self)
        self.podman.add_machine(shares=(share,))
        self.machine = spec(workspace_root=share, workspace_base=self.root)
        state = cr.inspect_machine(self.podman, self.machine)
        self.assertEqual((share,), state.shares)
        self.assertIsNone(cr.machine_refusal(self.machine, state))
        self.assertTrue(self.launch(runtime=self.runtime_for(self.machine)).ok)

    @requirements('S19-1b')
    def test_a_foreign_source_at_the_root_is_refused(self):
        for line in (share_line('/Users', ROOT_DIR), share_line(OWNER_HOME, ROOT_DIR),
                     share_line(ROOT_DIR + '/', ROOT_DIR), f'vol0 {ROOT_DIR} 9p rw,trans=virtio 0 0',
                     f'server:/export {ROOT_DIR} nfs4 rw,vers=4.2 0 0', f'/dev/vdb {ROOT_DIR} xfs rw 0 0',
                     f'tmpfs {ROOT_DIR} tmpfs rw 0 0'):
            self.podman.add_machine(shares=(), extra=(line,))
            self.assert_mounts_refused(line)

    @requirements('S19-1b')
    def test_any_additional_share_of_any_type_is_refused(self):
        for line in ('server:/export /mnt/extra nfs4 rw,vers=4.2,addr=10.0.0.2 0 0',
                     'server:/export /var/mnt nfs rw,vers=3 0 0', '//nas/share /mnt/smb cifs rw,vers=3.0 0 0',
                     'vol1 /mnt/p9 9p rw,trans=virtio 0 0', 'sshfs#me@host: /mnt/fuse fuse.sshfs rw 0 0',
                     share_line(OWNER_HOME + '/.config/containers', '/etc/containers'),
                     share_line('/private'), 'weird /mnt/weird weirdfs rw 0 0'):
            self.podman.add_machine(extra=(line,))
            self.assert_mounts_refused(line)

    @requirements('S19-1b')
    def test_any_mount_nested_under_the_root_is_refused(self):
        for line in (f'server:/export {ROOT_DIR}/nested nfs4 rw 0 0', share_line('/Users', ROOT_DIR + '/inner'),
                     f'tmpfs {ROOT_DIR}/scratch tmpfs rw 0 0', f'/dev/vda4 {ROOT_DIR}/bind xfs rw 0 0',
                     f'tmpfs {ROOT_DIR}/a\\040b tmpfs rw 0 0', f'proc {ROOT_DIR}/proc proc rw 0 0'):
            self.podman.add_machine(extra=(line,))
            self.assert_mounts_refused(line)

    @requirements('S19-1b')
    def test_a_share_beside_the_root_with_an_escaped_name_is_not_taken_for_it(self):
        self.podman.add_machine(shares=(), extra=(share_line(ROOT_DIR + ' x'),))
        self.assert_mounts_refused('escaped')

    @requirements('S19-1b')
    def test_the_root_given_with_a_trailing_slash_matches_its_share(self):
        share = isolated_share(self)
        self.podman.add_machine(shares=(share,))
        self.machine = spec(workspace_root=share + '/', workspace_base=self.root)
        self.assertTrue(self.launch(runtime=self.runtime_for(self.machine)).ok)


class ResolvedShareTests(RuntimeCase):
    """S19-1b/S19-1c: the share expected is the RESOLVED host folder (symlink, letter case), through the real reader."""

    __why_not_scenario__ = 'Real folders under a temporary directory and a fake podman client; no real machine.'

    def setUp(self):
        super().setUp()
        self.base = os.path.join(self.root, 'base')
        self.real = os.path.join(self.base, 'ws')
        os.makedirs(self.real)
        self.link = os.path.join(self.base, 'link')
        os.symlink(self.real, self.link)
        self.podman = MachineFake(self.host)

    def state(self, root):
        machine = spec(workspace_root=root, workspace_base=self.base)
        state = cr.inspect_machine(self.podman, machine)
        self.assertNotIsInstance(state, cr.Refusal)
        return cr.machine_refusal(machine, state)

    @requirements('S19-1b')
    def test_a_symlinked_root_expects_the_share_of_its_real_folder(self):
        self.podman.add_machine(shares=(self.real,))
        self.assertIsNone(self.state(self.link))
        self.podman.add_machine(shares=(self.link,))  # a machine made with the unresolved path
        self.assertEqual('machine_mounts', self.state(self.link).reason)

    @requirements('S19-1b')
    def test_a_root_in_another_letter_case_expects_the_share_of_the_folders_own_name(self):
        if not case_insensitive(self.real):
            self.skipTest('this filesystem is case-sensitive, so another case is another folder')
        self.podman.add_machine(shares=(self.real,))
        self.assertIsNone(self.state(os.path.join(self.base, 'WS')))
        self.podman.add_machine(shares=(os.path.join(self.base, 'WS'),))
        self.assertEqual('machine_mounts', self.state(self.real).reason)

    @requirements('S19-1c')
    def test_the_shares_come_from_the_named_machines_framed_answer_not_another_reader(self):
        self.podman.add_machine(shares=(self.real,))
        other = FakeHostFiles()
        other.files['/proc/mounts'] = '\n'.join(FCOS_MOUNTS + (share_line(OWNER_HOME),)) + '\n'
        machine = spec(workspace_root=self.real, workspace_base=self.base)
        state = cr.inspect_machine(self.podman, machine, other)
        self.assertEqual((self.real,), state.shares)
        self.assertEqual([], other.reads)
        self.assertIsNone(cr.machine_refusal(machine, state))

    @requirements('S19-1c')
    def test_an_unframed_or_partial_answer_is_unreadable_not_empty(self):
        self.podman.add_machine(shares=(self.real,))
        machine = spec(workspace_root=self.real, workspace_base=self.base)
        original = MachineFake.__call__

        def unframed(args, timeout):
            if tuple(args[:2]) == ('machine', 'ssh') and args[-1].startswith('for p in '):
                return cr.PodmanResult(0, self.podman.mounts_text('cocolo'), '')
            return original(self.podman, args, timeout)
        self.assertEqual('machine_unreadable', cr.inspect_machine(unframed, machine).reason)

        def short_line(args, timeout):
            result = original(self.podman, args, timeout)
            if tuple(args[:2]) == ('machine', 'ssh'):
                return cr.PodmanResult(0, result.stdout + 'garbage\n', '')
            return result
        self.assertEqual('machine_unreadable', cr.inspect_machine(short_line, machine).reason)


def exact_identity(path):
    """A case-SENSITIVE volume's view of a folder: its identity only when every name in the path is spelt as on disk."""
    parts = [part for part in path.split('/') if part]
    here = '/'
    for part in parts:
        try:
            if part not in os.listdir(here):
                return None
        except OSError:
            return None
        here = os.path.join(here, part)
    info = os.stat(here)
    return info.st_dev, info.st_ino


class CaseVolumeTests(unittest.TestCase):
    """S19-1d (round 3, confirm review new HIGH): folders are compared by identity on disk, never by folding case."""

    __why_not_scenario__ = 'Real folders under a temporary directory; a case-sensitive volume is faked at the seams.'

    def setUp(self):
        folder = tempfile.TemporaryDirectory(dir=SHORT_TMP)
        self.addCleanup(folder.cleanup)
        self.tmp = os.path.realpath(folder.name)
        self.base = os.path.join(self.tmp, 'WorkspaceBase')
        os.makedirs(os.path.join(self.base, 'ws'))

    def plan(self, root, base=None):
        return cr.machine_init_args(spec(workspace_root=root, workspace_base=base or self.base))

    def case_sensitive_volume(self):
        """Names resolve as given (no case is corrected) and a folder exists only under its exact name."""
        stack = [mock.patch.object(cr, '_canonical', os.path.realpath),
                 mock.patch.object(cr, '_identity', exact_identity, create=True)]
        for patch in stack:
            patch.start()
            self.addCleanup(patch.stop)

    @requirements('S19-1d')
    def test_on_a_case_sensitive_volume_another_case_of_the_base_is_another_folder(self):
        self.case_sensitive_volume()
        escape = self.plan(os.path.join(self.tmp, 'workspacebase', 'ws'))
        self.assertIsInstance(escape, cr.Refusal)
        self.assertEqual('machine_spec', escape.reason)
        self.assertIn('workspace base', escape.message)
        self.assertIsInstance(self.plan(os.path.join(self.base, 'ws'), os.path.join(self.tmp, 'workspacebase')),
                              cr.Refusal)
        root = os.path.join(self.base, 'ws')  # positive control: the exact names are inside
        self.assertEqual(f'{root}:{root}', self.plan(root)[self.plan(root).index('--volume') + 1])

    @requirements('S19-1d')
    def test_on_a_case_insensitive_volume_another_case_is_the_same_folder(self):
        if not case_insensitive(self.base):
            self.skipTest('this filesystem is case-sensitive')
        root = os.path.join(self.base, 'ws')
        plan = self.plan(os.path.join(self.tmp, 'workspacebase', 'WS'))
        self.assertEqual(f'{root}:{root}', plan[plan.index('--volume') + 1])  # the folder's own name
        with mock.patch.object(cr, '_canonical', os.path.realpath):  # no name correction: identity alone decides
            self.assertNotIsInstance(self.plan(os.path.join(self.tmp, 'workspacebase', 'ws')), cr.Refusal)


class WatchdogBindingTests(unittest.TestCase):
    """S19-3b (round 3, confirm review HIGH-2): the watchdog, the HM-1 sweep and run networks are bound as well."""

    __why_not_scenario__ = 'A fake podman behind the watchdog\'s own guarded runner; no real machine or process.'

    def setUp(self):
        folder = tempfile.TemporaryDirectory(dir=SHORT_TMP)
        self.addCleanup(folder.cleanup)
        self.tmp = os.path.realpath(folder.name)
        self.podman_path = os.path.join(self.tmp, 'podman')
        Path(self.podman_path).write_text('#!/bin/sh\nexit 99\n')  # never run: the guarded runner is replaced
        os.chmod(self.podman_path, 0o755)
        pin_engine(self, self.podman_path)
        self.host = FakeHostFiles()
        self.fake = MachineFake(self.host)
        self.fake.add_machine()
        self.captured = []
        self.started = container_launch.StartedContainer('lnc_' + '1' * 32, 'cocolo-run-' + '2' * 32, '3' * 64,
                                                         '/machine.slice/libpod-3.scope')

    def guarded(self, argv, timeout):
        """What run_guarded would run: recorded exactly, then answered by the fake (the client's own option off)."""
        argv = tuple(argv)
        self.captured.append(argv)
        self.assertEqual(self.podman_path, argv[0])
        rest = argv[1:]
        self.assertEqual('--log-level=error', rest[0])
        return self.fake(rest[1:], timeout)

    def watcher(self):
        runner = cr.SubprocessPodman(self.podman_path, global_args=('--log-level=error',))
        runtime = cr.ContainerRuntime('cocolo-test-project', runner=runner, machine_spec=spec())
        launcher = container_launch.ContainerLauncher(runtime, object(), container_launch.ContainerLaunchConfig(
            image='python@sha256:aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa', seccomp_profile='/x/seccomp.json'))
        argument = json.loads(launcher.watchdog_config(self.started)['argument'])
        watcher = process_tree.container_watcher(json.dumps(argument))
        return argument, watcher, sys.modules[type(watcher.runtime).__module__]

    @requirements('S19-3b')
    def test_the_watchdogs_gone_check_reads_the_cgroup_inside_the_named_machine_only(self):
        events = f'/sys/fs/cgroup{self.started.cgroup_path}/cgroup.events'
        self.host.files[events] = 'populated 1\nfrozen 0\n'  # inside cocolo the run's cgroup still has processes
        argument, watcher, module = self.watcher()
        with mock.patch.object(module, 'run_guarded', self.guarded):
            state = watcher.runtime._gone_state(self.started.name, self.started.cgroup_path)
        # The default machine has no such cgroup: reading it there would "prove" gone.
        self.assertEqual('present', state.state, state)
        script = ("for p in " + shlex.quote(events) + "; do printf '\\036%s\\n' \"$p\"; "
                  "if [ -e \"$p\" ]; then cat \"$p\" || printf '\\025'; else printf '\\030'; fi; done")
        self.assertEqual([
            (self.podman_path, '--log-level=error', '--connection', 'cocolo', 'container', 'inspect', self.started.name),
            (self.podman_path, '--log-level=error', 'machine', 'ssh', 'cocolo', script)], self.captured)
        self.assertEqual('cocolo', argument['machine'])
        self.assertEqual(['--log-level=error'], argument['global'])  # rebound from the client's own options
        self.assertEqual(('--log-level=error', '--connection', 'cocolo'), watcher.runtime.runner.global_args)

    @requirements('S19-3b')
    def test_the_watchdogs_stop_never_asks_the_default_machine(self):
        self.fake.add_container(self.started.name, {cr.PROJECT_LABEL: 'cocolo-test-project',
                                                    cr.RUN_LABEL: 'lnc_' + '1' * 32})
        events = f'/sys/fs/cgroup{self.started.cgroup_path}/cgroup.events'
        self.host.files[events] = 'populated 1\nfrozen 0\n'  # inside cocolo the cgroup outlives the container
        _, watcher, module = self.watcher()
        with mock.patch.object(module, 'run_guarded', self.guarded):
            result = watcher.stop(time.monotonic() + 2)
        self.assertNotEqual('gone', result.outcome, result)  # the default machine's missing cgroup proves nothing
        reads = [argv for argv in self.captured if 'machine' in argv]
        self.assertTrue(reads)
        for argv in reads:
            self.assertEqual((self.podman_path, '--log-level=error', 'machine', 'ssh', 'cocolo'), argv[:5], argv)
        for argv in self.captured:
            if argv not in reads:
                self.assertEqual(('--connection', 'cocolo'), argv[2:4], argv)

    @requirements('S19-3b')
    def test_a_watchdog_argument_for_another_machine_is_refused(self):
        argument, _, _ = self.watcher()
        for bad in ({**argument, 'machine': 'podman-machine-default'}, {**argument, 'machine': 5},
                    {**argument, 'machine': None}, {**argument, 'global': ['--connection', 'other']}):
            with self.assertRaises(ValueError, msg=bad):
                process_tree.container_watcher(json.dumps(bad))
        unbound = {key: value for key, value in argument.items() if key != 'machine'}
        self.assertIsNone(process_tree.container_watcher(json.dumps(unbound)).runtime.machine)  # as before S19

    @requirements('S19-3b')
    def test_a_runtime_given_only_a_machine_is_bound(self):
        runtime = cr.ContainerRuntime('cocolo-test-project', runner=self.fake, machine='cocolo')
        self.assertEqual('cocolo', runtime.machine)
        self.assertIsInstance(runtime.host_files, cr.MachineHostFiles)
        self.assertEqual('cocolo', runtime.host_files.machine)
        runtime.stop_orphans([], set())
        self.assertTrue(runtime.host_files.read(['/proc/mounts'])['/proc/mounts'])
        self.assertEqual(('machine', 'ssh', 'cocolo'), self.fake.raw_calls[-1][:3])
        for name in ('podman-machine-default', 'Cocolo', ''):
            with self.assertRaises(ValueError, msg=name):
                cr.ContainerRuntime('cocolo-test-project', runner=self.fake, machine=name)

    @requirements('S19-3b')
    def test_the_hm1_sweep_and_run_networks_go_to_the_machine(self):
        state = os.path.join(self.tmp, 'state')
        os.makedirs(os.path.join(state, 'projects'), mode=0o700)
        check = health_containers.ContainerCheck(state, runner=self.fake, host_files=self.host, machine='cocolo')
        self.assertEqual([], check._sweep(None))
        listing = [call for call in self.fake.raw_calls if 'ps' in call]
        # S26 go-live U4 (GL-CUS-3): HM-1 lists the run kind, then the runner kind, both on the machine
        self.assertEqual([('--connection', 'cocolo', 'ps', '--all', f'--filter=label={cr.KIND_LABEL}={kind}',
                           '--format=json') for kind in ('run', 'runner')], listing)
        networks = run_network.RunNetworks('cocolo-test-project', self.tmp, 'python@sha256:aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa', runner=self.fake,
                                           machine='cocolo')
        networks.runner(['network', 'ls'], 5)
        self.assertEqual(('--connection', 'cocolo', 'network', 'ls'), self.fake.raw_calls[-1])
        with self.assertRaises(ValueError):
            run_network.RunNetworks('cocolo-test-project', self.tmp, 'python@sha256:aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa', runner=self.fake,
                                    machine='podman-machine-default')

if __name__ == '__main__':
    unittest.main()
