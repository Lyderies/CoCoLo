"""U9 A1: import-installed hook, lazy atomic identity pins, no live clients."""
import subprocess
import sys
import textwrap
import unittest

import tests.support  # noqa: F401
from tests.support import ORCHESTRATION_ROOT
from test_framework import requirements
from tests import golive_native_paths as paths


class AcceptanceTests(unittest.TestCase):
    __why_not_scenario__ = 'Fresh interpreters check import and concurrent guard initialization; no provider or engine.'

    def run_child(self, body):
        root = paths.sessions_root(self)
        prelude = '''
import pathlib, sys
from unittest import mock
sys.path.insert(0, sys.argv[1])
'''
        done = subprocess.run([sys.executable, '-I', '-B', '-c', textwrap.dedent(prelude) + textwrap.dedent(body),
                              str(ORCHESTRATION_ROOT), str(root)], capture_output=True, text=True, timeout=15)
        self.assertEqual(0, done.returncode, done.stderr)

    @requirements('GL-LAUNCH-2', 'GL-SCOPE-1', 'SW-11', 'RUN-PKG')
    def test_A1_existing_runner_import_assertion_unchanged(self):
        # Invoke the original assertion verbatim without unrelated socket/custody fixtures.
        from tests import test_s32_runner
        test_s32_runner.RunnerTests.test_imports_have_no_record_or_process_effects(self)

    @requirements('GL-LAUNCH-2', 'GL-SCOPE-1')
    def test_A1_hook_installs_without_file_or_path_inspection(self):
        self.run_child('''
import builtins, os, shutil
with mock.patch.object(builtins, 'open', side_effect=AssertionError('file I/O')), \\
     mock.patch.object(shutil, 'which', side_effect=AssertionError('PATH inspection')), \\
     mock.patch.object(os, 'stat', side_effect=AssertionError('file stat')), \\
     mock.patch.object(os, 'lstat', side_effect=AssertionError('file lstat')):
    from codex_agents import child_launch as c
    assert c._GUARD_INSTALLED, 'hook missing at import'
    c.install_native_spawn_guard()
''')

    @requirements('GL-LAUNCH-2', 'GL-SCOPE-1')
    def test_A1_first_required_check_initializes_once_across_threads(self):
        self.run_child('''
import threading
from concurrent.futures import ThreadPoolExecutor
from codex_agents import child_launch as c
from codex_agents.providers import NativeLaunchRefused
entered, release = threading.Event(), threading.Event()
barrier = threading.Barrier(8)
tool_id = (1, 2, 3, b'tool')
def client_identity(path):
    entered.set()
    assert release.wait(5), 'initializer blocked'
    return (4, 5, 6, b'provider')
def check():
    barrier.wait(timeout=5)
    try:
        c._native_spawn_guard('subprocess.Popen', ('/bin/ps', ['/bin/ps'], None, {}))
        return 'allowed'
    except NativeLaunchRefused:
        return 'refused'
with mock.patch.object(c.shutil, 'which', return_value='/client') as lookup, \\
     mock.patch.object(c, '_file_identity', side_effect=client_identity) as identity, \\
     mock.patch.object(c, '_root_owned_tool', side_effect=lambda p: (p, tool_id)) as tool, \\
     mock.patch.object(c.os.path, 'realpath', side_effect=lambda p, **kw: p), \\
     mock.patch.object(c, 'native_refusal', return_value=None) as session:
    c.install_native_spawn_guard()
    c._native_spawn_guard('subprocess.Popen', ('/bin/ps', ['/bin/ps'], None, {}))
    lookup.assert_not_called()
    tool.assert_not_called()
    session.return_value = 'runner session'
    with ThreadPoolExecutor(max_workers=8) as pool:
        futures = [pool.submit(check) for _ in range(8)]
        try:
            assert entered.wait(2), 'first required check never initialized identities'
            assert not any(f.done() for f in futures), 'partially initialized pins were visible'
        finally:
            release.set()
        assert [f.result(timeout=5) for f in futures] == ['allowed'] * 8
    assert lookup.call_count == len(c.PROVIDER_CLIENTS), lookup.call_count
    assert identity.call_count == len(c.PROVIDER_CLIENTS), identity.call_count
    with mock.patch.object(c.shutil, 'which', side_effect=AssertionError('repeated PATH lookup')):
        assert c._allowed_native_tool('subprocess.Popen', ('/bin/ps', ['/bin/ps'], None, {}))
''')

    @requirements('GL-LAUNCH-2')
    def test_A1_failed_initialization_is_cached_and_refuses_native_and_git(self):
        for failure in ('provider', 'tool'):
            with self.subTest(failure=failure):
                self.run_child('''
from codex_agents import child_launch as c, git_plumbing as git
from codex_agents.providers import NativeLaunchRefused
failure = FAILURE
c.runner_sessions_root = lambda: pathlib.Path(sys.argv[2])
c.register_runner_session('test', 'project')
real_tool = c._root_owned_tool
def inspect(path):
    if failure == 'tool':
        raise PermissionError('cannot inspect tool')
    return real_tool(path)
with mock.patch.object(c.shutil, 'which', return_value='/client') as lookup, \\
     mock.patch.object(c, '_file_identity', side_effect=[(1, 2, 3, b'client'), OSError('unreadable client')]), \\
     mock.patch.object(c, '_root_owned_tool', side_effect=inspect):
    if failure == 'tool':
        lookup.return_value = None
    for attempt in range(2):
        try:
            c._native_spawn_guard('subprocess.Popen', ('/bin/ps', ['/bin/ps'], None, {}))
        except NativeLaunchRefused:
            pass
        else:
            raise AssertionError('failed initialization admitted native tool')
    assert lookup.call_count == len(c.PROVIDER_CLIENTS), lookup.call_count
with mock.patch.object(c.shutil, 'which', side_effect=AssertionError('retried failed initialization')):
    try:
        git.run_git(git.git_executable(), pathlib.Path(sys.argv[2]).parent, 'version')
    except (ValueError, NativeLaunchRefused):
        pass
    else:
        raise AssertionError('failed initialization admitted git')
'''.replace('FAILURE', repr(failure)))

    @requirements('GL-LAUNCH-2')
    def test_A1_git_permit_can_be_the_first_identity_consumer(self):
        self.run_child('''
from codex_agents import child_launch as c, git_plumbing as git
c.runner_sessions_root = lambda: pathlib.Path(sys.argv[2])
c.register_runner_session('test', 'project')
with mock.patch.object(c.shutil, 'which', return_value=None) as lookup:
    done = git.run_git(git.git_executable(), pathlib.Path(sys.argv[2]).parent, 'version')
    assert done.returncode == 0 and done.stdout.startswith(b'git version ')
    assert lookup.call_count == len(c.PROVIDER_CLIENTS), lookup.call_count
''')
