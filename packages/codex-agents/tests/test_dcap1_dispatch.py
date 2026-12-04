"""D-CAP-1 (decisions 1044, 1051, 1052; docs/requirements/dcap1): a refused dispatch names its cause and never holds
capacity until a service restart.

Integration stage: the in-process collector, account and project services (DriverHarness, the HostSlotHarness
helpers), the real CLI. The only injected fault is the child path's result preparation raising (what made
tonight's runs' worker packets carry no body), or a refused run-driver exchange; everything after it is the product's
own steps. The service is never restarted in these tests (`self.replacements` stays empty).
"""
import sqlite3
import tempfile
import threading
import time
import unittest
from concurrent.futures import Future
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from test_framework import requirements

from tests import test_review_runner
from tests.test_host_slots import HostSlotHarness
from tests.test_project_driver import DriverHarness

from codex_agents import (client_runtime, codex_worker, dispatch_api, launch_journal, prepared_dispatch, project_driver,
                          result_persistence, review_runner)
from codex_agents.history_contracts import HistoryError
from codex_agents.service_transport import ServiceTransportError


def child_returns_no_result():
    """The child runs and exits, then its result preparation fails: the worker packet has an error code, no body."""
    return mock.patch.object(codex_worker, '_PREPARE_RESULT', side_effect=RuntimeError('child path failed'))


class DcapHarness(HostSlotHarness):
    def history(self):
        path = self.state.root / 'projects' / self.project_id / 'history.sqlite3'
        return sqlite3.connect('file:' + str(path) + '?mode=ro', uri=True)

    def in_flight(self):
        return self.cli('learning-status')['project_capacity']['results_in_flight']['live']

    def close(self, orchestration, expected=0):
        return self.cli('learning-close-orchestration', '--orchestration-handle', orchestration, '--status', 'failed',
                        '--expected-sequence', '1', expected=expected)

    def finished_unclosed_review(self):
        """A review that finished and was recorded, its orchestration still open: its result stays (as tonight)."""
        self.succeed()
        run = self.open_run()
        code, dispatched = self.dispatch(run)
        self.assertEqual((0, 'result'), (code, dispatched.get('bridge_report', {}).get('outcome')), dispatched)
        self.record(run[0], run[1], run[3], dispatched)
        self.wait_released(1)
        return run

    def refused_review(self):
        run = self.open_run()
        with child_returns_no_result():
            code, refused = self.dispatch(run)
        self.assertEqual((2, 'dispatch_unavailable'), (code, refused.get('reason_code')), refused)
        return run, refused


class DispatchRefusalSequenceTests(DcapHarness):
    @requirements('DCAP1-1', 'DCAP1-2', 'DCAP1-4',
                  why_not_scenario='Tonight\'s sequence end to end: real CLI, service, account and store capacity.')
    def test_DCAP1_4_two_refused_reviews_then_a_third_is_admitted_without_a_restart(self):
        self.finished_unclosed_review()
        first, refused = self.refused_review()
        # DCAP1-1: the refusal says why: the dispatch stopped, because the child's worker returned no result.
        self.assertEqual(('dispatch_stopped', 'worker_failed'), (refused.get('cause'), refused.get('detail')), refused)
        # DCAP1-2: by the time the refusal is answered this service has settled the run, so the orchestration the
        # caller opened closes at once (tools/cocolo-review.sh's close-after-refusal, refused on the base).
        self.close(first[2])
        second, refused = self.refused_review()  # the retry, as tools/cocolo-review.sh's next review did
        self.assertEqual(('dispatch_stopped', 'worker_failed'), (refused.get('cause'), refused.get('detail')), refused)
        self.close(second[2])
        # Account slots and the store's reservations are free, with no service restart (in flight once the store's
        # expiry pass retires the settled reservations).
        self.assertEqual(0, self.account_slots())
        self.wait_for(lambda: self.in_flight() == 0, seconds=60)
        # The third review is admitted and returns its result (on the base: result_capacity_busy).
        self.succeed()
        run = self.open_run()
        code, dispatched = self.dispatch(run)
        self.assertEqual((0, 'result'), (code, dispatched.get('bridge_report', {}).get('outcome')), dispatched)
        self.assertEqual([], self.replacements)
        self.assertEqual(1, len(self.hosts))

    @requirements('DCAP1-1', why_not_scenario='Run status and learning-status of the same real refused run.')
    def test_DCAP1_1_run_status_and_learning_status_name_the_cause(self):
        run, _ = self.refused_review()
        self.wait_for(lambda: self.account_slots() == 0, seconds=60)
        status = self.cli('learning-run-status', '--orchestration-handle', run[2], '--run-handle', run[3])
        self.assertEqual({'reason_code': 'run_dispatch_failed', 'cause': 'worker_failed'}, status.get('run_failure'),
                         status)
        service = self.cli('learning-status')['project_service']
        failure = service.get('last_dispatch_failure') or {}
        self.assertEqual(('run_dispatch_failed', 'worker_failed'), (failure.get('reason_code'), failure.get('cause')),
                         service)
        self.assertIn('worker_failed', service['summary'])


class StuckAttemptTests(DcapHarness):
    @requirements('DCAP1-3', why_not_scenario='A real stuck run (as the 0.8.85 service holds them) and the real journal proof.')
    def test_DCAP1_3_an_already_stuck_attempt_is_settled_at_the_next_check_with_process_proof(self):
        # The state tonight's service holds: the dispatch job went unknown, the run stays `ready` (detection held off,
        # as in code without it), every reservation held, the orchestration not closable.
        with mock.patch.object(project_driver.RunDriver, '_dispatch_stopped', return_value=None):
            run, _ = self.refused_review()
            host = self.hosts[-1]
            stuck = [r for r in host._driver._runs.values() if r.key[0] == run[3]][0]
            self.assertEqual('ready', stuck.state)
            self.assertEqual(1, self.account_slots())
            self.assertEqual('history_orchestration_pending', self.close(run[2], expected=2)['reason_code'])
            bridge_run_id = stuck.receipt['bridge_run_id']
        # Without the proof that no process of it is left, nothing is released, however long it waits.
        proofs = []
        original = launch_journal.LaunchJournal.process_gone

        def recorded(journal, key):
            original(journal, key)
            proofs.append(key)
        with mock.patch.object(launch_journal, 'tree_state', return_value='alive'):
            self.cli('learning-status')
            time.sleep(2)
            self.assertEqual(1, self.account_slots())
        # The next check finds it and settles it on the launch journal's process proof; nothing is restarted.
        with mock.patch.object(launch_journal.LaunchJournal, 'process_gone', recorded):
            self.cli('learning-status')
            self.wait_for(lambda: self.account_slots() == 0, seconds=60)
        self.assertEqual([bridge_run_id], proofs)
        self.close(run[2])
        with self.history() as db:
            kind = db.execute("SELECT release_kind FROM project_holds WHERE kind='reservation' AND identity=?",
                              (bridge_run_id,)).fetchone()[0]
        self.assertIn(kind, {'lost', 'crashed'})
        self.assertEqual([], self.replacements)


class ClientCauseTests(DcapHarness):
    @requirements('DCAP1-1', why_not_scenario='Real CLI reply with the run driver exchange refused at the transport.')
    def test_DCAP1_1_a_prepare_exchange_failure_names_its_cause(self):
        run = self.open_run()
        from codex_agents.service_transport import ServiceTransportError
        with mock.patch.object(client_runtime, '_run_driver', side_effect=ServiceTransportError('service_refused_late')):
            code, refused = self.dispatch(run)
        self.assertEqual((2, 'dispatch_unavailable'), (code, refused.get('reason_code')), refused)
        self.assertEqual(('prepare_unreachable', 'service_refused_late'), (refused.get('cause'), refused.get('detail')),
                         refused)

    @requirements('DCAP1-1', why_not_scenario='Real CLI reply for a driver refusal code outside the start reasons.')
    def test_DCAP1_1_a_prepare_refusal_keeps_the_drivers_code(self):
        run = self.open_run()
        with mock.patch.object(client_runtime, '_run_driver',
                               return_value={'protocol': 1, 'state': 'refused', 'reason_code': 'history_conflict'}):
            code, refused = self.dispatch(run)
        self.assertEqual((2, 'dispatch_unavailable'), (code, refused.get('reason_code')), refused)
        self.assertEqual(('prepare_refused', 'history_conflict'), (refused.get('cause'), refused.get('detail')), refused)

    @requirements('DCAP1-1', 'DCAP1-2', why_not_scenario='A claimed run its client never dispatched, real services.')
    def test_DCAP1_2_a_ready_run_never_dispatched_is_failed_and_settled(self):
        run = self.open_run()
        self.succeed()
        # Its client gives up after the run is ready, before any submit (paths C1-C4 of ANALYSIS.md).
        from codex_agents import dispatch_api
        from codex_agents.service_transport import ServiceTransportError

        with mock.patch.object(dispatch_api, 'exchange_frame', side_effect=ServiceTransportError('transport_unavailable')):
            code, refused = self.dispatch(run)
        self.assertEqual(('submit_unreachable', 'transport_unavailable'),
                         (refused.get('cause'), refused.get('detail')), refused)
        self.assertEqual(1, self.account_slots())
        with mock.patch.object(project_driver, 'PREPARE_WAIT_SECONDS', 0):
            self.wait_for(lambda: self.account_slots() == 0, seconds=60)
        self.close(run[2])
        _, status = self.attempt('learning-run-status', '--orchestration-handle', run[2], '--run-handle', run[3])
        self.assertEqual({'reason_code': 'run_dispatch_failed', 'cause': 'dispatch_never_submitted'},
                         status.get('run_failure'), status)


class ReviewReplyCauseTests(unittest.TestCase):
    """The learning-review reply (tools/cocolo-review.sh saves it as worker-reply.txt) carries the step's cause.
    The review runner's own fixture (its setUp and step runner), without running its tests again here."""
    setUp = test_review_runner.ReviewRunnerTests.setUp
    guard_real_state = test_review_runner.ReviewRunnerTests.guard_real_state
    state_kw = test_review_runner.ReviewRunnerTests.state_kw
    run_step = test_review_runner.ReviewRunnerTests.run_step

    @requirements('DCAP1-1', why_not_scenario='Unit: the review runner with its CLI replaced, the refusal placed exactly.')
    def test_DCAP1_1_a_refused_dispatch_step_stops_the_review_with_its_cause(self):
        class Refusing(test_review_runner.FakeCli):
            def __call__(self, name, *args):
                if name == 'dispatch':
                    self.calls.append(name)
                    return {'ready': False, 'reason_code': 'dispatch_unavailable', 'cause': 'dispatch_stopped',
                            'detail': 'worker_failed', 'next_step': 'run learning-run-status'}
                return super().__call__(name, *args)
        with self.assertRaises(review_runner.ReviewError) as stopped:
            self.run_step('worker', Refusing())
        self.assertEqual(('dispatch_unavailable', 'dispatch'), (stopped.exception.reason_code, stopped.exception.detail))
        self.assertEqual({'cause': 'dispatch_stopped', 'detail': 'worker_failed'}, stopped.exception.cause)

    @requirements('DCAP1-1', why_not_scenario='Unit: a reply with free text in its cause fields, placed exactly.')
    def test_DCAP1_1_free_text_in_a_reply_never_becomes_the_cause(self):
        class Refusing(test_review_runner.FakeCli):
            def __call__(self, name, *args):
                if name == 'dispatch':
                    return {'ready': False, 'reason_code': 'dispatch_unavailable', 'cause': '/Users/x/secret path',
                            'detail': 'Traceback (most recent call last)'}
                return super().__call__(name, *args)
        with self.assertRaises(review_runner.ReviewError) as stopped:
            self.run_step('worker', Refusing())
        self.assertIsNone(stopped.exception.cause)


class PendingCloseStepTests(unittest.TestCase):
    @requirements('DCAP1-2', why_not_scenario='One fixed text; the sequence test above closes right after a refusal.')
    def test_DCAP1_2_a_pending_close_says_the_same_service_settles_it_so_retry_shortly(self):
        """After D-CAP-1 the service that ran a stopped dispatch settles it itself once the launch journal proves no
        child is left; only a run of an older, stopped service still waits for the next one. The step says so (and,
        as L8.3 requires, never tells anyone to restart the service)."""
        from codex_agents import refusal_steps
        step = refusal_steps.next_step('history_orchestration_pending')
        for words in ('learning-run-status', 'same service', 'launch journal', 'no child', 'learning-close-orchestration',
                      'again shortly', 'older'):
            self.assertIn(words, step)
        self.assertNotIn('the next service settles a lost one', step)
        self.assertNotIn('restart', step)


class TimeLimitTests(unittest.TestCase):
    """Past-the-limit checks of D-CAP-1's two time bounds (lifetime_caps.json, kind `time`)."""

    @requirements('DCAP1-2', why_not_scenario='Unit: the driver step with a fake clock, placed exactly at the limit.')
    def test_DCAP1_2_a_ready_run_counts_as_never_submitted_only_from_the_prepare_wait_on(self):
        from types import SimpleNamespace
        now = [1000.0]
        dispatch = SimpleNamespace(failure=lambda handle, attempt: None, submitted=lambda handle, attempt: False)
        driver = SimpleNamespace(_dispatch=dispatch, _clock=lambda: now[0])
        run = SimpleNamespace(key=('hrn_x', 1), ready_at=1000.0)
        stopped = project_driver.RunDriver._dispatch_stopped
        now[0] = 1000.0 + project_driver.PREPARE_WAIT_SECONDS - 0.001
        self.assertIsNone(stopped(driver, run))
        now[0] = 1000.0 + project_driver.PREPARE_WAIT_SECONDS
        self.assertEqual('dispatch_never_submitted', stopped(driver, run))
        dispatch.submitted = lambda handle, attempt: True  # a dispatch was accepted: never this cause
        self.assertIsNone(stopped(driver, run))
        dispatch.failure = lambda handle, attempt: 'worker_failed'  # its job ended: at once, whatever the time
        now[0] = 1000.0
        self.assertEqual('worker_failed', stopped(driver, run))

    @requirements('DCAP1-1', why_not_scenario='Unit: the client wait with a fake clock and driver replies.')
    def test_DCAP1_1_the_wait_for_a_stopped_dispatchs_cause_ends_at_its_limits(self):
        import tempfile
        from pathlib import Path

        class Clock:
            now = 0.0

            def monotonic(self):
                return self.now

            def sleep(self, seconds):
                self.now += seconds
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        (Path(directory.name) / 'run.sock').touch()
        endpoint = str(Path(directory.name) / 'control.sock')
        unsettled = {'protocol': 1, 'state': 'failed', 'reason_code': 'run_dispatch_failed',
                     'message': client_runtime.DISPATCH_STOPPED_MESSAGE + 'worker_failed'}
        silent = {'protocol': 1, 'state': 'ready', 'reason_code': None}
        for reply, limit, expected in ((unsettled, client_runtime.DISPATCH_STOP_WAIT_SECONDS, 'worker_failed'),
                                       (silent, client_runtime.DISPATCH_CAUSE_WAIT_SECONDS, None)):
            clock = Clock()
            with self.subTest(limit=limit), mock.patch.object(client_runtime, 'time', clock), \
                    mock.patch.object(client_runtime, '_run_driver', return_value=reply):
                self.assertEqual(expected, client_runtime._dispatch_stop_cause({}, endpoint, 'hrn_x', 1, 'a' * 64))
                self.assertGreaterEqual(clock.now, limit)  # never given up before its limit
                self.assertLess(clock.now, limit + 0.2)  # and not waited past it
        clock = Clock()
        settled = {**unsettled, 'message': unsettled['message'] + client_runtime.DISPATCH_SETTLED_SUFFIX}
        with mock.patch.object(client_runtime, 'time', clock), mock.patch.object(client_runtime, '_run_driver',
                                                                                 return_value=settled):
            self.assertEqual('worker_failed', client_runtime._dispatch_stop_cause({}, endpoint, 'hrn_x', 1, 'a' * 64))
        self.assertEqual(0.0, clock.now)  # settled: answered at once


# D-CAP-1 round 2 (docs/requirements/dcap1 DCAP1-5..10; the CoCoLo freeze analysis's dcap1-coverage and prevention
# findings, its verifier's additions included).

class FakeClock:
    now = 0.0

    def monotonic(self):
        return self.now

    def sleep(self, seconds):
        self.now += seconds


def settling_driver(snapshot, entry, *, run_state=None):
    """A fake owner for `RunDriver._settle_dispatch_failed`: one run whose dispatch ended, its proofs placed exactly.
    Returns the driver, the run, the clock, the settlements started and the runs it called settled."""
    started, settled, now = [], [], [100.0]
    run = SimpleNamespace(state='failed', reason='run_dispatch_failed', dispatch_cause='worker_failed',
                          own_settled=False, receipt={'bridge_run_id': 'b' * 32}, launch_token=None, future=None,
                          own_settle=None, own_settle_at=None, own_settle_failures=0,
                          prepared_inputs=SimpleNamespace(worker='worker'), **(run_state or {}))

    def submit(function, value):
        started.append(value)
        return Future()  # still running: the step waits for it
    driver = SimpleNamespace(_clock=lambda: now[0], _runs={('hrn_x', 1): run},
                             _runtime=SimpleNamespace(pool=SimpleNamespace(snapshot=snapshot)),
                             _journal=SimpleNamespace(entry=entry, settled=mock.Mock()),
                             _sweeper=SimpleNamespace(submit=submit), _settled_own=settled.append,
                             _settle_dispatch_entry=object())
    return driver, run, now, started, settled


class SettlementFailsClosedTests(unittest.TestCase):
    """DCAP1-5 and the no-premature-release cases: the settlement step itself, with a fake owner."""

    step = staticmethod(project_driver.RunDriver._settle_dispatch_failed)

    @requirements('DCAP1-5', why_not_scenario='Unit: the pool snapshot raising exactly while the worker is queued.')
    def test_DCAP1_5_a_failing_worker_snapshot_holds_the_run_and_is_asked_again(self):
        worker = {'state': 'queued', 'raise': True}

        def snapshot(handle):
            if worker['raise']:
                raise RuntimeError('the pool could not be read')
            return {'state': worker['state']}
        claimed = {'version': 1, 'state': 'claimed', 'bridge_run_id': 'b' * 32}
        driver, run, now, started, settled = settling_driver(snapshot, lambda key: claimed)
        self.step(driver)
        # Fail closed: a worker that could not be read may be queued, so nothing is settled or released.
        self.assertEqual(([], []), (started, settled))
        self.assertIsNotNone(run.own_settle_at, 'asked again later')
        now[0] = run.own_settle_at
        worker['raise'] = False  # readable now, and still queued: still held
        self.step(driver)
        self.assertEqual(([], []), (started, settled))
        worker['state'] = 'returned'  # its worker returned: the proof-gated settlement starts
        now[0] += project_driver.SETTLE_RETRY_MAX_SECONDS
        self.step(driver)
        self.assertEqual([claimed], started)
        self.assertEqual([], settled)

    @requirements('DCAP1-6', why_not_scenario='Unit: each launch-journal state that proves nothing, placed exactly.')
    def test_DCAP1_6_no_release_without_the_journals_process_proof(self):
        from codex_agents.launch_journal import JournalError

        def corrupt(key):
            raise JournalError('journal_unreadable')
        for name, entry in (('missing', lambda key: None), ('corrupt', corrupt),
                            ('spawning', lambda key: {'version': 1, 'state': 'spawning'}),
                            ('launched', lambda key: {'version': 1, 'state': 'launched'}),
                            ('unknown version', lambda key: {'version': 2, 'state': 'claimed'})):
            with self.subTest(entry=name):
                driver, run, now, started, settled = settling_driver(lambda handle: {'state': 'returned'}, entry)
                for _ in range(3):
                    self.step(driver)
                    now[0] += project_driver.SETTLE_RETRY_MAX_SECONDS
                self.assertEqual(([], [], False), (started, settled, run.own_settled))

    @requirements('DCAP1-6', why_not_scenario='Unit: a surviving descendant (no kernel proof yet), placed exactly.')
    def test_DCAP1_6_a_surviving_descendant_keeps_the_run_held_and_asked_again(self):
        watched = {'version': 1, 'state': 'watched', 'bridge_run_id': 'b' * 32}
        driver, run, now, started, settled = settling_driver(lambda handle: {'state': 'returned'}, lambda key: watched)
        self.step(driver)
        self.assertEqual([watched], started)
        no_proof = Future()
        no_proof.set_result(None)  # `_settle_dispatch_entry`: process_gone refused (a descendant is alive)
        run.own_settle = no_proof
        self.step(driver)
        self.assertEqual(([], False, 1), (settled, run.own_settled, run.own_settle_failures))
        driver._journal.settled.assert_not_called()
        self.assertGreater(run.own_settle_at, now[0])

    @requirements('DCAP1-6', why_not_scenario="Unit: the dispatch service's answer for each ended job state.")
    def test_DCAP1_6_a_job_ended_retired_without_a_result_is_detected_like_unknown(self):
        failure = prepared_dispatch.PreparedDispatchService.failure
        for state, cause, expected in (('retired', None, 'dispatch_retired'), ('unknown', 'worker_failed', 'worker_failed'),
                                       ('unknown', None, 'dispatch_step_failed'), ('publishing', None, None),
                                       ('published', None, None), ('running', None, None)):
            with self.subTest(state=state):
                service = SimpleNamespace(_jobs={('hrn_x', 1): SimpleNamespace(state=state, cause=cause)})
                self.assertEqual(expected, failure(service, 'hrn_x', 1))


class PublicationGapTests(DcapHarness):
    @requirements('DCAP1-6', why_not_scenario='Real services: the lane left reserved, its publication refused for good.')
    def test_DCAP1_6_a_run_whose_publication_is_refused_for_good_is_settled_not_held(self):
        from codex_agents import project_history
        run = self.open_run()
        self.succeed()
        with mock.patch.object(project_history.ProjectHistory, 'publish_result',
                               side_effect=HistoryError('history_conflict')):
            code, refused = self.dispatch(run)
        self.assertEqual((2, 'dispatch_unavailable'), (code, refused.get('reason_code')), refused)
        # Before: `run_failed` with an admitted claim kept every reservation until the next service.
        self.wait_for(lambda: self.account_slots() == 0, seconds=60)
        self.wait_for(lambda: self.attempt('learning-close-orchestration', '--orchestration-handle', run[2],
                                           '--status', 'failed', '--expected-sequence', '1')[0] == 0, seconds=60)
        self.wait_for(lambda: self.in_flight() == 0, seconds=60)
        self.assertEqual([], self.replacements)

    @requirements('DCAP1-6', why_not_scenario='Real services: the job goes unknown partway through its publication.')
    def test_DCAP1_6_a_job_gone_unknown_partway_through_publication_never_holds_the_run(self):
        """The lane already holds the result once the job hands it over, so the run commits and releases."""
        original, failed = prepared_dispatch.PreparedDispatchService._advance, []

        def advance(service, job):
            if job.state == 'publishing' and not failed:
                failed.append(job.state)
                raise prepared_dispatch.DispatchError('dispatch_conflict')
            return original(service, job)
        run = self.open_run()
        self.succeed()
        with mock.patch.object(prepared_dispatch.PreparedDispatchService, '_advance', advance):
            code, refused = self.dispatch(run)
        self.assertEqual(['publishing'], failed)
        self.assertEqual((2, 'dispatch_unavailable'), (code, refused.get('reason_code')), refused)
        self.wait_for(lambda: self.account_slots() == 0, seconds=60)
        self.wait_for(lambda: self.attempt('learning-close-orchestration', '--orchestration-handle', run[2],
                                           '--status', 'failed', '--expected-sequence', '1')[0] == 0, seconds=60)
        self.assertEqual([], self.replacements)


class PublicationRetryTests(DcapHarness):
    @requirements('DCAP1-7', why_not_scenario='Real services: the lane refuses the valid result once, transiently.')
    def test_DCAP1_7_a_valid_result_whose_handover_fails_once_is_retried_and_returned(self):
        original, calls = result_persistence.ResultPersistenceLane.submit, []

        def submit(lane, handle):
            calls.append(1)
            if len(calls) == 1:
                raise HistoryError('history_service_unavailable')
            return original(lane, handle)
        launched, execute = [], codex_worker._execute

        def counted(*arguments, **options):
            launched.append(1)
            return execute(*arguments, **options)
        self.succeed()
        run = self.open_run()
        with mock.patch.object(result_persistence.ResultPersistenceLane, 'submit', submit), \
                mock.patch.object(codex_worker, '_execute', counted):
            code, dispatched = self.dispatch(run)
        self.assertEqual((0, 'result'), (code, dispatched.get('bridge_report', {}).get('outcome')), dispatched)
        self.assertGreaterEqual(len(calls), 2)
        self.assertEqual([1], launched, 'the child is never launched again')

    @requirements('DCAP1-7', why_not_scenario="Real services: the hand-over keeps failing until the run's deadline.")
    def test_DCAP1_7_the_retries_end_at_the_assignment_deadline_then_the_run_is_failed_and_settled(self):
        calls, clock = [], []

        def submit(lane, handle):
            calls.append(1)
            raise HistoryError('history_service_unavailable')

        def wall_ms():
            clock.append(1)
            return 0 if len(clock) <= 2 else 1 << 62  # inside the deadline twice, then past it
        self.succeed()
        run = self.open_run()
        with mock.patch.object(result_persistence.ResultPersistenceLane, 'submit', submit), \
                mock.patch.object(prepared_dispatch, '_wall_ms', wall_ms, create=True):
            code, refused = self.dispatch(run)
        self.assertGreaterEqual(len(calls), 2, 'retried before the deadline')
        self.assertEqual(('dispatch_stopped', 'history_service_unavailable'),
                         (refused.get('cause'), refused.get('detail')), refused)
        self.wait_for(lambda: self.account_slots() == 0, seconds=60)
        self.close(run[2])


class ClientCausePersistedTests(DcapHarness):
    @requirements('DCAP1-8', why_not_scenario='Real CLI and services: the submit exchange refused at the transport.')
    def test_DCAP1_8_a_client_cause_is_kept_in_run_status_and_learning_status_and_after_never_submitted(self):
        run = self.open_run()
        self.succeed()
        with mock.patch.object(dispatch_api, 'exchange_frame', side_effect=ServiceTransportError('transport_unavailable')):
            code, refused = self.dispatch(run)
        self.assertEqual(('submit_unreachable', 'transport_unavailable'),
                         (refused.get('cause'), refused.get('detail')), refused)
        client = {'cause': 'submit_unreachable', 'detail': 'transport_unavailable'}
        _, status = self.attempt('learning-run-status', '--orchestration-handle', run[2], '--run-handle', run[3])
        self.assertEqual(client, status.get('client_failure'), status)
        failure = self.cli('learning-status')['project_service'].get('last_dispatch_failure') or {}
        self.assertEqual(('dispatch_unavailable', 'submit_unreachable', 'transport_unavailable'),
                         (failure.get('reason_code'), failure.get('cause'), failure.get('detail')), failure)
        with mock.patch.object(project_driver, 'PREPARE_WAIT_SECONDS', 0):
            self.wait_for(lambda: self.account_slots() == 0, seconds=60)
        _, status = self.attempt('learning-run-status', '--orchestration-handle', run[2], '--run-handle', run[3])
        self.assertEqual({'reason_code': 'run_dispatch_failed', 'cause': 'dispatch_never_submitted'},
                         status.get('run_failure'), status)
        self.assertEqual(client, status.get('client_failure'), status)  # the earlier client cause is kept
        failure = self.cli('learning-status')['project_service'].get('last_dispatch_failure') or {}
        self.assertEqual(('run_dispatch_failed', 'dispatch_never_submitted', 'submit_unreachable'),
                         (failure.get('reason_code'), failure.get('cause'), failure.get('detail')), failure)


class CauseCatalogueTests(unittest.TestCase):
    @requirements('DCAP1-8', why_not_scenario='Unit: the catalogue membership rule, each source of codes placed exactly.')
    def test_DCAP1_8_a_detail_is_a_member_of_the_fixed_catalogue_never_any_identifier(self):
        for unlisted in ('looks_like_a_code_but_unlisted', 'sk_live_abc123', 'some_user', 'Traceback', '/Users/x', ''):
            with self.subTest(unlisted=unlisted):
                self.assertIsNone(dispatch_api.cause_detail(unlisted))
                self.assertIsNone(dispatch_api.DispatchError('dispatch_unavailable', cause='prepare_refused',
                                                             detail=unlisted).detail)
        self.assertIs(frozenset, type(dispatch_api.CAUSE_DETAILS))
        sources = {'run driver': project_driver.REASON_CODES,
                   'worker packet': {'worker_input_invalid', 'worker_failed', 'worker_interrupted', 'worker_unavailable',
                                     'worker_result_discarded'},
                   'service hint': {'open_service_not_running', 'open_service_hint_refused',
                                    'open_service_other_version', 'service_connection_refused'},
                   'dispatch job': dispatch_api.DISPATCH_STATES | dispatch_api.DISPATCH_REASONS
                   | {'dispatch_step_failed', 'dispatch_never_submitted', 'dispatch_retired', 'publication_failed'},
                   'causes': dispatch_api.DISPATCH_CAUSES}
        for name, codes in sources.items():
            with self.subTest(source=name):
                self.assertEqual(set(), set(codes) - dispatch_api.CAUSE_DETAILS)


class StopCauseDeadlineTests(unittest.TestCase):
    @requirements('DCAP1-9', why_not_scenario='Unit: a run-driver exchange that blocks until its own timeout, fake clock.')
    def test_DCAP1_9_each_describe_gets_only_the_remaining_wait_so_the_limit_is_never_overrun(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        (Path(directory.name) / 'run.sock').touch()
        endpoint = str(Path(directory.name) / 'control.sock')
        unsettled = {'protocol': 1, 'state': 'failed', 'reason_code': 'run_dispatch_failed',
                     'message': client_runtime.DISPATCH_STOPPED_MESSAGE + 'worker_failed'}
        clock, exchanges = FakeClock(), []

        def blocking(contexts, control, operation, run_handle, attempt, digest, context, *, timeout):
            exchanges.append((clock.now, timeout))
            clock.now += timeout  # it answers only when its own timeout ends
            return unsettled
        limit = client_runtime.DISPATCH_STOP_WAIT_SECONDS
        with mock.patch.object(client_runtime, 'time', clock), mock.patch.object(client_runtime, '_run_driver', blocking):
            self.assertEqual('worker_failed', client_runtime._dispatch_stop_cause({}, endpoint, 'hrn_x', 1, 'a' * 64))
        for started, timeout in exchanges:
            self.assertLessEqual(started + timeout, limit + 1e-6, exchanges)
        self.assertLessEqual(clock.now, limit + 0.1 + 1e-6)


class ResultHoldersTests(DcapHarness):
    @requirements('DCAP1-10', why_not_scenario='Real services: a committed unclosed result and a held running one.')
    def test_DCAP1_10_learning_status_names_each_holder_of_result_capacity(self):
        self.finished_unclosed_review()
        holders = self.cli('learning-status')['project_service'].get('result_holders')
        self.assertEqual({'live': 0, 'committed_unclosed': 1, 'retiring': 0}, holders)
        with mock.patch.object(project_driver.RunDriver, '_dispatch_stopped', return_value=None):
            self.refused_review()  # held `ready`, as the 0.8.85 service holds them
            service = self.cli('learning-status')['project_service']
        self.assertEqual({'live': 1, 'committed_unclosed': 1, 'retiring': 0}, service.get('result_holders'), service)


class LateSubmissionTests(DcapHarness):
    @requirements('DCAP1-2', why_not_scenario='Real services: a submit that arrives after the never-submitted settlement.')
    def test_DCAP1_2_a_submission_racing_the_prepare_wait_boundary_launches_nothing_after_settlement(self):
        run = self.open_run()
        self.succeed()
        launched, execute = [], codex_worker._execute

        def counted(*arguments, **options):
            launched.append(1)
            return execute(*arguments, **options)
        original = client_runtime._run_driver

        def late(contexts, control, operation, *arguments, **options):
            reply = original(contexts, control, operation, *arguments, **options)
            if operation == 'run.prepare' and reply.get('state') == 'ready':
                # The client is delayed past the boundary: the driver fails and settles the run first.
                with mock.patch.object(project_driver, 'PREPARE_WAIT_SECONDS', 0):
                    self.wait_for(lambda: self.account_slots() == 0, seconds=60)
            return reply
        with mock.patch.object(client_runtime, '_run_driver', late), mock.patch.object(codex_worker, '_execute', counted):
            code, refused = self.dispatch(run)
        self.assertEqual((2, 'dispatch_not_authorized'), (code, refused.get('reason_code')), refused)
        time.sleep(1)
        self.assertEqual([], launched, 'nothing is launched after its settlement')
        self.assertEqual(0, self.account_slots())
        self.close(run[2])


class SettlementRestartTests(DcapHarness):
    """A settlement cut between the account and the store, then a service restart: finished once, never twice."""

    def setUp(self):
        self._host_stop = threading.Event()
        original = DriverHarness.start_project_host

        def first(harness, project, stop=None):
            return original(harness, project, stop or self._host_stop)
        with mock.patch.object(DriverHarness, 'start_project_host', first):
            super().setUp()

    def stop_host(self):
        host = [t for t in self.threads if t.name.startswith('test-project-host-')][0]
        self._host_stop.set()
        host.join(20)
        self.assertFalse(host.is_alive())
        self.threads.remove(host)
        self._host_stop = threading.Event()

    def released_at(self, bridge_run_id):
        return self.collector_ledger._connection.execute(
            'SELECT released_at_ms FROM active_run_capacity WHERE bridge_run_id=?', (bridge_run_id,)).fetchall()

    @requirements('DCAP1-2', 'DCAP1-3', why_not_scenario='Real services and a real restart, the store closure refused.')
    def test_DCAP1_3_a_settlement_cut_after_the_account_finishes_once_after_a_restart(self):
        original, cut = project_driver.RunDriver._settlement_step, []

        def store_closure_refused(driver, operation, *arguments, **options):
            if operation == 'record_account_settlement':
                cut.append(operation)
                raise HistoryError('history_service_unavailable')
            return original(driver, operation, *arguments, **options)
        with mock.patch.object(project_driver.RunDriver, '_settlement_step', store_closure_refused):
            run, _ = self.refused_review()
            self.wait_for(lambda: cut, seconds=60)
            held = [r for r in self.hosts[-1]._driver._runs.values() if r.key[0] == run[3]][0]
            bridge_run_id = held.receipt['bridge_run_id']
            self.assertFalse(held.own_settled)
            # The account released the slot; the store's closure did not commit.
            self.assertEqual(0, self.account_slots())
            first = self.released_at(bridge_run_id)
            self.assertEqual(1, len(first))
            self.stop_host()  # cut here: its own exit settlement is refused the same way
        self.start_project_host(self.project, self._host_stop)
        # The next service finishes it from the same requests: the orchestration closes, nothing is released twice.
        self.wait_for(lambda: self.attempt('learning-close-orchestration', '--orchestration-handle', run[2],
                                           '--status', 'failed', '--expected-sequence', '1')[0] == 0, seconds=60)
        self.assertEqual(first, self.released_at(bridge_run_id))
        self.assertEqual(0, self.account_slots())
        self.wait_for(lambda: self.in_flight() == 0, seconds=60)
