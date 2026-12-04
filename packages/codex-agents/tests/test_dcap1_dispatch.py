"""D-CAP-1 (decisions 1044, 1051, 1052; docs/requirements/dcap1): a refused dispatch names its cause and never holds
capacity until a service restart.

Integration stage: the in-process collector, account and project services (DriverHarness, the HostSlotHarness
helpers), the real CLI. The only injected fault is the child path's result preparation raising (what made
tonight's runs' worker packets carry no body), or a refused run-driver exchange; everything after it is the product's
own steps. The service is never restarted in these tests (`self.replacements` stays empty).
"""
import sqlite3
import time
import unittest
from unittest import mock

from test_framework import requirements

from tests import test_review_runner
from tests.test_host_slots import HostSlotHarness

from codex_agents import client_runtime, codex_worker, launch_journal, project_driver, review_runner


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
