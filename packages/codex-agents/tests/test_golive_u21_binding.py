"""D1325: selected writer authority and trusted VM completion, with no provider implementation."""
import ast
from dataclasses import replace
import inspect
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


class BindingTests(unittest.TestCase):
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
