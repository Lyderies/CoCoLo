"""H-N19: real owner-store run, fake engine, concurrent production recovery entry."""
import contextlib
import fcntl
import io
import os
from types import SimpleNamespace
import threading
import unittest
from unittest import mock

from test_framework import requirements
from tests import test_golive_routing as base
from codex_agents import child_launch, runner

CONSTRUCTION_CHECK = getattr(runner, '_require_contained_construction', None)


class OwnerConstructionTests(base.RunnerScrubberIntegrationTests):
    def setUp(self):
        super().setUp()
        # Restore the real constructor boundary over the low-level transport fixture.
        if CONSTRUCTION_CHECK is not None:
            self.enterContext(mock.patch.object(runner, '_require_contained_construction', CONSTRUCTION_CHECK))

    @requirements('G4F6-OWNER')
    def test_direct_transport_construction_outside_run_is_refused(self):
        with self.assertRaisesRegex(OSError, 'Runner.run'):
            self.transport(protect=False)
        self.assertEqual([], self.podman.commands('create'))

    @requirements('G4F6-OWNER')
    def test_factory_is_not_called_outside_owner_run_even_with_a_lock(self):
        r = self.registered_runner()
        r._owner_record_anchor = r.state_dir
        owner_state = r.state_dir
        self.addCleanup(setattr, r, 'state_dir', owner_state)
        provider = r.registry.resolve_provider('codex')
        with mock.patch.object(provider, 'open_runner_session', wraps=provider.open_runner_session) as factory:
            for state in ('idle', 'locked', 'legacy'):
                with self.subTest(state=state):
                    if state == 'locked':
                        self.assertTrue(r.acquire_lock())
                        from codex_agents import runner_store
                        r._contained_owner_store = runner_store.open_store(self.workspace, r._settings_root)
                    if state == 'legacy':
                        r._release_check_authority()
                        r.state_dir = r.project / '.orch'
                    with self.assertRaisesRegex(OSError, 'owner-store runner.*lock'):
                        r._prepare_runner_writer('codex')
                    factory.assert_not_called()
        r.state_dir = owner_state

    @requirements('G4F6-OWNER')
    def test_unlocked_descriptor_during_run_refuses_before_factory(self):
        r = self.registered_runner()
        reached = []

        def during_run():
            provider = r.registry.resolve_provider('codex')
            fcntl.flock(r._lock_fd, fcntl.LOCK_UN)
            try:
                with mock.patch.object(provider, 'open_runner_session', wraps=provider.open_runner_session) as factory:
                    with self.assertRaises(OSError):
                        r._prepare_runner_writer('codex')
                    factory.assert_not_called()
                reached.append(True)
            finally:
                fcntl.flock(r._lock_fd, fcntl.LOCK_EX | fcntl.LOCK_NB)

        r.loop = during_run
        self.assertEqual(0, r.run(first_message='fixture', model='fixture-model', effort='high'))
        self.assertEqual([True], reached)

    def run_once(self, r, before=None):
        """Keep run and loop real; stop after the first real begin_session attempt."""
        load = r.load_state
        begin = r.begin_session

        def loaded():
            load()
            if before is not None:
                before()

        def begun(*args, **kwargs):
            try:
                return begin(*args, **kwargs)
            finally:
                r.request_stop('fixture_finished')

        with mock.patch.object(r, 'load_state', side_effect=loaded), \
                mock.patch.object(r, 'begin_session', side_effect=begun), \
                mock.patch.object(r, 'failed_start', side_effect=lambda *args: None):
            return r.run(first_message='fixture', model='fixture-model', effort='high')

    def watch_runner_flocks(self, r):
        """Observe only this inode, leaving writer and custody locks real."""
        identity = os.fstat(r._lock_fd)
        calls = []
        flock = fcntl.flock

        def observed(fd, operation):
            info = os.fstat(fd)
            if (info.st_dev, info.st_ino) == (identity.st_dev, identity.st_ino):
                calls.append(operation)
            return flock(fd, operation)

        self.enterContext(mock.patch.object(fcntl, 'flock', side_effect=observed))
        return calls

    def assert_real_construction(self, provider):
        r = self.registered_runner()
        r.catalogue = SimpleNamespace(provider_for_model=lambda model: provider)
        factory = mock.Mock(side_effect=lambda policy: self.transport(provider, protect=False))
        r.registry = SimpleNamespace(resolve_provider=lambda name: SimpleNamespace(open_runner_session=factory))
        flocks = []
        self.assertEqual(0, self.run_once(r, lambda: flocks.append(self.watch_runner_flocks(r))))
        factory.assert_called_once_with(r.policy)
        self.assertIsNotNone(r.session.adapter._started, r.log_event.call_args_list)
        self.assertEqual([], flocks[0], 'verification must never acquire a second flock')
        self.assertIsNone(r._lock_fd)

    @requirements('G4F6-OWNER')
    def test_real_run_constructs_codex_begin_branch_without_lock_probe(self):
        self.assert_real_construction('codex')

    @requirements('G4F6-OWNER')
    def test_real_run_constructs_claude_begin_branch_without_lock_probe(self):
        self.assert_real_construction('claude')

    @requirements('G4F6-OWNER')
    def test_released_descriptor_with_competing_holder_refuses_in_run(self):
        r = self.registered_runner()
        factory = r.registry.resolve_provider('codex')
        original = factory.open_runner_session
        competitor = []

        def released():
            fcntl.flock(r._lock_fd, fcntl.LOCK_UN)
            fd = os.open(r.state_dir / 'runner.lock', os.O_RDWR)
            competitor.append(fd)
            self.addCleanup(os.close, fd)
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)

        with mock.patch.object(factory, 'open_runner_session', wraps=original) as opened:
            with self.assertRaisesRegex(OSError, 'lock'):
                self.run_once(r, released)
            opened.assert_not_called()
        self.assertEqual(1, len(competitor))
        self.assertEqual([], self.podman.commands('create'))

    @requirements('G4F6-OWNER')
    def test_external_unlock_refuses_without_reacquiring_or_probing(self):
        r = self.registered_runner()
        flocks = []

        def released():
            fcntl.flock(r._lock_fd, fcntl.LOCK_UN)
            flocks.append(self.watch_runner_flocks(r))

        with self.assertRaisesRegex(OSError, 'lock'):
            self.run_once(r, released)
        self.assertEqual([], flocks[0], 'an authority check must not take even a temporary lock')
        self.assertEqual([], self.podman.commands('create'))

    @requirements('G4F6-OWNER')
    def test_replaced_inode_refuses_through_real_run(self):
        r = self.registered_runner()
        factory = r.registry.resolve_provider('codex')

        flocks = []

        def replaced():
            flocks.append(self.watch_runner_flocks(r))
            r._verify_contained_owner()
            path = r.state_dir / 'runner.lock'
            path.rename(path.with_suffix('.old'))
            fd = os.open(path, os.O_CREAT | os.O_RDWR, 0o600)
            self.addCleanup(os.close, fd)
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            self.assertNotEqual(os.fstat(fd).st_ino, os.fstat(r._lock_fd).st_ino)

        with mock.patch.object(factory, 'open_runner_session', wraps=factory.open_runner_session) as opened:
            with self.assertRaisesRegex(OSError, 'lock'):
                self.run_once(r, replaced)
            opened.assert_not_called()
        self.assertEqual([], flocks[0])
        self.assertEqual([], self.podman.commands('create'))

    @requirements('G4F6-OWNER')
    def test_wrong_thread_refuses_both_begin_session_factories(self):
        r = self.registered_runner()
        factory = r.registry.resolve_provider('codex')
        results = []
        flocks = []
        begin = r.begin_session

        def other_thread():
            for provider in ('codex', 'claude'):
                try:
                    results.append(begin(provider, 'fixture-model', 'high', 'fixture'))
                except OSError:
                    results.append('refused')

        def loaded():
            flocks.append(self.watch_runner_flocks(r))
            with mock.patch.object(factory, 'open_runner_session', wraps=factory.open_runner_session) as opened:
                thread = threading.Thread(target=other_thread)
                thread.start()
                thread.join(5)
                self.assertFalse(thread.is_alive())
                self.assertEqual(['refused', False], results)
                opened.assert_not_called()
            # Restore the empty session assigned by the Claude refusal.
            r.session = runner.Session(r.clock())

        self.assertEqual(0, self.run_once(r, loaded))
        self.assertIsNotNone(r.session.adapter._started)
        self.assertEqual([], flocks[0])

    @requirements('G4F6-OWNER')
    def test_legacy_rejection_with_all_other_authority_intact(self):
        r = self.registered_runner()
        checked = []
        flocks = []

        def loaded():
            flocks.append(self.watch_runner_flocks(r))
            r._verify_contained_owner()
            project = r.project
            store = r._contained_owner_store
            # Only change the legacy-path predicate: store, fd, inode and thread stay valid.
            r.project = r.state_dir.parent
            state = r.state_dir
            legacy = r.project / '.orch'
            state.rename(legacy)
            r.state_dir = legacy
            store.root = legacy
            try:
                with self.assertRaisesRegex(OSError, 'owner-store runner.*lock'):
                    r._verify_contained_owner()
                checked.append(True)
            finally:
                legacy.rename(state)
                r.state_dir = state
                store.root = state
                r.project = project

        self.assertEqual(0, self.run_once(r, loaded))
        self.assertEqual([True], checked)
        self.assertEqual([], flocks[0])

    @requirements('G4F6-OWNER')
    def test_direct_constructor_in_run_initializes_no_adapter_state(self):
        from codex_agents.adapters.contained_transport import ContainedTransport
        r = self.registered_runner()
        checked = []
        flocks = []

        def loaded():
            flocks.append(self.watch_runner_flocks(r))
            adapter = ContainedTransport.__new__(ContainedTransport)
            with mock.patch('codex_agents.adapters.runner_transport.Adapter.__init__') as initialized:
                with self.assertRaisesRegex(OSError, 'Runner.run'):
                    ContainedTransport.__init__(adapter, {}, launcher=self.launcher,
                        bridge_run_id='fixture', session_id='fixture', provider='codex', deadline_ns=1)
                initialized.assert_not_called()
            self.assertEqual({}, vars(adapter))
            checked.append(True)

        self.assertEqual(0, self.run_once(r, loaded))
        self.assertEqual([True], checked)
        self.assertEqual([], flocks[0])

    @requirements('G4F6-OWNER')
    def test_new_writer_rechecks_after_factory_before_successor_reservation(self):
        r = self.registered_runner()
        factory = r.registry.resolve_provider('codex')
        construct = factory.open_runner_session
        attempts = []

        def invalidated(policy):
            adapter = construct(policy)
            attempts.append(adapter)
            fcntl.flock(r._lock_fd, fcntl.LOCK_UN)
            return adapter

        # Exercise run's real selection -> writer -> capacity path, without replacing loop.
        r.lifetime = mock.Mock()
        r.lifetime.packet.return_value = None
        r.lifetime.admission_selection.return_value = {'provider': 'codex', 'model': 'fixture-model'}
        with mock.patch.object(factory, 'open_runner_session', side_effect=invalidated), \
                mock.patch.object(self.launcher, 'reserve_runner_writer',
                    wraps=self.launcher.reserve_runner_writer) as reserve:
            result = self.run_once(r)
            reserve.assert_not_called()
        r.lifetime.start.assert_not_called()
        self.assertEqual(1, result)
        self.assertEqual(1, len(attempts))
        self.assertEqual([], self.podman.commands('create'))

    @requirements('G4F6-OWNER')
    def test_shutdown_cannot_clear_owner_during_factory(self):
        r = self.registered_runner()
        factory = r.registry.resolve_provider('codex')
        construct = factory.open_runner_session
        releasing, released = threading.Event(), threading.Event()
        threads, errors = [], []
        release = r._release_check_authority

        def release_requested():
            releasing.set()
            return release()

        self.enterContext(mock.patch.object(r, '_release_check_authority', side_effect=release_requested))

        def shutdown():
            try:
                r.shutdown()
            except BaseException as error:
                errors.append(error)
            finally:
                released.set()

        def constructing(policy):
            # Avoid retiring a session while testing only the shutdown authority transition.
            with mock.patch.object(r, '_shutdown_sessions'):
                thread = threading.Thread(target=shutdown)
                threads.append(thread)
                thread.start()
                self.assertTrue(releasing.wait(5))
                self.assertFalse(released.wait(0.05))
                self.assertIsNotNone(r._contained_owner_store,
                    'shutdown must not clear run scope before taking the construction mutex')
                return construct(policy)

        def loaded():
            try:
                with mock.patch.object(factory, 'open_runner_session', side_effect=constructing):
                    adapter = r._open_runner_session('codex')
                self.assertIsNotNone(adapter)
            finally:
                for thread in threads:
                    thread.join(5)
                    self.assertFalse(thread.is_alive())
            self.assertTrue(released.is_set())
            self.assertEqual([], errors)
            r.request_stop('fixture_finished')

        self.assertEqual(0, self.run_once(r, loaded))

    @requirements('G4F6-RELEASE')
    def test_production_release_refuses_concurrent_registered_runner_then_succeeds(self):
        r = self.registered_runner()
        state = r._settings_root
        sessions = state / 'runner-sessions'
        sessions.mkdir(mode=0o700, exist_ok=True)
        self.enterContext(mock.patch.object(child_launch, 'runner_sessions_root', return_value=sessions))
        ready, finish = threading.Event(), threading.Event()
        results, errors = [], []
        record = sessions / 'g4f6-running.json'

        def during_run():
            # A real registration, not an invented file or lock mock.
            child_launch.register_runner_session('g4f6-running', 'g4f6-project')
            ready.set()
            if not finish.wait(10):
                raise AssertionError('release entry did not finish')

        r.loop = during_run

        def run():
            try:
                results.append(r.run(first_message='fixture', model='fixture-model', effort='high'))
            except BaseException as error:
                errors.append(error)
                ready.set()

        thread = threading.Thread(target=run)
        thread.start()
        try:
            self.assertTrue(ready.wait(10), 'runner never reached its registered session')
            self.assertEqual([], errors)
            self.assertTrue(record.exists())
            output = io.StringIO()
            with contextlib.redirect_stdout(output):
                code = runner.main(['release-custody', record.name, '--project', str(self.workspace),
                                    '--state-root', str(state)])
            self.assertEqual(1, code, output.getvalue())
            self.assertIn('still holds its lock', output.getvalue())
            self.assertTrue(record.exists())
        finally:
            finish.set()
            thread.join(10)
        self.assertFalse(thread.is_alive())
        self.assertEqual([], errors)
        self.assertEqual([0], results)
        self.assertIsNone(r._lock_fd)
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(0, runner.main(['release-custody', record.name, '--project', str(self.workspace),
                                           '--state-root', str(state)]))
        self.assertFalse(record.exists())


# Reuse only the disposable owner-store/fake-engine fixture, not the inherited tests.
for _name in unittest.TestLoader().getTestCaseNames(base.RunnerScrubberIntegrationTests):
    if _name not in vars(OwnerConstructionTests):
        setattr(OwnerConstructionTests, _name, None)
