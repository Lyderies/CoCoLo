"""UAB4: introspected journal/custody closure and real start failure lock balance."""
import ast
import contextlib
import functools
import inspect
from pathlib import Path
import threading
import time
from types import SimpleNamespace
import unittest
from unittest import mock

from test_framework import requirements
from tests.test_container_launch_journal import (BRIDGE, OTHER_BRIDGE, HANDLE, IDENTITY, CLAIM, EVIDENCE,
                                                 deadline_ms, fake_launcher, lease_dict, write_intent)
from codex_agents import container_launch as cl
from codex_agents import launch_journal as lj
from codex_agents.launch_journal import LaunchJournal


def resolved(node, bindings):
    """Conservative name paths: retain every possible binding across branches."""
    if isinstance(node, ast.Name):
        return {node.id} | bindings.get(node.id, set())
    if isinstance(node, ast.Attribute):
        # Only the final receiver/member pair is needed for self calls and the
        # forbidden symbol names. This finite domain also handles a = a.member
        # and mutually recursive aliases without unbounded path expansion.
        return {base.split('.')[-1] + '.' + node.attr for base in resolved(node.value, bindings)}
    return set()


def bindings_for(node, inherited=None):
    bindings = {name: set(values) for name, values in (inherited or {}).items()}
    for child in ast.walk(node):
        if isinstance(child, (ast.Import, ast.ImportFrom)):
            for alias in child.names:
                name = alias.asname or alias.name.split('.')[0]
                path = ((child.module or '') + '.' if isinstance(child, ast.ImportFrom) else '') + alias.name
                bindings.setdefault(name, set()).add(path.lstrip('.'))
    def bind(target, value):
        if isinstance(target, (ast.Tuple, ast.List)) and isinstance(value, (ast.Tuple, ast.List)):
            return any([bind(left, right) for left, right in zip(target.elts, value.elts)])
        if not isinstance(target, ast.Name):
            return False
        old = bindings.setdefault(target.id, set())
        additions = resolved(value, bindings) - old
        old.update(additions)
        return bool(additions)

    # Fixed point follows alias chains regardless of source/branch order.
    changed = True
    while changed:
        changed = False
        for child in ast.walk(node):
            if isinstance(child, (ast.Assign, ast.AnnAssign)):
                targets = child.targets if isinstance(child, ast.Assign) else [child.target]
                for target in targets:
                    changed = bind(target, child.value) or changed
    return bindings


def is_policy(node, bindings):
    return any(name.split('.')[-1] == 'network_policy' for name in resolved(node, bindings))


def is_earlier_lock(node, bindings):
    return any(name.split('.')[-1] in {'NETWORK_LOCK', '_network_lock'}
               for name in resolved(node, bindings))


def inspect_closure(source, class_name, roots):
    """Follow self methods and module helpers; reject resolved policy/lock access.

    This is a static closure within the supplied production module, not a Python
    interpreter: imported external helper implementations are outside its scope.
    Aliases from imports and simple/annotated local assignments are unioned so
    an unexecuted branch or rebinding cannot hide a forbidden acquisition.
    """
    module = ast.parse(source)
    functions = {node.name: node for node in module.body if isinstance(node, ast.FunctionDef)}
    cls = next(node for node in module.body if isinstance(node, ast.ClassDef) and node.name == class_name)
    methods = {node.name: node for node in cls.body if isinstance(node, ast.FunctionDef)}
    globals_ = bindings_for(ast.Module(body=[node for node in module.body
                                          if not isinstance(node, (ast.ClassDef, ast.FunctionDef))], type_ignores=[]))
    found_methods, found_helpers = {}, {}
    pending = [(True, name) for name in roots]
    while pending:
        method, name = pending.pop()
        found = found_methods if method else found_helpers
        if name in found:
            continue
        node = (methods if method else functions)[name]
        found[name] = node
        bindings = bindings_for(node, globals_)
        for child in ast.walk(node):
            if isinstance(child, ast.Call):
                # No argument-to-parameter analysis: refuse lock-bearing calls
                # conservatively, even in dead branches or external helpers.
                arguments = [*child.args, *(keyword.value for keyword in child.keywords)]
                if any(is_earlier_lock(part, bindings) for argument in arguments
                       for part in ast.walk(argument)):
                    raise AssertionError(class_name + ' passes earlier lock to call: ' + name)
                if is_policy(child.func, bindings):
                    raise AssertionError(class_name + ' re-enters network_policy: ' + name)
                if any(target in {lock + '.' + operation for lock in {'NETWORK_LOCK', '_network_lock'}
                                  for operation in {'acquire', '__enter__'}}
                       for target in resolved(child.func, bindings)):
                    raise AssertionError(class_name + ' acquires earlier lock: ' + name)
                for target in resolved(child.func, bindings):
                    if target.startswith('self.') and target[5:] in methods:
                        pending.append((True, target[5:]))
                    elif target in functions:
                        pending.append((False, target))
            if isinstance(child, (ast.With, ast.AsyncWith)):
                for item in child.items:
                    if is_earlier_lock(item.context_expr, bindings):
                        raise AssertionError(class_name + ' acquires earlier lock: ' + name)
    return found_methods, found_helpers


def journal_closure():
    """Discover launcher policy bodies, owner callbacks and installed custody guards."""
    source = inspect.getsource(cl)
    module = ast.parse(source)
    roots, callbacks, owner_roots = set(), set(), set()

    def collect(node):
        for call in ast.walk(node):
            if not isinstance(call, ast.Call):
                continue
            fn = call.func
            if isinstance(fn, ast.Attribute):
                if isinstance(fn.value, ast.Attribute) and fn.value.attr == 'journal':
                    roots.add(fn.attr)
                if isinstance(fn.value, ast.Name) and fn.value.id == 'owner':
                    owner_roots.add(fn.attr)
            if isinstance(fn, ast.Name) and fn.id == 'TrustedRunOwner':
                owner_roots.add('__init__')

    bindings = bindings_for(module)
    for node in ast.walk(module):
        if isinstance(node, ast.With):
            for item in node.items:
                call = item.context_expr
                if isinstance(call, ast.Call) and is_policy(call.func, bindings):
                    collect(node)
        if isinstance(node, ast.Assign):
            if any(isinstance(target, ast.Attribute) and target.attr == 'custody_guard' for target in node.targets):
                if not isinstance(node.value, ast.Attribute):
                    raise AssertionError('unresolved custody callback')
                callbacks.add(node.value.attr)

    def closure(cls, names):
        methods, helpers = inspect_closure(inspect.getsource(inspect.getmodule(cls)), cls.__name__, names)
        for node in (*methods.values(), *helpers.values()):
            collect(node)
        return {name: inspect.unwrap(getattr(cls, name)) for name in methods}, helpers

    # ProxyTransport's indirect owner callbacks are included conservatively.
    owner_roots.update(name for name, _ in inspect.getmembers(cl.TrustedRunOwner, inspect.isfunction))
    owners, _ = closure(cl.TrustedRunOwner, owner_roots)
    custody, _ = closure(cl.ContainerLauncher, callbacks)
    journals, helpers = closure(LaunchJournal, roots)
    return roots, owners, custody, journals, {name: inspect.unwrap(getattr(lj, name)) for name in helpers}


class LockTrace:
    def __init__(self):
        self.held = []
        self.events = []
        self.callbacks = []

    def enter(self, name, rank, *, recursive=False):
        if self.callbacks and name in {'network', 'policy'}:
            raise AssertionError('journal/custody callback re-enters network_policy: ' + self.callbacks[-1])
        if name == 'policy' and any(row[0] == name for row in self.held):
            raise AssertionError('nested network_policy flock')
        if self.held and rank < self.held[-1][1] and not recursive:
            raise AssertionError('reverse lock order: ' + repr((self.held, name)))
        self.held.append((name, rank))
        self.events.append(('acquire', name, threading.get_ident()))

    def leave(self, name):
        if not self.held or self.held[-1][0] != name:
            raise AssertionError('unbalanced release: ' + name)
        self.held.pop()
        self.events.append(('release', name, threading.get_ident()))

    @contextlib.contextmanager
    def scope(self, name, rank):
        self.enter(name, rank)
        try:
            yield
        finally:
            self.leave(name)


class RecordedLock:
    def __init__(self, lock, trace, name, rank):
        self.lock, self.trace, self.name, self.rank = lock, trace, name, rank
        self.depth = 0
        self.acquired = self.released = 0
        self.nested = []

    def acquire(self, blocking=True, timeout=-1):
        # Bound a deliberate non-reentrant mutation without mistaking its timeout
        # for success. The assertions require the nested acquisition itself.
        if self.trace.callbacks and self.name == 'network':
            raise AssertionError('journal/custody callback re-enters network_policy')
        result = self.lock.acquire(blocking, min(timeout, 0.05) if timeout >= 0 else timeout)
        if self.depth:
            self.nested.append(result)
        if result:
            self.trace.enter(self.name, self.rank, recursive=bool(self.depth))
            self.depth += 1
            self.acquired += 1
        return result

    def release(self):
        self.trace.leave(self.name)
        self.depth -= 1
        self.released += 1
        self.lock.release()

    def __enter__(self):
        if not self.acquire(timeout=0.05):
            raise AssertionError('required nested acquisition failed')
        return self

    def __exit__(self, *args):
        self.release()


class LockOrderTests(unittest.TestCase):
    __why_not_scenario__ = 'Fake engine start and real temporary launch journal exercise launcher failure and custody; lock instrumentation needs direct boundaries.'

    def setUp(self):
        self.launcher = fake_launcher(self)
        with mock.patch.object(lj, 'runner_identity', return_value={
                'pid': 424242, 'birth': 'fake-birth', 'boot': 'a' * 32}):
            self.token = write_intent(self.launcher)
        self.journal.admitted(self.token, BRIDGE, deadline_ms())
        self.name = self.journal.entry(self.token)['container_name']
        self.trace = LockTrace()
        original = self.launcher._network_lock
        self.network = RecordedLock(original, self.trace, 'network', 0)
        self.launcher._network_lock = self.network
        if original is cl.NETWORK_LOCK:
            self.enterContext(mock.patch.object(cl, 'NETWORK_LOCK', self.network))
        self.journal._gate = RecordedLock(self.journal._gate, self.trace, 'journal', 3)
        self.manager = SimpleNamespace(authority_dir=Path(self.workspace).parent / 'authority',
                                       network_name=lambda token: 'fake-' + token,
                                       _inspect_network=lambda name: None)
        real_policy = cl.network_policy

        @contextlib.contextmanager
        def policy(*args, **kwargs):
            with self.trace.scope('policy', 1), real_policy(*args, **kwargs):
                yield
        self.enterContext(mock.patch.object(cl, 'network_policy', policy))
        self.enterContext(mock.patch.object(self.launcher, 'networks_for', return_value=self.manager))

    def instrument(self, cls, methods, seen):
        for name, method in methods.items():
            def wrapped(instance, *args, __name=name, __method=method, **kwargs):
                seen.add(__name)
                self.trace.callbacks.append(__name)
                try:
                    return __method(instance, *args, **kwargs)
                finally:
                    self.trace.callbacks.pop()
            functools.update_wrapper(wrapped, method)
            self.enterContext(mock.patch.object(cls, name, wrapped))

    @requirements('G4E2-ORDER')
    def test_static_closure_resolves_aliases_helpers_and_earlier_locks(self):
        cases = {
            'renamed policy import': 'from .container_launch import network_policy as policy\ndef helper(self):\n    with policy(None): pass',
            'local policy alias': 'def helper(self):\n    alias = network_policy\n    alias(None)',
            'module alias': 'from . import container_launch as launch\ndef helper(self):\n    alias = launch.network_policy\n    alias(None)',
            'renamed lock import': 'from .container_launch import NETWORK_LOCK as lock\ndef helper(self):\n    with lock: pass',
            'local lock alias': 'def helper(self):\n    lock = self._network_lock\n    lock.acquire()',
            'bound acquire alias': 'def helper(self):\n    take = NETWORK_LOCK.acquire\n    take()',
            'tuple aliases': 'def helper(self):\n    policy, lock = network_policy, NETWORK_LOCK\n    policy(None)',
            'unexecuted lock branch': 'def helper(self):\n    if False:\n        with NETWORK_LOCK: pass',
            'annotated lock alias': 'def helper(self):\n    lock: object = NETWORK_LOCK\n    with lock: pass',
            'helper lock argument': 'def leaf(lock):\n    lock.acquire()\ndef helper(self):\n    if False:\n        leaf(NETWORK_LOCK)',
            'helper keyword lock alias': 'def leaf(lock):\n    lock.acquire()\ndef helper(self):\n    alias = NETWORK_LOCK\n    if False:\n        leaf(lock=alias)',
            'unresolved helper lock argument': 'def helper(self):\n    if False:\n        external_helper(self._network_lock)',
        }
        for label, body in cases.items():
            with self.subTest(label=label):
                source = body + '\nclass Journal:\n    def entry(self):\n        helper(self)\n'
                with self.assertRaisesRegex(AssertionError, 'earlier lock|re-enters network_policy'):
                    inspect_closure(source, 'Journal', {'entry'})
        with self.assertRaisesRegex(AssertionError, 'earlier lock'):
            inspect_closure(
                'def helper(lock):\n    lock.acquire()\nclass Journal:\n    def entry(self):\n        if False:\n            helper(NETWORK_LOCK)\n',
                'Journal', {'entry'})
        methods, helpers = inspect_closure(
            'def leaf(): pass\ndef helper():\n    runner = runner.unbound\n    leaf()\nclass Journal:\n    def entry(self):\n        local = helper\n        local()\n',
            'Journal', {'entry'})
        self.assertEqual({'entry'}, set(methods))
        self.assertEqual({'helper', 'leaf'}, set(helpers))

    @requirements('G4E2-ORDER')
    def test_introspected_policy_journal_and_custody_closure_obeys_order(self):
        roots, owners, custody, journals, helpers = journal_closure()
        self.assertIn('_read_entry', helpers)
        self.assertEqual({'entry', 'entries', 'custody_closed'}, roots)
        self.assertEqual({'_custody_release_allowed'}, set(custody))
        self.assertTrue({'__init__', 'prepare', 'release', 'read_record', 'phase'} <= set(owners))
        self.assertIn('_network_lock', inspect.getdoc(inspect.unwrap(self.original_policy)))
        # The journal closure also includes _read's version-1 marker branch.
        # Add a synthetic legacy process entry so entries() exercises it too.
        self.journal.claimed(OTHER_BRIDGE, run_handle=HANDLE, attempt=1, host_client='codex-host-v1',
                             lease=lease_dict(), identity_digest=IDENTITY, claim_request_id=CLAIM,
                             storage_evidence=EVIDENCE, workspace=None)
        self.journal.spawning(OTHER_BRIDGE)
        self.journal.launched(OTHER_BRIDGE, 424243, 'fake-child-birth', '0' * 32)
        self.journal.process_intent('pit_' + 'f' * 32, run_handle=HANDLE, attempt=1,
                                    host_client='codex-host-v1', lease=lease_dict(),
                                    identity_digest=IDENTITY, claim_request_id=CLAIM,
                                    storage_evidence=EVIDENCE, workspace=None)
        seen_journal, seen_custody = set(), set()
        self.instrument(LaunchJournal, journals, seen_journal)
        seen_helpers = set()
        self.instrument(lj, helpers, seen_helpers)
        self.instrument(cl.ContainerLauncher, custody, seen_custody)
        self.launcher.runtime.custody_guard = self.launcher._custody_release_allowed
        # ProxyTransport's owner adapter calls these indirectly during retirement.
        # Exercise their production bodies over synthetic owner state and manager.
        owner_callbacks = {'stop', 'recover', 'before_unlock'}
        seen_owner = set()
        self.instrument(cl.TrustedRunOwner, {name: owners[name] for name in owner_callbacks}, seen_owner)
        owner = object.__new__(cl.TrustedRunOwner)
        owner.manager, owner.token, owner.deadline = self.manager, self.token, None
        owner.path = Path(self.manager.authority_dir) / 'fake-owner.json'
        owner.public_path = Path(self.manager.authority_dir) / 'public' / 'ca.pem'
        owner.data = {'version': 1, 'token': self.token, 'phase': 'registered'}
        self.manager.release_project_if_unused = lambda: SimpleNamespace(outcome='absent')
        with self.network, cl.network_policy(self.manager), self.trace.scope('owner', 2):
            self.assertIsNotNone(self.journal.entry(self.token))
            self.assertTrue(self.launcher.runtime._login_custody_closed(self.name))
            self.journal.runner_custody(self.token)
            self.assertFalse(self.launcher.runtime._login_custody_closed(self.name))
            self.assertFalse(self.launcher.runtime._login_custody_closed('missing'))
            self.journal.stopping(self.token)
            self.journal.stopped(self.token, True, 'fake child gone')
            self.assertTrue(self.launcher.runtime._login_custody_closed(self.name))
            self.assertTrue(owner.stop(None))
            with mock.patch.object(self.manager, '_inspect_network', side_effect=[
                    {'labels': {'cocolo.network-owner': 'fake-owner'}}, None]):
                def release_run(token):
                    self.assertEqual(self.token, token)
                    self.assertEqual([('network', 0), ('policy', 1), ('network', 0), ('owner', 2)],
                                     self.trace.held)
                    self.assertIn('stop', self.trace.callbacks)
                    return SimpleNamespace(outcome='removed')
                with mock.patch.object(self.manager, 'release_run', create=True, side_effect=release_run) as release:
                    owner.data['owner_id'] = 'fake-owner'
                    self.assertTrue(owner.stop(None))
                    release.assert_called_once_with(self.token)
            self.assertTrue(owner.recover(None))
            owner.before_unlock()
        self.assertEqual(owner_callbacks, seen_owner)
        self.assertEqual(set(journals), seen_journal, 'every introspected journal method must execute')
        self.assertEqual(set(custody), seen_custody)
        self.assertEqual(set(helpers), seen_helpers, 'every introspected journal helper must execute')
        self.assertEqual([], self.trace.held)
        self.assertEqual(self.network.acquired, self.network.released)
        self.assertTrue(any(event[:2] == ('acquire', 'journal') for event in self.trace.events))

    @requirements('G4E2-ORDER')
    def test_instrumented_locks_reject_reverse_order_before_policy_entry(self):
        with self.journal._gate:
            with self.assertRaisesRegex(AssertionError, 'reverse lock order'):
                with cl.network_policy(self.manager):
                    self.fail('reverse order reached policy')
        self.assertEqual([], self.trace.held)
        self.assertFalse(Path(self.manager.authority_dir).exists())

    # Preserve the original for introspection after setUp installs its wrapper.
    original_policy = staticmethod(cl.network_policy)

    @requirements('G4E2-REENTRANT')
    def test_start_failure_releases_network_with_successful_balanced_nested_lock(self):
        at_prepare, at_release, networks = [], [], set()
        launcher, trace, token = self.launcher, self.trace, self.token

        class Owner:
            def __init__(owner, launcher, runtime, manager, token, *, spec):
                owner.runtime = runtime
                owner.manager = manager
                owner.data = {'project': runtime.project_id, 'token': token,
                              'owner_id': 'fake-owner', 'phase': 'registered'}
                owner.transport = SimpleNamespace(_retirement=threading.Event(), _active=True)

            def prepare(owner, spec, provider):
                networks.add(token)
                owner.data['phase'] = 'network-prepared'
                at_prepare.append((threading.get_ident(), launcher._network_lock.depth))
                raise ValueError('fake preparation failed after network acquisition')

            def read_record(owner):
                at_release.append((threading.get_ident(), launcher._network_lock.depth))
                return dict(owner.data)

            def release(owner, deadline):
                # A fake acquired network, released through real _release_network.
                if token not in networks:
                    return False
                networks.remove(token)
                owner.data['phase'] = 'released'
                return True

        with mock.patch.object(cl, 'TrustedRunOwner', Owner):
            with self.assertRaises(cl.ContainerLaunchRefused) as refused:
                launcher.start(BRIDGE, ('fake-client',), workspace=self.workspace, run_tag='0' * 32,
                               deadline_ns=time.monotonic_ns() + 30_000_000_000, provider='codex')
        self.assertEqual('invalid_spec', refused.exception.reason)
        self.assertFalse(refused.exception.may_exist)
        self.assertEqual([(threading.get_ident(), 2)], at_prepare)
        self.assertEqual([(threading.get_ident(), 3)], at_release)
        self.assertEqual(set(), networks, 'the acquired fake network must be released')
        self.assertNotIn(token, launcher._network_runs)
        self.assertTrue(self.network.nested)
        self.assertTrue(all(self.network.nested), self.network.nested)
        self.assertEqual(0, self.network.depth)
        self.assertEqual(self.network.acquired, self.network.released)
        self.assertEqual([], trace.held)
        acquired = []

        def other_thread():
            result = self.network.lock.acquire(timeout=1)
            acquired.append(result)
            if result:
                self.network.lock.release()
        thread = threading.Thread(target=other_thread)
        thread.start()
        thread.join(5)
        self.assertFalse(thread.is_alive())
        self.assertEqual([True], acquired, 'lock must be free to another thread after failure')
        self.assertEqual([], self.podman.commands('create'))
