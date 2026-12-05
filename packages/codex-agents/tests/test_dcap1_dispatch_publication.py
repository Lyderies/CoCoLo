"""D-CAP-1 round 2 (docs/requirements/dcap1, DCAP1-6..8, DCAP1-10): publication gaps, hand-over retries, client causes
and result holders.

Split from tests/test_dcap1_dispatch.py (same tests and assertions) so each module fits its scenario budget. Integration
stage: the in-process collector, account and project services (its DcapHarness), the real CLI.
"""
from unittest import mock

from test_framework import requirements

from tests import test_dcap1_dispatch as base

from codex_agents import codex_worker, dispatch_api, prepared_dispatch, project_driver, result_persistence
from codex_agents.history_contracts import HistoryError
from codex_agents.service_transport import ServiceTransportError


class PublicationGapTests(base.DcapHarness):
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


class PublicationRetryTests(base.DcapHarness):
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


class ClientCausePersistedTests(base.DcapHarness):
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


class ResultHoldersTests(base.DcapHarness):
    @requirements('DCAP1-10', why_not_scenario='Real services: a committed unclosed result and a held running one.')
    def test_DCAP1_10_learning_status_names_each_holder_of_result_capacity(self):
        self.finished_unclosed_review()
        holders = self.cli('learning-status')['project_service'].get('result_holders')
        self.assertEqual({'live': 0, 'committed_unclosed': 1, 'retiring': 0}, holders)
        with mock.patch.object(project_driver.RunDriver, '_dispatch_stopped', return_value=None):
            self.refused_review()  # held `ready`, as the 0.8.85 service holds them
            service = self.cli('learning-status')['project_service']
        self.assertEqual({'live': 1, 'committed_unclosed': 1, 'retiring': 0}, service.get('result_holders'), service)
