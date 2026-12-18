"""D1325: selected writer authority and trusted VM completion, with no provider implementation."""
import ast
from dataclasses import replace
import inspect
import sys
import os
from pathlib import Path
import tempfile
import unittest
from unittest import mock

import tests.support  # noqa: F401
from test_framework import requirements
from codex_agents import child_launch, container_launch, login_store
from codex_agents.adapters.codex import CodexAdapter
from tests.test_container_launch_journal import fake_launcher

A, B = 'a' * 64, 'b' * 64


def _kill_owned_child(pid):
    """Only the kernel's unreaped-child relationship authorizes a fixture signal."""
    import signal
    try:
        exited = os.waitid(os.P_PID, pid, os.WEXITED | os.WNOHANG | os.WNOWAIT)
    except ChildProcessError:
        return
    if exited is None:
        os.kill(pid, signal.SIGKILL)


def _cleanup_linux_fixture(processes, writer, libc, prior):
    """Bounded exact-PID fake cleanup; always restore the harness subreaper."""
    import subprocess
    import time
    try:
        for process in processes:
            if process is None:
                continue
            try:
                if process.returncode is None:
                    _kill_owned_child(process.pid)
                process.wait(timeout=3)
            except (OSError, subprocess.TimeoutExpired):
                pass
        if isinstance(writer, Path):
            try:
                writer = int(writer.read_text())
            except (OSError, ValueError):
                writer = None
        if writer is not None:
            try:
                _kill_owned_child(writer)
            except ProcessLookupError:
                pass
            deadline = time.monotonic() + 3
            while time.monotonic() < deadline:
                try:
                    child, _ = os.waitpid(writer, os.WNOHANG)
                except ChildProcessError:
                    break
                if child:
                    break
                time.sleep(0.01)
    finally:
        if libc.prctl(36, prior, 0, 0, 0) != 0:
            raise AssertionError('failed to restore fixture subreaper')


class BindingTests(unittest.TestCase):
    __why_not_scenario__ = 'Selected-writer lease and binder refusal matrix on private temporary state; owner-flow cases share this module.'
    def setUp(self):
        self.temp = self.enterContext(tempfile.TemporaryDirectory())
        self.store = login_store.LoginStore(Path(self.temp).resolve() / 'state')

    def reserve(self, provider='codex', name='primary'):
        selected = self.store.reserve(provider, name)
        self.addCleanup(selected.writer.finish, gone=True)
        return selected

    def controller(self, source=None):
        api = getattr(login_store, 'VMLoginController', None)
        self.assertTrue(callable(api), 'trusted VM sign-in controller is missing')
        return api(self.store, identity_source=source)

    @requirements('U21-B1', 'GL-ID-1')
    def test_bind_without_writer_refuses_and_preserves_hold(self):
        self.store.hold_identity_mismatch('codex', 'primary', container='cocolo-test')
        held = self.store.root / 'login-identities/codex-primary.held'
        before = held.read_bytes()
        with self.assertRaises(ValueError):
            self.store.bind_identity('codex', 'primary', A)
        self.assertEqual(before, held.read_bytes())
        self.assertFalse(held.with_suffix('.identity').exists())

    @requirements('U21-B1', 'GL-ID-1')
    def test_only_current_exact_writer_can_bind(self):
        self.assertIn('selected', inspect.signature(self.store.bind_identity).parameters)
        current = self.reserve()
        other = self.reserve(name='other')
        foreign_store = login_store.LoginStore(Path(self.temp).resolve() / 'foreign')
        foreign = foreign_store.reserve('codex', 'primary')
        self.addCleanup(foreign.writer.finish, gone=True)
        self.store.hold_identity_mismatch('codex', 'primary', container='cocolo-test')
        held = self.store.root / 'login-identities/codex-primary.held'
        before = held.read_bytes()
        for selected in (self.store.login('codex', 'primary'), other, foreign,
                         replace(current, writer=other.writer)):
            with self.subTest(selected=selected):
                with self.assertRaises(ValueError):
                    self.store.bind_identity('codex', 'primary', A, selected=selected)
                self.assertEqual(before, held.read_bytes())
                self.assertIsNone(self.store.bound_identity('codex', 'primary'))
        current.writer.finish(gone=True)
        replacement = self.reserve()
        with self.assertRaises(ValueError):
            self.store.bind_identity('codex', 'primary', A, selected=current)
        self.assertEqual(before, held.read_bytes())
        self.store.bind_identity('codex', 'primary', B, selected=replacement)
        self.assertEqual(B, self.store.bound_identity('codex', 'primary'))
        self.assertFalse(held.exists())
        # A still-open fd for a replaced marker is no longer the current writer.
        lock = self.store.root / 'login-locks/codex-primary.lock'
        lock.unlink()
        successor = self.reserve()
        with self.assertRaises(ValueError):
            self.store.bind_identity('codex', 'primary', A, selected=replacement)
        self.assertEqual(B, self.store.bound_identity('codex', 'primary'))
        self.assertTrue(successor.writer.active)

    @requirements('U21-B2', 'GL-ID-1')
    def test_completion_success_observes_selected_login_with_writer(self):
        for provider in ('codex', 'claude'):
            events = []
            def commit(selected):
                self.assertEqual((provider, 'primary'), (selected.provider, selected.name))
                self.assertTrue(selected.writer.active)
                with self.assertRaises(login_store.LoginBusy):
                    self.store.reserve(provider, 'primary')
                events.append('commit')
                return True
            def observe(selected):
                self.assertEqual(['commit'], events)
                self.assertTrue(selected.writer.active)
                events.append('observe')
                return A
            source = mock.Mock(observe=mock.Mock(side_effect=observe))
            result = self.controller(source).sign_in(provider, 'primary', commit_credentials=commit)
            self.assertEqual(['commit', 'observe'], events)
            self.assertEqual(A, self.store.bound_identity(provider, 'primary'))
            self.assertIn('bound', result)
            self.reserve(provider).writer.finish(gone=True)

    @requirements('U21-B2', 'GL-ID-1')
    def test_default_unobservable_failure_and_invalid_identity_leave_unbound(self):
        for source in (None, mock.Mock(observe=mock.Mock(return_value=None)),
                       mock.Mock(observe=mock.Mock(side_effect=RuntimeError('SECRET'))),
                       mock.Mock(observe=mock.Mock(return_value='not-an-identity'))):
            with self.subTest(source=source):
                result = self.controller(source).sign_in('codex', 'primary', commit_credentials=lambda s: True)
                self.assertIsNone(self.store.bound_identity('codex', 'primary'))
                self.assertIn('unbound', result)
                self.assertNotIn('SECRET', result)
        source = mock.Mock()
        result = self.controller(source).sign_in('codex', 'primary', commit_credentials=lambda s: False)
        source.observe.assert_not_called()
        self.assertIn('unbound', result)

    @requirements('U21-B2', 'GL-ID-1')
    def test_resign_in_invalidates_before_commit_and_replaces_only_on_observation(self):
        source = mock.Mock(observe=mock.Mock(return_value=A))
        controller = self.controller(source)
        controller.sign_in('codex', 'primary', commit_credentials=lambda s: True)
        def commit(selected):
            self.assertIsNone(self.store.bound_identity('codex', 'primary'))
            return True
        source.observe.return_value = None
        controller.sign_in('codex', 'primary', commit_credentials=commit)
        self.assertIsNone(self.store.bound_identity('codex', 'primary'))
        self.store.hold_identity_mismatch('codex', 'primary', container='cocolo-test')
        controller.sign_in('codex', 'primary', commit_credentials=commit)
        self.assertTrue((self.store.root / 'login-identities/codex-primary.held').exists())
        source.observe.return_value = B
        controller.sign_in('codex', 'primary', commit_credentials=commit)
        self.assertEqual(B, self.store.bound_identity('codex', 'primary'))

    @requirements('U21-B2', 'GL-ID-1')
    def test_crash_after_credential_commit_leaves_no_old_binding(self):
        source = mock.Mock(observe=mock.Mock(return_value=A))
        controller = self.controller(source)
        controller.sign_in('codex', 'primary', commit_credentials=lambda s: True)
        class Crash(BaseException):
            pass
        committed = []
        def commit(selected):
            self.assertIsNone(self.store.bound_identity('codex', 'primary'))
            committed.append(selected.name)
            raise Crash()
        source.observe.reset_mock()
        with self.assertRaises(Crash):
            controller.sign_in('codex', 'primary', commit_credentials=commit)
        self.assertEqual(['primary'], committed)
        source.observe.assert_not_called()
        self.assertIsNone(login_store.LoginStore(self.store.root).bound_identity('codex', 'primary'))
        self.reserve().writer.finish(gone=True)

    @requirements('U21-B2', 'GL-ID-1')
    def test_invalidation_failure_never_commits_or_claims_the_old_binding_is_gone(self):
        source = mock.Mock(observe=mock.Mock(return_value=A))
        controller = self.controller(source)
        controller.sign_in('codex', 'primary', commit_credentials=lambda s: True)
        commit = mock.Mock(return_value=True)
        source.observe.reset_mock()
        with mock.patch.object(self.store, '_invalidate_sign_in_identity', side_effect=OSError('SECRET')):
            result = controller.sign_in('codex', 'primary', commit_credentials=commit)
        self.assertIn('could not start', result)
        self.assertNotIn('unbound', result)
        self.assertNotIn('SECRET', result)
        self.assertEqual(A, self.store.bound_identity('codex', 'primary'))
        commit.assert_not_called()
        source.observe.assert_not_called()
        selected = self.reserve()
        with self.assertRaises(login_store.LoginBusy):
            controller.sign_in('codex', 'primary', commit_credentials=commit)
        self.assertTrue(selected.writer.active)
        self.assertEqual(A, self.store.bound_identity('codex', 'primary'))
        commit.assert_not_called()

    @requirements('U21-B2', 'GL-ID-1')
    def test_failure_after_binding_is_written_never_reports_unbound_while_bound(self):
        # Stage B decision 1 (D1329): the identity file is replaced, then a later step (the folder sync) fails.
        real = login_store._write_private

        def write_then_fail(path, text):
            real(path, text)
            raise OSError(5, 'folder sync failed')
        source = mock.Mock(observe=mock.Mock(return_value=A))
        with mock.patch.object(login_store, '_write_private', write_then_fail):
            result = self.controller(source).sign_in('codex', 'primary', commit_credentials=lambda s: True)
        self.assertIn('unbound', result)
        self.assertIsNone(self.store.bound_identity('codex', 'primary'), 'reported unbound while still bound')
        # If even forgetting the binding fails, the owner is told the state is uncertain, never 'unbound'.
        with mock.patch.object(login_store, '_write_private', write_then_fail), \
                mock.patch.object(login_store.LoginStore, '_invalidate_sign_in_identity',
                                  side_effect=[None, OSError(5, 'unlink failed')]):
            result = self.controller(source).sign_in('codex', 'primary', commit_credentials=lambda s: True)
        self.assertNotIn('unbound', result)
        self.assertIn('sign in to this login again', result)

    @requirements('U21-B2', 'GL-ID-1')
    def test_stale_completion_never_reports_unbound_over_a_bound_successor(self):
        # D1332 (stage B confirm review): a sign-in that lost its writer must not say 'unbound' when the later
        # sign-in that took over has already bound the login, at the bind step or any earlier step.
        def take_over(selected):
            selected.writer.finish(gone=True)
            self.successor = self.reserve()
            self.store.bind_identity('codex', 'primary', B, selected=self.successor)

        def at_observe(selected):
            take_over(selected)
            return A

        def at_commit(selected):
            take_over(selected)
            return False

        for step, identity, commit in (('bind', mock.Mock(observe=mock.Mock(side_effect=at_observe)), lambda s: True),
                                       ('commit', mock.Mock(), at_commit)):
            with self.subTest(step=step):
                result = self.controller(identity).sign_in('codex', 'primary', commit_credentials=commit)
                self.assertNotIn('unbound', result)
                self.assertIn('later sign-in', result)
                self.assertEqual(B, self.store.bound_identity('codex', 'primary'))
                self.assertTrue(self.successor.writer.active)
                self.successor.writer.finish(gone=True)
        with mock.patch.object(self.store, 'bound_identity', side_effect=OSError('unreadable')):
            def lose(selected):
                selected.writer.finish(gone=True)
                self.successor = self.reserve()
                return A
            result = self.controller(mock.Mock(observe=mock.Mock(side_effect=lose))).sign_in(
                'codex', 'primary', commit_credentials=lambda s: True)
        self.assertNotIn('unbound', result)
        self.assertIn('check its status', result)
        self.successor.writer.finish(gone=True)

    @requirements('U21-B2', 'GL-ID-1')
    def test_stale_completion_cannot_bind_or_release_successor(self):
        def observe(selected):
            selected.writer.finish(gone=True)
            self.successor = self.reserve()
            return A
        result = self.controller(mock.Mock(observe=mock.Mock(side_effect=observe))).sign_in(
            'codex', 'primary', commit_credentials=lambda s: True)
        self.assertIn('unbound', result)
        self.assertIsNone(self.store.bound_identity('codex', 'primary'))
        self.assertTrue(self.successor.writer.active)
        with self.assertRaises(login_store.LoginBusy):
            self.store.reserve('codex', 'primary')

    @requirements('U21-B2')
    def test_container_sign_in_refuses_before_any_launch_or_reservation(self):
        launcher = fake_launcher(self)
        store = mock.Mock()
        launcher.start = mock.Mock()
        with self.assertRaisesRegex(container_launch.ContainerLaunchRefused,
                                    'CoCoLo sign-in happens in the VM controller'):
            launcher.start_provider('unused', CodexAdapter(), store, 'primary', login=True,
                                    workspace=self.workspace, run_tag='unused', deadline_ns=1)
        store.start.assert_not_called()
        launcher.start.assert_not_called()
        self.assertIsNone(container_launch.SETTINGS)


class FakePersistence:
    """H-N20 fake trusted credential persistence: writes a placeholder into the selected login folder only."""
    available = True

    def __init__(self, test, *, crash=None, result=True):
        self.test, self.crash, self.result, self.calls = test, crash, result, []

    def commit(self, selected):
        self.test.assertTrue(selected.writer.active)
        (selected.path / 'fake-credential').write_text(f'placeholder-{len(self.calls)}\n')
        self.calls.append((selected.provider, selected.name))
        if self.crash is not None:
            raise self.crash
        return self.result


class FakeSource:
    def __init__(self, *values):
        self.values, self.seen = list(values), []

    def observe(self, selected):
        self.seen.append((selected.provider, selected.name, selected.writer.active))
        value = self.values.pop(0)
        return value(selected) if callable(value) else value


class OwnerSignInEntryTests(unittest.TestCase):
    __why_not_scenario__ = 'Trusted owner entry exercised with fake persistence and identity sources against real private state and leases.'
    """H-N20 / H-U21-B-1 (provider-independent): the owner VM sign-in entry is the production caller of
    VMLoginController.sign_in. Fakes only: no provider persistence or identity source ships (D1325)."""

    def setUp(self):
        self.temp = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.state = self.temp / 'state'
        self.markers = (str(self.temp / 'absent-a'), str(self.temp / 'absent-b'))
        self.enterContext(mock.patch.dict(os.environ))
        os.environ.pop('COCOLO_CHILD_SESSION', None)

    def entry(self, provider='codex', name='primary', **kwargs):
        api = getattr(login_store, 'owner_vm_sign_in', None)
        self.assertTrue(callable(api), 'the owner VM sign-in entry is missing')
        with mock.patch.object(login_store, 'SIGN_IN_CONTAINMENT_MARKERS', self.markers):
            return api(self.state, provider, name, **kwargs)

    def store(self):
        return login_store.LoginStore(self.state)

    @requirements('N20-1', 'GL-ID-1')
    def test_entry_calls_the_controller_for_the_selected_writer_and_binds(self):
        for provider in ('codex', 'claude'):
            with self.subTest(provider=provider):
                persistence, source = FakePersistence(self), FakeSource(A)
                real = login_store.VMLoginController.sign_in
                calls = []

                def spy(controller, *args, **kwargs):
                    calls.append((controller.identity_source, args))
                    return real(controller, *args, **kwargs)
                with mock.patch.object(login_store.VMLoginController, 'sign_in', spy), \
                        mock.patch.object(login_store.LoginStore, 'bind_identity',
                                          autospec=True, side_effect=login_store.LoginStore.bind_identity) as bind:
                    result = self.entry(provider, persistence=persistence, identity_source=source)
                self.assertEqual([(source, (provider, 'primary'))], calls)
                self.assertEqual(1, bind.call_count, 'the existing lease-checked binder is used, once')
                self.assertEqual([(provider, 'primary')], persistence.calls)
                self.assertEqual([(provider, 'primary', True)], source.seen)
                self.assertIn('bound', result)
                self.assertNotIn('unbound', result)
                self.assertEqual(A, self.store().bound_identity(provider, 'primary'))
                # The writer is released after the entry returns.
                self.store().reserve(provider, 'primary').writer.finish(gone=True)

    @requirements('N20-1', 'GL-ID-1')
    def test_production_identity_source_is_unobservable_and_says_nothing_was_bound(self):
        persistence = FakePersistence(self)
        with mock.patch.object(login_store.TrustedIdentitySource, 'observe',
                               autospec=True, side_effect=login_store.TrustedIdentitySource.observe) as observe:
            result = self.entry(persistence=persistence)
        self.assertEqual(1, observe.call_count, 'the production default source was consulted')
        self.assertIn('unbound', result)
        self.assertIsNone(self.store().bound_identity('codex', 'primary'))
        for source in (FakeSource(None), FakeSource('A' * 64), FakeSource(lambda s: (_ for _ in ()).throw(
                RuntimeError('SECRET-TOKEN')))):
            result = self.entry(persistence=FakePersistence(self), identity_source=source)
            self.assertIn('unbound', result)
            self.assertNotIn('SECRET', result)
            self.assertIsNone(self.store().bound_identity('codex', 'primary'))
        source = FakeSource(A)
        result = self.entry(persistence=FakePersistence(self, result=False), identity_source=source)
        self.assertIn('unbound', result)
        self.assertEqual([], source.seen, 'no observation after a failed credential commit')

    @requirements('N20-2', 'GL-ID-1')
    def test_without_provider_persistence_the_entry_is_switched_off_and_changes_nothing(self):
        self.entry(persistence=FakePersistence(self), identity_source=FakeSource(A))
        lock = self.state / 'login-locks/codex-primary.lock'
        before = {p: p.read_bytes() for p in self.state.rglob('*') if p.is_file()}
        for persistence in (None, login_store.TrustedCredentialPersistence(), object()):
            with self.subTest(persistence=persistence), \
                    mock.patch.object(login_store.VMLoginController, 'sign_in') as sign_in:
                result = self.entry(persistence=persistence, identity_source=FakeSource(B))
                sign_in.assert_not_called()
                self.assertIn('not available yet', result)
                self.assertIn('nothing was changed', result)
        self.assertEqual(before, {p: p.read_bytes() for p in self.state.rglob('*') if p.is_file()})
        self.assertEqual(A, self.store().bound_identity('codex', 'primary'))
        self.assertTrue(lock.exists())
        self.assertIsNot(login_store.TrustedCredentialPersistence.available, True)
        self.assertIsNot(login_store.TrustedCredentialPersistence().commit(None), True)

    @requirements('N20-3', 'GL-ID-1')
    def test_re_sign_in_replaces_the_binding_only_through_the_entry(self):
        self.entry(persistence=FakePersistence(self), identity_source=FakeSource(A))
        self.assertEqual(A, self.store().bound_identity('codex', 'primary'))
        # A bind outside the entry (no writer) changes nothing.
        with self.assertRaises(ValueError):
            self.store().bind_identity('codex', 'primary', B)
        self.assertEqual(A, self.store().bound_identity('codex', 'primary'))
        # An unobservable re-sign-in forgets the old account; it is never kept as a guess.
        self.entry(persistence=FakePersistence(self), identity_source=FakeSource(None))
        self.assertIsNone(self.store().bound_identity('codex', 'primary'))
        self.store().hold_identity_mismatch('codex', 'primary', container='cocolo-test')
        result = self.entry(persistence=FakePersistence(self), identity_source=FakeSource(B))
        self.assertIn('bound', result)
        self.assertEqual(B, self.store().bound_identity('codex', 'primary'))
        self.assertFalse((self.state / 'login-identities/codex-primary.held').exists())

    @requirements('N20-3', 'GL-ID-1')
    def test_crash_after_persistence_leaves_the_login_unbound_and_resign_in_recovers(self):
        self.entry(persistence=FakePersistence(self), identity_source=FakeSource(A))

        class Crash(BaseException):
            pass
        source = FakeSource(B)
        persistence = FakePersistence(self, crash=Crash())
        with self.assertRaises(Crash):
            self.entry(persistence=persistence, identity_source=source)
        self.assertEqual([('codex', 'primary')], persistence.calls, 'credentials were persisted before the crash')
        self.assertEqual([], source.seen)
        self.assertIsNone(login_store.LoginStore(self.state).bound_identity('codex', 'primary'))
        result = self.entry(persistence=FakePersistence(self), identity_source=FakeSource(B))
        self.assertIn('bound', result)
        self.assertEqual(B, self.store().bound_identity('codex', 'primary'))

    @requirements('N20-3', 'GL-ID-1')
    def test_stale_completion_through_the_entry_neither_binds_nor_releases_the_successor(self):
        successor = []

        def lose(selected):
            selected.writer.finish(gone=True)
            successor.append(self.store().reserve('codex', 'primary'))
            return A
        result = self.entry(persistence=FakePersistence(self), identity_source=FakeSource(lose))
        self.addCleanup(successor[0].writer.finish, gone=True)
        self.assertIn('unbound', result)
        self.assertIsNone(self.store().bound_identity('codex', 'primary'))
        self.assertTrue(successor[0].writer.active)
        # While the successor holds the writer, the entry refuses plainly and changes nothing.
        persistence = FakePersistence(self)
        result = self.entry(persistence=persistence, identity_source=FakeSource(B))
        self.assertIn('could not be reserved', result)
        self.assertIn('no credential or binding was changed', result)
        self.assertEqual([], persistence.calls)
        self.assertTrue(successor[0].writer.active)

    def snapshot(self):
        return {str(p.relative_to(self.state)): (None if p.is_dir() else p.read_bytes()) for p in self.state.rglob('*')}

    def marker_view(self, present=(), unreadable=()):
        """Fake filesystem view of the PRODUCTION containment markers only: each listed path alone is present or its
        lookup fails with PermissionError; every other production marker is absent; other paths are real."""
        production = {str(path) for path in login_store.SIGN_IN_CONTAINMENT_MARKERS}
        real_exists, real_lstat = os.path.exists, os.lstat

        def name(path):
            return os.fspath(path) if isinstance(path, (str, bytes, os.PathLike)) else path

        def exists(path):
            if name(path) in production:
                return name(path) in present
            return real_exists(path)

        def lstat(path, *args, **kwargs):
            if name(path) in production:
                if name(path) in unreadable:
                    raise PermissionError(13, 'Permission denied', name(path))
                if name(path) in present:
                    return real_lstat(self.temp)
                raise FileNotFoundError(2, 'No such file or directory', name(path))
            return real_lstat(path, *args, **kwargs)
        return mock.patch.object(child_launch.os, 'lstat', lstat), mock.patch.object(child_launch.os.path, 'exists', exists)

    def production_entry(self, state, **view):
        """One isolated case against the production marker set (not patched): fresh state, cleared environment."""
        state.parent.mkdir()
        persistence, source = FakePersistence(self), FakeSource(A)
        lstat, exists = self.marker_view(**view)
        with lstat, exists, mock.patch.object(login_store.VMLoginController, 'sign_in',
                                              return_value='controller reached') as sign_in:
            result = login_store.owner_vm_sign_in(state, 'codex', 'primary',
                                                  persistence=persistence, identity_source=source)
        return result, sign_in, persistence

    def assert_contained_refusal(self, state, result, sign_in, persistence):
        sign_in.assert_not_called()
        self.assertIn('not from a CoCoLo child or container', result)
        self.assertIn('nothing was changed', result)
        self.assertEqual([], persistence.calls)
        self.assertFalse(state.exists())

    @requirements('N20-4', 'GL-ID-1')
    def test_entry_refuses_from_a_child_or_container_before_touching_state(self):
        self.assertEqual((child_launch.CHILD_CONTAINMENT_FILE, '/run/.containerenv', '/.dockerenv'),
                         login_store.SIGN_IN_CONTAINMENT_MARKERS)
        self.assertEqual('COCOLO_CHILD_SESSION', login_store.CHILD_SESSION_ENVIRONMENT)
        # Control: with no production marker and no child variable the entry reaches the controller, so every refusal
        # below is caused by its one marker alone.
        state = self.temp / 'control' / 'state'
        result, sign_in, _ = self.production_entry(state)
        self.assertEqual('controller reached', result)
        sign_in.assert_called_once()
        cases = [('env', '1'), ('env', 'other'), ('env', '')]
        cases += [('present', path) for path in login_store.SIGN_IN_CONTAINMENT_MARKERS]
        for number, (kind, value) in enumerate(cases):
            with self.subTest(kind=kind, value=value):
                state = self.temp / f'case-{number}' / 'state'
                self.assertNotIn(login_store.CHILD_SESSION_ENVIRONMENT, os.environ)
                if kind == 'env':
                    with mock.patch.dict(os.environ, {login_store.CHILD_SESSION_ENVIRONMENT: value}):
                        refusal = self.production_entry(state)
                else:
                    refusal = self.production_entry(state, present=(value,))
                self.assert_contained_refusal(state, *refusal)
        # The injected-path seam with real files: each marker alone, removed before the next case.
        for index in range(len(self.markers)):
            with self.subTest(file=index):
                marker, state = Path(self.markers[index]), self.temp / f'file-{index}' / 'state'
                state.parent.mkdir()
                marker.write_text('')
                try:
                    self.assertEqual([marker], [Path(m) for m in self.markers if Path(m).exists()])
                    persistence = FakePersistence(self)
                    with mock.patch.object(login_store.VMLoginController, 'sign_in') as sign_in, \
                            mock.patch.object(login_store, 'SIGN_IN_CONTAINMENT_MARKERS', self.markers):
                        result = login_store.owner_vm_sign_in(state, 'codex', 'primary', persistence=persistence,
                                                              identity_source=FakeSource(A))
                    self.assert_contained_refusal(state, result, sign_in, persistence)
                finally:
                    marker.unlink()

    @requirements('N20-4', 'GL-ID-1')
    def test_entry_refuses_when_a_marker_absence_cannot_be_confirmed(self):
        for number, path in enumerate(login_store.SIGN_IN_CONTAINMENT_MARKERS):
            with self.subTest(marker=path):
                state = self.temp / f'unconfirmed-{number}' / 'state'
                self.assert_contained_refusal(state, *self.production_entry(state, unreadable=(path,)))

    @requirements('N20-4', 'GL-ID-1')
    def test_no_settings_or_container_route_reaches_the_entry(self):
        params = inspect.signature(login_store.owner_vm_sign_in).parameters
        self.assertEqual(['state_root', 'provider', 'name', 'persistence', 'identity_source'], list(params))
        launch = inspect.getsource(container_launch)
        self.assertNotIn('owner_vm_sign_in', launch)
        self.assertNotIn('VMLoginController', launch)
        # Exactly one call of sign_in in the whole runtime package, and it is in the owner entry.
        package = Path(login_store.__file__).parent
        calls = []
        for path in sorted(package.rglob('*.py')):
            tree = ast.parse(path.read_text(encoding='utf-8'), str(path))
            for node in ast.walk(tree):
                if isinstance(node, ast.Call) and (
                        isinstance(node.func, ast.Attribute) and node.func.attr == 'sign_in'
                        or isinstance(node.func, ast.Name) and node.func.id == 'sign_in'):
                    calls.append((path.relative_to(package).as_posix(), node.lineno))
        self.assertGreater(len(list(package.rglob('*.py'))), 20, 'the walk covers the runtime package')
        self.assertEqual(1, len(calls), calls)
        entry = next(node for node in ast.parse(Path(login_store.__file__).read_text(encoding='utf-8')).body
                     if isinstance(node, ast.FunctionDef) and node.name == 'owner_vm_sign_in')
        self.assertEqual('login_store.py', calls[0][0])
        self.assertTrue(entry.lineno <= calls[0][1] <= entry.end_lineno, calls)
        for bad in (('nobody', 'primary'), ('codex', '../x'), ('codex', '')):
            with self.subTest(bad=bad):
                persistence = FakePersistence(self)
                result = self.entry(*bad, persistence=persistence, identity_source=FakeSource(A))
                self.assertIn('nothing was changed', result)
                self.assertEqual([], persistence.calls)
        self.assertFalse(self.state.exists())

    @requirements('N20-2', 'GL-ID-1')
    def test_truthy_non_true_availability_stays_switched_off(self):
        class Truthy:
            def __bool__(self):
                return True
        for value in (1, 'yes', Truthy(), 1.0, [True]):
            with self.subTest(available=value):
                persistence = FakePersistence(self)
                persistence.available = value
                with mock.patch.object(login_store.VMLoginController, 'sign_in') as sign_in:
                    result = self.entry(persistence=persistence, identity_source=FakeSource(A))
                sign_in.assert_not_called()
                self.assertIn('not available yet', result)
                self.assertIn('nothing was changed', result)
                self.assertEqual([], persistence.calls)
                self.assertFalse(self.state.exists())

    @requirements('N20-2', 'GL-ID-1')
    def test_unreadable_availability_refuses_plainly_with_nothing_changed(self):
        self.entry(persistence=FakePersistence(self), identity_source=FakeSource(A))
        before = self.snapshot()

        class Raising:
            @property
            def available(self):
                raise RuntimeError('SECRET-TOKEN')

            def commit(self, selected):
                raise AssertionError('never committed')
        with mock.patch.object(login_store.VMLoginController, 'sign_in') as sign_in:
            result = self.entry(persistence=Raising(), identity_source=FakeSource(B))
        sign_in.assert_not_called()
        self.assertIn('nothing was changed', result)
        self.assertIn('could not confirm that its trusted credential persistence is available', result)
        self.assertNotIn('live sign-in facts', result)  # cause unknown: name none (decision correction)
        self.assertNotIn('SECRET', result)
        self.assertEqual(before, self.snapshot())
        self.assertEqual(A, self.store().bound_identity('codex', 'primary'))

    @requirements('N20-3', 'GL-ID-1')
    def test_store_or_reserve_failure_refuses_plainly_with_nothing_changed(self):
        self.entry(persistence=FakePersistence(self), identity_source=FakeSource(A))
        before = self.snapshot()
        for target, error in (('reserve', OSError('SECRET-TOKEN')), ('reserve', RuntimeError('SECRET-TOKEN')),
                              ('__init__', OSError('SECRET-TOKEN'))):
            with self.subTest(target=target, error=type(error).__name__):
                persistence = FakePersistence(self)
                with mock.patch.object(login_store.LoginStore, target, side_effect=error):
                    result = self.entry(persistence=persistence, identity_source=FakeSource(B))
                self.assertIn('no credential or binding was changed', result)
                self.assertNotIn('SECRET', result)
                self.assertEqual([], persistence.calls)
                self.assertEqual(before, self.snapshot())
                self.assertEqual(A, self.store().bound_identity('codex', 'primary'))
        # The real reserve refusing an unsafe writer lock (ValueError) is plain too and changes nothing.
        lock = self.state / 'login-locks/codex-primary.lock'
        lock.chmod(0o644)
        try:
            persistence = FakePersistence(self)
            result = self.entry(persistence=persistence, identity_source=FakeSource(B))
        finally:
            lock.chmod(0o600)
        self.assertIn('no credential or binding was changed', result)
        self.assertEqual([], persistence.calls)
        self.assertEqual(before, self.snapshot())
        self.assertEqual(A, self.store().bound_identity('codex', 'primary'))

    @requirements('N20-3', 'GL-ID-1')
    def test_writer_cleanup_failure_is_reported_plainly_and_leaves_the_login_usable(self):
        self.entry(persistence=FakePersistence(self, result=False), identity_source=FakeSource(A))
        before = self.snapshot()
        real = login_store.LoginLease.finish

        def failing(lease, *, gone):
            real(lease, gone=gone)
            raise OSError('SECRET-TOKEN')
        with mock.patch.object(login_store.LoginLease, 'finish', failing):
            result = self.entry(persistence=FakePersistence(self, result=False), identity_source=FakeSource(A))
        self.assertIn('unbound', result)
        self.assertIn("check this login's status", result)
        self.assertNotIn('SECRET', result)
        self.assertEqual(before, self.snapshot())
        with mock.patch.object(login_store.LoginLease, 'finish', failing):
            result = self.entry(persistence=FakePersistence(self), identity_source=FakeSource(B))
        self.assertIn('is bound', result)
        self.assertIn("check this login's status", result)
        self.assertEqual(B, self.store().bound_identity('codex', 'primary'))
        # The writer was not left reserved.
        self.store().reserve('codex', 'primary').writer.finish(gone=True)

    @requirements('N20-3', 'GL-ID-1')
    def test_fresh_store_reserve_failure_says_exactly_what_may_remain(self):
        # H-N20 fix r2 G1: on a FRESH store, LoginStore() and reserve() create the login folders and an empty writer
        # lock file before the lock step fails. The refusal must not claim nothing changed; it says no credential or
        # binding changed and that an empty login folder or lock file may remain, which is exactly what is on disk.
        persistence = FakePersistence(self)
        with mock.patch.object(login_store.fcntl, 'flock', side_effect=OSError('SECRET-TOKEN')):
            result = self.entry(persistence=persistence, identity_source=FakeSource(A))
        self.assertNotIn('nothing was changed', result)
        self.assertIn('no sign-in started', result)
        self.assertIn('no credential or binding was changed', result)
        self.assertIn('an empty login folder or writer lock file may remain', result)
        self.assertNotIn('SECRET', result)
        self.assertEqual([], persistence.calls)
        self.assertEqual({'logins': None, 'logins/codex': None, 'logins/codex/primary': None, 'login-locks': None,
                          'login-locks/codex-primary.lock': b''}, self.snapshot())
        self.assertIsNone(self.store().bound_identity('codex', 'primary'))
        # The empty lock file is no writer marker: the login is reservable right away.
        self.store().reserve('codex', 'primary').writer.finish(gone=True)

    @requirements('N20-3', 'GL-ID-1')
    def test_true_writer_finish_failure_closes_the_descriptor_and_leaves_the_login_usable(self):
        # H-N20 fix r2 G2: the REAL LoginLease.finish fails at its clearing step (ftruncate) before its descriptor is
        # closed. The owner gets the plain message, the descriptor is still closed (no leaked OS lock) and, because a
        # sign-in never writes the lock file, the lock stays empty: a later reserve and sign-in work without
        # reconciliation. A BaseException from the same step still propagates with the same end state.
        self.entry(persistence=FakePersistence(self), identity_source=FakeSource(A))
        real = login_store.LoginLease.finish
        seen = []

        def failing(error):
            def finish(lease, *, gone):
                seen.append(lease._fd)
                with mock.patch.object(login_store.os, 'ftruncate', side_effect=error):
                    return real(lease, gone=gone)
            return finish
        with mock.patch.object(login_store.LoginLease, 'finish', failing(OSError('SECRET-TOKEN'))):
            result = self.entry(persistence=FakePersistence(self), identity_source=FakeSource(B))
        self.assertIn('is bound', result)
        self.assertIn('could not be released cleanly', result)
        self.assertIn("check this login's status", result)
        self.assertNotIn('SECRET', result)
        self.assertEqual(B, self.store().bound_identity('codex', 'primary'))
        self.assertEqual(1, len(seen))
        with self.assertRaises(OSError):
            os.fstat(seen[0])
        self.assertEqual(b'', (self.state / 'login-locks/codex-primary.lock').read_bytes())
        self.assertIn('is bound', self.entry(persistence=FakePersistence(self), identity_source=FakeSource(A)))
        with mock.patch.object(login_store.LoginLease, 'finish', failing(KeyboardInterrupt())):
            with self.assertRaises(KeyboardInterrupt):
                self.entry(persistence=FakePersistence(self), identity_source=FakeSource(B))
        self.assertEqual(2, len(seen))
        with self.assertRaises(OSError):
            os.fstat(seen[1])
        self.assertEqual(b'', (self.state / 'login-locks/codex-primary.lock').read_bytes())
        self.store().reserve('codex', 'primary').writer.finish(gone=True)

    @requirements('N20-3', 'GL-ID-1')
    def test_unexpected_error_after_reserve_never_claims_no_sign_in_started(self):
        # H-N20 fix r2 G3: only an open/reserve failure is reported as "no sign-in started"; an unexpected error once
        # the writer is reserved gets its own plain refusal, the raw error is never shown and the writer is released.
        self.entry(persistence=FakePersistence(self), identity_source=FakeSource(A))
        for error in (RuntimeError('SECRET-TOKEN'), login_store.LoginBusy('SECRET-TOKEN'), ValueError('SECRET-TOKEN')):
            with self.subTest(error=type(error).__name__):
                with mock.patch.object(login_store.VMLoginController, '_sign_in_selected', side_effect=error):
                    result = self.entry(persistence=FakePersistence(self), identity_source=FakeSource(B))
                self.assertNotIn('no sign-in started', result)
                self.assertNotIn('nothing was changed', result)
                self.assertNotIn('could not be reserved', result)
                self.assertIn('stopped unexpectedly after it reserved this login', result)
                self.assertIn('sign in to this login again before using it', result)
                self.assertNotIn('SECRET', result)
                self.store().reserve('codex', 'primary').writer.finish(gone=True)
        # An open or reserve failure still says no sign-in started.
        with mock.patch.object(login_store.LoginStore, 'reserve', side_effect=RuntimeError('SECRET-TOKEN')):
            result = self.entry(persistence=FakePersistence(self), identity_source=FakeSource(B))
        self.assertIn('no sign-in started', result)
        self.assertNotIn('stopped unexpectedly', result)

    @requirements('N20-3', 'GL-ID-1')
    def test_reused_controller_reports_a_later_reserve_failure_as_not_started(self):
        # Acceptance correction: `reserved` is reset per call, so a reused controller whose later reserve fails is never
        # read as holding the writer from its earlier call.
        controller = login_store.VMLoginController(self.store(), identity_source=FakeSource(A))
        controller.sign_in('codex', 'primary', commit_credentials=FakePersistence(self).commit)
        self.assertTrue(controller.reserved)
        with mock.patch.object(controller.store, 'reserve', side_effect=login_store.LoginBusy('busy')):
            with self.assertRaises(login_store.LoginBusy):
                controller.sign_in('codex', 'primary', commit_credentials=FakePersistence(self).commit)
        self.assertFalse(controller.reserved)

    @requirements('N20-3', 'GL-ID-1')
    def test_unsettled_writer_busy_text_does_not_promise_a_running_owner(self):
        # Acceptance correction: an unsettled writer also raises LoginBusy; the text points at status, not only a run.
        self.entry(persistence=FakePersistence(self), identity_source=FakeSource(A))
        with mock.patch.object(login_store.LoginStore, 'reserve',
                               side_effect=login_store.LoginBusy('the login has an unsettled writer')):
            result = self.entry(persistence=FakePersistence(self), identity_source=FakeSource(B))
        self.assertIn('recovery or your reconciliation may be needed', result)
        self.assertIn('no credential or binding was changed', result)

    @requirements('N20-3', 'GL-ID-1')
    def test_exclusive_create_collision_with_a_released_empty_lock_names_no_holder(self):
        # Decision correction: another creator made the lock file after the absence check and already released it
        # (empty, unlocked). The refusal must not claim the login is in use, and nothing may change.
        self.entry(persistence=FakePersistence(self), identity_source=FakeSource(A))
        before = self.snapshot()
        real_lstat = login_store.os.lstat

        def lstat(path, *args, **kwargs):
            if str(path).endswith('codex-primary.lock'):
                raise FileNotFoundError(path)
            return real_lstat(path, *args, **kwargs)
        persistence = FakePersistence(self)
        with mock.patch.object(login_store.os, 'lstat', side_effect=lstat):
            result = self.entry(persistence=persistence, identity_source=FakeSource(B))
        self.assertIn('could not be reserved', result)
        self.assertIn('may hold or have claimed it', result)
        self.assertNotIn('in use', result)
        self.assertIn('no credential or binding was changed', result)
        self.assertEqual([], persistence.calls)
        self.assertEqual(before, self.snapshot())
        self.assertEqual(A, self.store().bound_identity('codex', 'primary'))
        # The released lock stays usable: the next reservation succeeds.
        self.store().reserve('codex', 'primary').writer.finish(gone=True)

    @requirements('N20-3', 'GL-ID-1')
    def test_busy_login_refuses_with_the_store_files_unchanged(self):
        self.entry(persistence=FakePersistence(self), identity_source=FakeSource(A))
        holder = self.store().reserve('codex', 'primary')
        self.addCleanup(holder.writer.finish, gone=True)
        before = self.snapshot()
        persistence = FakePersistence(self)
        result = self.entry(persistence=persistence, identity_source=FakeSource(B))
        self.assertIn('could not be reserved', result)
        self.assertIn('no credential or binding was changed', result)
        self.assertEqual([], persistence.calls)
        self.assertEqual(before, self.snapshot())
        self.assertEqual(A, self.store().bound_identity('codex', 'primary'))
        self.assertTrue(holder.writer.active)


@requirements('G4F8-1', 'N20-3', 'GL-ID-1',
              why_not_scenario='Owner CLI with real files/flock; Linux cases launch fake providers to exercise kernel subreaper custody.')
class ProviderVMEntryTests(unittest.TestCase):
    """Fresh trusted provider sign-ins, through the owner command; all credentials are fakes."""

    def setUp(self):
        import importlib
        self.vm = importlib.import_module('codex_agents.owner_vm_login')
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve() / 'state'
        self.root.mkdir(mode=0o700)
        key = self.root / 'digest.key'
        key.write_bytes(b'F' * 32)
        key.chmod(0o600)
        self.account, self.fail_login, self.bad_file = 'first', False, None
        self.unobservable, self.login_calls, self.observations = False, [], []
        self.enterContext(mock.patch.object(self.vm.sys, 'platform', 'linux'))
        self.enterContext(mock.patch.object(child_launch, 'runner_sessions_root', return_value=self.root / 'runner-sessions'))
        self.enterContext(mock.patch.object(login_store, 'SIGN_IN_CONTAINMENT_MARKERS', (str(self.root / 'absent'),)))
        self.enterContext(mock.patch.dict(os.environ, {'OPENAI_API_KEY': 'fake-inherited-key',
                                                      'CODEX_HOME': '/fake-untrusted', 'HOME': '/fake-owner'}))
        os.environ.pop('COCOLO_CHILD_SESSION', None)
        self.enterContext(mock.patch.object(self.vm.providers, 'resolve_client',
                                           side_effect=lambda p, **kw: ('/trusted/' + p, 'd' * 64)))
        self.native_popen = self.vm.subprocess.Popen
        self.native_enable_subreaper = self.vm._enable_subreaper
        # The stop-helper unit fixtures exercise Linux flags on the macOS builder.
        for name, value in {'P_PID': 1, 'WEXITED': 4, 'WNOWAIT': 0x1000000, 'CLD_EXITED': 1}.items():
            if not hasattr(os, name):
                self.enterContext(mock.patch.object(os, name, value, create=True))
        self.enterContext(mock.patch.object(self.vm.subprocess, 'Popen', side_effect=self.login))
        self.enterContext(mock.patch.object(self.vm, '_enable_subreaper'))
        self.real_session_gone = self.vm._session_gone
        self.enterContext(mock.patch.object(self.vm, '_session_gone', return_value=True))
        self.real_wait_for_exit = self.vm._wait_for_exit
        self.enterContext(mock.patch.object(self.vm, '_wait_for_exit', side_effect=lambda process, **kw: process.wait(**kw)))
        self.real_stop_writers = self.vm._stop_writers
        self.enterContext(mock.patch.object(self.vm, '_stop_writers', return_value=True))
        self.real_bounded_output = self.vm.providers._bounded_output
        self.enterContext(mock.patch.object(self.vm.providers, '_bounded_output', side_effect=self.claude_status))
        self.enterContext(mock.patch.object(self.vm, 'ReadOnlyAppServerSession', side_effect=self.codex_session))

    def check_environment(self, env):
        self.assertNotIn('OPENAI_API_KEY', env)
        self.assertNotEqual('/fake-owner', env['HOME'])
        home = Path(env['HOME'])
        self.assertEqual(0o700, home.stat().st_mode & 0o777)
        self.assertFalse(home.is_relative_to(self.root / 'logins'))
        return home

    def login(self, argv, **kw):
        env = kw['env']
        home = self.check_environment(env)
        provider = Path(argv[0]).name
        self.assertEqual(['login', '--device-auth'] if provider == 'codex' else ['auth', 'login'], argv[1:])
        self.assertTrue(kw['start_new_session'])
        self.assertEqual(0o077, kw['umask'])
        selected = login_store.LoginStore(self.root)
        self.assertIsNone(selected.bound_identity(provider, 'primary'), 'old binding gone before provider sign-in')
        with self.assertRaises(login_store.LoginBusy):
            selected.reserve(provider, 'primary')
        folder = Path(env['CODEX_HOME' if provider == 'codex' else 'CLAUDE_CONFIG_DIR'])
        self.assertEqual(home / ('.' + provider), folder)
        credential = folder / ('auth.json' if provider == 'codex' else '.credentials.json')
        self.assertFalse(credential.exists(), 'never import cached workload/owner credentials')
        credential.write_text('FAKE-CREDENTIAL-' + self.account)
        credential.chmod(0o600)
        if self.bad_file == 'mode':
            credential.chmod(0o644)
        elif self.bad_file == 'symlink':
            credential.unlink()
            credential.symlink_to(home / 'missing')
        elif self.bad_file == 'missing':
            credential.unlink()
        self.login_calls.append((provider, home, credential))
        process = mock.Mock(pid=1234567)
        process.wait.return_value = 1 if self.fail_login else 0
        return process

    def claude_status(self, argv, *, environment, **kw):
        import json
        self.check_environment(environment)
        self.assertEqual(['/trusted/claude', 'auth', 'status', '--json'], argv)
        self.observations.append('claude')
        return json.dumps({'loggedIn': not self.unobservable, 'orgId': 'fake-org',
                           'email': self.account + '@example.invalid', 'authMethod': 'claude.ai',
                           'subscriptionType': 'max'}).encode()

    def codex_session(self, runtime, project_root, *, environ, **kw):
        self.check_environment(environ)
        self.assertEqual(environ, runtime.client_environment({}, Path(environ['TMPDIR'])))
        self.observations.append('codex')
        session = mock.Mock(client_path='/trusted/codex', client_sha256='d' * 64)
        def request(method, params):
            self.assertIn(method, ('initialize', 'account/rateLimits/read'))
            if method == 'initialize':
                return {}
            return {'rateLimits': {'accountId': None if self.unobservable else self.account}}
        session.request.side_effect = request
        return session

    def entry(self, provider, name='primary'):
        import contextlib
        import io
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            import cli
            with mock.patch.object(sys, 'argv', ['cli.py', 'vm-sign-in', '--state-root', str(self.root), provider, name]):
                cli.main()
        return output.getvalue()

    def bound(self, provider):
        return login_store.LoginStore(self.root).bound_identity(provider, 'primary')

    def expected(self, provider):
        from codex_agents import providers
        parts = (self.account,) if provider == 'codex' else ('fake-org', self.account + '@example.invalid')
        return providers._fingerprint(b'F' * 32, provider, *parts)

    def test_both_provider_commands_persist_observe_bind_and_resign_in(self):
        for provider in ('codex', 'claude'):
            with self.subTest(provider=provider):
                self.account = 'first'
                self.assertIn('is bound', self.entry(provider))
                self.assertEqual(self.expected(provider), self.bound(provider))
                target = self.root / 'logins' / provider / 'primary' / (
                    'auth.json' if provider == 'codex' else '.credentials.json')
                self.assertEqual('FAKE-CREDENTIAL-first', target.read_text())
                self.assertEqual(0o600, target.stat().st_mode & 0o777)
                self.account = 'second'
                self.assertIn('is bound', self.entry(provider))
                self.assertEqual(self.expected(provider), self.bound(provider))
                self.assertEqual('FAKE-CREDENTIAL-second', target.read_text())
                self.assertFalse(self.login_calls[-1][1].exists(), 'trusted staging removed after completion')
        self.assertEqual(['codex', 'codex', 'claude', 'claude'], self.observations)
        self.assertIsNone(container_launch.SETTINGS)

    def test_failed_and_unobservable_resign_in_leave_unbound(self):
        for provider in ('codex', 'claude'):
            for failure in ('login', 'identity', 'mode', 'symlink', 'missing', 'writers'):
                with self.subTest(provider=provider, failure=failure):
                    self.fail_login, self.unobservable, self.bad_file = False, False, None
                    self.assertIn('is bound', self.entry(provider))
                    before = len(self.observations)
                    self.fail_login = failure == 'login'
                    self.unobservable = failure == 'identity'
                    self.bad_file = failure
                    with mock.patch.object(self.vm, '_stop_writers', return_value=failure != 'writers'):
                        result = self.entry(provider)
                    self.assertIn('unbound', result)
                    self.assertIsNone(self.bound(provider))
                    if failure != 'identity':
                        self.assertEqual(before, len(self.observations), 'no observation after failed persistence')
                    self.fail_login, self.unobservable, self.bad_file = False, False, None
                    # This fake stopped-writer scenario retains staging. Reconcile
                    # the fake home before starting the next independent case.
                    if failure == 'writers':
                        import shutil
                        shutil.rmtree(self.login_calls[-1][1])

    def test_child_and_non_linux_command_never_launches(self):
        with mock.patch.dict(os.environ, {'COCOLO_CHILD_SESSION': ''}):
            self.assertIn('trusted VM', self.entry('codex'))
        with mock.patch.object(self.vm.sys, 'platform', 'darwin'):
            self.assertIn('Linux VM', self.entry('claude'))
        self.assertEqual([], self.login_calls)
        self.assertFalse((self.root / 'logins').exists())

    def test_observation_errors_never_expose_provider_output_or_keep_old_binding(self):
        for provider in ('codex', 'claude'):
            with self.subTest(provider=provider):
                self.assertIn('is bound', self.entry(provider))
                patch = (mock.patch.object(self.vm, 'ReadOnlyAppServerSession',
                                          side_effect=RuntimeError('FAKE-SECRET-PROVIDER-OUTPUT'))
                         if provider == 'codex' else
                         mock.patch.object(self.vm.providers, '_bounded_output',
                                           side_effect=RuntimeError('FAKE-SECRET-PROVIDER-OUTPUT')))
                with patch:
                    output = self.entry(provider)
                self.assertIn('unbound', output)
                self.assertNotIn('FAKE-SECRET', output)
                self.assertIsNone(self.bound(provider))

    def test_selected_workload_credential_is_never_used_for_identity(self):
        store = login_store.LoginStore(self.root)
        for provider in ('codex', 'claude'):
            with self.subTest(provider=provider):
                selected = store.login(provider, 'primary')
                other = store.login(provider, 'other')
                filename = 'auth.json' if provider == 'codex' else '.credentials.json'
                (selected.path / filename).write_text('FAKE-WORKLOAD-CREDENTIAL')
                (other.path / filename).write_text('FAKE-OTHER-LOGIN')
                self.assertIn('is bound', self.entry(provider))
                self.assertEqual(self.expected(provider), self.bound(provider))
                self.assertEqual('FAKE-CREDENTIAL-first', (selected.path / filename).read_text())
                self.assertEqual('FAKE-OTHER-LOGIN', (other.path / filename).read_text())
                self.assertIsNone(store.bound_identity(provider, 'other'))

    def test_writer_absence_requires_process_group_absence_and_reaping(self):
        process = mock.Mock(pid=1234567, returncode=None)
        with mock.patch.object(self.vm.os, 'waitid', create=True), \
                mock.patch.object(self.vm.os, 'getpgid', return_value=process.pid), \
                mock.patch.object(self.vm.os, 'getsid', return_value=process.pid), \
                mock.patch.object(self.vm.os, 'killpg') as kill:
            self.assertTrue(self.real_stop_writers(process))
            kill.assert_called_once_with(process.pid, self.vm.signal.SIGKILL)
        process.wait.assert_called_once_with(timeout=3)
        with mock.patch.object(self.vm.os, 'waitid', create=True), \
                mock.patch.object(self.vm.os, 'getpgid', return_value=process.pid), \
                mock.patch.object(self.vm.os, 'getsid', return_value=process.pid), \
                mock.patch.object(self.vm.os, 'killpg', side_effect=PermissionError('fake-denied')):
            self.assertFalse(self.real_stop_writers(process))
        process.wait.side_effect = self.vm.subprocess.TimeoutExpired('fake-command', 3)
        with mock.patch.object(self.vm.os, 'waitid', side_effect=ChildProcessError(), create=True), \
                mock.patch.object(self.vm.os, 'killpg') as kill:
            self.assertFalse(self.real_stop_writers(process), 'reaping is required')
            kill.assert_not_called()

    def test_installed_cli_refuses_foreign_state_before_sign_in(self):
        import cli
        manifest = self.root / 'fake-install-manifest'
        manifest.write_text('{}')
        with mock.patch.object(cli, 'INSTALL_MANIFEST', manifest), \
                mock.patch.object(cli, 'default_state_root', return_value=self.root / 'other-owner-state'):
            self.assertIn('--state-root is refused', self.entry('codex'))
        self.assertEqual([], self.login_calls)
        self.assertFalse((self.root / 'logins').exists())

    def test_failed_partial_credential_write_leaves_no_temporary_credential(self):
        # Renaming opaque credentials replaces the former userspace-copy path.
        real_replace = os.replace
        def replace(source, target):
            if Path(source).name == 'auth.json':
                raise OSError('FAKE-SECRET-RENAME-ERROR')
            return real_replace(source, target)
        with mock.patch.object(self.vm.os, 'replace', side_effect=replace):
            output = self.entry('codex')
        self.assertIn('unbound', output)
        self.assertNotIn('FAKE-SECRET', output)
        self.assertIsNone(self.bound('codex'))
        self.assertEqual([], list((self.root / 'logins/codex/primary').glob('.signin-*')))


    def test_publication_moves_opaque_bytes_without_reading_or_writing_them(self):
        real_read = login_store._read_private
        real_write = os.write
        real_os_read, real_pread = os.read, os.pread
        def checked_read(reader, fd, *args):
            opened = os.fstat(fd)
            for _, _, credential in self.login_calls:
                if credential.exists():
                    info = credential.stat()
                    self.assertNotEqual((info.st_dev, info.st_ino), (opened.st_dev, opened.st_ino))
            return reader(fd, *args)
        def read(path, limit):
            self.assertNotIn(Path(path).name, ('auth.json', '.credentials.json'))
            return real_read(path, limit)
        def write(fd, data):
            self.assertNotIn(b'FAKE-CREDENTIAL', bytes(data))
            return real_write(fd, data)
        with mock.patch.object(login_store, '_read_private', side_effect=read), \
                mock.patch.object(self.vm.os, 'write', side_effect=write), \
                mock.patch.object(self.vm.os, 'read', side_effect=lambda fd, *a: checked_read(real_os_read, fd, *a)), \
                mock.patch.object(self.vm.os, 'pread', side_effect=lambda fd, *a: checked_read(real_pread, fd, *a)):
            self.assertIn('is bound', self.entry('codex'))
        self.assertEqual(self.expected('codex'), self.bound('codex'))
        source = self.login_calls[-1][2]
        self.assertFalse(source.exists())

    def test_identity_short_write_then_zero_never_reports_bound(self):
        real_write = os.write
        writes = []
        def write(fd, data):
            if bytes(data) == (self.expected('codex') + '\n').encode():
                writes.append(fd)
                return real_write(fd, bytes(data)[:4])
            if fd in writes:
                return 0
            return real_write(fd, data)
        with mock.patch.object(login_store.os, 'write', side_effect=write):
            output = self.entry('codex')
        self.assertNotIn('is bound', output)
        self.assertIsNone(self.bound('codex'))
        self.assertEqual([], list((self.root / 'login-identities').glob('*.tmp')))

    def test_observation_launch_rejects_arbitrary_argv_and_overrides(self):
        transaction = self.vm.ProviderSignIn(self.vm.CollectorPaths(self.root))
        transaction.home = self.root
        transaction.selected = login_store.LoginStore(self.root).login('codex', 'primary')
        transaction.executable = '/trusted/codex'
        (self.root / '.codex').mkdir(mode=0o700)
        argv = ['/trusted/codex', 'app-server', '--listen', 'stdio://']
        with mock.patch.object(self.vm.subprocess, 'Popen') as popen:
            for bad, kw in ((['/bin/sh'], {}), (argv + ['--evil'], {}),
                            (argv, {'env': {'HOME': '/fake-owner'}}),
                            (argv, {'start_new_session': False}), (argv, {'cwd': '/'}),
                            (argv, {'preexec_fn': lambda: None})):
                with self.subTest(bad=bad, kw=list(kw)):
                    with self.assertRaises(ValueError):
                        transaction._observation_popen(bad, **kw)
            popen.assert_not_called()
            transaction._observation_popen(argv, env=transaction.environment(), cwd=self.root,
                stdin=self.vm.subprocess.PIPE, stdout=self.vm.subprocess.PIPE,
                stderr=self.vm.subprocess.DEVNULL, start_new_session=True)
            args, kw = popen.call_args
            self.assertEqual(['/trusted/codex', 'app-server', '-c', 'project_doc_max_bytes=0',
                              '--listen', 'stdio://'], args[0])
            self.assertEqual(transaction.environment(), kw['env'])
            self.assertEqual(self.root, kw['cwd'])
            self.assertTrue(kw['start_new_session'])
            self.assertEqual(0o077, kw['umask'])

    def test_detached_group_in_launch_session_refuses_binding(self):
        process = mock.Mock(pid=1234567, returncode=None)
        clock = iter([0, 0, 0, 0, 0, 5])
        with mock.patch.object(self.vm, '_session_gone', return_value=False), \
                mock.patch.object(self.vm.time, 'monotonic', side_effect=lambda: next(clock, 5)), \
                mock.patch.object(self.vm.os, 'waitid', return_value=None, create=True), \
                mock.patch.object(self.vm.os, 'getpgid', return_value=process.pid), \
                mock.patch.object(self.vm.os, 'getsid', return_value=process.pid), \
                mock.patch.object(self.vm.os, 'killpg') as kill:
            self.assertFalse(self.real_stop_writers(process), 'detached child is still a writer')
            kill.assert_called_once_with(process.pid, self.vm.signal.SIGKILL)
        with mock.patch.object(self.vm, '_stop_writers', return_value=False):
            output = self.entry('codex')
        self.assertIn('unbound', output)
        self.assertIsNone(self.bound('codex'))

    def test_stale_staging_is_swept_at_next_sign_in_without_entering_mount(self):
        stale = self.root / '.vm-signin-deadbeef'
        stale.mkdir(mode=0o700)
        (stale / 'fake-fragment').write_bytes(b'FAKE-CREDENTIAL')
        output = self.entry('codex')
        self.assertIn('reconcile', output)
        self.assertTrue(stale.exists())
        self.assertEqual([], self.login_calls)
        # The owner independently stops/reconciles writers and removes retained staging.
        import shutil
        shutil.rmtree(stale)
        self.assertIn('is bound', self.entry('codex'))
        self.assertEqual([], list((self.root / 'logins/codex/primary').glob('.signin-*')))

    def test_keyboard_interrupt_publication_reports_uncertain_binding(self):
        with mock.patch.object(self.vm.os, 'replace', side_effect=KeyboardInterrupt()):
            output = self.entry('codex')
        self.assertIn('binding status uncertain, run vm-sign-in again', output)
        self.assertNotIn('is bound', output)


    def test_real_observers_use_fixed_pipes_and_bounded_protocol(self):
        import io
        import json
        from codex_agents.adapters.app_server import ReadOnlyAppServerSession
        for provider in ('codex', 'claude'):
            with self.subTest(provider=provider):
                def popen(argv, **kw):
                    if argv[1:] in (['login', '--device-auth'], ['auth', 'login']):
                        return self.login(argv, **kw)
                    home = self.check_environment(kw['env'])
                    self.assertEqual(home, kw['cwd'])
                    self.assertTrue(kw['start_new_session'])
                    self.assertEqual(0o077, kw['umask'])
                    self.assertEqual(self.vm.subprocess.DEVNULL, kw['stderr'])
                    self.assertEqual(self.vm.subprocess.PIPE, kw['stdout'])
                    self.assertEqual(self.vm.subprocess.PIPE if provider == 'codex' else
                                     self.vm.subprocess.DEVNULL, kw['stdin'])
                    if provider == 'codex':
                        self.assertEqual(['/trusted/codex', 'app-server', '-c',
                            'project_doc_max_bytes=0', '--listen', 'stdio://'], argv)
                        output = (json.dumps({'id': 0, 'result': {}}) + '\n' + json.dumps(
                            {'id': 1, 'result': {'rateLimits': {'accountId': self.account}}}) + '\n').encode()
                    else:
                        output = self.claude_status(argv, environment=kw['env'])
                    read_fd, write_fd = os.pipe()
                    os.write(write_fd, output)
                    os.close(write_fd)
                    stdout = os.fdopen(read_fd, 'rb', buffering=0)
                    self.addCleanup(stdout.close)
                    return mock.Mock(pid=1234568, stdin=io.BytesIO(), stdout=stdout,
                                     wait=mock.Mock(return_value=0))
                # setUp mocks are bypassed only for the real wire/bounded-reader implementations.
                with mock.patch.object(self.vm, 'ReadOnlyAppServerSession', ReadOnlyAppServerSession), \
                        mock.patch.object(self.vm.providers, '_bounded_output', self.real_bounded_output), \
                        mock.patch.object(self.vm.subprocess, 'Popen', side_effect=popen), \
                        mock.patch.object(self.vm.os, 'killpg'):
                    self.assertIn('is bound', self.entry(provider))
                self.assertEqual(self.expected(provider), self.bound(provider))


    def test_kernel_metadata_detects_detached_session_and_unreadable_process_view(self):
        # A fake orphan has changed both group and session; subreaper parentage still detects it.
        # Use the original implementation captured before fixture kernel seams.
        own = (Path('/proc') / str(os.getpid()), 10, 10, os.getppid())
        parent = (Path('/proc') / str(os.getppid()), 10, 10, 1)
        for group, session, ppid in ((1234567, 42, 1), (42, 1234567, 1), (42, 42, os.getpid())):
            with self.subTest(group=group, session=session, ppid=ppid), \
                    mock.patch.object(self.vm, '_process_metadata', return_value=[
                        own, parent, (Path('/proc/42'), group, session, ppid)]), \
                    mock.patch.object(self.vm.os, 'waitpid', side_effect=ChildProcessError()):
                self.assertFalse(self.real_session_gone(1234567))
        with mock.patch.object(self.vm, '_process_metadata', return_value=[]):
            self.assertFalse(self.real_session_gone(1234567), 'empty process view is not writer-absence proof')
        with mock.patch.object(self.vm, '_process_metadata', side_effect=PermissionError('fake-denied')):
            self.assertFalse(self.real_session_gone(1234567))

    def test_live_or_uninspectable_staging_is_retained_and_refuses_sign_in(self):
        stale = self.root / '.vm-signin-deadbeef'
        stale.mkdir(mode=0o700)
        (stale / 'fake-fragment').write_bytes(b'FAKE-CREDENTIAL')
        with mock.patch.object(self.vm, '_staging_idle', return_value=False):
            output = self.entry('codex')
        self.assertIn('reconcile', output)
        self.assertTrue(stale.exists())
        self.assertEqual([], self.login_calls)

    def test_opaque_non_utf8_credential_and_metadata_limits(self):
        fake_login = self.login
        def binary_login(argv, **kw):
            process = fake_login(argv, **kw)
            self.login_calls[-1][2].write_bytes(b'FAKE-OPAQUE-\xff\x00')
            return process
        with mock.patch.object(self.vm.subprocess, 'Popen', side_effect=binary_login):
            self.assertIn('is bound', self.entry('codex'))
        target = self.root / 'logins/codex/primary/auth.json'
        self.assertEqual(b'FAKE-OPAQUE-\xff\x00', target.read_bytes())
        for kind in ('empty', 'oversize', 'hardlink'):
            def unsafe_login(argv, **kw):
                process = fake_login(argv, **kw)
                credential = self.login_calls[-1][2]
                if kind == 'hardlink':
                    os.link(credential, credential.with_name('extra-link'))
                else:
                    credential.write_bytes(b'' if kind == 'empty' else b'F' * 262145)
                return process
            with self.subTest(kind=kind), mock.patch.object(self.vm.subprocess, 'Popen', side_effect=unsafe_login):
                self.assertIn('unbound', self.entry('codex'))
                self.assertIsNone(self.bound('codex'))

    def test_vm_sign_in_sweeps_legacy_partial_credential_inside_mount(self):
        store = login_store.LoginStore(self.root)
        selected = store.login('codex', 'primary')
        fragment = selected.path / '.signin-0123456789abcdef'
        fragment.write_bytes(b'FAKE-PARTIAL-CREDENTIAL')
        fragment.chmod(0o600)
        unrelated = selected.path / 'keep-this'
        unrelated.write_bytes(b'FAKE-UNRELATED')
        self.assertIn('is bound', self.entry('codex'))
        self.assertFalse(fragment.exists())
        self.assertEqual(b'FAKE-UNRELATED', unrelated.read_bytes())

    def test_observation_detached_writer_refuses_before_final_publication(self):
        for provider in ('codex', 'claude'):
            with self.subTest(provider=provider):
                def stop(process):
                    return len(self.observations) == 0
                # The fake real observer registers a writer just as the real Popen callback does.
                original = self.codex_session if provider == 'codex' else self.claude_status
                def observer(*args, **kwargs):
                    transaction = active[0]
                    transaction.processes.append(mock.Mock(pid=1234568))
                    return original(*args, **kwargs)
                active = []
                real_commit = self.vm.ProviderSignIn.commit
                def commit(transaction, selected):
                    active.append(transaction)
                    return real_commit(transaction, selected)
                self.observations.clear()
                patch = (mock.patch.object(self.vm, 'ReadOnlyAppServerSession', side_effect=observer)
                         if provider == 'codex' else
                         mock.patch.object(self.vm.providers, '_bounded_output', side_effect=observer))
                with patch, mock.patch.object(self.vm.ProviderSignIn, 'commit', commit), \
                        mock.patch.object(self.vm, '_stop_writers', side_effect=stop):
                    output = self.entry(provider)
                self.assertIn('unbound', output)
                self.assertIn('writers could not be confirmed stopped', output)
                self.assertIsNone(self.bound(provider))
                self.assertFalse((self.root / 'logins' / provider / 'primary' /
                                  self.vm.CREDENTIAL_FILES[provider]).exists())
                import shutil
                shutil.rmtree(self.login_calls[-1][1])  # reconcile this fake writer before the next case


    def test_linux_fake_provider_leaves_setsid_child_and_binding_is_refused(self):
        if not Path('/proc/self/stat').is_file():
            self.skipTest('Linux /proc and PR_SET_CHILD_SUBREAPER required; native Linux acceptance check')
        import ctypes
        libc = ctypes.CDLL(None, use_errno=True)
        prior = ctypes.c_int()
        self.assertEqual(0, libc.prctl(37, ctypes.byref(prior), 0, 0, 0))
        pid_file = self.root / 'fake-detached.pid'
        script = self.root / 'fake-provider.py'
        script.write_text(
            'import os, sys, time\n'
            'child = os.fork()\n'
            'if child == 0:\n'
            '    os.setsid()\n'
            '    with open(sys.argv[1], "w") as out: out.write(str(os.getpid()))\n'
            '    time.sleep(30)\n'
            'else:\n'
            '    for attempt in range(500):\n'
            '        if os.path.exists(sys.argv[1]): break\n'
            '        time.sleep(0.01)\n')
        process = []
        detached_reaped = False
        def fake_provider(argv, **kw):
            child = self.native_popen([sys.executable, '-I', '-B', str(script), str(pid_file)], **kw)
            process.append(child)
            return child
        try:
            with mock.patch.object(self.vm.subprocess, 'Popen', side_effect=fake_provider), \
                    mock.patch.object(self.vm, '_enable_subreaper', self.native_enable_subreaper), \
                    mock.patch.object(self.vm, '_session_gone', self.real_session_gone), \
                    mock.patch.object(self.vm, '_stop_writers', self.real_stop_writers), \
                    mock.patch.object(self.vm, '_wait_for_exit', self.real_wait_for_exit):
                output = self.entry('codex')
            self.assertTrue(pid_file.exists(), 'the fake provider really detached a child')
            detached = int(pid_file.read_text())
            self.assertNotEqual(process[0].pid, os.getsid(detached))
            self.assertIn('unbound', output)
            self.assertIn('writers could not be confirmed stopped', output)
            self.assertIsNone(self.bound('codex'))
            # Once the adopted fake writer exits, production cleanup must reap it
            # and prove absence rather than retaining an adopted zombie forever.
            import time
            _kill_owned_child(detached)
            deadline = time.monotonic() + 3
            while not self.real_session_gone(process[0].pid):
                self.assertLess(time.monotonic(), deadline)
                time.sleep(0.01)
            detached_reaped = True
            with self.assertRaises(ChildProcessError):
                os.waitpid(detached, os.WNOHANG)
        finally:
            writer = pid_file if not detached_reaped else None
            _cleanup_linux_fixture(process, writer, libc, prior.value)

    def test_incomplete_process_view_refuses_even_without_visible_writers(self):
        own = (Path('/proc') / str(os.getpid()), 10, 10, os.getppid())
        parent = (Path('/proc') / str(os.getppid()), 10, 10, 1)
        for rows in ([], [own], [parent]):
            with self.subTest(rows=rows), mock.patch.object(self.vm, '_process_metadata', return_value=rows):
                self.assertFalse(self.real_session_gone(1234567))
        with mock.patch.object(self.vm, '_process_metadata', return_value=[own, parent]), \
                mock.patch.object(self.vm.os, 'waitpid', side_effect=ChildProcessError()):
            self.assertTrue(self.real_session_gone(1234567))

    def test_process_metadata_rejects_empty_proc_mount(self):
        with mock.patch.object(self.vm.os, 'scandir') as scan:
            scan.return_value.__enter__.return_value = iter([])
            with self.assertRaises((OSError, ValueError)):
                self.vm._process_metadata()

    def test_reaped_leader_never_signals_reused_group_on_repeated_cleanup(self):
        process = mock.Mock(pid=1234567, returncode=0)
        with mock.patch.object(self.vm.os, 'killpg') as kill:
            self.assertTrue(self.real_stop_writers(process))
            self.assertTrue(self.real_stop_writers(process))
            kill.assert_not_called()

    def test_leader_reaped_by_observer_never_signals_reused_group(self):
        process = mock.Mock(pid=1234567, returncode=None)
        with mock.patch.object(self.vm.os, 'waitid', side_effect=ChildProcessError(), create=True), \
                mock.patch.object(self.vm.os, 'killpg') as kill:
            self.assertTrue(self.real_stop_writers(process))
            kill.assert_not_called()

    def test_adopted_zombie_is_reaped_before_absence_decision(self):
        own = (Path('/proc') / str(os.getpid()), 10, 10, os.getppid())
        parent = (Path('/proc') / str(os.getppid()), 10, 10, 1)
        adopted = (Path('/proc/1234568'), 1234568, 1234568, os.getpid())
        with mock.patch.object(self.vm, '_process_metadata', side_effect=[[own, parent, adopted], [own, parent]]), \
                mock.patch.object(self.vm.os, 'waitpid', side_effect=[(1234568, 0), ChildProcessError()]) as wait:
            self.assertTrue(self.real_session_gone(1234567))
            self.assertEqual([mock.call(-1, os.WNOHANG), mock.call(-1, os.WNOHANG)], wait.call_args_list)

    def test_dispatch_reservation_never_scans_or_removes_login_entries(self):
        import warnings
        store = login_store.LoginStore(self.root)
        folder = store.login('codex', 'primary').path
        target = self.root / 'fake-outside'
        target.write_bytes(b'FAKE-KEEP')
        (folder / '.signin-1111111111111111').symlink_to(target)
        (folder / '.signin-2222222222222222').mkdir()
        os.mkfifo(folder / '.signin-3333333333333333')
        foreign = folder / '.signin-4444444444444444'
        foreign.write_bytes(b'FAKE-FOREIGN')
        matching = folder / '.signin-5555555555555555'
        matching.write_bytes(b'FAKE-MATCHING')
        real_stat = os.stat
        def metadata(path, *args, **kwargs):
            info = real_stat(path, *args, **kwargs)
            if path == foreign.name and kwargs.get('dir_fd') is not None:
                return type('Metadata', (), {'st_mode': info.st_mode, 'st_uid': os.getuid() + 1})()
            return info
        with mock.patch.object(login_store.os, 'stat', side_effect=metadata), warnings.catch_warnings():
            warnings.simplefilter('error')
            with mock.patch.object(login_store.os, 'listdir', side_effect=AssertionError('dispatch scanned login')), \
                    mock.patch.object(login_store.os, 'scandir', side_effect=AssertionError('dispatch scanned login')):
                reserved = store.reserve('codex', 'primary')
                reserved.writer.finish(gone=True)
                adapter = CodexAdapter()
                for login in (True, False):
                    lease = store.start(adapter, 'primary', login=login, request={'prompt': 'fake prompt'},
                                        run=lambda plan: mock.Mock())
                    lease.finish(gone=True)
        self.assertEqual(b'FAKE-KEEP', target.read_bytes())
        self.assertEqual(b'FAKE-FOREIGN', foreign.read_bytes())
        self.assertEqual(b'FAKE-MATCHING', matching.read_bytes())
        self.assertEqual(5, len(list(folder.iterdir())))

    def test_other_login_staging_lock_contention_preserves_selected_binding(self):
        store = login_store.LoginStore(self.root)
        selected = store.reserve('codex', 'primary')
        store.bind_identity('codex', 'primary', A, selected=selected)
        selected.writer.finish(gone=True)
        attempts = []
        def other_login(argv, **kw):
            home = self.check_environment(kw['env'])
            credential = home / '.codex/auth.json'
            credential.write_bytes(b'FAKE-OTHER-LOGIN')
            credential.chmod(0o600)
            self.login_calls.append(('codex', home, credential))
            # The first production sign-in for "other" is holding staging
            # custody at its provider launch. A concurrent "primary" must refuse.
            attempts.append(self.entry('codex'))
            self.assertEqual(A, self.bound('codex'))
            return mock.Mock(pid=1234567, wait=mock.Mock(return_value=0))
        with mock.patch.object(self.vm.subprocess, 'Popen', side_effect=other_login):
            output = self.entry('codex', 'other')
        self.assertIn('is bound', output)
        self.assertEqual(1, len(attempts))
        self.assertIn('no credential or binding was changed', attempts[0])
        self.assertEqual(A, self.bound('codex'))
        self.assertEqual(self.expected('codex'), store.bound_identity('codex', 'other'))
        self.assertEqual(1, len(self.login_calls), 'contending sign-in never launches a provider')

    def test_replacement_invocation_retains_staging_despite_unrelated_process_view(self):
        stale = self.root / '.vm-signin-old-subreaper'
        stale.mkdir(mode=0o700)
        (stale / '.session-1234567').touch()
        fragment = stale / 'fake-fragment'
        fragment.write_bytes(b'FAKE-CREDENTIAL')
        fd = os.open(fragment, os.O_RDWR)
        self.addCleanup(os.close, fd)
        # Original subreaper/session/cwd are gone; an escaped writer can still hold this fd.
        own = (Path('/proc') / str(os.getpid()), 10, 10, os.getppid())
        parent = (Path('/proc') / str(os.getppid()), 10, 10, 1)
        with mock.patch.object(self.vm, '_process_metadata', return_value=[own, parent]), \
                mock.patch.object(self.vm, '_session_gone', return_value=True):
            output = self.entry('codex')
        self.assertIn('reconcile', output)
        self.assertTrue(fragment.exists())
        self.assertEqual(b'FAKE-CREDENTIAL', os.pread(fd, 30, 0))
        self.assertEqual([], self.login_calls)

    def test_positional_name_is_not_reparsed_as_an_owner_option(self):
        import cli
        import contextlib
        import io
        output = io.StringIO()
        with contextlib.redirect_stdout(output), mock.patch.object(sys, 'argv',
                ['cli.py', 'vm-sign-in', '--state-root', str(self.root), 'codex', '--', '--state-root=/fake']):
            cli.main()
        self.assertIn('valid CoCoLo login name', output.getvalue())
        self.assertFalse((self.root / 'logins').exists())
        self.assertEqual([], self.login_calls)

    def test_linux_replacement_after_subreaper_death_retains_open_fake_credential(self):
        if not Path('/proc/self/stat').is_file():
            self.skipTest('Linux subreaper replacement acceptance check')
        import ctypes
        libc = ctypes.CDLL(None, use_errno=True)
        prior = ctypes.c_int()
        self.assertEqual(0, libc.prctl(37, ctypes.byref(prior), 0, 0, 0))
        original = replacement = None
        ready = None
        try:
            # The harness adopts the fake orphan solely to reap it after the test.
            self.assertEqual(0, libc.prctl(36, 1, 0, 0, 0))
            stale = self.root / '.vm-signin-original'
            stale.mkdir(mode=0o700)
            fragment = stale / 'fake-fragment'
            fragment.write_bytes(b'FAKE-OPEN-CREDENTIAL')
            ready = self.root / 'fake-writer.pid'
            original_script = self.root / 'fake-original.py'
            original_script.write_text(
                'import ctypes, os, sys, time\n'
                'assert ctypes.CDLL(None).prctl(36, 1, 0, 0, 0) == 0\n'
                'child = os.fork()\n'
                'if child == 0:\n'
                '    os.setsid()\n'
                '    os.chdir("/")\n'
                '    fd = os.open(sys.argv[1], os.O_RDWR)\n'
                '    with open(sys.argv[2], "w") as out: out.write(str(os.getpid()))\n'
                '    time.sleep(30)\n'
                'else:\n'
                '    for attempt in range(500):\n'
                '        if os.path.exists(sys.argv[2]): break\n'
                '        time.sleep(0.01)\n')
            replacement_script = self.root / 'fake-replacement.py'
            replacement_script.write_text(
                'import os, sys\n'
                'from pathlib import Path\n'
                'sys.path.insert(0, sys.argv[1])\n'
                'from codex_agents import login_store, owner_vm_login as vm\n'
                'os.environ.pop("COCOLO_CHILD_SESSION", None)\n'
                'login_store.SIGN_IN_CONTAINMENT_MARKERS = ()\n'
                'transaction = vm.ProviderSignIn(vm.CollectorPaths(Path(sys.argv[2])))\n'
                'transaction.commit = lambda selected: False\n'
                'try:\n'
                '    print(login_store.owner_vm_sign_in(sys.argv[2], "codex", "primary", '
                'persistence=transaction, identity_source=transaction))\n'
                'finally: transaction.close()\n')
            original = self.native_popen([sys.executable, '-I', '-B', str(original_script), str(fragment), str(ready)],
                                         start_new_session=True)
            (stale / ('.session-' + str(original.pid))).touch()
            self.assertEqual(0, original.wait(timeout=8))
            self.assertTrue(ready.exists())
            writer = int(ready.read_text())
            self.assertNotEqual(original.pid, os.getsid(writer))
            runtime = str(Path(self.vm.__file__).resolve().parent.parent)
            replacement = self.native_popen([sys.executable, '-I', '-B', str(replacement_script), runtime, str(self.root)],
                                            stdout=self.vm.subprocess.PIPE, stderr=self.vm.subprocess.PIPE)
            out, err = replacement.communicate(timeout=8)
            self.assertEqual(0, replacement.returncode, err.decode())
            self.assertIn('reconcile', out.decode())
            os.kill(writer, 0)  # the escaped writer survived the original subreaper
            self.assertEqual(b'FAKE-OPEN-CREDENTIAL', fragment.read_bytes())
        finally:
            writer = ready
            _cleanup_linux_fixture([original, replacement], writer, libc, prior.value)

    def test_visible_witnesses_do_not_hide_live_adopted_writer(self):
        own = (Path('/proc') / str(os.getpid()), 10, 10, os.getppid())
        parent = (Path('/proc') / str(os.getppid()), 10, 10, 1)
        # Snapshot churn may omit a newly adopted writer. The kernel still knows
        # that a child is alive, so absence must require ECHILD as well.
        with mock.patch.object(self.vm, '_process_metadata', return_value=[own, parent]), \
                mock.patch.object(self.vm.os, 'waitpid', return_value=(0, 0)):
            self.assertFalse(self.real_session_gone(1234567))

    def test_interrupted_spawn_and_registration_keep_custody_for_both_launches(self):
        for observer in (False, True):
            for point in ('spawn', 'append', 'marker'):
                with self.subTest(observer=observer, point=point):
                    case_root = self.root / f'case-{observer}-{point}'
                    case_root.mkdir(mode=0o700)
                    transaction = self.vm.ProviderSignIn(self.vm.CollectorPaths(case_root))
                    transaction.prepare()
                    home = transaction.home
                    (home / '.codex').mkdir(mode=0o700)
                    transaction.selected = login_store.LoginStore(self.root).login('codex', 'primary')
                    transaction.executable = '/trusted/codex'
                    class InterruptedList(list):
                        def append(self, value):
                            raise KeyboardInterrupt()
                    if point == 'append':
                        transaction.processes = InterruptedList()
                    def spawn(*args, **kwargs):
                        self.assertFalse(transaction.writers_gone, 'uncertain BEFORE Popen')
                        if point == 'spawn':
                            raise KeyboardInterrupt()
                        return mock.Mock(pid=1234567)
                    with mock.patch.object(self.vm.subprocess, 'Popen', side_effect=spawn), \
                            mock.patch.object(self.vm.Path, 'touch', side_effect=KeyboardInterrupt() if point == 'marker' else None), \
                            mock.patch.object(self.vm, '_session_gone', return_value=False):
                        with self.assertRaises(KeyboardInterrupt):
                            if observer:
                                transaction._observation_popen(['/trusted/codex', 'app-server', '--listen', 'stdio://'])
                            else:
                                transaction._login('codex', '/trusted/codex')
                        self.assertFalse(transaction.close())
                    self.assertTrue(home.exists(), 'ambiguous launch must retain staging')
                    # Independent absence proof permits a later close of this transaction.
                    with mock.patch.object(self.vm, '_session_gone', return_value=True):
                        self.assertTrue(transaction.close())
                    self.assertFalse(home.exists())

    def test_child_drain_and_process_scan_obey_shared_deadline(self):
        own = (Path('/proc') / str(os.getpid()), 10, 10, os.getppid())
        parent = (Path('/proc') / str(os.getppid()), 10, 10, 1)
        ticks = iter([0, 0, 0, 0, 2, 2, 2])
        with mock.patch.object(self.vm, '_process_metadata', return_value=[own, parent]), \
                mock.patch.object(self.vm.os, 'waitpid', return_value=(42, 0)) as drain, \
                mock.patch.object(self.vm.time, 'monotonic', side_effect=lambda: next(ticks, 2)):
            self.assertFalse(self.real_session_gone(1234567, deadline=1))
            self.assertLessEqual(drain.call_count, 4)
        with mock.patch.object(self.vm.time, 'monotonic', return_value=2), \
                mock.patch.object(self.vm.os, 'scandir') as scan:
            with self.assertRaises(TimeoutError):
                self.vm._process_metadata(deadline=1)
            scan.assert_not_called()

    def test_process_lookup_race_does_not_refuse_valid_process_view(self):
        own = mock.MagicMock(name='own')
        own.name = str(os.getpid())
        parent = mock.MagicMock(name='parent')
        parent.name = str(os.getppid())
        vanished = mock.MagicMock(name='vanished')
        vanished.name = '42'
        for entry in (own, parent, vanished):
            entry.path = '/proc/' + entry.name
        def read(path):
            if path.parent.name == '42':
                raise ProcessLookupError()
            ppid = os.getppid() if path.parent.name == str(os.getpid()) else 1
            return f'{path.parent.name} (fake) S {ppid} 10 10'
        context = mock.MagicMock()
        context.__enter__.return_value = iter([own, vanished, parent])
        with mock.patch.object(self.vm.os, 'scandir', return_value=context), \
                mock.patch.object(self.vm.Path, 'read_text', autospec=True, side_effect=read):
            self.assertEqual(2, len(self.vm._process_metadata()))

    def test_linux_normal_leader_exit_still_cleans_same_group_helper(self):
        if not Path('/proc/self/stat').is_file():
            self.skipTest('Linux WNOWAIT and subreaper acceptance check')
        import ctypes
        libc = ctypes.CDLL(None, use_errno=True)
        prior = ctypes.c_int()
        self.assertEqual(0, libc.prctl(37, ctypes.byref(prior), 0, 0, 0))
        process = None
        helper_identity = []
        ready = self.root / 'same-group.pid'
        transaction = self.vm.ProviderSignIn(self.vm.CollectorPaths(self.root))
        transaction.prepare()
        transaction.selected = login_store.LoginStore(self.root).login('codex', 'primary')
        script = self.root / 'same-group.py'
        script.write_text('import os,sys,time\n'
                          'child=os.fork()\n'
                          'if child == 0:\n'
                          '    time.sleep(30)\n'
                          'else:\n'
                          '    with open(sys.argv[1], "w") as out: out.write(str(child))\n')
        def spawn(argv, **kw):
            nonlocal process
            process = self.native_popen([sys.executable, '-I', '-B', str(script), str(ready)], **kw)
            return process
        def wait(process, **kw):
            result = self.real_wait_for_exit(process, **kw)
            pid = int(ready.read_text())
            fields = (Path('/proc') / str(pid) / 'stat').read_text().rsplit(')', 1)[1].split()
            helper_identity.append((pid, fields[19]))
            return result
        try:
            with mock.patch.object(self.vm.subprocess, 'Popen', side_effect=spawn), \
                    mock.patch.object(self.vm, '_enable_subreaper', self.native_enable_subreaper), \
                    mock.patch.object(self.vm, '_session_gone', self.real_session_gone), \
                    mock.patch.object(self.vm, '_stop_writers', self.real_stop_writers), \
                    mock.patch.object(self.vm, '_wait_for_exit', side_effect=wait):
                self.assertTrue(transaction._login('codex', '/trusted/codex'))
            self.assertTrue(transaction.writers_gone)
            self.assertTrue(helper_identity, 'capture helper identity before signalling')
            helper_stat = Path('/proc') / str(helper_identity[0][0]) / 'stat'
            if helper_stat.exists():
                self.assertNotEqual(helper_identity[0][1], helper_stat.read_text().rsplit(')', 1)[1].split()[19])
            with self.assertRaises(ChildProcessError):
                os.waitid(os.P_PID, int(ready.read_text()), os.WEXITED | os.WNOHANG | os.WNOWAIT)
        finally:
            try:
                _cleanup_linux_fixture([process], ready, libc, prior.value)
            finally:
                transaction.close()

    def test_exit_wait_keeps_leader_unreaped_and_is_deadline_bounded(self):
        process = mock.Mock(pid=1234567, returncode=None)
        waiter = self.real_wait_for_exit
        self.assertTrue(callable(waiter), 'must wait without reaping the group anchor')
        exited = type('Exit', (), {'si_code': os.CLD_EXITED if hasattr(os, 'CLD_EXITED') else 1, 'si_status': 0})()
        with mock.patch.object(self.vm.os, 'waitid', return_value=exited, create=True) as waitid:
            self.assertEqual(0, waiter(process, timeout=1))
            waitid.assert_called_once_with(os.P_PID, process.pid, os.WEXITED | os.WNOHANG | os.WNOWAIT)
            process.wait.assert_not_called()
        with mock.patch.object(self.vm.os, 'waitid', return_value=None, create=True), \
                mock.patch.object(self.vm.time, 'monotonic', side_effect=[0, 0, 2]), \
                mock.patch.object(self.vm.time, 'sleep'):
            with self.assertRaises(self.vm.subprocess.TimeoutExpired):
                waiter(process, timeout=1)

    def test_linux_fixture_cleanup_restores_subreaper_after_wait_timeout(self):
        cleanup = globals().get('_cleanup_linux_fixture')
        self.assertTrue(callable(cleanup), 'Linux fixture must guarantee cleanup and restoration')
        stuck = mock.Mock(returncode=None)
        stuck.wait.side_effect = self.vm.subprocess.TimeoutExpired('fake', 3)
        replacement = mock.Mock(returncode=None)
        libc = mock.Mock()
        libc.prctl.return_value = 0
        with mock.patch(__name__ + '._kill_owned_child') as kill:
            cleanup([stuck, replacement], None, libc, 0)
        self.assertEqual([mock.call(stuck.pid), mock.call(replacement.pid)], kill.call_args_list)
        replacement.wait.assert_called_once()
        libc.prctl.assert_called_once_with(36, 0, 0, 0, 0)

    def test_process_scan_is_incremental_and_checks_each_entry_deadline(self):
        entry = mock.Mock(name='entry')
        entry.name = 'not-a-pid'
        def entries():
            yield entry
            yield entry
            raise AssertionError('process view consumed after deadline')
        context = mock.MagicMock()
        context.__enter__.return_value = entries()
        with mock.patch.object(self.vm.os, 'scandir', return_value=context) as scan, \
                mock.patch.object(self.vm.time, 'monotonic', side_effect=[0, 0, 2]):
            with self.assertRaises(TimeoutError):
                self.vm._process_metadata(deadline=1)
            scan.assert_called_once_with('/proc')

    def test_owner_legacy_sweep_is_bounded_and_ignores_directory_errors(self):
        transaction = self.vm.ProviderSignIn(self.vm.CollectorPaths(self.root))
        selected = login_store.LoginStore(self.root).reserve('codex', 'primary')
        self.addCleanup(selected.writer.finish, gone=True)
        consumed = []
        def entries():
            for index in range(1000):
                consumed.append(index)
                yield type('Entry', (), {'name': 'unrelated'})()
        context = mock.MagicMock()
        context.__enter__.return_value = entries()
        with mock.patch.object(self.vm.os, 'scandir', return_value=context):
            transaction._sweep_legacy(selected)
        self.assertLessEqual(len(consumed), 129)
        with mock.patch.object(self.vm.os, 'scandir', side_effect=PermissionError('fake')):
            transaction._sweep_legacy(selected)

    def test_staging_cleanup_checks_deadline_before_enumerating_or_removing(self):
        transaction = self.vm.ProviderSignIn(self.vm.CollectorPaths(self.root))
        transaction.prepare()
        transaction.cleanup_deadline = 1
        with mock.patch.object(self.vm.time, 'monotonic', return_value=2), \
                mock.patch.object(self.vm, '_remove_staging') as remove:
            self.assertFalse(transaction.close())
            remove.assert_not_called()
        self.assertTrue(transaction.home.exists())

    def test_owner_sweep_retains_full_unsafe_entry_matrix(self):
        selected = login_store.LoginStore(self.root).login('codex', 'primary')
        folder = selected.path
        target = self.root / 'fake-target'
        target.write_bytes(b'FAKE')
        (folder / '.signin-1111111111111111').symlink_to(target)
        (folder / '.signin-2222222222222222').mkdir()
        os.mkfifo(folder / '.signin-3333333333333333')
        foreign = folder / '.signin-4444444444444444'
        foreign.write_bytes(b'FAKE')
        hardlink = folder / '.signin-5555555555555555'
        os.link(target, hardlink)
        valid = folder / '.signin-6666666666666666'
        valid.write_bytes(b'FAKE')
        valid.chmod(0o600)
        (folder / '.signin-invalid').write_bytes(b'FAKE')
        real_stat = os.stat
        def metadata(path, *args, **kw):
            info = real_stat(path, *args, **kw)
            if path == foreign.name and kw.get('dir_fd') is not None:
                return type('Metadata', (), {'st_mode': info.st_mode, 'st_uid': os.getuid() + 1})()
            return info
        with mock.patch.object(self.vm.time, 'monotonic', return_value=0), \
                mock.patch.object(self.vm.os, 'stat', side_effect=metadata):
            self.assertIn('is bound', self.entry('codex'))
        self.assertFalse(valid.exists())
        self.assertEqual(6, len(list(folder.iterdir())) - 1)  # published auth.json
        self.assertTrue(hardlink.exists())
        self.assertEqual(b'FAKE', target.read_bytes())

    def test_expired_writer_cleanup_retains_staging(self):
        # An inexhaustible clock ensures retention cannot be a swallowed StopIteration.
        transaction = self.vm.ProviderSignIn(self.vm.CollectorPaths(self.root))
        transaction.prepare()
        home = transaction.home
        process = mock.Mock(pid=1234567, returncode=0)
        transaction.processes.append(process)
        clock = iter([0, 5])
        with mock.patch.object(self.vm, '_stop_writers', self.real_stop_writers), \
                mock.patch.object(self.vm.time, 'monotonic', side_effect=lambda: next(clock, 5)):
            self.assertFalse(transaction.close())
        # A second cleanup would succeed if its budget were incorrectly reset.
        with mock.patch.object(self.vm, '_stop_writers', return_value=True) as retry:
            self.assertFalse(transaction.close())
            retry.assert_not_called()
        self.assertTrue(home.exists())

    def test_observe_expiry_is_terminal_through_finally_and_close(self):
        for provider in ('codex', 'claude'):
            with self.subTest(provider=provider):
                self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve() / 'state'
                self.root.mkdir(mode=0o700)
                (self.root / 'digest.key').write_bytes(b'F' * 32)
                (self.root / 'digest.key').chmod(0o600)
                transaction = self.vm.ProviderSignIn(self.vm.CollectorPaths(self.root))
                transaction.prepare()
                selected = login_store.LoginStore(self.root).reserve(provider, 'primary')
                try:
                    self.assertTrue(transaction.commit(selected))
                    home = transaction.home
                    process = mock.Mock(pid=1234567, returncode=0)
                    transaction.processes.append(process)
                    now = self.vm.time.monotonic()
                    clock = [now]
                    def expire_during_cleanup(process, **kw):
                        clock[0] = now + 5
                        return self.real_stop_writers(process, **kw)
                    with mock.patch.object(self.vm, '_stop_writers', side_effect=expire_during_cleanup), \
                            mock.patch.object(self.vm.time, 'monotonic', side_effect=lambda: clock[0]), \
                            mock.patch.object(transaction, '_publish') as publish:
                        self.assertIsNone(transaction.observe(selected))
                        publish.assert_not_called()
                    with mock.patch.object(self.vm, '_stop_writers', return_value=True) as retry:
                        self.assertFalse(transaction.close())
                        retry.assert_not_called()
                    self.assertTrue(home.exists())
                finally:
                    selected.writer.finish(gone=True)

    def test_login_cleanup_expiry_remains_terminal_on_close(self):
        transaction = self.vm.ProviderSignIn(self.vm.CollectorPaths(self.root))
        transaction.prepare()
        home = transaction.home
        selected = login_store.LoginStore(self.root).reserve('codex', 'primary')
        self.addCleanup(selected.writer.finish, gone=True)
        process = mock.Mock(pid=1234567, returncode=0)
        process.wait.return_value = 0
        clock = iter([0, 5])
        with mock.patch.object(self.vm.subprocess, 'Popen', return_value=process), \
                mock.patch.object(self.vm, '_stop_writers', self.real_stop_writers), \
                mock.patch.object(self.vm.time, 'monotonic', side_effect=lambda: next(clock, 5)):
            self.assertTrue(transaction._login('codex', '/trusted/codex'))
            self.assertFalse(transaction.writers_gone)
        with mock.patch.object(self.vm, '_stop_writers', return_value=True) as retry:
            self.assertFalse(transaction.close())
            retry.assert_not_called()
        self.assertTrue(home.exists())

    def test_shared_observer_cleanup_uses_transaction_anchor(self):
        from codex_agents.adapters.app_server import ReadOnlyAppServerSession
        process = mock.Mock(pid=1234567)
        cleanup = mock.Mock(return_value=True)
        wrapper = self.vm._AnchoredProcess(process, cleanup)
        with mock.patch.object(self.vm.os, 'killpg') as kill:
            self.vm.providers.stop_process_group(wrapper)
            session = object.__new__(ReadOnlyAppServerSession)
            session._process = wrapper
            session._runtime = self.vm.providers
            session.close()
            self.assertEqual(2, cleanup.call_count)
            kill.assert_not_called()
        process.wait.assert_not_called()

    def test_observer_methods_never_forward_raw_reaping_or_signalling(self):
        process = mock.Mock(pid=1234567, returncode=None)
        wrapper = self.vm._AnchoredProcess(process)
        with mock.patch.object(self.vm.os, 'waitid', return_value=None, create=True), \
                mock.patch.object(self.vm.os, 'getpgid', return_value=process.pid), \
                mock.patch.object(self.vm.os, 'getsid', return_value=process.pid), \
                mock.patch.object(self.vm.os, 'killpg') as kill:
            self.assertIsNone(wrapper.poll())
            wrapper.kill()
            wrapper.terminate()
            self.assertEqual(2, kill.call_count)
        for name in ('poll', 'kill', 'terminate', 'wait'):
            getattr(process, name).assert_not_called()
        with self.assertRaises((AttributeError, ValueError)):
            wrapper.communicate()

    def test_claude_observation_rejects_changed_executable(self):
        transaction = self.vm.ProviderSignIn(self.vm.CollectorPaths(self.root))
        transaction.prepare()
        selected = login_store.LoginStore(self.root).reserve('claude', 'primary')
        try:
            self.assertTrue(transaction.commit(selected))
            with mock.patch.object(self.vm.providers, 'resolve_client', return_value=('/trusted/claude', 'e' * 64)), \
                    mock.patch.object(self.vm.providers, '_bounded_output') as output:
                self.assertIsNone(transaction.observe(selected))
                output.assert_not_called()
        finally:
            transaction.close()
            selected.writer.finish(gone=True)

    def test_slow_successful_observation_signals_observer_group(self):
        self._observer_cleanup_boundary(timeout=False)

    def test_live_observer_timeout_signals_observer_group(self):
        self._observer_cleanup_boundary(timeout=True)

    def _observer_cleanup_boundary(self, *, timeout):
        now = [0.0]
        observer = mock.Mock(pid=2345678, returncode=None)
        observer.wait.return_value = 0
        original_session = self.codex_session
        def session(runtime, project_root, **kw):
            transaction = kw['popen'].__self__
            with mock.patch.object(self.vm.subprocess, 'Popen', return_value=observer):
                wrapper = transaction._observation_popen(['/trusted/codex', 'app-server', '--listen', 'stdio://'])
            result = original_session(runtime, project_root, **kw)
            request = result.request.side_effect
            def slow(method, params):
                now[0] = 20.0 if timeout else 5.0
                if timeout:
                    raise self.vm.subprocess.TimeoutExpired('fake observer', 15)
                return request(method, params)
            result.request.side_effect = slow
            result.close.side_effect = wrapper.anchored_cleanup
            return result
        with mock.patch.object(self.vm.time, 'monotonic', side_effect=lambda: now[0]), \
                mock.patch.object(self.vm, 'ReadOnlyAppServerSession', side_effect=session), \
                mock.patch.object(self.vm, '_stop_writers', self.real_stop_writers), \
                mock.patch.object(self.vm.os, 'waitid', return_value=None, create=True), \
                mock.patch.object(self.vm.os, 'getpgid', side_effect=lambda pid: pid), \
                mock.patch.object(self.vm.os, 'getsid', side_effect=lambda pid: pid), \
                mock.patch.object(self.vm.os, 'killpg') as kill:
            output = self.entry('codex')
        self.assertIn(mock.call(observer.pid, self.vm.signal.SIGKILL), kill.call_args_list)
        if timeout:
            self.assertIsNone(self.bound('codex'))
        else:
            self.assertIn('is bound', output)

    def test_expiry_still_signals_every_owned_live_group_once(self):
        transaction = self.vm.ProviderSignIn(self.vm.CollectorPaths(self.root))
        transaction.prepare()
        transaction.cleanup_deadline = 1
        processes = [mock.Mock(pid=pid, returncode=None) for pid in (2345678, 3456789)]
        transaction.processes.extend(processes)
        with mock.patch.object(self.vm.time, 'monotonic', return_value=2), \
                mock.patch.object(self.vm, '_stop_writers', self.real_stop_writers), \
                mock.patch.object(self.vm.os, 'waitid', return_value=None, create=True), \
                mock.patch.object(self.vm.os, 'getpgid', side_effect=lambda pid: pid), \
                mock.patch.object(self.vm.os, 'getsid', side_effect=lambda pid: pid), \
                mock.patch.object(self.vm.os, 'killpg') as kill:
            self.assertFalse(transaction.close())
            self.assertFalse(transaction.close())
        self.assertEqual([mock.call(p.pid, self.vm.signal.SIGKILL) for p in processes], kill.call_args_list)
        for process in processes:
            process.wait.assert_not_called()

    def test_sweep_100ms_cutoff_is_independent_of_entry_count(self):
        selected = login_store.LoginStore(self.root).login('codex', 'primary')
        valid = selected.path / '.signin-6666666666666666'
        valid.write_bytes(b'FAKE')
        transaction = self.vm.ProviderSignIn(self.vm.CollectorPaths(self.root))
        ticks = iter([0, 0.1])
        with mock.patch.object(self.vm.time, 'monotonic', side_effect=lambda: next(ticks, 0.1)):
            transaction._sweep_legacy(selected)
        self.assertTrue(valid.exists())

    def test_remove_staging_own_mid_walk_deadline(self):
        home = self.root / 'fake-staging'
        home.mkdir()
        for index in range(3):
            (home / str(index)).write_bytes(b'FAKE')
        now = [0]
        real_unlink = os.unlink
        def unlink(*args, **kw):
            real_unlink(*args, **kw)
            now[0] = 2
        with mock.patch.object(self.vm.time, 'monotonic', side_effect=lambda: now[0]), \
                mock.patch.object(self.vm.os, 'unlink', side_effect=unlink):
            with self.assertRaises(TimeoutError):
                self.vm._remove_staging(home, deadline=1)
        self.assertEqual(2, len(list(home.iterdir())))

    def test_staging_root_substitution_never_deletes_external_files(self):
        transaction = self.vm.ProviderSignIn(self.vm.CollectorPaths(self.root))
        transaction.prepare()
        original = transaction.home.with_name('fake-original')
        external = self.root / 'fake-external'
        external.mkdir()
        sentinel = external / 'sentinel'
        sentinel.write_bytes(b'FAKE')
        transaction.home.rename(original)
        transaction.home.symlink_to(external, target_is_directory=True)
        self.assertFalse(transaction.close())
        self.assertTrue(sentinel.exists())

    def test_staging_root_directory_replacement_fails_identity_check(self):
        transaction = self.vm.ProviderSignIn(self.vm.CollectorPaths(self.root))
        transaction.prepare()
        transaction.home.rename(transaction.home.with_name('fake-original'))
        transaction.home.mkdir()
        sentinel = transaction.home / 'sentinel'
        sentinel.write_bytes(b'FAKE')
        self.assertFalse(transaction.close())
        self.assertTrue(sentinel.exists())
        # Even after closing the descriptor, retries retain its captured identity.
        self.assertFalse(transaction.close())
        self.assertTrue(sentinel.exists())

    def test_owner_entry_reports_completed_binding_with_incomplete_removal(self):
        import contextlib
        import io
        output = io.StringIO()
        now = [0]
        remove = self.vm._remove_staging
        unlink = os.unlink
        def expire_after_unlink(*args, **kw):
            unlink(*args, **kw)
            now[0] = 5
        def remove_with_expiry(*args, **kw):
            with mock.patch.object(self.vm.os, 'unlink', side_effect=expire_after_unlink):
                return remove(*args, **kw)
        with mock.patch.object(self.vm.time, 'monotonic', side_effect=lambda: now[0]), \
                mock.patch.object(self.vm, '_remove_staging', side_effect=remove_with_expiry), \
                contextlib.redirect_stdout(output):
            code = self.vm.main(['--state-root', str(self.root), 'codex', 'primary'])
        self.assertEqual(1, code)
        self.assertEqual(self.expected('codex'), self.bound('codex'))
        self.assertIn('identity is bound', output.getvalue())
        self.assertIn('staging removal incomplete', output.getvalue())
        self.assertNotIn('writers could not be confirmed', output.getvalue())

    def test_staging_child_swap_never_redirects_deletion(self):
        home = self.root / 'fake-staging'
        home.mkdir()
        child = home / 'child'
        child.mkdir()
        external = self.root / 'fake-external'
        external.mkdir()
        sentinel = external / 'sentinel'
        sentinel.write_bytes(b'FAKE')
        real_scan = os.scandir
        swapped = [False]
        def scan(path):
            # Swap after the parent entry's no-follow directory check, at traversal.
            if not swapped[0] and (path == child or isinstance(path, int) and os.fstat(path).st_ino == child.stat().st_ino):
                swapped[0] = True
                child.rename(home / 'saved')
                child.symlink_to(external, target_is_directory=True)
            return real_scan(path)
        with mock.patch.object(self.vm.os, 'scandir', side_effect=scan):
            with self.assertRaises((OSError, ValueError)):
                self.vm._remove_staging(home, deadline=self.vm.time.monotonic() + 4)
        self.assertTrue(swapped[0])
        self.assertTrue(sentinel.exists())

    def test_close_expiry_mid_removal_preserves_known_writer_custody(self):
        transaction = self.vm.ProviderSignIn(self.vm.CollectorPaths(self.root))
        transaction.prepare()
        (transaction.home / 'fake').write_bytes(b'FAKE')
        now = [0]
        real_unlink = os.unlink
        def unlink(*args, **kw):
            real_unlink(*args, **kw)
            now[0] = 5
        with mock.patch.object(self.vm.time, 'monotonic', side_effect=lambda: now[0]), \
                mock.patch.object(self.vm.os, 'unlink', side_effect=unlink):
            self.assertFalse(transaction.close())
        self.assertTrue(transaction.writers_gone)
        self.assertTrue(transaction.home.exists())

    def test_close_expiry_after_final_rmdir_reports_complete_removal(self):
        transaction = self.vm.ProviderSignIn(self.vm.CollectorPaths(self.root))
        transaction.prepare()
        now = [0]
        real_rmdir = os.rmdir
        def rmdir(*args, **kw):
            real_rmdir(*args, **kw)
            now[0] = 5
        with mock.patch.object(self.vm.time, 'monotonic', side_effect=lambda: now[0]), \
                mock.patch.object(self.vm.os, 'rmdir', side_effect=rmdir):
            self.assertTrue(transaction.close())
        self.assertTrue(transaction.writers_gone)
        self.assertFalse(transaction.home.exists())

    def test_main_reports_binding_and_cleanup_boundaries(self):
        import contextlib
        import io
        for bound, gone, removed in ((True, True, True), (True, True, False),
                                      (True, False, False), (False, False, False)):
            with self.subTest(bound=bound, gone=gone, removed=removed):
                transaction = mock.Mock(writers_gone=gone)
                transaction.close.return_value = removed
                output = io.StringIO()
                result = 'CoCoLo sign-in identity is bound.' if bound else 'CoCoLo sign-in is unbound.'
                with mock.patch.object(self.vm, 'ProviderSignIn', return_value=transaction), \
                        mock.patch.object(login_store, 'owner_vm_sign_in', return_value=result), \
                        contextlib.redirect_stdout(output):
                    code = self.vm.main(['--state-root', str(self.root), 'codex', 'primary'])
                self.assertEqual(0 if bound and removed else 1, code)
                if bound:
                    self.assertIn('identity is bound', output.getvalue())
                if not removed:
                    self.assertIn('staging removal incomplete' if gone else 'writers could not be confirmed', output.getvalue())

    def test_rejected_unshipped_helper_digest_is_not_admitted(self):
        from codex_agents import installed_helpers
        self.assertNotIn('7e7e985cf7fe70113025f89d11b7a1c7cbc575801552af5193ecfa5238c04ae9',
                         installed_helpers.HELPER_DIGEST_HISTORY['cli.py'])

    def test_linux_fixture_refuses_unowned_file_pid(self):
        libc = mock.Mock()
        libc.prctl.return_value = 0
        with mock.patch.object(os, 'waitid', side_effect=ChildProcessError(), create=True), \
                mock.patch.object(os, 'kill') as kill:
            _cleanup_linux_fixture([], 1234567, libc, 0)
        kill.assert_not_called()
        libc.prctl.assert_called_once_with(36, 0, 0, 0, 0)

    def test_owner_entry_interrupt_during_each_launch_retains_unbound_staging(self):
        import shutil
        from codex_agents.adapters.app_server import ReadOnlyAppServerSession
        for provider in ('codex', 'claude'):
            for observer in (False, True):
                with self.subTest(provider=provider, observer=observer):
                    def spawn(argv, **kwargs):
                        is_login = argv[1:] in (['login', '--device-auth'], ['auth', 'login'])
                        if is_login and observer:
                            return self.login(argv, **kwargs)
                        raise KeyboardInterrupt()
                    with mock.patch.object(self.vm.subprocess, 'Popen', side_effect=spawn), \
                            mock.patch.object(self.vm, 'ReadOnlyAppServerSession', ReadOnlyAppServerSession), \
                            mock.patch.object(self.vm.providers, '_bounded_output', self.real_bounded_output), \
                            mock.patch.object(self.vm, '_session_gone', return_value=False):
                        output = self.entry(provider)
                    self.assertIn('binding status uncertain', output)
                    self.assertIn('private sign-in state was retained', output)
                    self.assertIsNone(self.bound(provider))
                    homes = list(self.root.glob('.vm-signin-*'))
                    self.assertEqual(1, len(homes))
                    shutil.rmtree(homes[0])  # reconcile fake-only ambiguous writer for the next case
