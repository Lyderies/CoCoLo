"""U9 E1-E6 acceptance corrections; no provider, engine or activation."""
import os
from pathlib import Path
import subprocess
import sys
import textwrap
import unittest
from unittest import mock

import tests.support  # noqa: F401
from tests.support import ORCHESTRATION_ROOT
from test_framework import requirements
from tests import golive_native_paths as paths
from codex_agents import child_launch as c, git_plumbing as git, providers
from codex_agents import enforce_guard, host_paths, launch_journal, process_tree, project_start


class GuardTests(unittest.TestCase):
    __why_not_scenario__ = 'Isolated interpreter and harmless native Git/getconf; no provider or engine.'

    def setUp(self):
        self.root = paths.sessions_root(self)
        for name, value in (('_PINS_READY', None), ('_NATIVE_TOOLS', {}),
                            ('_PROVIDER_IDENTITIES', [])):
            self.enterContext(mock.patch.object(c, name, value))
        self.enterContext(mock.patch.object(c.shutil, 'which', return_value=None))

    @requirements('GL-LAUNCH-2')
    def test_E1_putenv_cannot_hide_inherited_loader_controls(self):
        body = r"""
import os, pathlib, sys
from unittest import mock
sys.path.insert(0, sys.argv[1])
from codex_agents import child_launch as c, providers
root = pathlib.Path(sys.argv[2])
c.runner_sessions_root = lambda: root
marker = root.parent / 'native-loader-marker'
os.environ.pop('LD_PRELOAD', None)
os.putenv('LD_PRELOAD', str(marker))
assert 'LD_PRELOAD' not in os.environ
c.register_runner_session('putenv-test', 'project')
with mock.patch.object(c.shutil, 'which', return_value=None):
    for path in ('/bin/ps', '/usr/bin/getconf'):
        path = os.path.realpath(path)
        for event, args in (
            ('subprocess.Popen', (path, [path], None, None)),
            ('os.exec', (path, [path], None)),
            ('os.posix_spawn', (path, [path], None)),
            ('os.spawn', (0, path, [path], None)),
        ):
            try:
                c._native_spawn_guard(event, args)
            except providers.NativeLaunchRefused:
                pass
            else:
                raise AssertionError('implicit native environment admitted: ' + event)
    import subprocess
    try:
        subprocess.run(['/usr/bin/getconf', 'ARG_MAX'], capture_output=True, timeout=5)
    except providers.NativeLaunchRefused:
        pass
    else:
        raise AssertionError('real getconf inherited native-only LD_PRELOAD')
    done = subprocess.run(['/usr/bin/getconf', 'ARG_MAX'], env={'PATH': os.defpath},
                          capture_output=True, timeout=5)
    assert done.returncode == 0, done.stderr
    assert done.stdout.strip().isdigit(), done.stdout
assert not marker.exists(), 'loader marker appeared'
"""
        done = subprocess.run([sys.executable, '-I', '-B', '-c', textwrap.dedent(body),
                               str(ORCHESTRATION_ROOT), str(self.root)],
                              capture_output=True, text=True, timeout=15)
        self.assertEqual(0, done.returncode, done.stderr)

    @requirements('GL-LAUNCH-2')
    def test_E1_real_getconf_directory_caller_with_clean_environment(self):
        c.register_runner_session('getconf-caller', 'project')
        name = 'DARWIN_USER_TEMP_DIR' if sys.platform == 'darwin' else 'PATH'
        with mock.patch.dict(os.environ, {'LD_LIBRARY_PATH': '/poison', 'DYLD_INSERT_LIBRARIES': '/poison'}):
            value = host_paths.darwin_directory(name)
        self.assertIsNotNone(value, 'real getconf caller failed with clean env')
        self.assertTrue(os.path.isabs(value))

    @requirements('GL-LAUNCH-2')
    def test_E2_hardened_git_alias_refuses_exact_pin_runs(self):
        executable = git.git_executable()
        self.assertIsNotNone(executable)
        alias = self.root.parent / 'git-alias'
        alias.symlink_to(executable)
        c.register_runner_session('alias-test', 'project')
        with self.assertRaises((ValueError, providers.NativeLaunchRefused)):
            git.run_git(str(alias), self.root.parent, 'version')
        done = git.run_git(executable, self.root.parent, 'version')
        self.assertEqual(0, done.returncode)
        self.assertTrue(done.stdout.startswith(b'git version '))
        c.end_runner_session('alias-test')
        done = git.run_git(executable, self.root.parent, 'version')
        self.assertEqual(0, done.returncode)
        self.assertTrue(done.stdout.startswith(b'git version '))

    @requirements('GL-LAUNCH-2')
    def test_E4_unsafe_primary_is_omitted_at_snapshot_time(self):
        primary, alternative = '/unsafe/bin/ps', '/safe/bin/ps'
        real_stat = os.stat
        def info(path, *args, **kwargs):
            if os.fspath(path).startswith(('/unsafe', '/safe')):
                return mock.Mock(st_uid=0, st_mode=0o40775 if path == '/unsafe' else 0o40755)
            return real_stat(path, *args, **kwargs)
        with mock.patch.object(c, 'NATIVE_TOOL_PATHS', (primary, alternative)), \
                mock.patch.object(c.os.path, 'realpath', side_effect=lambda p, **kw: os.fspath(p)), \
                mock.patch.object(c.os, 'stat', side_effect=info), \
                mock.patch.object(c, '_file_identity', return_value=(1, 2, 3, b'ps')):
            self.assertTrue(c._ensure_native_tool_pins())
            self.assertNotIn(primary, c._NATIVE_TOOLS, 'unsafe primary pinned at snapshot time')
            self.assertIn(alternative, c._NATIVE_TOOLS, 'safe alternative lost')
            self.assertFalse(c._allowed_native_tool('subprocess.Popen', (primary, [primary], None, {})))
            self.assertTrue(c._allowed_native_tool('subprocess.Popen', (alternative, [alternative], None, {})))

    @requirements('GL-LAUNCH-2')
    def test_E1_E5_callers_use_clean_environments_and_merged_usr_real_paths(self):
        realpath = os.path.realpath
        def merged(path, **kwargs):
            path = os.fspath(path)
            mapping = {'/bin/ps': '/usr/bin/ps', '/usr/bin/getconf': '/usr/libexec/getconf'}
            if path in mapping or path in mapping.values():
                return mapping.get(path, path)
            return realpath(path, **kwargs)
        identity = (1, 2, 3, b'tool')
        with mock.patch.object(c.os.path, 'realpath', side_effect=merged), \
                mock.patch.object(c, '_root_owned_tool', side_effect=lambda p: (merged(p), identity)):
            self.assertTrue(c._ensure_native_tool_pins())
            self.assertEqual({'/usr/bin/ps', '/usr/libexec/getconf'}, set(c._NATIVE_TOOLS))
            c.register_runner_session('merged-test', 'project')
            def checked(argv, **kwargs):
                self.assertIn(argv[0], c._NATIVE_TOOLS, 'caller requested an alias instead of the pin')
                env = kwargs.get('env')
                self.assertIsNotNone(env, 'caller inherited the native environment')
                self.assertLessEqual(set(env), {'PATH', 'LANG', 'LC_ALL', 'TZ'})
                self.assertEqual(os.defpath, env['PATH'])
                c._native_spawn_guard('subprocess.Popen', (argv[0], argv, kwargs.get('cwd'), env))
                return subprocess.CompletedProcess(argv, 0, '/tmp\n' if argv[0].endswith('getconf') else '')
            def popen(argv, **kwargs):
                checked(argv, **kwargs)
                process = mock.MagicMock(pid=999999, returncode=0)
                process.communicate.return_value = (b'123 1\n', b'')
                process.__enter__.return_value = process
                return process
            with mock.patch.dict(os.environ, {'LD_LIBRARY_PATH': '/poison', 'DYLD_INSERT_LIBRARIES': '/poison'}), \
                    mock.patch.object(subprocess, 'run', side_effect=checked), \
                    mock.patch.object(subprocess, 'Popen', side_effect=popen), \
                    mock.patch.object(os.path, 'isfile', return_value=True), \
                    mock.patch.object(host_paths.os, 'lstat', return_value=mock.Mock(st_uid=0, st_mode=0o100755)):
                # Session discovery is independent of the lstat fixture for getconf.
                with mock.patch.object(c, 'runner_session_active', return_value='test session'):
                    for name, call in (
                        ('process_tree', process_tree.process_table),
                        ('launch_journal', launch_journal._listed_pids),
                        ('project_start', lambda: project_start._find_child('/state', '/project')),
                        ('enforce_guard', lambda: enforce_guard.default_ancestry(123)),
                        ('getconf', lambda: host_paths.darwin_directory('DARWIN_USER_TEMP_DIR')),
                    ):
                        with self.subTest(caller=name):
                            result = call()
                            if name in ('process_tree', 'launch_journal'):
                                self.assertEqual({123: 1}, result)
                            if name == 'getconf':
                                self.assertEqual('/tmp', result)

    @requirements('GL-LAUNCH-2')
    def test_E6_status_names_backstop_limits_and_uses_PY(self):
        status = Path(__file__).resolve().parents[3] / 'docs/requirements/s26/STATUS-u9.md'
        text = status.read_text()
        self.assertIn('native code and ctypes spawns are outside it', text)
        self.assertNotIn('~/', text)
