"""D-CAP-1 (docs/requirements/dcap1, DCAP1-2, DCAP1-3): a submission racing the prepare wait, and a settlement cut
between the account and the store, then a restart.

Split from tests/test_dcap1_dispatch.py (same tests and assertions) so each module fits its scenario budget. Integration
stage: the in-process collector, account and project services (its DcapHarness), the real CLI.
"""
import threading
import time
from unittest import mock

from test_framework import requirements

from tests import test_dcap1_dispatch as base
from tests.test_project_driver import DriverHarness

from codex_agents import client_runtime, codex_worker, project_driver
from codex_agents.history_contracts import HistoryError


class LateSubmissionTests(base.DcapHarness):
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


class SettlementRestartTests(base.DcapHarness):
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
