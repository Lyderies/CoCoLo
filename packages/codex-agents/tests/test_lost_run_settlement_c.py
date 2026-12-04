"""A project service that stops or crashes while its run holds account capacity. (part c)

Part of the 0.8.76 split of test_lost_run_settlement.py by test (decision 517; decisions 423/439/490 precedent). Shared helpers stay in test_lost_run_settlement.py; this module runs only the tests defined here.
"""
import contextlib
import json
import sys
import time
import unittest
from unittest import mock

from tests.test_bridge import null_filled, result

from codex_agents import project_driver
from codex_agents.account_api import AccountClient, AccountError

from tests.test_lost_run_settlement import (
    LostRunAfterStopTestsBase,
)


class LostRunAfterStopTests(LostRunAfterStopTestsBase):

    @__import__('test_framework').requirements('B2-OUTCOME', 'RS-B-5', why_not_scenario='Real CLI and service boundaries check stored-result recheck refusals, immediate recording or orchestration counts after recovery (B2, decision 119 A).')
    def test_C3_a_refused_claim_an_earlier_host_could_not_fence_is_fenced_by_the_next(self):
        # 0.3.3 requirement C3 (owner): on 0.8.22, a live project's refused claim could
        # not be fenced (C2), so its run kept its lease, and with it one of the project's places for
        # unfinished results, for good; no command settled it. The next project service fences every
        # such lease of an earlier instance by itself: the run's binding ends abandoned, its result
        # place is free again, and the abandonment command says the run is already closed.
        from codex_agents import project_service
        orchestration, run_handle = self.leave_a_refused_claim_unfenced()
        # The next service has room for one unfinished result only: the next run can start only once
        # the earlier lease no longer holds it.
        with mock.patch.object(project_service, 'MAX_ACTIVE_ATTEMPTS', 1):
            self.start_host()
            self.wait_for(lambda: self.bindings() == ['abandoned'], seconds=30)
            # LRS-1/LRS-6: `run_settling` is the service's documented not-final answer ("ask again
            # shortly") while it still lists earlier leases or closes an earlier fence (C3d): ask again
            # until it is final, within the same bound as the binding wait above.
            end, closed = time.monotonic() + 30, None
            while closed is None:
                closed = self.cli_until_not_settling('learning-classify-host-run-abandoned', '--run-handle',
                                                     run_handle, '--reason', 'recovery_unavailable', end=end)
            self.assertEqual(('already_closed', 'never_claimed'), (closed['classification'], closed['capacity_state']))
            self.assertEqual('result', self.next_run(orchestration, 'after')['bridge_report']['outcome'])
        # C7: the report counts the closed run as abandoned, not pending; B2 (decision 92 A / 119 A): the
        # service records the next run's result itself, so nothing is pending or active.
        status = self.cli('learning-orchestration-status', '--orchestration-handle', orchestration)
        report = self.cli('learning-orchestration-report', '--orchestration-id', status['orchestration_id'])
        self.assertEqual((1, 0, 0), (report['runs']['abandoned'], report['runs']['pending'],
                                     report['runs']['current_active']), report['runs'])
        # Its usage is not known either: abandoned is never counted as fully attributed.
        self.assertNotEqual('complete', report['usage']['child_attribution'])
        self.assertEqual(1, report['usage']['unknown_runs']['input_tokens'])  # B2 (119 A): the recorded run's usage is known

    def test_C3a_a_failed_history_request_is_asked_again(self):
        from codex_agents import result_persistence
        orchestration, run_handle = self.leave_a_refused_claim_unfenced()
        original, failed = result_persistence.ResultPersistenceLane._earlier, {'list': 0, 'settle': 0}

        def once(lane, request):
            # Fixture fix for 0.3.4 R2: the lane also takes the service's 'expire' requests now; only the
            # two kinds under test fail once.
            if request.kind in failed and failed[request.kind] == 0:
                failed[request.kind] += 1
                with lane._lock:
                    request.state, request.reason = 'failed', 'history_unavailable'
                return
            return original(lane, request)
        with mock.patch.object(result_persistence.ResultPersistenceLane, '_earlier', autospec=True, side_effect=once):
            self.start_host()
            self.closes_after_restart(run_handle, orchestration)
        self.assertEqual({'list': 1, 'settle': 1}, failed)

    def test_C3e_a_lease_the_sweep_cannot_read_never_stops_the_others(self):
        # A live project on 0.8.23: one earlier lease whose orchestration could not be read failed the
        # whole listing, and no run was closed. Two runs in two orchestrations; one record removed.
        import sqlite3
        self.leave_a_refused_claim_unfenced(count=2)
        history = self.state.root / 'projects' / self.project_id / 'history.sqlite3'
        connection = sqlite3.connect(history, timeout=30)
        with connection:
            first = connection.execute("SELECT orchestration_handle FROM project_orchestrations "
                                       "ORDER BY rowid LIMIT 1").fetchone()[0]
            connection.execute("DELETE FROM project_orchestration_checkpoints WHERE orchestration_handle=?", (first,))
            connection.execute("DELETE FROM project_orchestrations WHERE orchestration_handle=?", (first,))
            # B6 (RS-B-B6-1): its register row goes too (a 0.8.23 store had none; one left held is refused at open).
            connection.execute("DELETE FROM project_holds WHERE kind='orchestration' AND identity=?", (first,))
        connection.close()
        self.start_host()
        self.wait_for(lambda: self.bindings() == ['pending', 'abandoned'], seconds=60)

    def test_C3f_a_lease_an_earlier_version_left_is_closed_by_the_next_version(self):
        # The owner's read-only check: the live project's lease was readable and the only
        # pending one, yet it stayed open. It named 0.8.22's runtime; the account takes requests only
        # under its own, so every fence was refused. Here the first services run as an earlier
        # version (another runtime digest throughout), and the next ones as this version.
        import importlib
        earlier = 'e' * 64
        modules = [importlib.import_module('codex_agents.' + name) for name in (
            'account_host', 'account_service', 'client_runtime', 'collector_client', 'collector_runtime',
            'learning_store', 'project_driver', 'project_host_client', 'project_runtime', 'project_service',
            'service_host')] + [sys.modules[name] for name in ('cli', 'tests.test_bridge') if name in sys.modules
                                and hasattr(sys.modules[name], 'COLLECTOR_RUNTIME_DIGEST')]
        self.stop_services()
        with contextlib.ExitStack() as stack:
            for module in modules:
                if hasattr(module, 'COLLECTOR_RUNTIME_DIGEST'):
                    stack.enter_context(mock.patch.object(module, 'COLLECTOR_RUNTIME_DIGEST', earlier))
            self.start_services()
            orchestration, run_handle = self.leave_a_refused_claim_unfenced(stop=self.stop_services)
        self.start_services()
        self.closes_after_restart(run_handle, orchestration)

    def test_O10_E1_an_account_that_stops_mid_fence_does_not_use_up_the_refusal_retries(self):
        from codex_agents.account_api import AccountError
        orchestration, run_handle = self.leave_a_refused_claim_unfenced()
        original, calls = AccountClient.fence_claim, []
        stops = ('account_closed_without_reply', 'service_refused_busy', 'service_refused_unavailable',
                 'service_refused_late')

        def stopping(client, fence, **options):
            calls.append(1)
            if len(calls) <= project_driver.MAX_FENCE_ATTEMPTS + 1:
                raise AccountError(stops[len(calls) % len(stops)])
            return original(client, fence, **options)
        with mock.patch.object(project_driver, 'FENCE_RETRY_SECONDS', 0.01), \
                mock.patch.object(project_driver, 'FENCE_RETRY_MAX_SECONDS', 0.05), \
                mock.patch.object(AccountClient, 'fence_claim', autospec=True, side_effect=stopping):
            self.start_host()
            self.closes_after_restart(run_handle, orchestration)

    def test_a_claimed_run_not_yet_launched_when_its_host_stops_is_settled(self):
        orchestration, run_handle = self.stopped_in('consuming', [
            {'type': 'turn.completed', 'usage': {'input_tokens': 1}}])
        self.assertEqual(1, len(self.launches()))  # Only the next run's child; the claimed one never started.
        self.assertEqual(('abandoned', 'service_lost', 1), self.claimed_bindings()[0])
        self.assert_lost_status(orchestration, run_handle, 'released')

    def test_a_finished_child_not_yet_reported_when_its_host_stops_is_settled(self):
        self.stopped_in('reporting', [{'type': 'turn.completed', 'usage': {'input_tokens': 1}}])
        self.assertEqual(2, len(self.launches()))

    def test_a_lost_reply_and_repeated_restarts_settle_the_run_exactly_once(self):
        replies, original = [], AccountClient.settle_lost_run

        def lossy(client, *args, **options):
            reply = original(client, *args, **options)
            replies.append(reply)
            if len(replies) == 1:
                raise AccountError('account_unavailable')  # Committed, but the reply never arrived.
            return reply

        with mock.patch.object(AccountClient, 'settle_lost_run', lossy):
            context, route_path, orchestration, run_handle = self.open_run()
            self.frames('codex', [{'type': 'thread.started', 'thread_id': 'orphan'}, {'sleep': 30},
                                  {'type': 'turn.completed', 'usage': {'input_tokens': 1}}])
            (self.tools / 'codex-last-message.json').write_text(json.dumps(null_filled(result())))
            dispatch = self.separate_dispatch(context, route_path, run_handle)
            self.wait_for(self.launches, seconds=30)
            self.restart_host()
            dispatch.communicate(timeout=30)
            self.wait_for(lambda: len(replies) >= 2, seconds=30)
            # B4s (RS-B-B4-4): the run is settled once its journal says so (after the closure is recorded and the
            # workspace removed); a stop before that replays the identical request, by design.
            self.wait_for(lambda: self.journal_states() in ([], ['settled']), seconds=30)
            for _ in range(2):
                self.restart_host()
        self.assertEqual([False, True], [reply['known'] for reply in replies[:2]])
        self.assertEqual(1, len({reply['receipt_digest'] for reply in replies}))
        self.assertEqual(2, len(replies))  # Settled runs are never sent again.
        self.assertEqual(0, self.counted())
        self.assertEqual([('abandoned', 'service_lost', 1)], self.claimed_bindings())
        self.assert_lost_status(orchestration, run_handle, 'released')
        self.assertEqual('result', self.next_run(orchestration, 'again')['bridge_report']['outcome'])
        self.assertEqual(2, len(self.launches()))


if __name__ == "__main__":
    unittest.main()
