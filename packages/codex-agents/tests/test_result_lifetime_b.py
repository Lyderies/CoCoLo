"""0.3.4: a project's results never fill its store for good (DESIGN-0.3.4-result-capacity.md). (part b)

Part of the 0.8.76 split of test_result_lifetime.py by test (decision 517; decisions 423/439/490 precedent). Shared helpers stay in test_result_lifetime.py; this module runs only the tests defined here.
"""

import json
import unittest

from test_framework import requirements
from tests.test_bridge import null_filled, result

from tests.test_result_lifetime import (
    ResultLifetimeTestsBase,
)


class ResultLifetimeTests(ResultLifetimeTestsBase):

    def test_034_R3_a_full_result_store_is_named_with_its_remedy(self):
        """R3: a dispatch refused because the project's result store is full says so, instead of the
        generic run_failed of 0.8.29, and says what frees space."""
        from unittest import mock
        from codex_agents import project_history
        from codex_agents.history_contracts import HistoryError
        context, route_path, _, run_handle = self.open_run()
        with mock.patch.object(project_history.ProjectHistory, '_check_result_capacity',
                               side_effect=HistoryError('history_result_capacity')):
            refused = self.cli('dispatch', *context, '--route', route_path, '--run-handle', run_handle, expected=2)
        self.assertEqual('result_capacity_full', refused['reason_code'], refused)
        self.assertIn('close finished orchestrations', refused['error'])
        self.assertEqual([], [i for i in self.invocations('codex') if 'exec' in i['argv']])

    def test_DR_3_a_result_whose_dispatch_reply_was_lost_is_read_and_recorded_by_a_later_command(self):
        """O10 DR-3: the first dispatch's reply is dropped; dispatching the same run again returns the same
        result without a second child, and the host records it."""
        context, route_path, orchestration, run_handle = self.open_run()
        self.frames('codex', [{'type': 'turn.completed', 'usage': {'input_tokens': 1}}])
        (self.tools / 'codex-last-message.json').write_text(json.dumps(null_filled(result())))
        first = self.cli('dispatch', *context, '--route', route_path, '--run-handle', run_handle)  # reply lost
        later = self.cli('dispatch', *context, '--route', route_path, '--run-handle', run_handle)
        observation = self.write('observation.json', {'run_handle': run_handle, 'result_attempts': [
            {'status': 'accepted', 'reason_code': None, 'receipt_id': None}]})
        recorded = self.cli('learning-record-host-result', *context, '--route', route_path,
                            '--result', self.write('result.json', later['result']), '--observation', observation)
        self.assertRegex(recorded['host_outcome_digest'], '^[0-9a-f]{64}$')
        self.assertEqual(1, len([i for i in self.invocations('codex') if 'exec' in i['argv']]))
        # review r1 MED-2: the later read is the same result, and exactly one record is stored for it
        self.assertEqual(first['result'], later['result'])
        self.wait_for(lambda: ('driver', 'retiring', 'released') in self.stopped_runs, seconds=30)
        self.assertEqual(['committed'], self.result_states())

    @requirements('SK-2', why_not_scenario='Single lost-reply case on the real host and driver; the surrounding lifecycle is covered by the sibling DR-3 and R8 checks.')
    def test_SK_2_a_reply_lost_on_the_wire_after_the_child_finished_leaves_a_result_that_is_recorded(self):
        """O10 SK-2 (with DR-3 and the lost-run settlement): the first dispatch's reply is really lost (the
        connection drops after the service took the submit), the child runs to its end with nobody waiting, and a
        later dispatch of the same run reads the published result, the host records it once, and the run's account
        slot is released: the result is neither lost nor run twice."""
        from unittest import mock
        from codex_agents import dispatch_api
        from codex_agents.service_transport import ServiceTransportError
        context, route_path, orchestration, run_handle = self.open_run()
        self.frames('codex', [{'type': 'turn.completed', 'usage': {'input_tokens': 1}}])
        (self.tools / 'codex-last-message.json').write_text(json.dumps(null_filled(result())))
        real, dropped = dispatch_api.exchange_frame, []

        def lossy(endpoint, frame, **options):
            reply = real(endpoint, frame, **options)  # the service took the request and answered...
            if not dropped:
                dropped.append(reply)
                raise ServiceTransportError('transport_unavailable')  # ...but the reply never reached the client
            return reply

        with mock.patch.object(dispatch_api, 'exchange_frame', lossy):
            code, lost = self.attempt('dispatch', *context, '--route', route_path, '--run-handle', run_handle)
        self.assertEqual(1, len(dropped))
        self.assertNotEqual(0, code)  # the first dispatch got nothing back
        self.assertNotIn('result', lost)
        self.wait_for(lambda: len([i for i in self.invocations('codex') if 'exec' in i['argv']]) == 1, seconds=30)
        later = self.cli('dispatch', *context, '--route', route_path, '--run-handle', run_handle)
        self.record(context, route_path, run_handle, later)
        self.assertEqual(1, len([i for i in self.invocations('codex') if 'exec' in i['argv']]))
        self.wait_for(lambda: ('driver', 'retiring', 'released') in self.stopped_runs, seconds=30)
        self.assertEqual(['committed'], self.result_states())
        self.wait_for(lambda: self.collector_ledger._connection.execute(
            'SELECT COUNT(*) FROM active_run_capacity WHERE released_at_ms IS NULL').fetchone()[0] == 0, seconds=30)

    def test_RC_3_a_run_refused_for_result_space_ends_its_account_binding_at_once(self):
        """O10 RC-3 (B0-1): the refused run's binding is abandoned and its slot released now, not after 24 h."""
        from unittest import mock
        from codex_agents import project_history
        from codex_agents.history_contracts import HistoryError
        context, route_path, _, run_handle = self.open_run()
        with mock.patch.object(project_history.ProjectHistory, '_check_result_capacity',
                               side_effect=HistoryError('history_result_capacity_busy')):
            self.cli('dispatch', *context, '--route', route_path, '--run-handle', run_handle, expected=2)
        ledger = self.collector_ledger
        self.wait_for(lambda: ledger._connection.execute(
            "SELECT COUNT(*) FROM host_run_bindings WHERE binding_state='abandoned'").fetchone()[0] == 1, seconds=30)
        self.assertEqual(0, ledger._connection.execute(
            "SELECT COUNT(*) FROM active_run_capacity WHERE released_at_ms IS NULL").fetchone()[0])

    def test_RC_2_status_shows_the_results_in_flight_against_the_space_for_them(self):
        context, route_path, orchestration, run_handle = self.open_run()
        capacity = self.cli('learning-status')['project_capacity']
        self.assertEqual({'live': 0, 'limit': 3}, capacity['results_in_flight'])  # 3 MiB, 1 MiB each

    def test_034_R9_status_shows_each_project_limit_with_its_live_count(self):
        """R9: learning-status shows, for this project's store, how near each limit is."""
        context, route_path, orchestration, run_handle = self.open_run()
        self.frames('codex', [{'type': 'turn.completed', 'usage': {'input_tokens': 1}}])
        (self.tools / 'codex-last-message.json').write_text(json.dumps(null_filled(result())))
        self.cli('dispatch', *context, '--route', route_path, '--run-handle', run_handle)
        capacity = self.cli('learning-status')['project_capacity']
        # Corrected for O10 RC-2 (requirement): status also shows the results in flight.
        self.assertEqual({'results', 'results_in_flight', 'orchestrations', 'cleanup_reservations', 'operational_qa',
                          'qa_check_receipts'}, set(capacity))
        for name, limit in (('results', 64), ('orchestrations', 256), ('cleanup_reservations', 4096),
                            ('operational_qa', 16_384), ('qa_check_receipts', 16_384)):
            self.assertEqual(limit, capacity[name]['limit'], name)
        self.assertEqual(1, capacity['results']['live'])
        self.assertEqual(1, capacity['orchestrations']['live'])
        # Corrected for review 034-security: live means the account's release is not yet acknowledged,
        # which for a finished run depends on timing; the count is checked for its type.
        self.assertIs(int, type(capacity['cleanup_reservations']['live']))
        self.assertEqual(0, capacity['operational_qa']['live'])

    def test_034_R8_every_run_ending_returns_every_live_count_to_where_it_started(self):
        """R8: after each way a run can end, and its orchestration closes, nothing stays held: no live
        result, no open orchestration, no account slot. A run with no result needs R7 to close."""
        import dataclasses
        from unittest import mock
        from codex_agents import codex_preparation
        self.assertEqual((0, 0, 0), self.live_counts())

        def succeeded(context, route_path, orchestration, run_handle):
            self.frames('codex', [{'type': 'turn.completed', 'usage': {'input_tokens': 1}}])
            (self.tools / 'codex-last-message.json').write_text(json.dumps(null_filled(result())))
            self.record(context, route_path, run_handle,
                        self.cli('dispatch', *context, '--route', route_path, '--run-handle', run_handle))
            return 'completed'

        def cancelled(context, route_path, orchestration, run_handle):
            self.frames('codex', [{'type': 'thread.started', 'thread_id': 'quiet'}, {'sleep': 30},
                                  {'type': 'turn.completed', 'usage': {'input_tokens': 1}}])
            (self.tools / 'codex-last-message.json').write_text(json.dumps(null_filled(result())))
            launched = len([i for i in self.invocations('codex') if 'exec' in i['argv']])
            process = self.separate_dispatch(context, route_path, run_handle)
            self.wait_for(lambda: len([i for i in self.invocations('codex') if 'exec' in i['argv']]) > launched,
                          seconds=30)
            self.cli('learning-cancel-run', '--orchestration-handle', orchestration, '--run-handle', run_handle)
            output, _ = process.communicate(timeout=30)
            self.record(context, route_path, run_handle, json.loads(output))
            return 'cancelled'

        def refused_in_preparation(context, route_path, orchestration, run_handle):
            with mock.patch.object(codex_preparation.bridge, 'codex_managed_configuration_present', return_value=True):
                self.cli('dispatch', *context, '--route', route_path, '--run-handle', run_handle, expected=2)
            return 'failed'

        def client_changed(context, route_path, orchestration, run_handle):
            original = codex_preparation.CodexPreparationLane.prepared

            def changed(lane, handle):
                return dataclasses.replace(original(lane, handle), client_identity=('/srv/other/codex', 'f' * 64))
            with mock.patch.object(codex_preparation.CodexPreparationLane, 'prepared', autospec=True, side_effect=changed):
                self.cli('dispatch', *context, '--route', route_path, '--run-handle', run_handle, expected=2)
            return 'failed'

        for ending in (succeeded, cancelled, refused_in_preparation, client_changed):
            with self.subTest(ending=ending.__name__):
                context, route_path, orchestration, run_handle = self.open_run()
                status = ending(context, route_path, orchestration, run_handle)
                self.cli('learning-close-orchestration', '--orchestration-handle', orchestration, '--status', status)
                self.wait_for(lambda: self.live_counts() == (0, 0, 0), seconds=60)

    def test_034_R1f_a_released_attempt_is_removed_with_its_release_acknowledgement(self):
        """R1f: a real run, released by the account and recorded, of a closed orchestration: past its hard
        deadline and the grace, every row of the attempt goes, its release acknowledgement first."""
        from unittest import mock
        from codex_agents import project_history
        tables = ('result_reservations', 'result_leases', 'project_cleanup_reservations',
                  'project_cleanup_receipts', 'project_cleanup_acknowledgements')
        context, route_path, orchestration, run_handle = self.open_run()
        self.frames('codex', [{'type': 'turn.completed', 'usage': {'input_tokens': 1}}])
        (self.tools / 'codex-last-message.json').write_text(json.dumps(null_filled(result())))
        dispatched = self.cli('dispatch', *context, '--route', route_path, '--run-handle', run_handle)
        self.record(context, route_path, run_handle, dispatched)
        self.wait_for(lambda: ('driver', 'retiring', 'released') in self.stopped_runs, seconds=30)
        self.cli('learning-close-orchestration', '--orchestration-handle', orchestration, '--status', 'completed')
        self.wait_for(lambda: self.result_states() == ['expired'], seconds=60)
        self.assertEqual((1, 1, 1, 1, 1), self.store_rows(*tables))
        import time
        later = time.time_ns() // 1_000_000 + 8 * 86_400_000  # Past the hard deadline and the grace.
        with mock.patch.object(project_history.ProjectHistory, '_result_now', return_value=later):
            self.wait_for(lambda: self.store_rows(*tables) == (0, 0, 0, 0, 0), seconds=60)


if __name__ == "__main__":
    unittest.main()
