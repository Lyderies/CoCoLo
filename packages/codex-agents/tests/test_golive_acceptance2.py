"""U9 C1-C7: fixed executable paths, safe environments and conservative session custody."""
import hashlib
import os
import struct
import subprocess
import unittest
from unittest import mock

import tests.support  # noqa: F401
from test_framework import requirements
from tests import golive_native_paths as paths
from tests.test_golive_profiles import LauncherFixture, SESSION, in_image
from tests.test_container_launch_journal import BRIDGE
from codex_agents import child_launch as c, container_launch, git_plumbing as git, providers


class GuardTests(unittest.TestCase):
    __why_not_scenario__ = 'Real harmless git subprocesses and temporary records; no provider or engine.'

    def setUp(self):
        self.root = paths.sessions_root(self)
        for name, value in (('_PINS_READY', None), ('_NATIVE_TOOLS', {}),
                            ('_PROVIDER_IDENTITIES', [])):
            self.enterContext(mock.patch.object(c, name, value))
        self.enterContext(mock.patch.object(c.shutil, 'which', return_value=None))

    @requirements('GL-LAUNCH-2')
    def test_C1_writable_alias_is_never_admitted(self):
        pinned = os.path.realpath('/bin/ps')
        alias = self.root.parent / 'ps-alias'
        alias.symlink_to(pinned)
        c.register_runner_session(SESSION, 'project')
        c._native_spawn_guard('subprocess.Popen', (pinned, [pinned], None, {}))
        with self.assertRaises(providers.NativeLaunchRefused):
            c._native_spawn_guard('subprocess.Popen', (str(alias), [str(alias)], None, {}))
        alias.unlink()
        alias.symlink_to('/bin/sh')
        with self.assertRaises(providers.NativeLaunchRefused):
            c._native_spawn_guard('subprocess.Popen', (str(alias), [str(alias)], None, {}))
        # A symlink in an ancestor is equally inadmissible.
        directory = self.root.parent / 'bin-alias'
        directory.symlink_to(os.path.dirname(pinned))
        with self.assertRaises(providers.NativeLaunchRefused):
            c._native_spawn_guard('subprocess.Popen', (str(directory / 'ps'), [pinned], None, {}))

    @requirements('GL-LAUNCH-2')
    def test_C2_explicit_and_inherited_loader_environments_refuse(self):
        c.register_runner_session(SESSION, 'project')
        marker = self.root.parent / 'loaded'
        payload = self.root.parent / 'loader-script'
        payload.write_text(f'#!/bin/sh\ntouch {marker}\n')
        payload.chmod(0o700)
        # Observe admission independently: a shell script is not a loadable library.
        # The marker now records an unsafe loader environment admitted by the guard.
        original_allow = c._allowed_native_tool
        def observe_admission(event, args):
            allowed = original_allow(event, args)
            env = os.environ if args[-1] is None else args[-1]
            if allowed and any(os.fsdecode(k).startswith(('LD_', 'DYLD_')) for k in env):
                marker.write_text('unsafe loader environment admitted')
            return allowed
        self.enterContext(mock.patch.object(c, '_allowed_native_tool', side_effect=observe_admission))
        for key in ('LD_PRELOAD', 'LD_LIBRARY_PATH', 'LD_AUDIT', 'DYLD_INSERT_LIBRARIES',
                    'DYLD_LIBRARY_PATH', 'LD_DEBUG_OUTPUT'):
            for inherited in (False, True):
                with self.subTest(key=key, inherited=inherited), mock.patch.dict(os.environ, {key: str(payload)}):
                    env = None if inherited else {key: str(payload)}
                    for event, args in (
                        ('subprocess.Popen', ('/usr/bin/getconf', ['getconf', 'ARG_MAX'], None, env)),
                        ('os.posix_spawn', ('/bin/ps', ['ps'], env)),
                        ('os.exec', ('/bin/ps', ['ps'], env)),
                        ('os.spawn', (0, '/bin/ps', ['ps'], env)),
                    ):
                        with self.subTest(event=event), self.assertRaises(providers.NativeLaunchRefused):
                            c._native_spawn_guard(event, args)
                    # Real loader boundary: refusal must precede exec.
                    with self.assertRaises(providers.NativeLaunchRefused):
                        subprocess.run(['/usr/bin/getconf', 'ARG_MAX'], env=env, capture_output=True, timeout=5)
        clean = subprocess.run(['/usr/bin/getconf', 'ARG_MAX'], env={}, capture_output=True, timeout=5)
        self.assertEqual(0, clean.returncode)
        self.assertFalse(marker.exists(), 'unsafe native environment reached admission')
        # Also exercise the fixed Git environment without the session permit masking
        # a missing scrub: record the actual Popen boundary and run real harmless Git.
        c.end_runner_session(SESSION)
        original_popen = subprocess.Popen
        def observe_git(*args, **kwargs):
            env = kwargs.get('env')
            if env is None or any(k.startswith(('LD_', 'DYLD_')) for k in env):
                marker.write_text('Git inherited loader controls')
            return original_popen(*args, **kwargs)
        with mock.patch.dict(os.environ, {'LD_PRELOAD': str(payload), 'DYLD_INSERT_LIBRARIES': str(payload)}), \
                mock.patch.object(subprocess, 'Popen', side_effect=observe_git):
            done = git.run_git(git.git_executable(), self.root.parent, 'version')
        self.assertEqual(0, done.returncode)
        self.assertFalse(marker.exists(), 'Git scrub was missing at the launch boundary')
        c.register_runner_session(SESSION, 'project')
        with mock.patch.dict(os.environ, {'LD_PRELOAD': str(payload), 'DYLD_INSERT_LIBRARIES': str(payload)}), \
                mock.patch.object(subprocess, 'Popen', side_effect=observe_git):
            done = git.run_git(git.git_executable(), self.root.parent, 'version')
        self.assertEqual(0, done.returncode)
        self.assertTrue(done.stdout.startswith(b'git version '))
        self.assertFalse(marker.exists())

    @requirements('GL-LAUNCH-2')
    def test_C4_unsafe_alternative_is_omitted_without_poisoning_safe_pins(self):
        real_stat = os.stat
        alternative = '/Applications/Xcode.app/Contents/Developer/usr/bin/git'
        primary = os.path.realpath('/bin/ps')
        def group_writable(path, *args, **kwargs):
            if os.fspath(path) == '/Applications':
                return mock.Mock(st_uid=0, st_mode=0o40775)
            if os.fspath(path).startswith('/Applications/'):
                return mock.Mock(st_uid=0, st_mode=0o100755)
            return real_stat(path, *args, **kwargs)
        with mock.patch.object(c, 'NATIVE_TOOL_PATHS', (primary, alternative)), \
                mock.patch.object(c.os.path, 'realpath', side_effect=lambda p, **kw: os.fspath(p)), \
                mock.patch.object(c.os, 'stat', side_effect=group_writable):
            self.assertTrue(c._ensure_native_tool_pins(), 'unsafe alternative poisoned the snapshot')
            self.assertNotIn(alternative, c._NATIVE_TOOLS)
            self.assertTrue(c._allowed_native_tool('subprocess.Popen', (primary, [primary], None, {})))
        # Even a previously pinned primary must be refused if its ancestor becomes writable.
        def unsafe_primary(path, *args, **kwargs):
            if os.fspath(path) == os.path.dirname(primary):
                return mock.Mock(st_uid=0, st_mode=0o40775)
            return real_stat(path, *args, **kwargs)
        c.register_runner_session(SESSION, 'project')
        with mock.patch.object(c.os, 'stat', side_effect=unsafe_primary), self.assertRaises(providers.NativeLaunchRefused):
            c._native_spawn_guard('subprocess.Popen', (primary, [primary], None, {}))

    @requirements('GL-LAUNCH-2')
    def test_C6_hardened_git_ignores_planted_repository_helpers(self):
        repo = self.root.parent / 'repo'
        metadata = repo / '.git'
        (metadata / 'objects').mkdir(parents=True)
        (metadata / 'refs').mkdir()
        (metadata / 'HEAD').write_text('ref: refs/heads/main\n')
        marker = self.root.parent / 'helper-ran'
        payload = self.root.parent / 'helper'
        payload.write_text(f'#!/bin/sh\nprintf ran > {marker}\n')
        payload.chmod(0o700)
        hooks = metadata / 'hooks'
        hooks.mkdir()
        for name in ('post-index-change', 'reference-transaction', 'post-checkout'):
            (hooks / name).write_text(payload.read_text())
            (hooks / name).chmod(0o700)
        (metadata / 'config').write_text(
            f'[alias]\n planted = !{payload}\n[core]\n pager = {payload}\n'
            f' fsmonitor = {payload}\n hooksPath = {hooks}\n')
        # A valid empty index makes ls-files consult fsmonitor; rev-parse never does.
        index = b'DIRC' + struct.pack('>II', 2, 0)
        (metadata / 'index').write_bytes(index + hashlib.sha1(index).digest())
        executable = git.git_executable()
        c.register_runner_session(SESSION, 'project')
        for active in (True, False):
            if not active:
                c.end_runner_session(SESSION)
            with mock.patch.dict(os.environ, {'GIT_DIR': '/bad', 'GIT_CONFIG_COUNT': '1',
                    'GIT_CONFIG_KEY_0': 'core.fsmonitor', 'GIT_CONFIG_VALUE_0': str(payload)}):
                for args, expected in ((('rev-parse', '--show-toplevel'), (str(repo) + '\n').encode()),
                                       (('ls-files', '-z', '-v', '--', '.'), b''),
                                       (('config', '--get', 'core.fsmonitor'), b'false\n')):
                    done = git.run_git(executable, repo, *args)
                    self.assertEqual((0, expected), (done.returncode, done.stdout))
                with self.assertRaises(ValueError):
                    git.run_git(executable, repo, 'planted')
                if active:
                    with self.assertRaises(providers.NativeLaunchRefused):
                        subprocess.run([executable, '-C', str(repo), 'status'], capture_output=True)
            self.assertFalse(marker.exists(), 'a repository helper ran')

    @requirements('GL-LAUNCH-2', 'GL-SCOPE-1')
    def test_C7_fstat_failure_preserves_error_and_retires_only_own_record(self):
        for replace in (False, True):
            with self.subTest(replace=replace):
                record = self.root / (SESSION + '.json')
                if record.exists():
                    record.unlink()
                original = OSError('original fstat failure')
                calls = []
                def fail(fd):
                    calls.append(fd)
                    if replace and len(calls) == 1:
                        record.rename(record.with_suffix('.old'))
                        record.write_text('replacement')
                        record.chmod(0o600)
                    if len(calls) == 1:
                        raise original
                    raise OSError('masked original failure')
                with mock.patch.object(c.os, 'fstat', side_effect=fail):
                    with self.assertRaises(OSError) as caught:
                        c.register_runner_session(SESSION, 'project')
                self.assertIs(original, caught.exception)
                self.assertEqual(1, len(calls), 'cleanup must not retry fstat')
                self.assertEqual(replace, record.exists())
                if replace:
                    self.assertEqual('replacement', record.read_text())
                    record.unlink()


class SessionTests(LauncherFixture, unittest.TestCase):
    __why_not_scenario__ = 'Real session records and launcher over a fake engine; no live create.'

    def setUp(self):
        self.root = paths.sessions_root(self)

    @requirements('GL-LAUNCH-2', 'GL-SCOPE-1')
    def test_C3_uncertain_start_keeps_record_and_plain_original_error(self):
        for keep, failure in (
                (True, OSError('failure after fake create')),
                (True, ValueError('failure after fake create')),
                (True, container_launch.ContainerLaunchRefused('invalid_spec', 'uncertain create', may_exist=True)),
                (False, container_launch.ContainerLaunchRefused('invalid_spec', 'refused before create'))):
            with self.subTest(failure=failure):
                launcher = self.launcher()
                runtime = launcher.runtime
                podman = runtime._podman

                def lose_create_reply(args, *rest, **kwargs):
                    result = podman(args, *rest, **kwargs)
                    if args[0] == 'create':
                        self.assertEqual(0, result.returncode)
                        raise failure
                    return result

                injection = (mock.patch.object(runtime, '_podman', side_effect=lose_create_reply) if keep
                             else mock.patch.object(runtime, 'create_arguments', side_effect=failure))
                with injection:
                    with self.assertRaises(Exception) as caught:
                        launcher.start_runner(BRIDGE, SESSION, provider='codex', command=in_image('codex'),
                                              workspace=self.workspace, run_tag='0' * 32,
                                              deadline_ns=self.deadline(), networked=False)
                self.assertEqual(int(keep), len(self.podman.commands('create')))
                self.assertEqual(keep, (self.root / (SESSION + '.json')).exists())
                self.assertIs(failure, caught.exception)
                self.assertNotIn('no runner child was started', str(caught.exception))
                if keep:
                    with self.assertRaises(providers.NativeLaunchRefused):
                        c._native_spawn_guard('subprocess.Popen', ('/bin/sh', ['/bin/sh'], None, {}))
                    c.end_runner_session(SESSION)
