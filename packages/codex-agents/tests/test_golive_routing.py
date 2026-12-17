"""GL-ID-3: real nonblocking writer locks, fake engines and capacity sentinels."""
from dataclasses import replace
from pathlib import Path
import fcntl
import io
import json
import os
import time
import threading
import unittest
from unittest import mock
from types import SimpleNamespace

import tests.support  # noqa: F401
from test_framework import requirements
from codex_agents import container_launch, runner
from codex_agents.login_store import LoginStore, LoginBusy
from codex_agents.result_scrubbing import ResultScrubber
from codex_agents.runner_store import StoreRefused
from codex_agents.adapters.contained_transport import ContainedTransport
from tests import golive_native_paths
from tests.login_identity_support import fixture_bind_identity
from tests.test_container_launch_journal import fake_launcher, write_intent, BRIDGE, deadline_ms
from tests.test_container_recovery import complete_recovery_intent


@requirements('GL-ID-3', 'GL-CON-5', why_not_scenario='Production runner reservation, sealed start and scrubber with disposable logins and a fake engine; no provider or socket.')
class RunnerScrubberIntegrationTests(unittest.TestCase):
    """Stage D: no dispatch admission and no result_scrubber replacement."""

    def setUp(self):
        # Low-level transport fixture; test_g4f6_owner restores the real constructor check.
        self.enterContext(mock.patch('codex_agents.runner._require_contained_construction'))
        golive_native_paths.sessions_root(self)
        self.launcher = fake_launcher(self, attach=lambda started: ['fixture-attach', started.container_id])
        self.addCleanup(self.launcher.close)
        self.store = LoginStore(self.launcher.runtime.state_root)
        self.launcher.config = replace(self.launcher.config,
            login_names=(('codex', 'selected'), ('claude', 'reader')))
        self.token = complete_recovery_intent(self.launcher, identity_decided=False)
        self.journal.admitted(self.token, BRIDGE, deadline_ms())
        # Only this disposable fake-engine launcher crosses the shipped gate.
        self.enterContext(mock.patch.object(container_launch, 'ACTIVATION_BLOCKERS', ()))

    def start(self):
        selected = self.launcher.reserve_runner_writer('u12-scrubber', 'codex')
        self.assertEqual({}, self.launcher._admissions, 'runner must not borrow a dispatch admission')
        # The reservation, not a later configuration lookup, selects the login.
        self.launcher.config = replace(self.launcher.config,
            login_names=(('codex', 'reader'), ('claude', 'reader')))
        started = self.launcher.start_runner(BRIDGE, 'u12-scrubber', provider='codex',
            command=('/usr/local/bin/codex', 'fixture-turn'), workspace=self.workspace,
            run_tag='0' * 32, deadline_ns=time.monotonic_ns() + 300_000_000_000,
            networked=False)
        self.addCleanup(self.launcher.stop, started, 'run_ended')
        self.assertEqual({}, self.launcher._admissions)
        self.assertEqual({}, self.launcher._runner_admissions)
        return selected, started

    def transport(self, provider='codex', *, protect=True):
        adapter = ContainedTransport({}, launcher=self.launcher, bridge_run_id=BRIDGE,
            session_id='u12-scrubber', provider=provider,
            deadline_ns=time.monotonic_ns() + 300_000_000_000, networked=False)
        if protect:
            adapter.protect_result()
        return adapter

    def test_unreserved_reader_refuses_before_accessing_stdout(self):
        adapter = self.transport(protect=False)
        stdout = mock.MagicMock()
        adapter.proc = SimpleNamespace(stdout=stdout)
        try:
            with self.assertRaisesRegex(OSError, 'Login material could not be protected'):
                adapter._read()
        except AttributeError as error:
            self.fail(f'unreserved reading must refuse plainly: {error}')
        stdout.__iter__.assert_not_called()
        self.assertIsNone(adapter.events.get(0))

    def test_successor_retains_predecessor_selection_after_config_change(self):
        selected, started = self.start()
        # start() has already changed the configured login from selected to reader.
        self.launcher.reserve_runner_successor('next-selected', 'codex', started)
        successor = self.launcher._runner_admissions['next-selected']
        self.assertEqual(selected.path, successor.path)
        self.assertEqual(selected.name, successor.name)
        self.assertEqual(selected.provider, successor.provider)
        self.assertEqual(selected.state_root, successor.state_root)
        self.assertIsNot(selected.writer, successor.writer)
        adapter = ContainedTransport({}, launcher=self.launcher, bridge_run_id=BRIDGE,
            session_id='next-selected', provider='codex',
            deadline_ns=time.monotonic_ns() + 300_000_000_000, networked=False)
        adapter.protect_result()
        self.assertEqual((selected.path,), adapter._scrub_result._folders)
        with self.assertRaises(LoginBusy):
            self.store.reserve('codex', 'selected')
        self.store.reserve('codex', 'reader').writer.finish(gone=True)

    def test_contained_selection_outside_owner_run_refuses_before_reservation(self):
        r = self.production_runner(owner_scope=True)
        with mock.patch.object(self.launcher, 'reserve_runner_writer',
                               wraps=self.launcher.reserve_runner_writer) as reserve:
            with self.assertRaisesRegex(OSError, 'owner-store runner.*lock'):
                r._prepare_runner_writer('codex')
        reserve.assert_not_called()
        self.assertEqual([], self.podman.commands('create'))

    def registered_runner(self):
        from codex_agents import runner_store
        from codex_agents.learning_store import LearningLedger, LearningState
        state = Path(self.launcher.runtime.state_root).parent / 'runner-owner'
        ledger = LearningLedger(LearningState(state))
        try:
            ledger.register_project(Path(self.workspace), now_ms=1)
        finally:
            ledger.close()
        store = runner_store.open_store(Path(self.workspace), state)
        r = self.production_runner(owner_scope=True)
        r.state_dir, r._settings_root = store.root, state
        r.records.dir = r.core.dir = store.root / 'records'
        r.ledger.path = store.root / 'records' / 'commands.jsonl'
        r.catalogue = SimpleNamespace(provider_for_model=lambda model: 'codex')
        self.enterContext(mock.patch.object(runner.signal, 'signal'))
        return r

    def assert_runner_released(self, r):
        self.assertIsNone(r._lock_fd)
        self.assertIsNone(r._contained_owner_store)
        fd = os.open(r.state_dir / 'runner.lock', os.O_RDWR)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        finally:
            os.close(fd)
        self.assertEqual([], self.podman.commands('create'))

    def test_registered_runner_busy_before_capacity_releases_project_lock(self):
        r = self.registered_runner()
        other = self.store.reserve('codex', 'selected')
        self.addCleanup(other.writer.finish, gone=True)
        r.lifetime = mock.Mock()
        r.lifetime.admission_selection.return_value = {'provider': 'codex', 'model': 'fixture-model'}
        r.lifetime.start.side_effect = AssertionError('busy selection took capacity')
        r.loop = mock.Mock(side_effect=AssertionError('busy runner entered loop'))
        with mock.patch.object(r, '_require_contained_owner', wraps=r._require_contained_owner) as owner:
            result = r.run(first_message='fixture', model='fixture-model', effort='high')
        self.assertEqual([mock.call(), mock.call(), mock.call(), mock.call()], owner.call_args_list)
        r.lifetime.start.assert_not_called()
        self.assertEqual(1, result)
        self.assertRegex(r.display.out.getvalue().lower(), 'busy.*retry|writer.*retry')
        self.assert_runner_released(r)
        with self.assertRaises(LoginBusy):
            self.store.reserve('codex', 'selected')

    def state_path_failure(self, call, error):
        r = self.registered_runner()
        state = r.state_dir / 'state.json'
        # Build a valid record through the production writer, then simulate a fresh process.
        r._owner_record_anchor = r.state_dir
        r._accrue(5)
        r.save_state()
        original = state.read_bytes()
        self.assertEqual(5, json.loads(original)['daily']['cost_usd'])
        r.daily_cost = 0
        del r._owner_record_anchor
        path = r._state_refusal_path
        seen = []
        def check(*args, **kwargs):
            seen.append(True)
            if len(seen) == call:
                raise error
            return path(*args, **kwargs)
        stderr = io.StringIO()
        # Dispatch only the inert status parser into this disposable run. The run gate stays closed.
        with mock.patch.object(r, '_state_refusal_path', side_effect=check), \
                mock.patch.object(r, 'begin_session', side_effect=AssertionError('session started')), \
                mock.patch.object(runner, '_owner_command', side_effect=lambda *args, admission: r.run()), \
                mock.patch.object(runner.sys, 'stderr', stderr):
            caught = None
            try:
                result = runner.main(['status', '--project', str(self.workspace), '--state-root', str(r._settings_root)])
            except (OSError, ValueError) as exc:
                caught, result = exc, None
        self.assertGreaterEqual(len(seen), call, (caught, stderr.getvalue(), r.display.out.getvalue()))
        self.assert_runner_released(r)
        with self.subTest(record='preserved'):
            self.assertEqual(5, json.loads(state.read_bytes())['daily']['cost_usd'])
            self.assertEqual(original, state.read_bytes())
        with self.subTest(report='plain'):
            self.assertIsNone(caught, 'refusal escaped the command')
            self.assertNotEqual(0, result)
            report = stderr.getvalue() + r.display.out.getvalue()
            self.assertRegex(report.lower(), 'accounting|refusal|state.*unavailable')
            self.assertNotIn('Traceback', report)
            self.assertNotIn('private-fixture', report)

    @requirements('GL-STORE-11')
    def test_registered_runner_reports_state_lookup_failure_before_load(self):
        self.state_path_failure(1, OSError('private-fixture'))

    @requirements('GL-STORE-11')
    def test_registered_runner_reports_state_lookup_failure_before_orphan_closure(self):
        self.state_path_failure(2, ValueError('private-fixture'))

    @requirements('GL-STORE-11')
    def test_unavailable_refusal_path_holds_both_counters_without_writing(self):
        r = self.registered_runner()
        state = r.state_dir / 'state.json'
        self.assertFalse(state.exists())
        with mock.patch.object(r, '_state_refusal_path', side_effect=FileNotFoundError('owner root missing')), \
                mock.patch.object(r, '_persist_state_refusal', wraps=r._persist_state_refusal) as persist, \
                mock.patch.object(r, 'save_state', wraps=r.save_state) as save, \
                mock.patch.object(r, 'begin_session', side_effect=AssertionError('unexpected session')):
            self.assertEqual(2, r.run())
            save.assert_not_called()
            r.save_state()  # A later save must also preserve the unavailable state.
            persist.assert_not_called()
        self.assertTrue(r._state_refused)
        self.assertTrue(r._daily_cost_invalid)
        self.assertTrue(r._daily_wtokens_invalid)
        self.assertFalse(state.exists())
        self.assert_runner_released(r)

    @requirements('GL-STORE-11')
    def test_failed_second_lookup_preserves_existing_marker_and_orphan(self):
        from codex_agents import spiral_records
        from codex_agents.collector_paths import StateError
        r = self.registered_runner()
        marker = r._state_refusal_path()
        spiral_records.write_launch(r.core.dir, launch_id='L-2', step_id='S35',
                                    started_ms=1, runner_pid=os.getpid() + 1)
        interval = r.core.dir / 'launches.jsonl'
        original = interval.read_bytes()
        # A concurrent refusal arrives after load_state, before the orphan check.
        lookup = r._state_refusal_path
        def second(*args, **kwargs):
            if not marker.exists():
                marker.write_bytes(b'prior refusal evidence\n')
            raise StateError('private-fixture')
        def first(*args, **kwargs):
            path = lookup(*args, **kwargs)
            refusal.side_effect = second
            return path
        with mock.patch.object(r, '_state_refusal_path', side_effect=first) as refusal, \
                mock.patch.object(r, '_persist_state_refusal', wraps=r._persist_state_refusal) as persist, \
                mock.patch.object(r, 'begin_session', side_effect=AssertionError('unexpected session')):
            self.assertEqual(2, r.run())
            self.assertEqual(2, refusal.call_count)
            persist.assert_not_called()
        self.assertTrue(r._state_refused and r._daily_cost_invalid and r._daily_wtokens_invalid)
        self.assertEqual(b'prior refusal evidence\n', marker.read_bytes())
        self.assertEqual(original, interval.read_bytes())
        self.assertIsNone(spiral_records.read_launches(r.core.dir)[0]['ended_ms'])
        self.assertNotIn('private-fixture', r.display.out.getvalue())
        self.assert_runner_released(r)

    def test_owner_run_holds_lock_through_contained_custody_and_billing_release(self):
        from codex_agents import child_launch, runner_store
        from codex_agents.learning_store import LearningLedger, LearningState
        state = Path(self.launcher.runtime.state_root).parent / 'owner-state'
        ledger = LearningLedger(LearningState(state))
        ledger.register_project(Path(self.workspace), now_ms=1)
        ledger.close()
        store = runner_store.open_store(Path(self.workspace), state)
        sessions = state / 'runner-sessions'
        sessions.mkdir(mode=0o700, exist_ok=True)
        record = sessions / 'owner-run.json'
        record.write_text('{}')
        self.enterContext(mock.patch.object(child_launch, 'runner_sessions_root', return_value=sessions))
        r = self.production_runner(owner_scope=True)
        r.state_dir = store.root
        r._settings_root = state
        r.records.dir = r.core.dir = store.root / 'records'
        r.ledger.path = store.root / 'records' / 'commands.jsonl'
        reached = []
        def during_run():
            adapter = r.session.adapter
            self.assertIsInstance(adapter, ContainedTransport)
            self.assertIsNotNone(adapter._started)
            self.assertEqual(store.root, r.state_dir)
            fd = os.open(store.root / 'runner.lock', os.O_RDWR)
            try:
                with self.assertRaises(BlockingIOError):
                    fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            finally:
                os.close(fd)
            code, message = runner.release_billing_record(store, record.name)
            self.assertEqual(1, code)
            self.assertIn('still holds its lock', message)
            self.assertTrue(record.exists())
            reached.append(True)
        r.loop = during_run
        r.catalogue = SimpleNamespace(provider_for_model=lambda model: 'codex')
        try:
            result = r.run(first_message='fixture', model='fixture-model', effort='high')
        except OSError as error:
            self.fail(f'owner-store run must reach its contained session: {error}')
        self.assertEqual([True], reached, r.display.out.getvalue())
        self.assertEqual(0, result)
        self.assertIsNone(r._lock_fd)
        code, message = runner.release_billing_record(store, record.name)
        self.assertEqual(0, code, message)
        self.assertFalse(record.exists())

    def test_runner_selected_login_scrubs_real_transport_result(self):
        selected, started = self.start()
        secret = 'u12-selected-opaque-material-7329'
        decoys = ('u12-unselected-opaque-material-6418', 'u12-other-provider-material-9537')
        for login, value in ((selected, secret),
                             (self.store.login('codex', 'reader'), decoys[0]),
                             (self.store.login('claude', 'reader'), decoys[1])):
            (login.path / 'auth.json').write_text(json.dumps({'access_token': value}))
        try:
            adapter = self.transport()
        except OSError as error:
            self.fail(f'a real started runner must supply its selected login to the scrubber: {error}')
        self.addCleanup(adapter.close)
        self.assertIsInstance(adapter._scrub_result, ResultScrubber)
        self.assertEqual((selected.path,), adapter._scrub_result._folders)
        self.assertIs(selected, self.launcher._bound[started.token][1])
        # Drive the real transport reader, including feed/finish and event buffering.
        frame = {'type': 'result', 'answer': 'safe ' + ' '.join((secret, *decoys))}
        adapter.proc = SimpleNamespace(stdout=[json.dumps(frame) + '\n'])
        adapter._read()
        result = adapter.events.get(0)
        self.assertIsNotNone(result)
        self.assertNotIn(secret, json.dumps(result))
        self.assertEqual('safe [removed] ' + ' '.join(decoys), result['answer'])
        with self.assertRaises(LoginBusy):
            self.store.reserve('codex', 'selected')

    def test_missing_runner_binding_refuses_and_releases_unused_writer(self):
        _, started = self.start()
        self.assertTrue(self.launcher.stop(started, 'run_ended'))
        self.assertTrue(self.journal.custody_closed(started.token))
        self.assertNotIn(started.token, self.launcher._bound, 'closed custody must remove its binding')
        with self.assertRaises(ValueError):
            self.launcher.result_scrubber('codex', BRIDGE)
        pending = self.launcher.reserve_runner_writer('u12-scrubber', 'codex')
        self.addCleanup(pending.writer.finish, gone=True)
        with self.assertRaisesRegex(OSError, '^Login material could not be protected; no child was started\\.$'):
            self.transport()
        self.assertEqual({}, self.launcher._admissions)
        self.assertEqual({}, self.launcher._runner_admissions,
                         'scrubber refusal must release the unused runner admission')
        self.assertFalse(pending.writer.active)
        self.store.reserve('codex', 'reader').writer.finish(gone=True)

    def test_uncertain_runner_binding_lives_until_composite_custody_closes(self):
        selected, started = self.start()
        self.journal.helpers(started.token, 'pending')
        self.assertFalse(self.launcher.stop(started, 'run_ended'))
        self.assertFalse(self.launcher.complete_custody(started))
        self.assertIs(selected, self.launcher._bound[started.token][1])
        self.journal.helpers(started.token, 'gone')
        self.assertTrue(self.launcher.complete_custody(started))
        self.assertNotIn(started.token, self.launcher._bound)
        self.assertTrue(self.launcher.complete_custody(started))
        with self.assertRaises(ValueError):
            self.launcher.result_scrubber('codex', BRIDGE)

    def test_recovery_settlement_removes_runner_binding(self):
        from codex_agents.container_recovery import ContainerRecovery
        _, started = self.start()
        # Simulate an independent stop which recorded proof before host recovery.
        self.assertTrue(self.launcher.runtime_of(started).stop(started.name,
            grace_seconds=0, cgroup_path=started.cgroup_path).gone)
        self.journal.stopping(started.token, 'service_lost')
        self.journal.stopped(started.token, True, 'fixture death proof')
        # The account admitted this run, and trusted after-run evidence has resolved its identity.
        self.journal.identity_admitted(started.token)
        recovery = ContainerRecovery(self.launcher, self.journal,
            fence=lambda entry: self.fail('already admitted'),
            settle=lambda entry: {'state': 'settled'}, remove_workspace=lambda path: True)
        self.assertEqual({started.token: 'settled'}, recovery.recover(
            [self.journal.entry(started.token)], orphans=False))
        self.assertNotIn(started.token, self.launcher._bound)
        with self.assertRaises(ValueError):
            self.launcher.result_scrubber('codex', BRIDGE)

    def production_runner(self, *, owner_scope=False):
        from codex_agents import runner_proc
        from tests.test_golive_transport import Attachment
        self.enterContext(mock.patch.object(runner_proc, 'ProcGroup', side_effect=Attachment))
        r = runner.Runner(self.workspace, runner.load_policy(), out=io.StringIO())
        self.addCleanup(r.shutdown)
        if not owner_scope:
            r._require_contained_owner = mock.Mock()  # scope is exercised by real run below
        provider = SimpleNamespace(open_runner_session=lambda policy: self.transport(protect=False))
        r.registry = SimpleNamespace(resolve_provider=lambda name: provider)
        r.log_event = mock.Mock(wraps=r.log_event)
        r.validate_selection = mock.Mock()
        r.weighted_usage = mock.Mock(return_value=False)
        r._launch_usage_block = mock.Mock(return_value=None)
        r._gate = mock.Mock(return_value=None)  # isolated fake-engine dispatch permission
        r.paused = mock.Mock(return_value=True)
        r.records.snapshot_git = mock.Mock()
        return r

    def test_production_begin_session_protects_exact_reserved_login_before_start(self):
        r = self.production_runner()
        selected = []
        original = self.launcher.reserve_runner_writer
        def reserve(*args):
            login = original(*args)
            selected.append(login)
            (login.path / 'auth.json').write_text('{"access_token": "u12-production-secret-7264"}')
            self.launcher.config = replace(self.launcher.config,
                login_names=(('codex', 'reader'), ('claude', 'reader')))
            return login
        with mock.patch.object(self.launcher, 'reserve_runner_writer', side_effect=reserve):
            self.assertTrue(r.begin_session('codex', 'fixture-model', 'high', 'fixture prompt'),
                            f'real begin_session must reserve and protect before sealed start: {r.log_event.call_args_list}')
        adapter = r.session.adapter
        self.assertIsNotNone(adapter._started)
        self.assertEqual((selected[0].path,), adapter._scrub_result._folders)
        self.assertIs(selected[0], self.launcher._bound[adapter._started.token][1])
        self.assertTrue(all(login is selected[0] for login in selected))
        self.assertEqual({}, self.launcher._runner_admissions)
        self.assertEqual({}, self.launcher._admissions)
        frames = adapter._scrub_result.feed({'answer': 'u12-production-secret-7264'})
        frames += adapter._scrub_result.finish()
        self.assertNotIn('u12-production-secret-7264', json.dumps(frames))
        with self.assertRaises(LoginBusy):
            self.store.reserve('codex', 'selected')

    def test_production_scrubber_refusal_releases_reservation_before_start(self):
        r = self.production_runner()
        (self.store.login('codex', 'selected').path / 'auth.json').write_text('{"access_token":')
        with mock.patch.object(self.launcher, 'reserve_runner_writer',
                               wraps=self.launcher.reserve_runner_writer) as reserve:
            try:
                r._prepare_runner_writer('codex')
            except OSError as error:
                self.assertEqual('Login material could not be protected; no child was started.', str(error))
            else:
                self.fail('unsafe login material must refuse before capacity or start')
            self.assertTrue(reserve.called, 'the scrubber must use a reserved selection')
        self.assertEqual({}, self.launcher._runner_admissions)
        self.assertEqual({}, self.launcher._bound)
        self.assertEqual([], self.podman.commands('create'))
        self.store.reserve('codex', 'selected').writer.finish(gone=True)

    def test_different_provider_refuses_without_releasing_live_runner_custody(self):
        selected, started = self.start()
        self.assertIn(started.token, self.launcher._bound,
                      'provider mismatch must exercise a real runner binding')
        with self.assertRaisesRegex(OSError, '^Login material could not be protected; no child was started\\.$'):
            self.transport('claude')
        self.assertEqual({}, self.launcher._admissions)
        self.assertEqual({}, self.launcher._runner_admissions)
        self.assertTrue(selected.writer.active)
        with self.assertRaises(LoginBusy):
            self.store.reserve('codex', 'selected')
        self.store.reserve('claude', 'reader').writer.finish(gone=True)


@requirements('GL-ID-3', why_not_scenario='Real writer locks and launcher over fake podman; no live providers or sockets.')
class RoutingTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(mock.patch('codex_agents.runner._require_contained_construction'))
        golive_native_paths.sessions_root(self)
        self.launcher = fake_launcher(self)
        self.launcher.config = replace(self.launcher.config, login_names=(('codex', 'reader'), ('claude', 'reader')))
        self.addCleanup(self.launcher.close)
        self.store = LoginStore(self.launcher.runtime.state_root)
        # Runner fixtures have no dispatch admission. Supply protected synthetic
        # login material without reserving a second writer just for the scrubber.
        self.enterContext(mock.patch.object(self.launcher, 'result_scrubber',
            side_effect=lambda provider, bridge, **kwargs: ResultScrubber([self.store.login(provider, 'reader').path])))
        self.token = write_intent(self.launcher)
        self.journal.admitted(self.token, BRIDGE, deadline_ms())
        self.enterContext(mock.patch.object(container_launch, 'ACTIVATION_BLOCKERS', ()))

    def adapter(self, provider='codex', session='u12'):
        return ContainedTransport({}, launcher=self.launcher, bridge_run_id=BRIDGE, session_id=session,
            provider=provider, deadline_ns=time.monotonic_ns() + 300_000_000_000, networked=False)

    def reserve(self, provider):
        selected = self.store.reserve(provider, 'reader')
        self.addCleanup(selected.writer.finish, gone=True)
        return selected

    def free(self, provider):
        try:
            self.store.reserve(provider, 'reader').writer.finish(gone=True)
            return True
        except LoginBusy:
            return False

    def start(self, provider='codex'):
        return self.launcher.start_runner(BRIDGE, 'u12', provider=provider,
            command=(f'/usr/local/bin/{provider}', 'fixture-turn'), workspace=self.workspace,
            run_tag='0' * 32, deadline_ns=time.monotonic_ns() + 60_000_000_000, networked=False)

    def test_both_writers_busy_refuses_plainly(self):
        self.reserve('codex')
        self.reserve('claude')
        with self.assertRaisesRegex(container_launch.ContainerLaunchRefused, 'busy.*retry'):
            self.start()
        self.assertEqual([], self.podman.commands('create'))

    def test_busy_selected_runner_provider_is_not_substituted(self):
        self.reserve('codex')
        with self.assertRaisesRegex(container_launch.ContainerLaunchRefused, 'busy.*retry'):
            self.start()
        self.assertTrue(self.free('claude'))
        self.assertEqual([], self.podman.commands('create'))

    def lifetime_runner(self):
        r = runner.Runner.__new__(runner.Runner)
        r._require_contained_owner = mock.Mock()  # writer/capacity unit fixture
        r._settings_root = Path(self.workspace) / 'settings'
        r.session = SimpleNamespace(adapter=self.adapter('codex', 'old'), provider='codex')
        r.policy = {}
        r.registry = mock.Mock()
        r.registry.resolve_provider.return_value.open_runner_session.return_value = self.adapter('claude', 'next')
        r._lifetime_retry_at = 0
        r._lifetime_failures = 0
        r.mono = time.monotonic
        r.log_event = mock.Mock()
        r.lifetime = mock.Mock()
        return r

    def test_cross_provider_handoff_reserves_the_new_writer_before_capacity(self):
        r = self.lifetime_runner()
        def capacity(*args):
            self.assertFalse(self.free('claude'), 'next_provider writer must precede capacity')
            return True
        r.lifetime.handoff.side_effect = capacity
        self.assertTrue(r._lifetime_call('handoff', {'provider': 'claude'}, {}))

    def test_failed_reservation_holds_no_capacity(self):
        self.reserve('claude')
        r = self.lifetime_runner()
        self.assertFalse(r._lifetime_call('handoff', {'provider': 'claude'}, {}))
        r.lifetime.handoff.assert_not_called()

    def test_handoff_model_resolves_its_writer_before_capacity(self):
        r = self.lifetime_runner()
        r.catalogue = mock.Mock()
        r.catalogue.provider_for_model.return_value = 'claude'
        selection = {'model': 'successor-model'}
        def capacity(*args):
            self.assertFalse(self.free('claude'), 'the selected model writer must precede capacity')
            self.assertTrue(self.free('codex'), 'the current provider must not be substituted')
            return True
        r.lifetime.handoff.side_effect = capacity
        try:
            result = r._lifetime_call('handoff', selection, {})
        except (KeyError, ValueError) as error:
            self.fail(f'hand-off selection must resolve without a raw lookup error: {error}')
        self.assertTrue(result)
        r.catalogue.provider_for_model.assert_called_once_with('successor-model')
        r.lifetime.handoff.assert_called_once_with(selection, {})

    def test_handoff_unknown_target_refuses_plainly_without_capacity(self):
        for selection in ({}, {'model': 'unknown-model'}):
            with self.subTest(selection=selection):
                r = self.lifetime_runner()
                r.catalogue = mock.Mock()
                r.catalogue.provider_for_model.side_effect = ValueError('unknown model')
                pending = self.adapter('claude', 'unused')
                pending.reserve_writer()
                r._reserved_runner_adapter = pending
                try:
                    result = r._lifetime_call('handoff', selection, {})
                except (KeyError, ValueError) as error:
                    self.fail(f'unknown hand-off target must refuse plainly: {error}')
                self.assertFalse(result)
                r.lifetime.handoff.assert_not_called()
                r.registry.resolve_provider.assert_not_called()
                self.assertTrue(self.free('codex'))
                self.assertTrue(self.free('claude'))
                self.assertIn('hand-off provider', r.log_event.call_args.kwargs['error'])

    def test_refused_capacity_releases_the_new_writer(self):
        r = self.lifetime_runner()
        def refuse(*args):
            self.assertFalse(self.free('claude'), 'reservation must exist before refusal')
            return False
        r.lifetime.handoff.side_effect = refuse
        self.assertFalse(r._lifetime_call('handoff', {'provider': 'claude'}, {}))
        self.assertTrue(self.free('claude'))

    def test_runner_holds_writer_until_composite_custody_is_gone(self):
        started = self.start()
        self.assertFalse(self.free('codex'), 'runner must hold its writer throughout its session')
        self.journal.helpers(started.token, 'pending')
        self.launcher.stop(started, 'run_ended')
        self.assertFalse(self.free('codex'), 'container death alone is insufficient')
        self.journal.helpers(started.token, 'gone')
        self.assertTrue(self.launcher.complete_custody(started))
        self.assertTrue(self.free('codex'))

    def test_precreate_refusal_releases_writer(self):
        with mock.patch.object(self.launcher, 'start', side_effect=container_launch.ContainerLaunchRefused('invalid_spec', 'test')):
            with self.assertRaises(container_launch.ContainerLaunchRefused):
                self.start()
        self.assertTrue(self.free('codex'))

    def test_runner_reserves_before_start_capacity(self):
        a = self.adapter()
        self.assertTrue(callable(getattr(a, 'reserve_writer', None)), 'contained start needs a writer reservation seam')
        a.reserve_writer()
        self.assertFalse(self.free('codex'))
        self.assertTrue(a.close())
        self.assertTrue(self.free('codex'))

    def run_with_continuation(self, *, resumed, busy=False, pending=False, explicit=None, outage=False, authoritative=False):
        import json
        from codex_agents.runner_lifetime import Lifetime
        selection = {'provider': 'claude', 'model': 'resumed-model', 'effort': 'high'}
        snapshot = {'orchestration_handle': 'sealed-handle', 'sequence': 1}
        path = Path(self.workspace) / 'lifetime.json'
        if resumed:
            path.write_text(json.dumps({'schema_version': 1, 'snapshot': snapshot,
                'session_id': 'saved-session', 'pending': ({'operation': 'orchestration.rollover',
                    'payload': {'next_session_id': 'next-session', 'cause': 'session'},
                    'request_id': 'exact-replay'} if pending else None)}))
        wanted = 'claude' if resumed else 'codex'
        calls = []
        packet_times = []
        ticks = [0.0]
        def exchange(operation, payload, request_id):
            calls.append((operation, request_id))
            if operation == 'orchestration.packet':
                packet_times.append(ticks[0])
                if outage and len(packet_times) == 1:
                    from codex_agents.client_runtime import RuntimeOrchestrationError
                    raise RuntimeOrchestrationError('unavailable')
                return {'resume_state': {'next': selection} if resumed else {}}
            self.assertFalse(self.free(wanted), 'authoritative provider writer must precede lifetime admission/replay')
            self.assertTrue(self.free('codex' if resumed else 'claude'), 'do not reserve the default provider on resume')
            return {'current': {'snapshot': snapshot}, 'rolled_over': pending}
        life = Lifetime(path, SimpleNamespace(exchange=exchange))
        r = self.lifetime_runner()
        r.lifetime = life
        r.policy = runner.load_policy()
        r.policy.update(default_provider='codex', default_model='requested-model')
        r.project, r.state_dir = Path(self.workspace), Path(self.workspace) / '.orch'
        r.catalogue = mock.Mock()
        r.catalogue.models = {name: {'provider': provider, 'client_aliases': {}, 'efforts': ['high', r.policy['default_effort']]}
            for name, provider in (('resumed-model', 'claude'), ('requested-model', 'codex'))}
        r.catalogue.provider_for_model.side_effect = lambda model: 'claude' if model == 'resumed-model' and not authoritative else 'codex'
        r.registry.resolve_provider.side_effect = lambda provider: SimpleNamespace(efforts=['high', r.policy['default_effort']],
            open_runner_session=lambda policy: self.adapter(provider, 'initial-' + provider))
        r.core, r.display = mock.Mock(), mock.Mock()
        for name in ('_record', '_unmark', 'load_state', '_restore_custody', '_close_orphan_launches',
                     'loop', 'failed_start'):
            setattr(r, name, mock.Mock())
        r.acquire_lock = r._earlier_sessions_ended = mock.Mock(return_value=True)
        r.daily_total = mock.Mock(return_value=0)
        r.resume_text = mock.Mock(return_value=None)
        r.begin_session = mock.Mock(return_value=True)
        r.shutdown = r._release_pending_writer
        r.rc = 0
        r.mono = lambda: ticks[0]
        r.stopping = mock.Mock(return_value=False)
        r.drain_inbox = mock.Mock()
        def sleep(seconds):
            ticks[0] += seconds
            self.assertLess(ticks[0], 3, 'resume must recover with bounded backoff')
        if busy:
            self.reserve(wanted)
        original = life.start
        def start():
            self.assertFalse(self.free(wanted), 'selected writer must be held before Lifetime.start')
            self.assertTrue(self.free('codex' if resumed else 'claude'), 'wrong initial reservation')
            return original()
        with mock.patch.object(runner, 'validate_policy', return_value=[]), \
                mock.patch('codex_agents.runner_store.open_owner_store', return_value=None), \
                mock.patch.object(runner.orch_records, 'secure_dir'), \
                mock.patch('codex_agents.runner_archive.upgrade'), \
                mock.patch.object(runner.signal, 'signal'), mock.patch.object(runner.time, 'sleep', side_effect=sleep), \
                mock.patch.object(life, 'start', side_effect=start) as started:
            try:
                result = r.run(first_message='continue', model=explicit)
            except Exception as error:
                self.fail(f'resume must hold/retry or refuse plainly: {error!r}')
        if busy:
            self.assertEqual(1, result)
            started.assert_not_called()
            r.begin_session.assert_not_called()
            self.assertFalse(any(op != 'orchestration.packet' for op, _ in calls))
        else:
            self.assertEqual(0, result)
            self.assertEqual(wanted, r.begin_session.call_args.args[0])
            self.assertTrue(self.free(wanted))
            if pending:
                self.assertIn(('orchestration.rollover', 'exact-replay'), calls)
        if explicit:
            r.registry.resolve_provider.assert_not_called()
            self.assertTrue(self.free('codex'))
            self.assertIn('conflict', r.display.on_alert.call_args.args[0])
        if outage:
            self.assertGreaterEqual(packet_times[1] - packet_times[0], 1.0)
            r.drain_inbox.assert_called()

    def test_initial_lifetime_reserves_selected_provider_before_start(self):
        self.run_with_continuation(resumed=False)

    def test_resumed_lifetime_reserves_authoritative_provider_before_start(self):
        self.run_with_continuation(resumed=True)

    def test_resumed_busy_provider_takes_no_lifetime_capacity(self):
        self.run_with_continuation(resumed=True, busy=True)

    def test_pending_lifetime_replay_reserves_recovered_provider_first(self):
        self.run_with_continuation(resumed=True, pending=True)

    def test_resume_conflicting_model_refuses_before_any_writer_or_capacity(self):
        self.run_with_continuation(resumed=True, busy=True, explicit='requested-model')

    def test_resume_uses_authoritative_provider_before_catalogue(self):
        self.run_with_continuation(resumed=True, authoritative=True)

    def test_resume_packet_outage_uses_bounded_retry(self):
        self.run_with_continuation(resumed=True, outage=True)

    def handoff_admission(self, saved, target, *, explicit=None, refused=True):
        r = self.lifetime_runner()
        r.policy = runner.load_policy()
        r.project, r.state_dir = Path(self.workspace), Path(self.workspace) / '.orch'
        r.catalogue = mock.Mock()
        r.catalogue.models = {name: {'provider': name.split('-')[0], 'client_aliases': {}, 'efforts': ['high']}
            for name in ('claude-saved', 'claude-next', 'codex-next', 'codex-explicit')}
        r.catalogue.provider_for_model.side_effect = lambda model: 'claude' if model.startswith('claude') else 'codex'
        r.lifetime.admission_selection.return_value = saved
        r.lifetime.start.return_value = True
        r.core, r.display = mock.Mock(), mock.Mock()
        for name in ('_record', '_unmark', 'load_state', '_restore_custody', '_close_orphan_launches',
                     'loop', 'failed_start', 'begin_session', 'preamble_text'):
            setattr(r, name, mock.Mock())
        r.acquire_lock = r._earlier_sessions_ended = mock.Mock(return_value=True)
        r.daily_total = mock.Mock(return_value=0)
        r.shutdown = r._release_pending_writer
        r.rc = 0
        r.registry.resolve_provider.side_effect = lambda provider: SimpleNamespace(efforts=['high', r.policy['default_effort']],
            open_runner_session=lambda policy: self.adapter(provider, 'handoff-' + provider))
        def start():
            self.assertFalse(self.free(target['provider']), 'hand-off writer must precede start/replay')
            return True
        r.lifetime.start.side_effect = start
        with mock.patch.object(runner, 'validate_policy', return_value=[]), \
                mock.patch('codex_agents.runner_store.open_owner_store', return_value=None), \
                mock.patch.object(runner.orch_records, 'secure_dir'), \
                mock.patch('codex_agents.runner_archive.upgrade'), \
                mock.patch.object(runner.signal, 'signal'), \
                mock.patch.object(runner.orch_handoff, 'read_handoff', return_value=('fixture', None)), \
                mock.patch.object(runner.orch_handoff, 'validate_next', return_value=[]), \
                mock.patch.object(runner.orch_handoff, 'parse_next', return_value=target):
            result = r.run(handoff_file='fixture', model=explicit)
        if refused:
            self.assertEqual(1, result, 'conflicting selection must refuse before admission')
            r.registry.resolve_provider.assert_not_called()
            r.lifetime.start.assert_not_called()
            r.begin_session.assert_not_called()
            message = r.display.on_alert.call_args.args[0]
            self.assertIn('conflict', message)
            for value in (saved.get('provider'), saved.get('model'), target['provider'], target['model']):
                if value:
                    self.assertIn(value, message)
        else:
            self.assertEqual(0, result)
            r.lifetime.start.assert_called_once()
            self.assertEqual((target['provider'], explicit or target['model']), r.begin_session.call_args.args[:2])
        self.assertTrue(self.free('claude'))
        self.assertTrue(self.free('codex'))

    def test_handoff_conflicting_saved_provider_refuses_before_replay(self):
        self.handoff_admission({'provider': 'claude', 'model': 'claude-saved'},
                               {'provider': 'codex', 'model': 'codex-next', 'effort': 'high'})

    def test_handoff_conflicting_saved_model_refuses_before_replay(self):
        self.handoff_admission({'provider': 'claude', 'model': 'claude-saved'},
                               {'provider': 'claude', 'model': 'claude-next', 'effort': 'high'})

    def test_matching_saved_handoff_reserves_before_replay(self):
        target = {'provider': 'claude', 'model': 'claude-saved', 'effort': 'high'}
        self.handoff_admission(target, target, explicit='claude-saved', refused=False)

    def test_explicit_model_conflicting_with_fresh_handoff_refuses_before_capacity(self):
        self.handoff_admission({}, {'provider': 'claude', 'model': 'claude-next', 'effort': 'high'},
                               explicit='codex-explicit')

    def test_matching_explicit_model_with_fresh_handoff_reserves_before_capacity(self):
        self.handoff_admission({}, {'provider': 'claude', 'model': 'claude-next', 'effort': 'high'},
                               explicit='claude-next', refused=False)

    def test_cleanup_io_failure_closes_predecessor_and_successor_descriptors(self):
        for role in ('predecessor', 'successor'):
            for operation in ('ftruncate', 'fsync'):
                with self.subTest(role=role, operation=operation):
                    selected = self.launcher.reserve_runner_writer('cleanup', 'codex')
                    lease = selected.writer
                    if role == 'successor':
                        lease.claim('fixture-container')
                        successor = lease.reserve_successor()
                        lease.finish(gone=True)
                        lease = successor
                        self.launcher._runner_admissions['cleanup'] = replace(selected, writer=lease)
                    self.addCleanup(lease.finish, gone=True)
                    fd = lease._fd
                    with mock.patch('codex_agents.login_store.os.' + operation, side_effect=OSError('injected ' + operation)):
                        with self.assertRaisesRegex(OSError, 'injected ' + operation):
                            self.launcher.release_runner_writer('cleanup')
                    self.assertNotIn('cleanup', self.launcher._runner_admissions)
                    # Keep each subcase independent even when the red implementation leaks.
                    try:
                        with self.assertRaises(OSError, msg='cleanup failure must still close the descriptor'):
                            os.fstat(fd)
                        self.assertFalse(lease.active)
                        self.assertTrue(self.free('codex'), 'cleanup error must release the final lock')
                    finally:
                        lease.finish(gone=True)

    def test_successor_login_value_error_is_plain_refusal(self):
        old = self.start()
        with mock.patch.object(LoginStore, 'login', side_effect=ValueError('invalid synthetic login')):
            try:
                with self.assertRaisesRegex(container_launch.ContainerLaunchRefused, 'busy.*retry'):
                    self.launcher.reserve_runner_successor('bad-successor', 'codex', old)
            except ValueError as error:
                self.fail(f'successor login must refuse plainly, not leak ValueError: {error}')
        self.assertNotIn('bad-successor', self.launcher._runner_admissions)
        self.assertFalse(self.free('codex'), 'failed successor must preserve predecessor custody')

    def test_close_releases_all_pending_writers_after_io_errors(self):
        for fail_both, dispatch in ((False, False), (True, False), (False, True), (True, True)):
            with self.subTest(fail_both=fail_both, dispatch=dispatch):
                # A fresh launcher for each close, with two independent provider locks.
                launcher = fake_launcher(self)
                launcher.config = replace(launcher.config, login_names=(('codex', 'reader'), ('claude', 'reader')))
                self.addCleanup(launcher.close)
                if dispatch:
                    store = LoginStore(launcher.runtime.state_root)
                    fixture_bind_identity(store, 'codex', 'reader', 'a' * 64)
                    launcher.admit_dispatch('codex', 'codex', 'a' * 64)
                    leases = [launcher._admissions['codex'].selected.writer,
                              launcher.reserve_runner_writer('claude', 'claude').writer]
                else:
                    leases = [launcher.reserve_runner_writer(provider, provider).writer for provider in ('codex', 'claude')]
                fds = [lease._fd for lease in leases]
                for lease in leases:
                    self.addCleanup(lease.finish, gone=True)
                errors = [OSError('first fsync'), OSError('second fsync')]
                real_fsync = os.fsync
                def fsync(fd):
                    if fd == fds[0] or fail_both and fd == fds[1]:
                        raise errors[fds.index(fd)]
                    return real_fsync(fd)
                with mock.patch('codex_agents.login_store.os.fsync', side_effect=fsync):
                    with self.assertRaises(Exception) as caught:
                        launcher.close()
                self.assertEqual({}, launcher._runner_admissions, 'close must attempt every pending release')
                self.assertEqual({}, launcher._admissions, 'close must attempt every dispatch release')
                for fd, lease in zip(fds, leases):
                    with self.assertRaises(OSError):
                        os.fstat(fd)
                    self.assertFalse(lease.active)
                if fail_both:
                    self.assertIsInstance(caught.exception, ExceptionGroup)
                    self.assertEqual(errors, list(caught.exception.exceptions))
                else:
                    self.assertIs(errors[0], caught.exception)
                self.assertIn('Pending admission: codex', errors[0].__notes__)
                store = LoginStore(launcher.runtime.state_root)
                for provider in ('codex', 'claude'):
                    store.reserve(provider, 'reader').writer.finish(gone=True)

    def test_real_shutdown_continues_after_pending_writer_io_error(self):
        r = self.lifetime_runner()
        r.policy = runner.load_policy()
        current = self.adapter('codex')
        current._started = self.start()
        current._helper_pending = True
        self.journal.helpers(current._started.token, 'pending')
        r.session.adapter = current
        pending = self.adapter('claude', 'pending-shutdown')
        pending.reserve_writer()
        lease = self.launcher._runner_admissions['pending-shutdown'].writer
        fd = lease._fd
        r._reserved_runner_adapter = pending
        r._unretired, r._stop = None, 'command'
        r.held = []
        r.state_dir = Path(self.workspace)
        r._lock_fd = os.open(r.state_dir / 'shutdown.lock', os.O_CREAT | os.O_RDWR, 0o600)
        lock_fd = r._lock_fd
        for name in ('record_stop', 'check_cleanup', 'save_state', '_write_custody', '_end_launch_record', '_unmark'):
            setattr(r, name, mock.Mock())
        error = OSError('pending fsync')
        real_fsync = os.fsync
        def fsync(descriptor):
            if descriptor == fd:
                raise error
            return real_fsync(descriptor)
        try:
            with mock.patch('codex_agents.login_store.os.fsync', side_effect=fsync), \
                    mock.patch.object(runner.orch_proc, 'retry_unfinished') as retry, \
                    mock.patch.object(runner.orch_proc, 'clear_journal') as clear:
                with self.assertRaises(Exception) as caught:
                    r.shutdown()
            r.record_stop.assert_called_once()
            self.assertIs(r._unretired, current, 'uncertain live custody must remain unretired')
            r._end_launch_record.assert_not_called()
            self.assertFalse(self.free('codex'), 'uncertain custody must keep its writer locked')
            self.assertTrue(self.free('claude'))
            self.assertIsNone(r._reserved_runner_adapter)
            self.assertNotIn('pending-shutdown', self.launcher._runner_admissions)
            with self.assertRaises(OSError):
                os.fstat(fd)
            retry.assert_called_once()
            r.check_cleanup.assert_called_with(force=True)
            r.save_state.assert_called_once()
            clear.assert_called_once_with(r._write_custody)
            self.assertIsNone(r._lock_fd)
            with self.assertRaises(OSError):
                os.fstat(lock_fd)
            self.assertIs(error, caught.exception)
        finally:
            if r._lock_fd is not None:
                os.close(r._lock_fd)
                r._lock_fd = None
            current._helper_pending = False
            current.close()

    def shutdown_runner(self):
        r = runner.Runner(Path(self.workspace), runner.load_policy(), out=io.StringIO(),
                          registry=mock.Mock(), catalogue=mock.Mock())
        for name in ('record_stop', 'check_cleanup', 'save_state', '_write_custody'):
            setattr(r, name, mock.Mock())
        self.enterContext(mock.patch.object(runner.orch_proc, 'retry_unfinished'))
        self.enterContext(mock.patch.object(runner.orch_proc, 'clear_journal'))
        return r

    def test_shutdown_single_store_refusal_retains_identity_and_notes(self):
        r = self.shutdown_runner()
        error = StoreRefused('record_unreadable')
        error.add_note('save-state cleanup context')
        r.save_state.side_effect = error
        with self.assertRaises(Exception) as caught:
            r.shutdown()
        self.assertIs(error, caught.exception)
        self.assertEqual(['save-state cleanup context'], caught.exception.__notes__)

    def test_shutdown_two_failures_preserves_both_errors(self):
        r = self.shutdown_runner()
        errors = [OSError('stop record failed'), StoreRefused('record_unreadable')]
        r.record_stop.side_effect, r.save_state.side_effect = errors
        with self.assertRaises(ExceptionGroup) as caught:
            r.shutdown()
        self.assertEqual(tuple(errors), caught.exception.exceptions)
        runner.orch_proc.clear_journal.assert_called_once_with(r._write_custody)

    def test_main_reports_store_refusal_from_real_run_shutdown(self):
        for other_failure in (False, True):
            with self.subTest(other_failure=other_failure):
                r = self.shutdown_runner()
                refusal = StoreRefused('record_unreadable')
                r.save_state.side_effect = refusal
                if other_failure:
                    r.record_stop.side_effect = OSError('stop record failed')
                # Reach real run's finally before any session can start. Dispatch the
                # inert status CLI to this fixture; no activation gate is opened.
                for name in ('_record', 'load_state', '_restore_custody'):
                    setattr(r, name, mock.Mock())
                r.acquire_lock = mock.Mock(return_value=True)
                r._earlier_sessions_ended = mock.Mock(return_value=False)
                stderr = io.StringIO()
                with mock.patch('codex_agents.runner_store.open_owner_store', return_value=None), \
                        mock.patch('codex_agents.runner_archive.upgrade'), \
                        mock.patch.object(runner.signal, 'signal'), \
                        mock.patch.object(runner, '_owner_command', side_effect=lambda *args, admission: r.run()), \
                        mock.patch.object(runner.sys, 'stderr', stderr):
                    try:
                        result = runner.main(['status', '--project', str(self.workspace)])
                    except Exception as error:
                        self.fail(f'main must report shutdown refusal plainly: {error!r}')
                self.assertEqual(2, result)
                self.assertIn(str(refusal), stderr.getvalue())
                self.assertNotIn('Traceback', stderr.getvalue())
                self.assertEqual(other_failure, 'stop record failed' in stderr.getvalue())
                r.save_state.assert_called_once()
                self.assertEqual([], self.podman.commands('create'))

    def test_main_reports_nested_store_refusals_and_other_cleanup_errors(self):
        refusal = StoreRefused('record_unreadable')
        other = OSError('journal cleanup failed')
        other.add_note('journal cleanup context')
        group = ExceptionGroup('cleanup', [ExceptionGroup('nested', [refusal, other]),
                                           ValueError('invalid cleanup state')])
        stderr = io.StringIO()
        with mock.patch('codex_agents.runner_store.open_owner_store', return_value=None), \
                mock.patch.object(runner, '_owner_command', side_effect=group), \
                mock.patch.object(runner.sys, 'stderr', stderr):
            try:
                result = runner.main(['status', '--project', str(self.workspace)])
            except Exception as error:
                self.fail(f'main must report nested store refusals plainly: {error!r}')
        self.assertEqual(2, result)
        for message in (str(refusal), 'journal cleanup failed', 'journal cleanup context', 'invalid cleanup state'):
            self.assertIn(message, stderr.getvalue())
        self.assertNotIn('Traceback', stderr.getvalue())

    def test_main_preserves_cleanup_groups_without_store_refusals(self):
        group = ExceptionGroup('cleanup', [OSError('journal failed'), ValueError('invalid state')])
        with mock.patch('codex_agents.runner_store.open_owner_store', return_value=None), \
                mock.patch.object(runner, '_owner_command', side_effect=group):
            with self.assertRaises(ExceptionGroup) as caught:
                runner.main(['status', '--project', str(self.workspace)])
        self.assertIs(group, caught.exception)

    def test_successor_store_errors_are_plain_refusals(self):
        old = self.start()
        for kind in (ValueError, OSError):
            with self.subTest(kind=kind), mock.patch('codex_agents.login_store.LoginStore', side_effect=kind('store unavailable')):
                try:
                    with self.assertRaisesRegex(container_launch.ContainerLaunchRefused, 'busy.*retry'):
                        self.launcher.reserve_runner_successor('bad-store', 'codex', old)
                except (ValueError, OSError) as error:
                    self.fail(f'store construction must produce a plain refusal: {error!r}')
            self.assertNotIn('bad-store', self.launcher._runner_admissions)
            self.assertFalse(self.free('codex'))
        self.launcher.stop(old, 'run_ended')
        self.assertTrue(self.launcher.complete_custody(old))

    def test_start_refusal_preserved_when_writer_cleanup_fails(self):
        selected = self.launcher.reserve_runner_writer('u12', 'codex')
        fd = selected.writer._fd
        original = container_launch.ContainerLaunchRefused('invalid_spec', 'original start refusal')
        cleanup = OSError('cleanup fsync failed')
        real_fsync = os.fsync
        def fsync(descriptor):
            if descriptor == fd:
                raise cleanup
            return real_fsync(descriptor)
        with mock.patch.object(self.launcher, 'start', side_effect=original), \
                mock.patch('codex_agents.login_store.os.fsync', side_effect=fsync):
            with self.assertRaises(Exception) as caught:
                self.start()
        self.assertIs(original, caught.exception, 'cleanup must not replace the original refusal')
        self.assertIn('cleanup fsync failed', ' '.join(getattr(caught.exception, '__notes__', ())))
        with self.assertRaises(OSError):
            os.fstat(fd)
        self.assertEqual({}, self.launcher._runner_admissions)
        self.assertEqual(set(), self.launcher._runner_starting)
        self.assertTrue(self.free('codex'))

    def test_invalid_effort_and_handoff_provider_refuse_before_capacity(self):
        for handoff, effort, provider in ((False, 'invalid', 'codex'), (True, 'invalid', 'claude'),
                                         (True, None, 'codex')):
            with self.subTest(handoff=handoff, effort=effort, provider=provider):
                r = self.lifetime_runner()
                r.policy = runner.load_policy()
                r.policy.update(default_model='codex-model', default_effort='high')
                r.project, r.state_dir = Path(self.workspace), Path(self.workspace) / '.orch'
                r.catalogue = SimpleNamespace(models={
                    'codex-model': {'provider': 'codex', 'client_aliases': {}, 'efforts': ['high']},
                    'claude-model': {'provider': 'claude', 'client_aliases': {}, 'efforts': ['high']}},
                    provider_for_model=lambda model: model.split('-')[0])
                r.registry.resolve_provider.side_effect = lambda provider: SimpleNamespace(efforts=['high'])
                r.lifetime.admission_selection.return_value = {}
                r.lifetime.start.return_value = True
                r.core, r.display = mock.Mock(), mock.Mock()
                for name in ('_record', '_unmark', 'load_state', '_restore_custody', '_close_orphan_launches',
                             'loop', 'failed_start', 'begin_session', 'preamble_text', 'resume_text', '_prepare_runner_writer'):
                    setattr(r, name, mock.Mock())
                r.acquire_lock = r._earlier_sessions_ended = mock.Mock(return_value=True)
                r.daily_total = mock.Mock(return_value=0)
                r.shutdown = r._release_pending_writer
                r.rc = 0
                target = {'provider': provider, 'model': 'claude-model', 'effort': 'high'}
                with mock.patch.object(runner, 'validate_policy', return_value=[]), \
                        mock.patch('codex_agents.runner_store.open_owner_store', return_value=None), \
                        mock.patch.object(runner.orch_records, 'secure_dir'), \
                        mock.patch('codex_agents.runner_archive.upgrade'), \
                        mock.patch.object(runner.signal, 'signal'), \
                        mock.patch.object(runner.orch_handoff, 'read_handoff', return_value=('fixture', None)), \
                        mock.patch.object(runner.orch_handoff, 'validate_next', return_value=[]), \
                        mock.patch.object(runner.orch_handoff, 'parse_next', return_value=target):
                    result = r.run(handoff_file='fixture' if handoff else None, effort=effort)
                self.assertEqual(1, result, 'invalid selection must refuse before capacity')
                r.lifetime.start.assert_not_called()
                r._prepare_runner_writer.assert_not_called()
                r.begin_session.assert_not_called()
                self.assertIn('catalogue', r.display.on_alert.call_args.args[0])

    def test_duplicate_flock_survives_either_holder_closing(self):
        for first in ('predecessor', 'successor'):
            with self.subTest(first=first):
                predecessor = self.reserve('codex').writer
                predecessor.claim('fixture-container')
                successor = predecessor.reserve_successor()
                self.addCleanup(successor.finish, gone=True)
                holders = {'predecessor': predecessor, 'successor': successor}
                holders[first].finish(gone=True)
                path = self.store.root / 'login-locks' / 'codex-reader.lock'
                fd = os.open(path, os.O_RDWR)
                try:
                    with self.assertRaises(BlockingIOError):
                        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    holders['successor' if first == 'predecessor' else 'predecessor'].finish(gone=True)
                    fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                finally:
                    os.close(fd)

    def concurrent_starts(self, same_session, same_provider=True):
        bridges = [BRIDGE, 'brg_' + '8' * 32]
        if not same_session:
            token = write_intent(self.launcher, run_handle='hrn_' + '8' * 48)
            self.journal.admitted(token, bridges[1], deadline_ms())
        barrier = threading.Barrier(2)
        reserved = threading.Barrier(2)
        original = self.launcher.reserve_runner_writer
        results = []
        def reserve(*args, **kwargs):
            value = original(*args, **kwargs)
            try:
                reserved.wait(.2)
            except threading.BrokenBarrierError:
                pass
            return value
        def start(index):
            barrier.wait(2)
            try:
                value = self.launcher.start_runner(bridges[0 if same_session else index], 'race' if same_session else 'race-' + str(index),
                    provider='codex' if same_provider or index == 0 else 'claude',
                    command=('/usr/local/bin/' + ('codex' if same_provider or index == 0 else 'claude'), 'fixture-turn'),
                    workspace=self.workspace, run_tag='0' * 32,
                    deadline_ns=time.monotonic_ns() + 60_000_000_000, networked=False)
            except Exception as error:
                value = error
            results.append(value)
        with mock.patch.object(self.launcher, 'reserve_runner_writer', side_effect=reserve):
            threads = [threading.Thread(target=start, args=(i,)) for i in range(2)]
            for thread in threads:
                thread.start()
            for thread in threads:
                thread.join(3)
            self.assertFalse(any(thread.is_alive() for thread in threads), 'starts must be bounded')
        refused = [r for r in results if isinstance(r, Exception)]
        successes = [r for r in results if not isinstance(r, Exception)]
        self.assertEqual(1 if same_provider else 2, len(successes))
        self.assertEqual(1 if same_provider else 0, len(refused))
        for error in refused:
            self.assertIsInstance(error, container_launch.ContainerLaunchRefused, 'no raw KeyError on duplicate')
            self.assertRegex(str(error), 'already active' if same_session else 'busy.*retry')
        self.assertEqual(len(successes), len(self.podman.commands('create')), 'refused start creates nothing')
        self.assertEqual({}, self.launcher._runner_admissions)
        for started in successes:
            self.assertTrue(self.launcher.stop(started, 'run_ended'))
            self.assertTrue(self.launcher.complete_custody(started))
        self.assertTrue(self.free('codex'))
        self.assertTrue(self.free('claude'))

    def test_concurrent_same_session_start_refuses_plainly(self):
        self.concurrent_starts(True)

    def test_concurrent_distinct_sessions_have_exclusive_writers(self):
        self.concurrent_starts(False)

    def test_concurrent_distinct_providers_can_start(self):
        self.concurrent_starts(False, False)

    def same_provider_successor(self):
        r = self.lifetime_runner()
        r.session.adapter._started = self.start()
        successor = self.adapter('codex', 'successor')
        r.registry.resolve_provider.return_value.open_runner_session.return_value = successor
        r.lifetime.handoff.return_value = True
        self.assertTrue(r._lifetime_call('handoff', {'provider': 'codex'}, {}))
        self.assertIs(successor, getattr(r, '_reserved_runner_adapter', None),
                      'live predecessor must reserve its successor before capacity')
        return r, successor

    def test_live_same_provider_handoff_keeps_writer_across_dispatch_window(self):
        # Bind before the predecessor takes the writer that it hands to the successor.
        fixture_bind_identity(self.store, 'codex', 'reader', 'a' * 64)
        r, successor = self.same_provider_successor()
        old = r.session.adapter._started
        self.journal.helpers(old.token, 'pending')
        self.launcher.stop(old, 'run_ended')
        self.assertFalse(self.free('codex'))
        with self.assertRaisesRegex(container_launch.ContainerLaunchRefused, 'busy.*retry'):
            self.launcher.start_runner(BRIDGE, 'successor', provider='codex',
                command=('/usr/local/bin/codex', 'fixture-turn'), workspace=self.workspace,
                run_tag='0' * 32, deadline_ns=time.monotonic_ns() + 60_000_000_000, networked=False)
        self.journal.helpers(old.token, 'gone')
        self.assertTrue(self.launcher.complete_custody(old))
        with self.assertRaisesRegex(container_launch.ContainerLaunchRefused, 'busy.*retry'):
            self.launcher.admit_dispatch('hrn_' + '9' * 48, 'codex', 'a' * 64)
        successor.reserve_writer()
        token = write_intent(self.launcher, run_handle='hrn_' + '7' * 48)
        bridge = 'brg_' + '7' * 32
        self.journal.admitted(token, bridge, deadline_ms())
        started = self.launcher.start_runner(bridge, 'successor', provider='codex',
            command=('/usr/local/bin/codex', 'fixture-turn'), workspace=self.workspace,
            run_tag='0' * 32, deadline_ns=time.monotonic_ns() + 60_000_000_000, networked=False)
        self.assertFalse(self.free('codex'), 'successor keeps the transferred writer')
        r._release_pending_writer()
        self.assertFalse(self.free('codex'), 'pending cleanup cannot release started custody')
        self.assertTrue(self.launcher.stop(started, 'run_ended'))
        self.assertTrue(self.launcher.complete_custody(started))
        self.assertTrue(self.free('codex'))

    def test_cancelled_same_provider_successor_preserves_predecessor_custody(self):
        r, successor = self.same_provider_successor()
        marker = self.store.root / 'login-locks' / 'codex-reader.lock'
        before = marker.read_bytes()
        self.assertIn(b'container:', before)
        r._release_pending_writer()
        self.assertEqual(before, marker.read_bytes(), 'cancelling a successor preserves durable old custody')
        self.assertFalse(self.free('codex'))
        old = r.session.adapter._started
        self.assertTrue(self.launcher.stop(old, 'run_ended'))
        self.assertTrue(self.launcher.complete_custody(old))
        self.assertTrue(self.free('codex'))

    def refused_begin(self, gate):
        r = self.lifetime_runner()
        r._prepare_runner_writer('claude')
        self.assertFalse(self.free('claude'))
        r.stopping = mock.Mock(return_value=gate == 'stop')
        r._replacement_allowed = mock.Mock(return_value=gate != 'replacement')
        r.weighted_usage = mock.Mock(return_value=gate in ('unmeasured', 'window'))
        r.codex_unavailable_reason = mock.Mock(return_value='no measurement' if gate == 'unmeasured' else None)
        r.window = {}
        r.clock = time.time
        r.alert = mock.Mock()
        r._defer_start = mock.Mock()
        r._launch_usage_block = mock.Mock(return_value='usage full' if gate == 'usage' else None)
        with mock.patch.object(runner.orch_codex_usage, 'window_over', return_value=('full', 123)):
            result = r.begin_session('claude', 'resumed-model', 'high', 'continue')
        self.assertEqual(gate == 'window', result)
        self.assertTrue(self.free('claude'), 'early begin_session refusal must release the successor immediately')
        self.assertIsNone(r._reserved_runner_adapter)
        self.assertEqual([], self.podman.commands('create'))

    def test_stop_releases_reserved_successor_immediately(self):
        self.refused_begin('stop')

    def test_usage_refusal_releases_reserved_successor_immediately(self):
        self.refused_begin('usage')

    def test_failed_replacement_releases_reserved_successor_immediately(self):
        self.refused_begin('replacement')

    def test_unmeasured_usage_releases_reserved_successor_immediately(self):
        self.refused_begin('unmeasured')

    def test_deferred_window_releases_reserved_successor_immediately(self):
        self.refused_begin('window')

    def completed_adapter(self):
        adapter = self.adapter()
        adapter._started = self.start()
        self.assertTrue(self.launcher.stop(adapter._started, 'run_ended'))
        self.assertTrue(self.launcher.complete_custody(adapter._started))
        self.assertTrue(self.free('codex'))
        return adapter

    def test_completed_transport_cannot_authorize_capacity(self):
        r = self.lifetime_runner()
        r.session.adapter = self.completed_adapter()
        self.assertFalse(r._lifetime_call('capacity'), 'an old started handle is not a writer reservation')
        r.lifetime.capacity.assert_not_called()
        self.assertTrue(self.free('codex'))

    def test_completed_transport_cannot_authorize_checkpoint(self):
        r = self.lifetime_runner()
        r.session.adapter = self.completed_adapter()
        self.assertFalse(r._lifetime_call('checkpoint', {}), 'checkpoint may itself consume capacity')
        r.lifetime.checkpoint.assert_not_called()

    def test_completed_same_provider_handoff_reserves_fresh_writer(self):
        r = self.lifetime_runner()
        r.session.adapter = self.completed_adapter()
        successor = self.adapter('codex', 'fresh')
        r.registry.resolve_provider.return_value.open_runner_session.return_value = successor
        def capacity(*args):
            self.assertFalse(self.free('codex'), 'completed predecessor cannot authorize successor capacity')
            return True
        r.lifetime.handoff.side_effect = capacity
        self.assertTrue(r._lifetime_call('handoff', {'provider': 'codex'}, {}))
        self.assertIs(successor, r._reserved_runner_adapter)

    def test_dispatch_contention_refuses_before_registration_without_rerouting(self):
        from codex_agents import project_driver
        from codex_agents.history_contracts import HistoryError
        self.reserve('codex')
        driver = project_driver.RunDriver.__new__(project_driver.RunDriver)
        driver._containers, driver._runs = self.launcher, {}
        driver._dispatch = SimpleNamespace(_jobs={})
        driver._scope = object()
        prospective = SimpleNamespace(route={'provider': 'codex'}, snapshot=lambda: None)
        values = dict.fromkeys(project_driver._REGISTER_FIELDS)
        values.update(purpose='register', host_client='codex-host-v1', assignment={'attempt': 1}, run_id='run-1')
        with mock.patch.object(project_driver, 'open_inputs_digest', return_value='digest'), \
                mock.patch.object(project_driver, 'OpenScopeContext', return_value=prospective), \
                mock.patch.object(LoginStore, 'bound_identity', return_value='a' * 64), \
                mock.patch.object(driver, '_submit_registration') as submit:
            with self.assertRaisesRegex(HistoryError, 'busy.*retry'):
                driver._register(('hrn_' + '1' * 48, 1), 'digest', values, 'codex-host-v1',
                    account_identity={'codex': {'identity_available': True, 'account_fingerprint': 'a' * 64}})
        submit.assert_not_called()
        self.assertEqual({}, driver._runs)
        self.assertEqual({}, driver._dispatch._jobs)
        self.assertTrue(self.free('claude'))

    def review_contention(self, step, *, alternate=False):
        from codex_agents import review_runner
        from tests.test_review_runner import ReviewRunnerTests, FakeCli, ROUTE
        case = ReviewRunnerTests('runTest')
        case.setUp()
        self.addCleanup(case.doCleanups)
        case.state = case.state.resolve()
        if step == 'verify':
            case.run_step('worker', FakeCli())
        # The route is selected by the task router before admission. Verification's worker is Codex.
        selected = 'claude' if step == 'verify' or alternate else 'codex'
        busy = 'codex' if alternate else selected
        self.reserve(busy)
        fake = FakeCli()
        def cli(name, *args):
            answer = fake(name, *args)
            if name == 'learning-route':
                return {**ROUTE, 'provider': selected}
            if name == 'learning-open-host-run':
                try:
                    self.launcher.admit_dispatch('hrn_' + '2' * 48, selected, 'a' * 64)
                except container_launch.ContainerLaunchRefused as error:
                    return {'ready': False, 'reason_code': error.reason, 'error': str(error)}
            return answer
        with mock.patch.object(LoginStore, 'bound_identity', return_value='a' * 64):
            if alternate:
                result = case.run_step(step, cli)
                self.assertEqual(selected, result['provider'])
                self.assertIn('dispatch', fake.calls)
            else:
                with self.assertRaises(review_runner.ReviewError) as caught:
                    case.run_step(step, cli)
                self.assertEqual('cocolo_login_busy', caught.exception.reason_code)
                self.assertNotIn('dispatch', fake.calls)
                self.assertEqual(1, fake.calls.count('learning-route'))
                self.assertRegex(str(caught.exception), 'busy.*retry', 'review caller must retain a plain retry refusal')
        self.assertEqual([], self.podman.commands('create'))

    def test_review_contention_reports_plain_retry_without_switching(self):
        self.review_contention('worker')

    def test_verify_contention_reports_plain_retry_without_switching(self):
        self.review_contention('verify')

    def test_review_task_authorized_alternative_route_uses_available_provider(self):
        self.review_contention('worker', alternate=True)
