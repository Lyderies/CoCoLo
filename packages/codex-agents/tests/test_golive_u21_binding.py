"""D1325: selected writer authority and trusted VM completion, with no provider implementation."""
from dataclasses import replace
import inspect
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
