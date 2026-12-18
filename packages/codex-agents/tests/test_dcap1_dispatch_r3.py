"""D-CAP-1 round 3 (docs/requirements/dcap1 DCAP1-11, DCAP1-14, and the review's coverage gaps for DCAP1-3, DCAP1-6).

Integration stage: the in-process collector, account and project services (test_dcap1_dispatch's DcapHarness), the
real CLI. Each test injects one fault (or two at once, for DCAP1-11); everything after it is the product's own steps.
"""
import threading
from unittest import mock

from test_framework import requirements

from tests import test_dcap1_dispatch as base
from tests.test_project_driver import DriverHarness

from codex_agents import codex_worker, launch_journal, prepared_dispatch, result_persistence
from codex_agents.history_contracts import HistoryError


class RestartHarness(base.DcapHarness):
    """A host this test can stop; the next command's ensure starts the next one (as in production)."""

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

    def closes(self, orchestration):
        return self.attempt('learning-close-orchestration', '--orchestration-handle', orchestration,
                            '--status', 'failed', '--expected-sequence', '1')[0] == 0

    def dispatch_results(self):
        with self.history() as db:
            return db.execute("SELECT COUNT(*) FROM records WHERE record_type='dispatch_result'").fetchone()[0]


class CombinedFaultTests(base.DcapHarness):
    @requirements('DCAP1-11', why_not_scenario='Real services: the hand-over and the pool read both fail once, together.')
    def test_DCAP1_11_a_valid_result_survives_a_failed_handover_and_a_failed_pool_read_together(self):
        submit, snapshot = result_persistence.ResultPersistenceLane.submit, codex_worker.CodexWorkerPool.snapshot
        armed, faults = [], []

        def failing_submit(lane, handle):
            if not faults:
                faults.append('submit')
                armed.append(1)  # the next pool read (the retry's check) fails too
                raise HistoryError('history_service_unavailable')
            return submit(lane, handle)

        def failing_snapshot(pool, handle):
            if armed:
                armed.pop()
                faults.append('snapshot')
                raise codex_worker.CodexWorkerError('worker_unavailable')
            return snapshot(pool, handle)
        launched, execute = [], codex_worker._execute

        def counted(*arguments, **options):
            launched.append(1)
            return execute(*arguments, **options)
        self.succeed()
        run = self.open_run()
        with mock.patch.object(result_persistence.ResultPersistenceLane, 'submit', failing_submit), \
                mock.patch.object(codex_worker.CodexWorkerPool, 'snapshot', failing_snapshot), \
                mock.patch.object(codex_worker, '_execute', counted):
            code, dispatched = self.dispatch(run)
        self.assertEqual(['submit', 'snapshot'], faults)
        self.assertEqual((0, 'result'), (code, dispatched.get('bridge_report', {}).get('outcome')), dispatched)
        self.assertEqual([1], launched, 'the child is never launched again')


class WriterFaultTests(RestartHarness):
    @requirements('DCAP1-14', why_not_scenario='Real services: the store writer faults while it publishes the result.')
    def test_DCAP1_14_a_writer_fault_names_its_cause_and_the_next_command_frees_the_capacity(self):
        from codex_agents import project_history

        class WriterFault(BaseException):
            """Escapes the writer's per-operation handling: the lane faults (O10 D12, D13)."""

        run = self.open_run()
        self.succeed()
        first = self.hosts[-1]
        with mock.patch.object(project_history.ProjectHistory, 'publish_result', side_effect=WriterFault('stopped')):
            code, refused = self.dispatch(run)
        self.assertEqual((2, 'dispatch_unavailable'), (code, refused.get('reason_code')), refused)
        # The hold is explicit: the reply names the writer fault (never `unclassified`).
        self.assertEqual('service_writer_fault', refused.get('detail'), refused)
        # Bounded: the faulted service stops at once (D13); the next command's service settles the run with the
        # journal's process proof, so its capacity is free without anyone restarting anything.
        self.wait_for(lambda: first._closed, seconds=30)
        self.open_run()  # the next review's open finds no service and starts one (production's ensure)
        self.assertEqual(1, len(self.replacements))
        self.wait_for(lambda: self.account_slots() == 0, seconds=60)
        self.wait_for(lambda: self.closes(run[2]), seconds=60)
        self.wait_for(lambda: self.in_flight() == 0, seconds=60)


class PublicationContentTests(base.DcapHarness):
    @requirements('DCAP1-6', why_not_scenario='Real services: the job goes unknown partway, the stored result is read.')
    def test_DCAP1_6_a_job_gone_unknown_partway_through_publication_keeps_its_committed_result(self):
        original, failed = prepared_dispatch.PreparedDispatchService._advance, []

        def advance(service, job):
            if job.state == 'publishing' and not failed:
                failed.append(job.state)
                raise prepared_dispatch.DispatchError('dispatch_conflict')
            return original(service, job)
        run = self.open_run()
        self.succeed()
        with mock.patch.object(prepared_dispatch.PreparedDispatchService, '_advance', advance):
            self.dispatch(run)
        self.wait_for(lambda: self.account_slots() == 0, seconds=60)
        with self.history() as db:
            stored = db.execute("SELECT COUNT(*) FROM records WHERE record_type='dispatch_result'").fetchone()[0]
        self.assertEqual(1, stored, 'the result the lane held is committed, once')


class JournalCutRestartTests(RestartHarness):
    @requirements('DCAP1-3', why_not_scenario='Real services and a restart, the journal marking refused.')
    def test_DCAP1_3_a_settlement_cut_before_its_journal_mark_finishes_once_after_a_restart(self):
        marks = []

        def refused(journal, bridge_run_id, outcome, **options):
            marks.append(outcome)
            raise launch_journal.JournalError('journal_unavailable')
        with mock.patch.object(launch_journal.LaunchJournal, 'settled', refused):
            run, _ = self.refused_review()
            self.wait_for(lambda: marks, seconds=60)
            self.assertEqual(0, self.account_slots())  # the account and the store settled it; the journal did not
            held = [r for r in self.hosts[-1]._driver._runs.values() if r.key[0] == run[3]][0]
            bridge_run_id = held.receipt['bridge_run_id']
            first = self.released_at(bridge_run_id)
            self.assertEqual(1, len(first))
            self.stop_host()
        self.start_project_host(self.project, self._host_stop)
        self.wait_for(lambda: self.closes(run[2]), seconds=60)
        entry = self.hosts[-1]._driver._journal.entry
        self.wait_for(lambda: (entry(bridge_run_id) or {'state': 'settled'})['state'] == 'settled', seconds=60)
        self.assertEqual(first, self.released_at(bridge_run_id))  # never released twice
        self.assertEqual(0, self.account_slots())
        self.wait_for(lambda: self.in_flight() == 0, seconds=60)
