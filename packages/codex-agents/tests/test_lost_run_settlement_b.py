"""A project service that stops or crashes while its run holds account capacity. (part b)

Part of the 0.8.76 split of test_lost_run_settlement.py by test (decision 517; decisions 423/439/490 precedent). Shared helpers stay in test_lost_run_settlement.py; this module runs only the tests defined here.
"""
import json
import unittest
from unittest import mock

from tests.test_bridge import null_filled, result

from codex_agents import project_driver
from codex_agents.account_api import AccountClient

from tests.test_lost_run_settlement import (
    LostRunAfterStopTestsBase,
)


class LostRunAfterStopTests(LostRunAfterStopTestsBase):

    def test_C3b_every_earlier_lease_is_found_whatever_the_next_services_capacity(self):
        # The review: the listing refused outright when there were more earlier leases than the
        # next service may hold entries, and the sweep stopped. Two leases, a service of one entry.
        from codex_agents import project_service
        from codex_agents.result_contracts import ResultCapacity
        self.leave_a_refused_claim_unfenced(count=2)
        small = project_service._result_capacity()
        with mock.patch.object(project_service, '_result_capacity', return_value=ResultCapacity(
                1, small.max_reserved_bytes, small.reservation_ms, small.retention_ms)):
            self.start_host()
            self.wait_for(lambda: self.bindings() == ['abandoned', 'abandoned'], seconds=60)

    def test_C3c_an_unreachable_account_does_not_use_up_the_refusal_retries(self):
        from codex_agents.account_api import AccountError
        orchestration, run_handle = self.leave_a_refused_claim_unfenced()
        original, calls = AccountClient.fence_claim, []

        def flaky(client, fence, **options):
            calls.append(1)
            if len(calls) <= project_driver.MAX_FENCE_ATTEMPTS + 1:
                raise AccountError('account_unavailable')
            if len(calls) == project_driver.MAX_FENCE_ATTEMPTS + 2:
                raise AccountError('claim_busy')
            return original(client, fence, **options)
        with mock.patch.object(project_driver, 'FENCE_RETRY_SECONDS', 0.01), \
                mock.patch.object(project_driver, 'FENCE_RETRY_MAX_SECONDS', 0.05), \
                mock.patch.object(AccountClient, 'fence_claim', autospec=True, side_effect=flaky):
            self.start_host()
            self.closes_after_restart(run_handle, orchestration)

    def test_O10_E2_a_lease_the_listing_could_not_read_yet_is_listed_again_and_fenced(self):
        from codex_agents.history_contracts import HistoryError
        from codex_agents.orchestration_store import OrchestrationOwner
        self.leave_a_refused_claim_unfenced(count=2)
        original, calls = OrchestrationOwner.metadata_for, []

        def not_yet(owner, binding):
            calls.append(1)
            if len(calls) <= 3:
                raise HistoryError('history_service_unavailable')
            return original(owner, binding)
        with mock.patch.object(project_driver, 'FENCE_RETRY_SECONDS', 0.01), \
                mock.patch.object(project_driver, 'FENCE_RETRY_MAX_SECONDS', 0.05), \
                mock.patch.object(OrchestrationOwner, 'metadata_for', autospec=True, side_effect=not_yet):
            self.start_host()
            self.wait_for(lambda: self.bindings() == ['abandoned', 'abandoned'], seconds=60)

    def test_a_run_preparing_when_its_host_stops_holds_nothing_afterwards(self):
        self.stopped_in('preparing', [{'type': 'turn.completed', 'usage': {'input_tokens': 1}}], settled=False)
        self.assertEqual(1, len(self.launches()))

    def test_a_running_child_when_its_host_stops_is_settled(self):
        orchestration, run_handle = self.stopped_in('ready', [
            {'type': 'thread.started', 'thread_id': 'orphan'}, {'sleep': 30},
            {'type': 'turn.completed', 'usage': {'input_tokens': 1}}], reached=self.launches)
        self.assertEqual(2, len(self.launches()))
        self.assert_process_gone(self.launches()[0])
        self.assertEqual(('abandoned', 'service_lost', 1), self.claimed_bindings()[0])

    def test_a_run_whose_terminal_was_sent_when_its_host_stops_is_settled(self):
        self.stopped_in('terminal', [{'type': 'turn.completed', 'usage': {'input_tokens': 1}}])

    def test_a_run_releasing_when_its_host_stops_is_released_once(self):
        self.stopped_in('releasing', [{'type': 'turn.completed', 'usage': {'input_tokens': 1}}])
        # Released by its own host or settled by the next: either way it no longer counts, once.
        first = self.claimed_bindings()[0]
        self.assertIn(first, {('terminal', None, 1), ('abandoned', 'service_lost', 1)})

    def test_a_released_run_leaves_no_launch_evidence_behind(self):
        context, route_path, orchestration, run_handle = self.open_run()
        self.frames('codex', [{'type': 'turn.completed', 'usage': {'input_tokens': 1}}])
        (self.tools / 'codex-last-message.json').write_text(json.dumps(null_filled(result())))
        self.assertEqual('result', self.cli('dispatch', *context, '--route', route_path,
                                            '--run-handle', run_handle)['bridge_report']['outcome'])
        self.wait_for(lambda: self.claimed_bindings()[0][2] == 1, seconds=30)
        self.wait_for(lambda: not [p for p in self.journal().iterdir() if p.name.startswith('brg_')], seconds=10)
        self.restart_host()
        self.assertEqual([('terminal', None, 1)], self.claimed_bindings())


if __name__ == "__main__":
    unittest.main()
