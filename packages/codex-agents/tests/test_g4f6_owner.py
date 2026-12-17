"""H-N19: real owner-store run, fake engine, concurrent production recovery entry."""
import contextlib
import fcntl
import io
import os
import subprocess
import sys
import time
from types import SimpleNamespace
import threading
import unittest
import uuid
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
            self.assertEqual(1, self.run_once(r, released))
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

        self.assertEqual(1, self.run_once(r, released))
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
            self.assertEqual(1, self.run_once(r, replaced))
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
                self.assertEqual([False, False], results)
                opened.assert_not_called()
            # Restore the empty session assigned by the Claude refusal.
            r.session = runner.Session(r.clock())

        self.assertEqual(1, self.run_once(r, loaded))
        self.assertIsNone(r.session.adapter)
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
        def shutdown():
            releasing.set()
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
                    with self.assertRaisesRegex(OSError, 'lock'):
                        r._open_runner_session('codex')
            finally:
                for thread in threads:
                    thread.join(5)
                    self.assertFalse(thread.is_alive())
            self.assertTrue(released.is_set())
            self.assertEqual([], errors)
            r.request_stop('fixture_finished')

        self.assertEqual(0, self.run_once(r, loaded))

    def change_lock(self, r, change):
        if change == 'unlock':
            fcntl.flock(r._lock_fd, fcntl.LOCK_UN)
        else:
            path = r.state_dir / 'runner.lock'
            path.rename(path.with_suffix('.displaced'))
            fd = os.open(path, os.O_CREAT | os.O_RDWR, 0o600)
            os.close(fd)

    def change_between_verification_and_factory(self, change):
        r = self.registered_runner()

        def loaded():
            # A memory-only factory may return a previously allocated adapter.
            adapter = r._open_runner_session('codex')
            def changed(provider):
                self.change_lock(r, change)
                return SimpleNamespace(open_runner_session=mock.Mock(return_value=adapter))
            with mock.patch.object(r.registry, 'resolve_provider', side_effect=changed):
                with self.assertRaisesRegex(OSError, 'lock'):
                    r._open_runner_session('codex')
            self.assertIsNone(adapter._started)
            self.assertIsNone(adapter._scrub_result)
            r.request_stop('fixture_finished')

        self.assertEqual(1, self.run_once(r, loaded))
        self.assertEqual([], self.podman.commands('create'))

    @requirements('G4F6-OWNER')
    def test_external_replacement_between_verification_and_factory_discards_result(self):
        self.change_between_verification_and_factory('replace')

    @requirements('G4F6-OWNER')
    def test_external_unlock_between_verification_and_factory_discards_result(self):
        self.change_between_verification_and_factory('unlock')

    def factory_change(self, change):
        r = self.registered_runner()
        provider = r.registry.resolve_provider('codex')
        construct = provider.open_runner_session
        made = []
        def changed(policy):
            adapter = construct(policy)
            made.append(adapter)
            self.change_lock(r, change)
            return adapter
        def loaded():
            with mock.patch.object(provider, 'open_runner_session', side_effect=changed):
                with self.assertRaisesRegex(OSError, 'lock'):
                    r._open_runner_session('codex')
            r.request_stop('fixture_finished')
        self.assertEqual(1, self.run_once(r, loaded))
        self.assertEqual(1, len(made))
        self.assertIsNone(made[0]._scrub_result)
        self.assertIsNone(made[0]._started)
        self.assertEqual({}, self.launcher._runner_admissions)
        self.assertEqual([], self.podman.commands('create'))

    @requirements('G4F6-OWNER')
    def test_external_unlock_during_factory_discards_result(self):
        self.factory_change('unlock')

    @requirements('G4F6-OWNER')
    def test_external_replacement_during_factory_discards_result(self):
        self.factory_change('replace')

    @requirements('G4F6-OWNER')
    def test_factory_construction_has_no_external_effects(self):
        from codex_agents.adapters.codex import CodexAdapter
        from codex_agents.adapters.claude import ClaudeAdapter
        r = self.registered_runner()
        def loaded():
            root = self.launcher.runtime.state_root.parent
            def files():
                return {str(p.relative_to(root)): p.read_bytes() for p in root.rglob('*') if p.is_file()}
            before = files()
            with mock.patch.object(self.launcher, 'reserve_runner_writer', side_effect=AssertionError('reservation')), \
                    mock.patch.object(self.launcher, 'result_scrubber', side_effect=AssertionError('custody')), \
                    mock.patch.object(self.launcher, 'start_runner', side_effect=AssertionError('launch')), \
                    mock.patch.object(threading.Thread, 'start', side_effect=AssertionError('thread')), \
                    mock.patch.object(runner.subprocess, 'Popen', side_effect=AssertionError('process')):
                for provider in ('codex', 'claude'):
                    adapter = r._open_runner_session(provider)
                    self.assertIsNone(adapter._started)
                    self.assertIsNone(adapter._scrub_result)
                # Shipped provider factories also only initialize in-memory transports.
                for cls in (CodexAdapter, ClaudeAdapter):
                    cls().open_runner_session(r.policy)
            self.assertEqual(before, files())
            self.assertEqual({}, self.launcher._runner_admissions)
            r.request_stop('fixture_finished')
        self.assertEqual(0, self.run_once(r, loaded))
        self.assertEqual([], self.podman.commands('create'))

    @requirements('G4F6-OWNER')
    def test_shutdown_during_factory_with_real_cleanup_prevents_start(self):
        r = self.registered_runner()
        r.catalogue = SimpleNamespace(provider_for_model=lambda model: 'claude')
        factory = r.registry.resolve_provider('claude')
        construct = factory.open_runner_session
        entered, released = threading.Event(), threading.Event()
        threads, errors, adapters = [], [], []
        allow_release = threading.Event()
        mutex = r._check_mutex
        class ObservedMutex:
            def __enter__(self):
                if threading.get_ident() != getattr(r, '_owner_run_thread', threading.get_ident()):
                    entered.set()
                return mutex.__enter__()
            def __exit__(self, *args):
                return mutex.__exit__(*args)
        r._check_mutex = ObservedMutex()
        release = r._release_check_authority
        begin = r.begin_session
        def releasing():
            entered.set()
            if not allow_release.wait(5):
                raise AssertionError('startup never left admission')
            return release()
        def begun(*args, **kwargs):
            try:
                return begin(*args, **kwargs)
            finally:
                allow_release.set()
        def shutdown():
            try:
                r.shutdown()
            except BaseException as error:
                errors.append(error)
            finally:
                released.set()
        def constructing(policy):
            adapter = construct(policy)
            adapters.append(adapter)
            thread = threading.Thread(target=shutdown)
            threads.append(thread)
            thread.start()
            self.assertTrue(entered.wait(5))
            # Old cleanup has missed Session.adapter; fixed cleanup is waiting
            # for admission. The release barrier makes both schedules deterministic.
            return adapter
        def launch_record():
            allow_release.set()
            self.assertTrue(released.wait(5), 'shutdown could not finish before start')
        with mock.patch.object(factory, 'open_runner_session', side_effect=constructing), \
                mock.patch.object(r, '_release_check_authority', side_effect=releasing), \
                mock.patch.object(r, 'begin_session', side_effect=begun), \
                mock.patch.object(r, '_start_launch_record', side_effect=launch_record), \
                mock.patch('codex_agents.adapters.contained_transport.ContainedTransport.start') as start:
            self.assertEqual(0, self.run_once(r))
            for thread in threads:
                thread.join(5)
                self.assertFalse(thread.is_alive())
            start.assert_not_called()
        self.assertEqual([], errors)
        self.assertEqual(1, len(adapters))
        self.assertIsNone(r._lock_fd)
        self.assertEqual({}, self.launcher._runner_admissions)
        self.assertEqual('stopping', runner.Runner._gate(r))
        self.assertEqual([], self.podman.commands('create'))

    @requirements('G4F6-OWNER')
    def test_live_predecessor_successor_reservation_and_lost_authority(self):
        r = self.registered_runner()
        begin = r.begin_session
        factory = r.registry.resolve_provider('codex')
        construct = factory.open_runner_session
        def begun(*args, **kwargs):
            result = begin(*args, **kwargs)
            self.assertTrue(result)
            predecessor = r.session.adapter
            self.assertTrue(predecessor.holds_writer_custody())
            self.assertTrue(predecessor.is_alive())
            with mock.patch.object(self.launcher, 'reserve_runner_successor',
                                   wraps=self.launcher.reserve_runner_successor) as reserve:
                pending = r._prepare_runner_writer('codex')
                reserve.assert_called_once_with(pending.session_id, 'codex', predecessor._started)
            r._release_pending_writer()
            def invalidated(policy):
                adapter = construct(policy)
                self.change_lock(r, 'unlock')
                return adapter
            with mock.patch.object(factory, 'open_runner_session', side_effect=invalidated), \
                    mock.patch.object(self.launcher, 'reserve_runner_successor',
                                      wraps=self.launcher.reserve_runner_successor) as reserve:
                with self.assertRaisesRegex(OSError, 'lock'):
                    r._prepare_runner_writer('codex')
                reserve.assert_not_called()
            r.request_stop('fixture_finished')
            return result
        # Give the successor its own writer key, as production factories do.
        number = iter(range(10))
        def distinct(policy):
            adapter = self.transport(protect=False)
            adapter.session_id = 'f6-session-' + str(next(number))
            return adapter
        construct = distinct
        with mock.patch.object(factory, 'open_runner_session', side_effect=distinct), \
                mock.patch.object(r, 'begin_session', side_effect=begun):
            self.assertEqual(0, r.run(first_message='fixture', model='fixture-model', effort='high'))

    def lifecycle_runner(self):
        r = self.registered_runner()
        r._gate = runner.Runner._gate.__get__(r)
        r.paused = lambda: False
        def construct(policy):
            adapter = self.transport(protect=False)
            adapter.session_id = 'f6d-' + uuid.uuid4().hex
            return adapter
        provider = SimpleNamespace(open_runner_session=construct)
        r.registry = SimpleNamespace(resolve_provider=lambda name: provider)
        r.policy = dict(r.policy, max_failed_starts=2, failed_start_backoff_s=0)
        r.loop = lambda: r.request_stop('fixture_finished')
        return r

    def run_lifecycle(self, r):
        return r.run(first_message='fixture', model='fixture-model', effort='high')

    def assert_lock_changed_after_launch_record(self, change):
        r = self.lifecycle_runner()
        record = r._start_launch_record
        def changed():
            record()
            self.change_lock(r, change)
        with mock.patch.object(r, '_start_launch_record', side_effect=changed), \
                mock.patch.object(self.launcher, 'start_runner', wraps=self.launcher.start_runner) as launch:
            result = self.run_lifecycle(r)
            launch.assert_not_called()
            self.assertEqual(1, result)
        self.assertEqual(0, r.failed_starts)

    @requirements('H-G4F6-1')
    def test_unlock_after_launch_record_stops_before_launch(self):
        self.assert_lock_changed_after_launch_record('unlock')

    @requirements('H-G4F6-1')
    def test_replace_after_launch_record_stops_before_launch(self):
        self.assert_lock_changed_after_launch_record('replace')

    def assert_lock_changed_before_send(self, change, dispatch):
        r = self.lifecycle_runner()
        def during_run():
            adapter = r.session.adapter
            self.assertIsNotNone(adapter._started, r.log_event.call_args_list)
            r._first_pending = 'pending first'
            with mock.patch.object(adapter, 'send', wraps=adapter.send) as send, \
                    mock.patch.object(adapter, '_write', wraps=adapter._write) as write:
                if dispatch == 'queued':
                    adapter._queued.append('queued prompt')
                    adapter._queued_bytes = len('queued prompt')
                    adapter._inflight = False
                self.change_lock(r, change)
                if dispatch == 'later':
                    self.assertFalse(r._send('later prompt'))
                elif dispatch == 'first':
                    self.assertFalse(r.send_first())
                else:
                    adapter.pump()
                send.assert_not_called()
                write.assert_not_called()
                self.assertTrue(r.stopping())
        r.loop = during_run
        self.assertEqual(1, self.run_lifecycle(r))

    @requirements('H-G4F6-1')
    def test_unlock_before_later_send_stops(self):
        self.assert_lock_changed_before_send('unlock', 'later')

    @requirements('H-G4F6-1')
    def test_unlock_before_first_send_stops(self):
        self.assert_lock_changed_before_send('unlock', 'first')

    @requirements('H-G4F6-1')
    def test_unlock_before_queued_send_stops(self):
        self.assert_lock_changed_before_send('unlock', 'queued')

    @requirements('H-G4F6-1')
    def test_replace_before_later_send_stops(self):
        self.assert_lock_changed_before_send('replace', 'later')

    @requirements('H-G4F6-1')
    def test_replace_before_first_send_stops(self):
        self.assert_lock_changed_before_send('replace', 'first')

    @requirements('H-G4F6-1')
    def test_replace_before_queued_send_stops(self):
        self.assert_lock_changed_before_send('replace', 'queued')

    @requirements('H-G4F6-2')
    def test_concurrent_shutdown_real_failed_start_no_retry_or_write_after_release(self):
        r = self.lifecycle_runner()
        provider = r.registry.resolve_provider('codex')
        construct = provider.open_runner_session
        entered = threading.Event()
        threads, errors, after_release, stopping = [], [], [], []
        mutex = r._check_mutex
        class ObservedMutex:
            def __enter__(self):
                if threading.get_ident() != getattr(r, '_owner_run_thread', threading.get_ident()):
                    entered.set()
                return mutex.__enter__()
            def __exit__(self, *args):
                return mutex.__exit__(*args)
        r._check_mutex = ObservedMutex()
        def shutdown():
            try:
                r.shutdown()
                fd = os.open(r.state_dir / 'runner.lock', os.O_RDWR)
                self.addCleanup(os.close, fd)
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                after_release.append(self.owner_files(r))
            except BaseException as error:
                errors.append(error)
        def constructing(policy):
            adapter = construct(policy)
            thread = threading.Thread(target=shutdown)
            threads.append(thread)
            thread.start()
            self.assertTrue(entered.wait(5))
            stopping.append(r.stopping())
            return adapter
        begin = r.begin_session
        def begun(*args, **kwargs):
            result = begin(*args, **kwargs)
            # Force shutdown and successor ownership before the real retry path
            # and Runner.run's finally block continue. Do not replace failed_start.
            for thread in threads:
                thread.join(5)
                self.assertFalse(thread.is_alive())
            return result
        with mock.patch.object(provider, 'open_runner_session', side_effect=constructing) as factory, \
                mock.patch.object(r, 'begin_session', side_effect=begun), \
                mock.patch.object(r, 'save_state', wraps=r.save_state) as save:
            try:
                result = self.run_lifecycle(r)
            finally:
                for thread in threads:
                    thread.join(5)
                    self.assertFalse(thread.is_alive())
            self.assertEqual(0, result)
            factory.assert_called_once()
            self.assertEqual(0, r.failed_starts)
            self.assertEqual(1, save.call_count)
        self.assertEqual([], errors)
        self.assertEqual([True], stopping)
        # Stale callers and repeated cleanup cannot change the successor's store.
        r.save_state()
        r.log_event('stale_fixture_write')
        r.shutdown()
        self.assertEqual([self.owner_files(r)], after_release)

    def owner_files(self, r):
        return {str(p.relative_to(r.state_dir)): p.read_bytes()
                for p in r.state_dir.rglob('*') if p.is_file()}

    def assert_fresh_codex_owner_loss(self, phase):
        r = self.lifecycle_runner()
        snapshots = []
        def lose():
            self.change_lock(r, 'replace')
            snapshots.append(self.owner_files(r))
        if phase == 'initial':
            close = r._close_orphan_launches
            def closed():
                close()
                lose()
            boundary = mock.patch.object(r, '_close_orphan_launches', side_effect=closed)
        elif phase == 'retry':
            begin = r.begin_session
            attempts = []
            def failed_launch():
                raise OSError('fixture launch failure')
            def attempted(*args, **kwargs):
                attempts.append(True)
                result = begin(*args, **kwargs)
                if len(attempts) == 1:
                    self.assertFalse(result)
                    lose()
                return result
            boundary = contextlib.ExitStack()
            boundary.enter_context(mock.patch.object(r, '_start_launch_record', side_effect=failed_launch))
            boundary.enter_context(mock.patch.object(r, 'begin_session', side_effect=attempted))
        else:
            def later():
                r.end_session()
                lose()
                self.assertFalse(r.begin_session('codex', 'fixture-model', 'high', 'later'))
            r.loop = later
            boundary = contextlib.nullcontext()
        with boundary:
            self.assertEqual(1, self.run_lifecycle(r))
        if phase == 'retry':
            self.assertEqual(2, len(attempts))
            self.assertEqual(1, r.failed_starts)
        self.assertEqual(snapshots[-1], self.owner_files(r), 'authority loss must fence owner writes')

    @requirements('H-G4F6-3')
    def test_fresh_codex_owner_loss_on_initial_is_controlled(self):
        self.assert_fresh_codex_owner_loss('initial')

    @requirements('H-G4F6-3')
    def test_fresh_codex_owner_loss_on_retry_is_controlled(self):
        self.assert_fresh_codex_owner_loss('retry')

    @requirements('H-G4F6-3')
    def test_fresh_codex_owner_loss_on_later_is_controlled(self):
        self.assert_fresh_codex_owner_loss('later')

    @requirements('H-G4F6-4')
    def test_shutdown_during_writer_preparation_does_not_reserve(self):
        r = self.lifecycle_runner()
        provider = r.registry.resolve_provider('codex')
        construct = provider.open_runner_session
        entered = threading.Event()
        threads, errors = [], []
        mutex = r._check_mutex
        class ObservedMutex:
            def __enter__(self):
                if threading.get_ident() != getattr(r, '_owner_run_thread', threading.get_ident()):
                    entered.set()
                return mutex.__enter__()
            def __exit__(self, *args):
                return mutex.__exit__(*args)
        r._check_mutex = ObservedMutex()
        def shutdown():
            try:
                r.shutdown()
            except BaseException as error:
                errors.append(error)
        def constructing(policy):
            adapter = construct(policy)
            thread = threading.Thread(target=shutdown)
            threads.append(thread)
            thread.start()
            self.assertTrue(entered.wait(5))
            return adapter
        r.lifetime = mock.Mock()
        r.lifetime.packet.return_value = None
        r.lifetime.admission_selection.return_value = {'provider': 'codex', 'model': 'fixture-model'}
        with mock.patch.object(provider, 'open_runner_session', side_effect=constructing), \
                mock.patch.object(self.launcher, 'reserve_runner_writer', wraps=self.launcher.reserve_runner_writer) as reserve:
            try:
                self.assertEqual(0, self.run_lifecycle(r))
            finally:
                for thread in threads:
                    thread.join(5)
                    self.assertFalse(thread.is_alive())
            reserve.assert_not_called()
        self.assertEqual([], errors)
        r.lifetime.start.assert_not_called()
        self.assertEqual({}, self.launcher._runner_admissions)

    @requirements('G4F6-OWNER')
    def test_clean_legacy_run_refuses_before_provider_construction(self):
        r = self.production_runner(owner_scope=True)
        r.catalogue = SimpleNamespace(provider_for_model=lambda model: 'codex')
        state = self.launcher.runtime.state_root.parent / 'unregistered-owner'
        state.mkdir(mode=0o700)
        r._settings_root = state
        self.enterContext(mock.patch('codex_agents.collector_paths.default_state_root', return_value=state))
        factory = r.registry.resolve_provider('codex')
        r.policy = dict(r.policy, max_failed_starts=2, failed_start_backoff_s=0)
        with mock.patch.object(factory, 'open_runner_session', wraps=factory.open_runner_session) as opened:
            self.assertEqual(1, self.run_lifecycle(r))
            opened.assert_not_called()
        self.assertRegex(r.display.out.getvalue(), 'owner-store runner.*lock')
        self.assertIsNone(r._lock_fd)
        self.assertEqual([], self.podman.commands('create'))
        self.assertEqual(0, r.failed_starts)

    @requirements('H-G4F6-4')
    def test_shutdown_during_predecessor_custody_check_prevents_reservation(self):
        r = self.lifecycle_runner()
        entered = threading.Event()
        threads, errors = [], []
        mutex = r._check_mutex
        class ObservedMutex:
            def __enter__(self):
                if threading.get_ident() != getattr(r, '_owner_run_thread', threading.get_ident()):
                    entered.set()
                return mutex.__enter__()
            def __exit__(self, *args):
                return mutex.__exit__(*args)
        r._check_mutex = ObservedMutex()
        def shutdown():
            try:
                r.shutdown()
            except BaseException as error:
                errors.append(error)
        def during_run():
            current = r.session.adapter
            custody = current.holds_writer_custody
            def checking():
                held = custody()
                thread = threading.Thread(target=shutdown)
                threads.append(thread)
                thread.start()
                self.assertTrue(entered.wait(5))
                return held
            r.lifetime = mock.Mock()
            with mock.patch.object(current, 'holds_writer_custody', side_effect=checking), \
                    mock.patch.object(self.launcher, 'reserve_runner_successor',
                                      wraps=self.launcher.reserve_runner_successor) as reserve:
                self.assertIsNone(r._lifetime_call('handoff', {'provider': 'codex'}, {}))
                reserve.assert_not_called()
            r.lifetime.handoff.assert_not_called()
            self.assertEqual(0, r._lifetime_failures)
        r.loop = during_run
        try:
            self.assertEqual(0, self.run_lifecycle(r))
        finally:
            for thread in threads:
                thread.join(5)
                self.assertFalse(thread.is_alive())
        self.assertEqual([], errors)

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

    @requirements('H-G4F6-2')
    def test_custody_publication_finishes_while_runner_mutex_is_held(self):
        from codex_agents import runner_proc
        r = self.lifecycle_runner()
        entered = threading.Event()
        errors = []

        def publish():
            try:
                # Same lock order and callback as the background custody tracker.
                with runner_proc._journal_lock:
                    entered.set()
                    runner_proc._publish(strict=True)
            except BaseException as error:
                errors.append(error)

        def during_run():
            worker = threading.Thread(target=publish, daemon=True)
            try:
                with r._check_mutex:
                    worker.start()
                    self.assertTrue(entered.wait(2))
                    worker.join(2)
                    self.assertFalse(worker.is_alive(), 'tracker journal -> runner mutex deadlocks runner cleanup')
            finally:
                # Red run unwinds the mutex before joining, so it fails without hanging.
                worker.join(2)
            self.assertFalse(worker.is_alive())
            self.assertEqual([], errors)

        r.loop = during_run
        self.assertEqual(0, self.run_lifecycle(r))
        path = r.state_dir / 'custody.json'
        self.assertTrue(path.exists())
        retired = path.read_bytes()
        r._write_custody({'stale': True})
        self.assertEqual(retired, path.read_bytes())

    def assert_startup_writer_after_shutdown(self, method):
        r = self.lifecycle_runner()
        original = getattr(r, method)
        snapshots, errors = [], []

        def paused_writer():
            # Pause at the production call boundary, before its serialization.
            worker = threading.Thread(target=shutdown, daemon=True)
            worker.start()
            worker.join(2)
            self.assertFalse(worker.is_alive(), 'shutdown must finish before startup resumes')
            self.assertEqual([], errors)
            self.assertIsNone(r._lock_fd)
            snapshots.append(self.owner_files(r))
            return original()

        def shutdown():
            try:
                r.shutdown()
            except BaseException as error:
                errors.append(error)

        if method == '_keep_unreadable_custody':
            r.state_dir.mkdir(parents=True, exist_ok=True)
            (r.state_dir / 'custody.json').write_text('{unreadable')
        from codex_agents import spiral_records
        with mock.patch.object(r, method, side_effect=paused_writer), \
                mock.patch.object(spiral_records, 'close_orphans', wraps=spiral_records.close_orphans) as close:
            self.run_lifecycle(r)
            if method == '_close_orphan_launches':
                close.assert_not_called()
        self.assertEqual(1, len(snapshots))
        self.assertEqual(snapshots[0], self.owner_files(r), 'startup wrote after runner.lock release')

    @requirements('H-G4F6-2', 'H-G4F6-4')
    def test_startup_orphan_close_after_shutdown_cannot_write(self):
        self.assert_startup_writer_after_shutdown('_close_orphan_launches')

    @requirements('H-G4F6-2', 'H-G4F6-4')
    def test_startup_unreadable_custody_after_shutdown_cannot_write(self):
        self.assert_startup_writer_after_shutdown('_keep_unreadable_custody')

    @requirements('H-G4F6-2')
    def test_startup_retry_drain_after_shutdown_keeps_dirty_and_never_acks(self):
        r = self.lifecycle_runner()
        r.lifetime = mock.Mock()
        r._lifetime_retry_at = float('inf')
        drain = r.drain_inbox
        snapshots = []
        def retired_drain():
            # run has already observed stopping() == False at the retry boundary.
            worker = threading.Thread(target=r.shutdown)
            worker.start()
            worker.join(2)
            self.assertFalse(worker.is_alive())
            self.assertIsNone(r._lock_fd)
            r.ledger.performed('pending-command', {'command_id': 'pending-command', 'state': 'done'})
            snapshots.append(self.owner_files(r))
            drain()
        with mock.patch.object(r, 'drain_inbox', side_effect=retired_drain), \
                mock.patch.object(r.core, 'ack', wraps=r.core.ack) as ack:
            self.run_lifecycle(r)
            ack.assert_not_called()
        self.assertEqual(1, len(snapshots))
        self.assertTrue(r.ledger.dirty)
        self.assertEqual('pending-command', r.ledger.pending[0]['command_id'])
        self.assertEqual(snapshots[0], self.owner_files(r))

    @requirements('H-G4F6-2')
    def test_external_unlock_before_ack_preserves_pending_and_staging(self):
        r = self.lifecycle_runner()
        def during_run():
            r.ledger.performed('pending-command', {'command_id': 'pending-command', 'state': 'done'})
            r.save_state()
            r.ledger.dirty = False
            snapshot = self.owner_files(r)
            fcntl.flock(r._lock_fd, fcntl.LOCK_UN)
            with mock.patch.object(r.core, 'ack', wraps=r.core.ack) as ack:
                with self.assertRaises(OSError):
                    r.flush_acks()
                ack.assert_not_called()
            self.assertEqual(1, len(r.ledger.pending))
            self.assertEqual(snapshot, self.owner_files(r))
        r.loop = during_run
        self.assertEqual(1, self.run_lifecycle(r))

    @requirements('H-G4F6-2')
    def test_skipped_staging_save_does_not_clear_dirty_or_ack(self):
        r = self.lifecycle_runner()
        def during_run():
            r.ledger.performed('pending-command', {'command_id': 'pending-command', 'state': 'done'})
            with mock.patch.object(r, 'save_state', return_value=None), \
                    mock.patch.object(r.core, 'ack', wraps=r.core.ack) as ack:
                r.drain_inbox()
                ack.assert_not_called()
            self.assertTrue(r.ledger.dirty)
        r.loop = during_run
        self.assertEqual(0, self.run_lifecycle(r))

    @requirements('H-G4F6-2')
    def test_forced_decisions_timeout_retries_without_new_trigger_or_tick(self):
        r = self.lifecycle_runner()
        def during_run():
            folder = r.core.dir
            folder.mkdir(parents=True, exist_ok=True)
            r.clock = lambda: 100.0
            data = {'goal': {'id': 'g'}, 'questions': [], 'steps': [], 'decisions': []}
            engine = mock.Mock()
            engine.store.load.return_value = data
            r.goal = engine
            r._decisions_sig = None  # unchanged, absent decisions file
            r.goal_event('owner_message')
            with mock.patch.object(runner, '_acquire_record_lock', side_effect=[BlockingIOError('deadline'), None]) as lock:
                r.goal_step()
                self.assertEqual([], r._goal_triggers)
                self.assertGreater(r._goal_tick_at, r.clock())
                r.goal_step()
                self.assertEqual(2, lock.call_count)
                r.goal_step()
                self.assertEqual(2, lock.call_count, 'successful reconciliation clears pending force')
            engine.iterate.assert_called_once_with('owner_message')
            engine.tick.assert_not_called()
        r.loop = during_run
        self.assertEqual(0, self.run_lifecycle(r))

    @requirements('H-G4F6-2')
    def test_record_lock_deadline_requires_failed_acquisition_and_retry(self):
        now = [100.0]
        failures = []
        def busy(fd, flags):
            self.assertEqual(fcntl.LOCK_EX | fcntl.LOCK_NB, flags)
            failures.append(now[0])
            raise BlockingIOError('held')
        def advance(delay):
            self.assertEqual(.01, delay)
            now[0] += .5
        with mock.patch.object(runner.time, 'monotonic', side_effect=lambda: now[0]), \
                mock.patch.object(runner.time, 'sleep', side_effect=advance), \
                mock.patch.object(fcntl, 'flock', side_effect=busy):
            with self.assertRaises(BlockingIOError):
                runner._acquire_record_lock(123, lambda: False)
        self.assertEqual([100.0, 100.5, 101.0], failures)

    def assert_shutdown_cancels_flock(self, operation):
        r = self.lifecycle_runner()
        errors, completed = [], threading.Event()

        def during_run():
            folder = r.core.dir
            folder.mkdir(parents=True, exist_ok=True)
            (folder / 'goal').mkdir(exist_ok=True)
            (folder / 'goal' / 'proposals.jsonl').write_text('{}\n')
            decisions = folder / 'decisions.jsonl'
            decisions.write_text('')
            r.inbox_offset = runner.INBOX_READ_MAX
            r.inbox_stream = 'fixture-stream'
            engine = SimpleNamespace(store=SimpleNamespace(load=lambda: {
                'goal': {'id': 'g'}, 'questions': [{'id': 'q', 'text': 'question'}]}))
            target = {'inbox': r.state_dir, 'proposals': folder,
                      'decisions': folder, 'append': decisions}[operation]
            holder = subprocess.Popen([sys.executable, '-I', '-c',
                'import fcntl,os,sys; fd=os.open(sys.argv[1],os.O_RDONLY); '
                'fcntl.flock(fd,fcntl.LOCK_EX); print("held",flush=True); sys.stdin.readline()',
                str(target)], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
            retried = threading.Event()
            release_retry = threading.Event()
            failures = []
            finished = threading.Event()
            flock = fcntl.flock
            identity = target.stat()
            def observed(fd, flags):
                info = os.fstat(fd)
                if (info.st_dev, info.st_ino) == (identity.st_dev, identity.st_ino):
                    try:
                        return flock(fd, flags)
                    except BlockingIOError:
                        failures.append(flags)
                        if len(failures) >= 2:
                            retried.set()
                            release_retry.wait(2)
                        raise
                return flock(fd, flags)
            def work():
                try:
                    with r._check_mutex:
                        if operation == 'inbox':
                            r.compact_inbox()
                        elif operation == 'proposals':
                            r._goal_proposals(engine)
                        else:
                            r._goal_decisions(engine, force=True)
                except BlockingIOError:
                    pass  # cancellation leaves records for a later pass
                except BaseException as error:
                    errors.append(error)
                finally:
                    finished.set()
            def stop():
                try:
                    r.shutdown()
                    completed.set()
                except BaseException as error:
                    errors.append(error)
            workers = []
            try:
                self.assertEqual('held', holder.stdout.readline().strip())
                with mock.patch.object(fcntl, 'flock', side_effect=observed), \
                        mock.patch.object(runner.time, 'monotonic', return_value=100.0):
                    workers.append(threading.Thread(target=work, daemon=True))
                    workers[-1].start()
                    self.assertTrue(retried.wait(2), 'must observe two failed acquisitions')
                    self.assertFalse(finished.is_set(), 'must keep retrying before cancellation')
                    self.assertEqual([fcntl.LOCK_EX | fcntl.LOCK_NB] * 2, failures)
                    workers.append(threading.Thread(target=stop, daemon=True))
                    workers[-1].start()
                    limit = time.perf_counter() + 2
                    while not r._shutdown_requested and time.perf_counter() < limit:
                        time.sleep(.001)
                    self.assertTrue(r._shutdown_requested)
                    release_retry.set()
                    self.assertTrue(completed.wait(.75), 'frozen deadline requires shutdown cancellation')
                    self.assertIsNone(holder.poll(), 'holder must retain the flock until shutdown completes')
            finally:
                release_retry.set()
                holder.communicate('release\n', timeout=3)
                for worker in workers:
                    worker.join(3)
                    self.assertFalse(worker.is_alive())
            self.assertEqual([], errors)
            self.assertIsNone(r._lock_fd)
        # No adapter is needed: the real run enters its loop after controlled refusal.
        with mock.patch.object(r, 'begin_session', return_value=True):
            r.loop = during_run
            self.run_lifecycle(r)

    @requirements('H-G4F6-2')
    def test_shutdown_cancels_inbox_folder_flock(self):
        self.assert_shutdown_cancels_flock('inbox')

    @requirements('H-G4F6-2')
    def test_shutdown_cancels_goal_proposals_flock(self):
        self.assert_shutdown_cancels_flock('proposals')

    @requirements('H-G4F6-2')
    def test_shutdown_cancels_goal_decisions_folder_flock(self):
        self.assert_shutdown_cancels_flock('decisions')

    @requirements('H-G4F6-2')
    def test_shutdown_cancels_goal_decisions_append_flock(self):
        self.assert_shutdown_cancels_flock('append')

    @requirements('H-G4F6-2')
    def test_pump_and_runner_poll_share_owner_then_transport_lock_order(self):
        r = self.lifecycle_runner()
        attempted = threading.Event()
        errors = []
        mutex = r._check_mutex
        owner_thread = threading.get_ident()
        class ObservedMutex:
            def __enter__(self):
                if threading.get_ident() != owner_thread:
                    attempted.set()
                return mutex.__enter__()
            def __exit__(self, *args):
                return mutex.__exit__(*args)
        r._check_mutex = ObservedMutex()
        def during_run():
            adapter = r.session.adapter
            lock = adapter._lock
            class BoundedLock:
                def __enter__(self):
                    if not lock.acquire(timeout=.5):
                        raise TimeoutError('transport lock waits on pump holding owner gate')
                def __exit__(self, *args):
                    lock.release()
            adapter._lock = BoundedLock()
            def pump():
                try:
                    adapter.pump()
                except BaseException as error:
                    errors.append(error)
            worker = threading.Thread(target=pump, daemon=True)
            try:
                with r._check_mutex:
                    worker.start()
                    self.assertTrue(attempted.wait(2))
                    adapter.poll(0)
            finally:
                worker.join(2)
            self.assertFalse(worker.is_alive())
            self.assertEqual([], errors)
        r.loop = during_run
        # The off-owner pump is refused after the lock-order proof completes.
        self.assertEqual(1, self.run_lifecycle(r))


# Reuse only the disposable owner-store/fake-engine fixture, not the inherited tests.
for _name in unittest.TestLoader().getTestCaseNames(base.RunnerScrubberIntegrationTests):
    if _name not in vars(OwnerConstructionTests):
        setattr(OwnerConstructionTests, _name, None)
