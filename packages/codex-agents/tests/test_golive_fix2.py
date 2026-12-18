"""Final U9 regressions: isolated stand-ins and fake engines; all shipped gates stay closed."""
import os
import shutil
import subprocess
import sys
import textwrap
import unittest
from unittest import mock

import tests.support  # noqa: F401
from tests.support import ORCHESTRATION_ROOT
from test_framework import requirements
from tests import golive_native_paths as paths
from tests.test_golive_profiles import LauncherFixture, in_image, SESSION, PROJECT
from tests.test_container_launch_journal import BRIDGE
from codex_agents import child_launch, container_launch, git_plumbing, providers


class GuardTests(unittest.TestCase):
    __why_not_scenario__ = 'Isolated interpreters and harmless stand-ins; no real provider or engine.'

    def setUp(self):
        self.root = paths.sessions_root(self)

    @requirements('GL-LAUNCH-2')
    def test_H1_git_escapes_refuse_before_any_descendant(self):
        child_launch.register_runner_session(SESSION, PROJECT)
        marker = self.root.parent / 'descendant'
        payload = self.root.parent / 'payload'
        payload.write_text(f'#!/bin/sh\ntouch {marker}\n')
        payload.chmod(0o700)
        cases = [(['-c', f'alias.x=!{payload}', 'x'], {}),
                 (['-c', f'core.pager={payload}', 'log'], {}),
                 (['-c', f'core.fsmonitor={payload}', 'status'], {}),
                 (['-c', f'core.hooksPath={payload}', 'commit'], {}),
                 (['ls-remote', 'ssh://invalid'], {'GIT_SSH_COMMAND': str(payload)}),
                 (['version'], {'DEVELOPER_DIR': str(payload)}),
                 (['status'], {})]
        for args, environment in cases:
            with self.subTest(args=args), self.assertRaises(providers.NativeLaunchRefused):
                child_launch._native_spawn_guard('subprocess.Popen', ('/usr/bin/git', ['/usr/bin/git', *args], None, environment))
        # Real alias escape in a writable repository: no git write command is run.
        repo = self.root.parent / 'repo'
        (repo / '.git' / 'objects').mkdir(parents=True)
        (repo / '.git' / 'refs').mkdir()
        (repo / '.git' / 'HEAD').write_text('ref: refs/heads/main\n')
        (repo / '.git' / 'config').write_text(f'[alias]\n x = !{payload}\n[core]\n fsmonitor = {payload}\n')
        with self.assertRaises(providers.NativeLaunchRefused):
            subprocess.run(['/usr/bin/git', '-C', str(repo), 'x'], capture_output=True, timeout=10)
        self.assertFalse(marker.exists(), 'a descendant executed')

    @requirements('GL-LAUNCH-2', 'GL-SCOPE-1')
    def test_H2_fresh_process_observes_other_process_session_and_none_mode(self):
        script = textwrap.dedent('''
            import pathlib, subprocess, sys
            sys.path.insert(0, sys.argv[1])
            from codex_agents import child_launch
            root = pathlib.Path(sys.argv[2])
            child_launch.runner_sessions_root = lambda: root
            if sys.argv[3] == 'register':
                child_launch.register_runner_session('external', 'project')
            else:
                try:
                    subprocess.run(['/bin/sh', '-c', 'exit 0'], check=True)
                    outcome = 'started'
                except Exception as error:
                    outcome = type(error).__name__
                assert outcome == sys.argv[3], outcome
                assert child_launch._GUARD_INSTALLED, 'no import hook'
        ''')
        def run(mode):
            # Parent has no local session; each child imports independently.
            done = subprocess.run([sys.executable, '-I', '-B', '-c', script, str(ORCHESTRATION_ROOT),
                                   str(self.root), mode], capture_output=True, text=True, timeout=15)
            self.assertEqual(0, done.returncode, done.stderr)
        with self.subTest(mode='none'):
            run('started')
        run('register')
        # A registered the record; B must see it without a registration/discovery call.
        with mock.patch.object(child_launch, 'runner_sessions_root', return_value=self.root.parent / 'absent'):
            run('NativeLaunchRefused')

    @requirements('GL-LAUNCH-2')
    def test_M1_user_owned_allowlist_entry_refuses(self):
        tool = self.root.parent / 'ps'
        shutil.copyfile('/bin/ps', tool)
        tool.chmod(0o755)
        child_launch.register_runner_session(SESSION, PROJECT)
        real_stat = os.stat
        def safe_ancestors(path, *args, **kwargs):
            info = real_stat(path, *args, **kwargs)
            if os.fspath(path) != str(tool):
                return mock.Mock(st_uid=0, st_mode=info.st_mode & ~0o022)
            return info
        # Isolate file ownership from writable temporary ancestors and cached pins.
        with mock.patch.object(child_launch.os, 'stat', side_effect=safe_ancestors), \
                mock.patch.object(child_launch, 'NATIVE_TOOL_PATHS', (str(tool),)), \
                mock.patch.object(child_launch, '_PINS_READY', None), \
                mock.patch.object(child_launch, '_NATIVE_TOOLS', {}), \
                mock.patch.object(child_launch, '_PROVIDER_IDENTITIES', []), \
                mock.patch.object(child_launch.shutil, 'which', return_value=None), \
                mock.patch.object(child_launch, '_root_owned_tool', wraps=child_launch._root_owned_tool) as inspected:
            with self.assertRaises(providers.NativeLaunchRefused):
                child_launch._native_spawn_guard('subprocess.Popen', (str(tool), [str(tool)], None, {}))
            self.assertIn(mock.call(str(tool)), inspected.call_args_list)

    @requirements('GL-LAUNCH-2')
    def test_M1_provider_identity_is_pinned_at_first_check_not_repeated(self):
        script = textwrap.dedent('''
            import pathlib, shutil, sys
            from unittest import mock
            sys.path.insert(0, sys.argv[1])
            with mock.patch.object(shutil, 'which', return_value='/bin/ps'):
                from codex_agents import child_launch
                # A1 defers identities, but not the hook, until the first required check.
                assert child_launch._GUARD_INSTALLED, 'no import hook'
                assert not child_launch._allowed_native_tool('subprocess.Popen', ('/bin/ps', ['/bin/ps'], None, {})), 'provider identity admitted'
            child_launch.runner_sessions_root = lambda: pathlib.Path(sys.argv[2])
            child_launch.register_runner_session('pinned', 'project')
            with mock.patch.object(shutil, 'which', side_effect=AssertionError('spawn PATH lookup')):
                assert not child_launch._allowed_native_tool('subprocess.Popen', ('/bin/ps', ['/bin/ps'], None, {})), 'provider identity admitted'
        ''')
        done = subprocess.run([sys.executable, '-I', '-B', '-c', script, str(ORCHESTRATION_ROOT), str(self.root)],
                              capture_output=True, text=True, timeout=15)
        self.assertEqual(0, done.returncode, done.stderr)

    @requirements('GL-LAUNCH-2')
    def test_H1_hardened_plumbing_works_and_rejects_alias_config(self):
        child_launch.register_runner_session(SESSION, PROJECT)
        executable = git_plumbing.git_executable()
        self.assertIsNotNone(executable)
        done = git_plumbing.run_git(executable, self.root.parent, 'version')
        self.assertEqual(0, done.returncode)
        self.assertTrue(done.stdout.startswith(b'git version '))
        child_launch.end_runner_session(SESSION)
        from tests.test_hardened_git import fixture_git
        fixture_git(self.root.parent, 'init', '-q')
        # Trusted fixture outside every child-writable workspace; keep real
        # execution, environment scrubbing and fixed config override evidence.
        with mock.patch.dict(os.environ, {'GIT_SSH_COMMAND': '/bad', 'DEVELOPER_DIR': '/bad'}):
            done = git_plumbing.run_git(executable, self.root.parent, 'version')
        self.assertEqual(0, done.returncode)
        self.assertTrue(done.stdout.startswith(b'git version '))
        bounded = git_plumbing.run_git(executable, self.root.parent, 'version', max_output_bytes=4096)
        self.assertEqual(done.stdout, bounded.stdout)
        try:
            result = git_plumbing.run_git(executable, self.root.parent, 'rev-parse', '--local-env-vars')
        except ValueError as error:
            self.fail(f"valid plumbing fixture must reach the route: {error}")
        self.assertEqual(0, result.returncode)
        self.assertIn(b'GIT_DIR', result.stdout)
        for key, expected in (('core.fsmonitor', b'false\n'), ('core.pager', b'cat\n')):
            result = git_plumbing.run_git(executable, self.root.parent, 'config', '--get', key)
            self.assertEqual((0, expected), (result.returncode, result.stdout))
        with self.assertRaises((ValueError, providers.NativeLaunchRefused)):
            git_plumbing.run_git(executable, self.root.parent, 'x', config=('alias.x=!false',))

    @requirements('GL-LAUNCH-2')
    def test_M1_copied_provider_hash_and_root_ownership_are_enforced(self):
        client = self.root.parent / 'codex'
        copy = self.root.parent / 'ps'
        client.write_bytes(b'harmless provider stand-in')
        shutil.copyfile(client, copy)
        identity = child_launch._file_identity(client)
        copied = child_launch._file_identity(copy)
        self.assertNotEqual(identity[:2], copied[:2])
        with mock.patch.object(child_launch, '_PROVIDER_IDENTITIES', [identity]):
            self.assertTrue(child_launch._provider_identity(copied))
            with mock.patch.object(child_launch, '_NATIVE_TOOLS', {str(copy): copied}), \
                    mock.patch.object(child_launch, '_root_owned_tool', return_value=(str(copy), copied)):
                self.assertFalse(child_launch._allowed_native_tool('subprocess.Popen', (str(copy), [str(copy)], None, {})))
        with self.assertRaises(ValueError):
            child_launch._root_owned_tool(str(copy))
        # Root-owned file in a user-owned ancestor is still inadmissible.
        original = os.stat
        def file_owned(path, *args, **kwargs):
            info = original(path, *args, **kwargs)
            if str(path) == str(copy):
                return mock.Mock(st_uid=0, st_mode=info.st_mode)
            return info
        with mock.patch.object(child_launch.os, 'stat', side_effect=file_owned), self.assertRaises(ValueError):
            child_launch._root_owned_tool(str(copy))

    @requirements('GL-SCOPE-1')
    def test_H2_one_session_folder_stat_without_reading_records_when_empty(self):
        self.root.mkdir(mode=0o700)
        original = os.lstat
        seen = []
        def counted(path, *args, **kwargs):
            if os.fspath(path) == str(self.root):
                seen.append(path)
            return original(path, *args, **kwargs)
        with mock.patch.object(child_launch.os, 'lstat', side_effect=counted):
            child_launch._native_spawn_guard('subprocess.Popen', ('/bin/sh', ['/bin/sh'], None, {}))
        self.assertEqual(1, len(seen), 'each spawn must stat the sessions folder once')


class SessionTests(LauncherFixture, unittest.TestCase):
    __why_not_scenario__ = 'Real seal consumption and session locks over the fake engine.'

    def setUp(self):
        self.root = paths.sessions_root(self)

    def start_runner(self, launcher):
        return launcher.start_runner(BRIDGE, SESSION, provider='codex', command=in_image('codex'),
                                     workspace=self.workspace, run_tag='0' * 32, deadline_ns=self.deadline(), networked=False)

    @requirements('GL-LAUNCH-2', 'GL-SCOPE-1')
    def test_M3_identity_error_unwinds_receipt_without_removing_replacement(self):
        for replace in (False, True):
            with self.subTest(replace=replace):
                launcher = self.launcher()
                record = self.root / (SESSION + '.json')
                if record.exists():
                    record.unlink()
                original = container_launch.runner_session_identity
                calls = []
                def fail_once(session):
                    calls.append(session)
                    if len(calls) > 1:
                        return original(session)
                    if replace:
                        record.rename(record.with_suffix('.old'))
                        record.write_text('replacement')
                        record.chmod(0o600)
                    raise OSError('one-shot identity failure')
                with mock.patch.object(container_launch, 'runner_session_identity', side_effect=fail_once):
                    with self.assertRaises(container_launch.ContainerLaunchRefused):
                        self.start_runner(launcher)
                self.assertEqual(replace, record.exists(), 'stranded or incorrectly retired session')
                self.assertEqual([], self.podman.commands('create'))
                if replace:
                    self.assertEqual('replacement', record.read_text())
                    record.unlink()
                self.assertIs(container_launch.runner_session_identity, original)

    def consume_with(self, kind):
        launcher = self.launcher()
        consume = launcher.start
        def intercept(*args, **kwargs):
            if kind == 'activation':
                patch = mock.patch.object(container_launch, 'ACTIVATION_BLOCKERS', (('closed', 'fixture'),))
            elif kind == 'image':
                patch = mock.patch.dict(container_launch.IN_IMAGE_CLIENTS, {'codex': '/different/image/client'})
            else:
                patch = mock.patch.object(container_launch, 'runner_session_identity', return_value=('other-owner',))
            with patch:
                return consume(*args, **kwargs)
        with mock.patch.object(launcher, 'start', side_effect=intercept):
            with self.assertRaises(container_launch.ContainerLaunchRefused):
                self.start_runner(launcher)
        self.assertEqual([], self.podman.commands('create'))

    @requirements('GL-LAUNCH-2')
    def test_M2_only_activation_invalid(self):
        self.consume_with('activation')

    @requirements('GL-LAUNCH-2')
    def test_M2_only_image_identity_invalid(self):
        self.consume_with('image')

    @requirements('GL-LAUNCH-2')
    def test_M2_only_session_ownership_invalid(self):
        self.consume_with('session')
