"""D1325: selected writer authority and trusted VM completion, with no provider implementation."""
from dataclasses import replace
import inspect
import os
from pathlib import Path
import tempfile
import unittest
from unittest import mock

import tests.support  # noqa: F401
from test_framework import requirements
from codex_agents import container_launch, login_store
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
        self.assertIn('in use', result)
        self.assertIn('nothing was changed', result)
        self.assertEqual([], persistence.calls)
        self.assertTrue(successor[0].writer.active)

    @requirements('N20-4', 'GL-ID-1')
    def test_entry_refuses_from_a_child_or_container_before_touching_state(self):
        cases = [('env', '1'), ('env', 'other'), ('marker', 0), ('marker', 1)]
        for kind, value in cases:
            with self.subTest(kind=kind, value=value):
                persistence, source = FakePersistence(self), FakeSource(A)
                markers = list(self.markers)
                env = {}
                if kind == 'env':
                    env['COCOLO_CHILD_SESSION'] = value
                else:
                    Path(markers[value]).write_text('')
                    self.addCleanup(Path(markers[value]).unlink)
                with mock.patch.dict(os.environ, env), \
                        mock.patch.object(login_store.VMLoginController, 'sign_in') as sign_in, \
                        mock.patch.object(login_store, 'SIGN_IN_CONTAINMENT_MARKERS', tuple(markers)):
                    result = login_store.owner_vm_sign_in(self.state, 'codex', 'primary',
                                                          persistence=persistence, identity_source=source)
                sign_in.assert_not_called()
                self.assertIn('not from a CoCoLo child or container', result)
                self.assertIn('nothing was changed', result)
                self.assertEqual([], persistence.calls)
                self.assertFalse(self.state.exists())
        from codex_agents import child_launch
        self.assertEqual({child_launch.CHILD_CONTAINMENT_FILE, '/run/.containerenv', '/.dockerenv'},
                         set(login_store.SIGN_IN_CONTAINMENT_MARKERS))

    @requirements('N20-4', 'GL-ID-1')
    def test_no_settings_or_container_route_reaches_the_entry(self):
        params = inspect.signature(login_store.owner_vm_sign_in).parameters
        self.assertEqual(['state_root', 'provider', 'name', 'persistence', 'identity_source'], list(params))
        launch = inspect.getsource(container_launch)
        self.assertNotIn('owner_vm_sign_in', launch)
        self.assertNotIn('VMLoginController', launch)
        # Exactly one production caller of the controller: the entry.
        self.assertEqual(1, inspect.getsource(login_store).count('VMLoginController('))
        self.assertIn('VMLoginController(', inspect.getsource(login_store.owner_vm_sign_in))
        for bad in (('nobody', 'primary'), ('codex', '../x'), ('codex', '')):
            with self.subTest(bad=bad):
                persistence = FakePersistence(self)
                result = self.entry(*bad, persistence=persistence, identity_source=FakeSource(A))
                self.assertIn('nothing was changed', result)
                self.assertEqual([], persistence.calls)
        self.assertFalse(self.state.exists())
