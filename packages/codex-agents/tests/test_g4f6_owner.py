"""H-N19: real owner-store run, fake engine, concurrent production recovery entry."""
import contextlib
import fcntl
import io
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
