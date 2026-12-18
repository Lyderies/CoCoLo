"""BATCH-0888-1, BATCH-0888-2 (docs/requirements/batch0888/MERGE-BRIEF.md, "Corrections after the merge review"): the
restart's stop and the update's idle-only stop meet against the REAL launch journal (its `_gate`, launch gate and commit
window), the real run driver's delegation and `busy`, and the service host's real serve pass and act point. The host
and its request path are those of test_batch0888_stop_kinds (a host built without sockets)."""
import contextlib
import os
from pathlib import Path
import tempfile
import threading
import time
from types import SimpleNamespace
import unittest
from unittest import mock

from test_framework import requirements

import tests.support  # noqa: F401  (the native package import path)
from tests.support import SHORT_TMP
from tests import test_batch0888_stop_kinds as stop_kinds  # the module: its tests are not run again here
from tests.test_launch_journal import BRIDGE, claimed

from codex_agents import launch_journal, service_restart
from codex_agents.hosts import CODEX_HOST_CLIENT, OWNER_CLIENT
from codex_agents.launch_journal import JournalError, LaunchJournal
from codex_agents.project_driver import RunDriver
from codex_agents.service_host import ProjectServiceHost

WHY = "Component: a launch on another thread competes with the serve loop's restart decision on the real launch journal's lock (a bounded join proves it waits), with the journal's clock moved by the test."
ask = stop_kinds.StopKindsTests.request  # a request as the service's writer thread authorizes it


class _Clock:
    """The launch journal's monotonic clock, moved on by the test (its other time functions are the real ones)."""

    def __init__(self):
        self.offset = 0.0

    def monotonic(self):
        return time.monotonic() + self.offset

    def __getattr__(self, name):
        return getattr(time, name)


class RealJournalStopKindsTests(unittest.TestCase):
    """Merge review C1/C3 (040-batch0888-merge-review): the two stop kinds meet against the REAL launch journal (its
    `_gate`, launch gate and commit window) and the real run driver's delegation and `busy`, with the service host's
    real serve pass (`serve_once`) and act point (`service_stop_due`). Only the frontend and the runtime's thread pool
    are stand-ins; held work is a job in the runtime's own job table, read by the real `work_held`."""

    def setUp(self):
        temporary = tempfile.TemporaryDirectory(dir=SHORT_TMP)
        self.addCleanup(temporary.cleanup)
        self.root = Path(os.path.realpath(temporary.name))
        self.clock = _Clock()
        patcher = mock.patch.object(launch_journal, 'time', self.clock)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.journal = LaunchJournal(self.root / 'launches')
        self.addCleanup(self.journal.release)
        claimed(self.journal)  # a claimed run: no child yet (never blocks a restart); its spawn is a launch
        driver = RunDriver.__new__(RunDriver)
        driver._journal, driver._usage, driver._runs = self.journal, {}, {}
        driver.step = lambda: None
        runtime = (self.root / 'rt')
        runtime.mkdir(mode=0o700)
        host = ProjectServiceHost.__new__(ProjectServiceHost)
        host._pid, host._thread, host._closed = os.getpid(), threading.current_thread(), False
        host._stop_gate, host._work_seen, host._update_stop_requested = threading.Lock(), True, False
        host._frontend = mock.Mock()
        host._runtime = SimpleNamespace(pool=SimpleNamespace(_jobs={}), persistence=SimpleNamespace(_jobs={}),
                                        run_once=lambda: None)
        host._driver = driver
        host._endpoints = {kind: runtime / name for kind, name in
                           (('control', 'c.sock'), ('project', 'p.sock'), ('driver', 'd.sock'))}
        self.host, self.runtime = host, runtime
        host.serve_once()  # a first finished pass that held no work

    def restart_stop(self):
        """learning-restart-service's stop with the journal's real proof digest and the command's deadline."""
        digest = launch_journal.proof_digest(self.journal.directory)
        self.assertIsNotNone(digest)
        payload = {'proof_digest': digest, 'decide_by_ms': time.time_ns() // 1_000_000 + 10_000}
        reply = ask(self.host, 'service.stop_for_restart', payload, OWNER_CLIENT)
        self.assertTrue(reply.restart_stop, 'the journal refused the restart')
        return payload

    def update_stop(self):
        return ask(self.host, 'service.stop_for_update', {}, OWNER_CLIENT)

    def launch(self):
        """The run's spawn, the step before its child is created: 'launched', or 'refused' by the closed gate."""
        try:
            self.journal.spawning(BRIDGE)
        except JournalError as error:
            self.assertIn('closed for a restart', str(error))
            return 'refused'
        return 'launched'

    def past_the_window(self):
        self.clock.offset += launch_journal.RESTART_COMMIT_SECONDS + 1

    def compete_at_the_commit(self):
        """A launch on another thread arriving exactly while the serve loop decides the restart's stop: it waits on
        the journal's `_gate` (held through the window check and the commit) and is decided by that outcome."""
        outcomes, real = [], self.journal.commit_restart_stop

        def commit():
            with self.journal._gate:
                competitor = threading.Thread(target=lambda: outcomes.append(self.launch()))
                competitor.start()
                competitor.join(0.2)
                self.assertTrue(competitor.is_alive(), 'a launch went past the journal gate during the decision')
                result = real()
            competitor.join(10)
            self.assertFalse(competitor.is_alive())
            return result
        self.journal.commit_restart_stop = commit
        return outcomes

    @requirements('BATCH-0888-1', 'BATCH-0888-2', why_not_scenario=WHY)
    def test_C1a_a_pending_restart_then_an_idle_only_update_granted_and_committed_is_one_stop_the_update(self):
        request = self.restart_stop()
        self.assertEqual('refused', self.launch(), 'the accepted restart did not close the launch gate')
        self.assertIsNotNone(self.update_stop(), 'a pending restart refused the idle-only update grant')
        self.assertEqual('if_idle', self.host._update_stop_requested)
        self.assertTrue(self.host.service_stop_due())
        self.assertEqual('idle', self.host._update_stop_requested, 'the idle-only grant was not committed')
        self.assertIsNone(ask(self.host, 'history.read_record', {'record_id': 'rec_' + '1' * 32},
                                                 CODEX_HOST_CLIENT), 'a service committed to its update stop admitted work')
        self.assertFalse(getattr(self.host, '_restart_stop_requested', False), 'the superseded restart was not withdrawn')
        self.assertTrue(self.host.service_stop_due(), 'the committed update stop was not kept')
        # Until the service has left, its gate stays closed (nothing launches while it stops) ...
        self.assertEqual('refused', self.launch())
        # ... and the restart's own stop was never begun: once its window ends the gate is open, so only one stop
        # (the update's) was acted on.
        self.past_the_window()
        self.assertEqual('launched', self.launch(), "the restart's own stop was acted on as well")
        # C3: the restart's command is told the update's stop, not its own, stopped the service.
        self.assertTrue(service_restart._superseded(self.runtime, **request))
        self.assertFalse((self.runtime / service_restart.RESTART_SUPERSEDED).exists(), 'the record was not consumed')

    @requirements('BATCH-0888-1', why_not_scenario=WHY)
    def test_C1b_a_launch_competing_with_an_expired_restart_window_is_not_refused_and_nothing_is_committed(self):
        self.restart_stop()
        self.past_the_window()
        outcomes = self.compete_at_the_commit()
        self.assertFalse(self.host.service_stop_due(), 'a restart stop was begun past its window')
        self.assertEqual(['launched'], outcomes, 'the withdrawn restart still refused a launch')
        self.assertFalse(getattr(self.host, '_restart_stop_requested', False))
        self.assertFalse(self.host.service_stop_due())

    @requirements('BATCH-0888-1', why_not_scenario=WHY)
    def test_C1b_a_launch_competing_with_the_restart_commit_is_refused_for_good(self):
        request = self.restart_stop()
        outcomes = self.compete_at_the_commit()
        self.assertTrue(self.host.service_stop_due(), 'the accepted restart did not begin inside its window')
        self.assertEqual(['refused'], outcomes, 'a launch went ahead as the restart stop was committed')
        self.past_the_window()
        self.assertEqual('refused', self.launch(), 'the committed restart gate reopened')
        self.assertFalse(service_restart._superseded(self.runtime, **request), 'its own stop reported as superseded')

    @requirements('BATCH-0888-1', why_not_scenario=WHY)
    def test_C1c_held_work_seen_by_a_serve_pass_cancels_the_update_grant_and_the_pending_restart_begins(self):
        request = self.restart_stop()
        self.update_stop()
        self.host._runtime.pool._jobs['run'] = object()  # work admitted: the stuck run a restart is for
        self.host.serve_once()
        self.assertIs(False, self.host._update_stop_requested, 'held work did not cancel the idle-only grant')
        self.assertTrue(self.host._restart_stop_requested, 'the serve pass withdrew the accepted restart')
        self.assertEqual('refused', self.launch(), "the serve pass reopened the restart's launch gate")
        self.assertTrue(self.host.service_stop_due(), 'the restart did not begin inside its window')
        self.past_the_window()
        self.assertEqual('refused', self.launch(), 'the restart stop was not committed')
        self.assertFalse(service_restart._superseded(self.runtime, **request))

    @requirements('BATCH-0888-1', 'BATCH-0888-2', why_not_scenario=WHY)
    def test_C1c_an_idle_serve_pass_keeps_both_and_the_update_stop_wins(self):
        request = self.restart_stop()
        self.update_stop()
        self.host.serve_once()
        self.assertEqual('if_idle', self.host._update_stop_requested)
        self.assertTrue(self.host._restart_stop_requested)
        self.assertTrue(self.host.service_stop_due())
        self.assertEqual('idle', self.host._update_stop_requested)
        self.past_the_window()
        self.assertEqual('launched', self.launch(), "the restart's own stop was acted on as well")
        self.assertTrue(service_restart._superseded(self.runtime, **request))

    def command(self, *, with_update):
        """learning-restart-service's stop (`service_restart._stop`) sent to this host: the service accepts it and,
        `with_update`, an idle-only update grant arrives before the act point; the service then leaves (there is no
        host lock here: 'absent', as after the service released it)."""
        host = self.host

        class Client:
            def __init__(self, *arguments, **options):
                pass

            def _call(self, operation, identity, payload):
                reply = ask(host, operation, payload, OWNER_CLIENT)
                if with_update:
                    ask(host, 'service.stop_for_update', {}, OWNER_CLIENT)
                if not host.service_stop_due():
                    raise AssertionError('the service did not stop')
                return {'stopping': reply.restart_stop is True}

        scope = SimpleNamespace(project_id='prj_' + '1' * 32, runtime_digest='a' * 64)
        digest = launch_journal.proof_digest(self.journal.directory)
        with mock.patch('codex_agents.takeover_preflight.client_paths'), \
                mock.patch('codex_agents.service_enrollment.read_capability'), \
                mock.patch('codex_agents.client_runtime.enroll_clients'), \
                mock.patch('codex_agents.history_api.HistoryClient', Client):
            return service_restart._stop(None, None, scope, None, self.runtime, digest)

    @requirements('BATCH-0888-2', why_not_scenario=WHY)
    def test_C3_the_restart_command_reports_that_the_update_stop_not_its_own_stopped_the_service(self):
        self.assertEqual('superseded', self.command(with_update=True))
        self.assertEqual('service_stopped_for_update', service_restart.STOP_REFUSALS['superseded'])
        self.assertIn('not through this command', service_restart.REASONS['service_stopped_for_update'])

    @requirements('BATCH-0888-2', why_not_scenario=WHY)
    def test_C3_the_restarts_own_stop_is_still_reported_stopped_whatever_earlier_record_is_left(self):
        digest = launch_journal.proof_digest(self.journal.directory)
        service_restart.note_superseded(self.runtime, digest, 1)  # an earlier request's record (another deadline)
        self.assertEqual('stopped', self.command(with_update=False))


    # Final review (040-batch0888-final-run-20261206-155448) R1-R3, BATCH-0888-3: the command reports who stopped the
    # service only from what the service positively recorded, and a stop it cannot attribute is said to be unknown.

    def stop_command(self, *, with_update, between=None, lock='absent', wait=0.3):
        """`service_restart._stop` against this host, as `command` does, with `between` run after the service accepted
        the restart and before its act point, and the host lock as `lock` says: 'absent' (the service left), 'held'
        (still held by a process: the old service, or the update's new one) or 'unknown' (cannot be checked)."""
        host = self.host

        class Client:
            def __init__(self, *arguments, **options):
                pass

            def _call(self, operation, identity, payload):
                reply = ask(host, operation, payload, OWNER_CLIENT)
                if with_update:
                    ask(host, 'service.stop_for_update', {}, OWNER_CLIENT)
                if between is not None:
                    between()
                if not host.service_stop_due():
                    raise AssertionError('the service did not stop')
                return {'stopping': reply.restart_stop is True}

        scope = SimpleNamespace(project_id='prj_' + '1' * 32, runtime_digest='a' * 64)
        digest = launch_journal.proof_digest(self.journal.directory)
        held = None
        if lock == 'held':
            from codex_agents.project_host_client import HOST_LOCK
            import fcntl
            held = os.open(self.runtime / HOST_LOCK, os.O_RDWR | os.O_CREAT, 0o600)
            fcntl.flock(held, fcntl.LOCK_EX)
        try:
            with contextlib.ExitStack() as stack:
                for target in ('codex_agents.takeover_preflight.client_paths',
                               'codex_agents.service_enrollment.read_capability',
                               'codex_agents.client_runtime.enroll_clients'):
                    stack.enter_context(mock.patch(target))
                stack.enter_context(mock.patch('codex_agents.history_api.HistoryClient', Client))
                stack.enter_context(mock.patch.object(service_restart, 'STOP_WAIT_SECONDS', wait))
                if lock == 'unknown':
                    stack.enter_context(mock.patch.object(service_restart, '_host_lock', return_value='unknown'))
                return service_restart._stop(None, None, scope, None, self.runtime, digest)
        finally:
            if held is not None:
                os.close(held)

    def records(self):
        return sorted(path.name for path in self.runtime.iterdir() if path.name.startswith('restart-'))

    @requirements('BATCH-0888-3', why_not_scenario=WHY)
    def test_R1_the_restarts_own_stop_is_reported_stopped_because_the_service_recorded_it(self):
        real, seen = service_restart._stop_record, []

        def read(directory, name, *request):
            seen.append(self.records())  # what the service left when the command saw its lock released
            return real(directory, name, *request)
        with mock.patch.object(service_restart, '_stop_record', read, create=True):
            self.assertEqual('stopped', self.stop_command(with_update=False))
        # Recorded by the service before it left (before its host lock was released), and only that record.
        self.assertEqual(['restart-committed.json'], seen[0] if seen else [], 'the committed stop was not recorded')
        self.assertEqual([], self.records(), 'the command did not consume its own record')

    @requirements('BATCH-0888-3', why_not_scenario=WHY)
    def test_R1_the_restarts_own_stop_whose_record_could_not_be_written_is_not_reported_stopped(self):
        with mock.patch.object(service_restart, 'note_restart_committed', side_effect=OSError('disk full'),
                               create=True):
            outcome = self.stop_command(with_update=False)
        self.assertEqual('unattributed', outcome, 'a stop the service did not record was reported as its own')

    @requirements('BATCH-0888-3', why_not_scenario=WHY)
    def test_R1_an_update_stop_whose_superseded_record_could_not_be_written_is_not_reported_stopped(self):
        with mock.patch.object(service_restart, 'note_superseded', side_effect=OSError('disk full')):
            outcome = self.stop_command(with_update=True)
        self.assertEqual('unattributed', outcome, "an update's stop was reported as the restart's own")

    @requirements('BATCH-0888-3', why_not_scenario=WHY)
    def test_R1_an_update_stop_with_no_recorded_request_is_not_reported_stopped(self):
        def lose_the_request():
            self.host._restart_request = None
        self.assertEqual('unattributed', self.stop_command(with_update=True, between=lose_the_request))

    @requirements('BATCH-0888-3', why_not_scenario=WHY)
    def test_R1_a_valid_superseded_record_whose_removal_fails_is_still_reported_superseded(self):
        unlink, os_unlink = Path.unlink, os.unlink

        def refuse(path, *arguments, **options):
            if Path(path).name == service_restart.RESTART_SUPERSEDED:
                raise PermissionError('cannot remove')
            return (unlink if isinstance(path, Path) else os_unlink)(path, *arguments, **options)
        with mock.patch.object(Path, 'unlink', refuse), mock.patch('os.unlink', refuse):
            outcome = self.stop_command(with_update=True)
        self.assertEqual('superseded', outcome, 'a failed clean-up turned a valid record into another outcome')

    @requirements('BATCH-0888-3', why_not_scenario=WHY)
    def test_R1_each_outcome_is_reported_with_its_own_plain_reason(self):
        self.assertEqual({'superseded': 'service_stopped_for_update',
                          'superseded_unconfirmed': 'service_update_stop_unconfirmed',
                          'unattributed': 'service_stop_cause_unknown'},
                         {key: service_restart.STOP_REFUSALS.get(key)
                          for key in ('superseded', 'superseded_unconfirmed', 'unattributed')})
        unknown = service_restart.REASONS['service_stop_cause_unknown']
        self.assertIn('could not confirm', unknown)
        self.assertIn('has stopped', unknown)
        unconfirmed = service_restart.REASONS['service_update_stop_unconfirmed']
        self.assertIn('not yet confirmed', unconfirmed)
        self.assertNotIn('stopped for', unconfirmed)

    @requirements('BATCH-0888-3', why_not_scenario=WHY)
    def test_R2_an_update_takeover_with_the_host_lock_still_held_at_the_deadline_is_not_reported_stopped(self):
        for lock in ('held', 'unknown'):
            with self.subTest(lock=lock):
                if lock == 'unknown':
                    self.setUp()  # a fresh service for the second request
                self.assertEqual('superseded_unconfirmed', self.stop_command(with_update=True, lock=lock),
                                 'the service was said to have stopped while its lock was not seen released')
                self.assertEqual([], self.records())

    @requirements('BATCH-0888-3', why_not_scenario=WHY)
    def test_R3_an_update_stop_acted_on_before_the_restart_flag_is_set_is_reported_superseded(self):
        """The verifier's race: the journal closes the launch gate for the restart on the writer thread, and the
        owner thread acts on a due update stop before the restart's request is recorded under the stop gate."""
        real = self.journal.close_for_restart
        acted = []

        def close_then_the_owner_thread_acts(*arguments, **options):
            result = real(*arguments, **options)
            acted.append(self.host.service_stop_due())
            return result
        self.update_stop()
        self.journal.close_for_restart = close_then_the_owner_thread_acts
        request = self.restart_stop()
        self.assertEqual([True], acted, "the update's stop was not acted on inside the window")
        self.assertEqual('idle', self.host._update_stop_requested)
        self.assertTrue(service_restart._superseded(self.runtime, **request),
                        'the restart request recorded after the update stop won was not reported superseded')



if __name__ == '__main__':
    unittest.main()
