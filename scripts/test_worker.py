"""Isolated unittest worker and sticky layer guards (TF-1, TF-5, TF-9..13)."""
from __future__ import annotations

import faulthandler
import importlib.abc
import importlib.machinery
import json
import os
import resource
from pathlib import Path
import select
import selectors
from threading import local as ThreadContext
import socket
import sys
import tempfile
import threading
import time
import traceback
import unittest


class Guard:
    def __init__(self, layer, module):
        self.layer, self.module = layer, module
        self.test = None
        self.violations = []

    def deny(self, operation):
        message = f'{self.layer} test {self.module} {self.test or "import"} must not {operation}'
        self.violations.append({'test': self.test, 'operation': operation, 'module': self.module, 'layer': self.layer})
        raise RuntimeError(message)

    def install(self):
        if self.layer not in ('unit', 'component'):
            return
        processes = {'subprocess.Popen', 'os.posix_spawn', 'os.spawn', 'os.exec', 'os.fork', 'os.forkpty', 'os.system'}
        sockets = {'socket.__new__', 'socket.connect', 'socket.bind', 'socket.getaddrinfo',
                   'socket.gethostbyname', 'socket.gethostbyaddr', 'socket.getnameinfo', 'socket.sendto'}
        def audit(event, args):
            if self.layer not in ('unit', 'component'):
                return
            if event in processes:
                self.deny('start a process (' + event + ')')
            if event in sockets:
                self.deny('use a socket (' + event + ')')
        sys.addaudithook(audit)
        # Existing/inherited sockets must obey the same policy as newly constructed ones.
        def refused(name, original):
            def call(*args, **kwargs):
                if self.layer not in ('unit', 'component'):
                    return original(*args, **kwargs)
                self.deny('use a socket (' + name + ')')
            return call
        for name in ('connect', 'connect_ex', 'bind', 'listen', 'accept', 'sendto', 'sendmsg',
                     'send', 'sendall', 'recv', 'recv_into', 'recvfrom', 'recvfrom_into', 'recvmsg', 'recvmsg_into'):
            if hasattr(socket.socket, name):
                setattr(socket.socket, name, refused('socket.' + name, getattr(socket.socket, name)))
        for name in ('socketpair', 'create_connection', 'create_server', 'fromfd', 'fromshare',
                     'getaddrinfo', 'gethostbyname', 'gethostbyname_ex', 'gethostbyaddr', 'getnameinfo'):
            if hasattr(socket, name):
                setattr(socket, name, refused('socket.' + name, getattr(socket, name)))
        if self.layer != 'unit':
            return
        real_sleep = time.sleep
        def no_sleep(seconds):
            if self.layer != 'unit':
                return real_sleep(seconds)
            self.deny('sleep')
        time.sleep = no_sleep
        context = ThreadContext()
        real_start = threading.Thread.start
        def start(thread, *args, **kwargs):
            context.starting = True
            try:
                return real_start(thread, *args, **kwargs)
            finally:
                context.starting = False
        threading.Thread.start = start
        real_wait, real_join, real_select = threading.Condition.wait, threading.Thread.join, select.select
        def wait(condition, timeout=None):
            if self.layer != 'unit' or getattr(context, 'starting', False):
                return real_wait(condition, timeout)
            if timeout is None or timeout > 0:
                self.deny('block on a condition/event wait')
            return real_wait(condition, timeout)
        def join(thread, timeout=None):
            if self.layer != 'unit':
                return real_join(thread, timeout)
            if thread.is_alive() and (timeout is None or timeout > 0):
                self.deny('block on thread join')
            return real_join(thread, timeout)
        def poll_select(read, write, error, timeout=None):
            if self.layer != 'unit':
                return real_select(read, write, error, timeout)
            ready = real_select(read, write, error, 0)
            if timeout != 0 and not any(ready):
                self.deny('block on select')
            return ready
        threading.Condition.wait, threading.Thread.join, select.select = wait, join, poll_select
        for name in ('poll', 'epoll'):
            if not hasattr(select, name):
                continue
            factory = getattr(select, name)
            guard = self
            class Poll:
                def __init__(self, *args, _factory=factory, **kwargs):
                    self.inner = _factory(*args, **kwargs)
                def __getattr__(self, name):
                    return getattr(self.inner, name)
                def poll(self, timeout=None, *args, **kwargs):
                    if guard.layer != 'unit':
                        return self.inner.poll(timeout, *args, **kwargs)
                    ready = self.inner.poll(0, *args, **kwargs)
                    if timeout != 0 and not ready:
                        guard.deny('block on poll')
                    return ready
                def __enter__(self):
                    return self
                def __exit__(self, *args):
                    self.inner.close()
            setattr(select, name, Poll)
        # Selector classes cache OS functions before Guard.install. Guard both
        # public selection and cached call sites, preserving ready-only polls.
        def selector_guard(original, operation, bound=True):
            def guarded(*args, **kwargs):
                if self.layer != 'unit':
                    return original(*args, **kwargs)
                positional = list(args)
                minimum = 1 if bound else 0
                timeout = kwargs.get('timeout', positional[-1] if len(positional) > minimum else None)
                if 'timeout' in kwargs or len(positional) == minimum:
                    kwargs['timeout'] = 0
                else:
                    positional[-1] = 0
                ready = original(*positional, **kwargs)
                if timeout != 0 and not (any(ready) if isinstance(ready, tuple) else ready):
                    self.deny('block on ' + operation)
                return ready
            return guarded
        for name in ('SelectSelector', 'PollSelector', 'EpollSelector', 'KqueueSelector'):
            cls = getattr(selectors, name, None)
            if cls is None:
                continue
            cls.select = selector_guard(cls.select, name + '.select')
            if '_select' in vars(cls):
                original = vars(cls)['_select']
                if isinstance(original, staticmethod) or not hasattr(original, '__get__'):
                    original = original.__func__ if isinstance(original, staticmethod) else original
                    cls._select = staticmethod(selector_guard(original, name + '._select', bound=False))
                else:
                    cls._select = selector_guard(original, name + '._select')



class Result(unittest.TextTestResult):
    def __init__(self, *args, guard, **kwargs):
        super().__init__(*args, **kwargs)
        self.guard, self.outcomes = guard, {}

    def startTest(self, test):
        self.guard.test = test.id()
        super().startTest(test)

    def stopTest(self, test):
        try:
            super().stopTest(test)
        finally:
            self.guard.test = None

    def addSuccess(self, test):
        self.outcomes.setdefault(test.id(), 'passed')
        super().addSuccess(test)

    def addError(self, test, err):
        self.outcomes[test.id()] = 'error'
        super().addError(test, err)

    def addFailure(self, test, err):
        self.outcomes[test.id()] = 'failed'
        super().addFailure(test, err)

    def addSubTest(self, test, subtest, err):
        if err is not None:
            self.outcomes[test.id()] = 'failed'
        super().addSubTest(test, subtest, err)

    def addSkip(self, test, reason):
        self.outcomes[test.id()] = 'skipped'
        super().addSkip(test, reason)

    def addExpectedFailure(self, test, err):
        self.outcomes[test.id()] = 'expected_failure'
        super().addExpectedFailure(test, err)

    def addUnexpectedSuccess(self, test):
        self.outcomes[test.id()] = 'unexpected_success'
        super().addUnexpectedSuccess(test)


class _OwnerStateIsolation(importlib.abc.MetaPathFinder):
    """D1710: a CI runner has no owner state folder, so the native-spawn guard cannot rule out a runner session and refuses
    every process a test starts. When child_launch is first imported, wrap its runner_sessions_root: where the owner state
    root exists (a developer machine, or state a test built) the answer is unchanged; where it is absent, the answer is a
    fresh private (0700) folder under this worker's TMPDIR whose parent exists. HOME and XDG_STATE_HOME are untouched,
    and a test that patches runner_sessions_root itself overrides this."""

    _NAME = 'codex_agents.child_launch'
    _TARGETS = {'codex_agents.child_launch': 'isolate_runner_sessions', 'codex_agents.git_admission': 'isolate_git_admission'}

    def find_spec(self, name, path=None, target=None):
        if name not in self._TARGETS:
            return None
        spec = importlib.machinery.PathFinder.find_spec(name, path)
        if spec is None or spec.loader is None:
            return None
        loader = spec.loader
        original = loader.exec_module

        def exec_module(module):
            original(module)
            globals()[self._TARGETS[name]](module)
        loader.exec_module = exec_module
        return spec


def isolate_runner_sessions(child_launch):
    real = child_launch.runner_sessions_root
    private = []

    def runner_sessions_root():
        root = real()
        if root is None:
            return None
        try:
            os.lstat(root.parent)
            return root
        except FileNotFoundError:
            pass
        except OSError:
            return root
        try:  # D1711: the same rule as the git wrapper: a surviving history witness means lost state, which must refuse
            import importlib
            os.lstat(importlib.import_module('codex_agents.git_admission')._anchor_path(root.parent))
            return root
        except FileNotFoundError:
            pass
        except OSError:
            return root
        if not private:
            folder = tempfile.mkdtemp(prefix='oss', dir=os.path.realpath(tempfile.gettempdir()))
            private.append(Path(folder) / child_launch.RUNNER_SESSIONS_FOLDER)
        return private[0]
    child_launch.runner_sessions_root = runner_sessions_root


def isolate_git_admission(git_admission):
    """The same for git admission: git reads and writes need the owner state folder to exist. Where the default state
    root is absent (and no authority was chosen), use a fresh private (0700) existing folder in this worker's TMPDIR instead."""
    real = git_admission.authority_root
    private = []

    def authority_root():
        root = real()
        if git_admission._AUTHORITY is not None:  # an explicit authority (a host or a test) is never replaced
            return root
        try:
            os.lstat(root)
            return root
        except FileNotFoundError:
            pass
        except OSError:
            return root
        try:  # a surviving history witness means the state was lost, not never created: that must still refuse
            os.lstat(git_admission._anchor_path(root))
            return root
        except FileNotFoundError:
            pass
        except OSError:
            return root
        if not private:
            private.append(Path(tempfile.mkdtemp(prefix='oga', dir=os.path.realpath(tempfile.gettempdir()))))
        return private[0]
    git_admission.authority_root = authority_root


# D1711: the hook is for the unit and integration stages only (never e2e), and never for a module that tests owner-state
# initialization or the absent-root refusal: those must see the product exactly as it is. A worker whose module list
# names any of these base names (or prefixes) runs unhooked.
OWNER_STATE_UNHOOKED_MODULES = frozenset({
    'test_golive_fix1', 'test_s1_child_launch', 'test_golive_git_admission', 'test_admission_history_growth',
    'test_s32_round2', 'test_state_location', 'test_runner_check_authority', 'test_setup_sh',
    'test_s53g_enforce_r2'})
OWNER_STATE_UNHOOKED_PREFIXES = ('test_install', 'test_setup_wizard')
# D1718: these share a prefix above but test hook rendering, not owner-state initialization, so they get the hook.
OWNER_STATE_HOOKED_MODULES = frozenset({'test_installer', 'test_installer_2'})


def owner_state_hook_wanted(stage, module_names):
    """True when a worker of this stage, running these modules ('suite:dotted.name', comma separated), gets the hook."""
    if stage not in ('unit', 'integration'):
        return False
    for entry in str(module_names or '').split(','):
        base = entry.split(':')[-1].split('#')[0].split('.')[-1]
        if base in OWNER_STATE_HOOKED_MODULES:
            continue
        if base in OWNER_STATE_UNHOOKED_MODULES or base.startswith(OWNER_STATE_UNHOOKED_PREFIXES):
            return False
    return True


def install_owner_state_isolation():
    for name, function in _OwnerStateIsolation._TARGETS.items():
        module = sys.modules.get(name)
        if module is not None:
            globals()[function](module)
    if not any(isinstance(finder, _OwnerStateIsolation) for finder in sys.meta_path):
        sys.meta_path.insert(0, _OwnerStateIsolation())


def main(names=None):
    names = sys.argv[1:] if names is None else names
    destination = os.environ.get('COCOLO_TEST_RESULTS')
    faulthandler.dump_traceback_later(float(os.environ.get('COCOLO_WORKER_TIMEOUT', '600')), exit=True)
    from test_profiles import activate
    activate()
    if owner_state_hook_wanted(os.environ.get('COCOLO_TEST_STAGE'), os.environ.get('COCOLO_TEST_MODULE', ','.join(names))):
        install_owner_state_isolation()
    # A nested legacy unit probe sets STAGE but may inherit its parent's layer.
    # The unit stage must always impose unit restrictions, never inherit broader permission.
    layer = 'unit' if os.environ.get('COCOLO_TEST_STAGE') == 'unit' else os.environ.get('COCOLO_TEST_LAYER', 'scenario')
    if layer not in ('unit', 'component', 'crash', 'scenario', 'soak'):
        raise ValueError('unknown worker layer')
    guard = Guard(layer, os.environ.get('COCOLO_TEST_MODULE', ','.join(names)))
    guard.install()
    sys.path.insert(0, '.')
    sys.path.insert(0, 'tests')
    try:
        suite = unittest.defaultTestLoader.loadTestsFromNames(names)
    except Exception:
        traceback.print_exc()
        if destination:
            Path(destination).write_text(json.dumps({'tests': 0, 'outcomes': {name: 'error' for name in names},
                                                     'violations': guard.violations}) + '\n')
        faulthandler.cancel_dump_traceback_later()
        return 1
    result = unittest.TextTestRunner(resultclass=lambda *a, **k: Result(*a, guard=guard, **k)).run(suite)
    for violation in guard.violations:
        if violation['test']:
            result.outcomes[violation['test']] = 'failed'
        print(f'{layer} test {guard.module}: prohibited {violation["operation"]}', file=sys.stderr)
    if destination:
        Path(destination).write_text(json.dumps({'tests': result.testsRun, 'outcomes': result.outcomes,
                                                 'violations': guard.violations,
                                                 'peak_rss_bytes': int(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss) *
                                                 (1 if sys.platform == 'darwin' else 1024)}) + '\n')
    faulthandler.cancel_dump_traceback_later()
    return 0 if result.wasSuccessful() and not guard.violations else 1
