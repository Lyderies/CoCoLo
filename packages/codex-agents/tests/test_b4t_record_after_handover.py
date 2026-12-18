"""RS-B-B4t-2.1: a finished result stays recordable and recheckable after a service hand-over.

The e2e (L12.3, decision 481) records and rechecks a result that finished before an update, the way the primary does
(no route given), on the successor service. The successor does not hold the finished run in its memory, so the
record must find it, and prove its owner, from the durable project store. Here the hand-over is a stop of the
project service and a fresh one for the same project (nothing in memory is kept): the real CLI, the in-process
collector, account and project services, and the product run driver.
"""
import json
import os
import sqlite3
import sys
import threading
from pathlib import Path
from unittest import mock

from tests.test_bridge import cli, init_frame, null_filled, result, result_frame
from tests.test_project_driver import ClaudeChildHarness, DriverHarness

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / 'scripts'))
from test_framework import requirements  # noqa: E402

WHY = ('Real CLI, collector, account and project-service boundaries with a stopped and replaced project service; a '
       'full update World is the e2e L12.3 scene, run separately.')
ACCEPTED = [{'status': 'accepted', 'reason_code': None, 'receipt_id': None}]


class HandOver:
    """A project service stopped and replaced by a fresh one, as an update's hand-over does."""

    def setUp(self):
        self._host_stop = threading.Event()
        original = DriverHarness.start_project_host

        def first(harness, project, stop=None):
            return original(harness, project, stop or self._host_stop)

        with mock.patch.object(DriverHarness, 'start_project_host', first):
            super().setUp()

    def hand_over(self):
        host = [t for t in self.threads if t.name.startswith('test-project-host-')][0]
        self._host_stop.set()
        host.join(20)
        self.assertFalse(host.is_alive())
        self.threads.remove(host)
        self._host_stop = threading.Event()
        self.start_project_host(self.project, self._host_stop)

    def history_counts(self):
        """The project store's record counts by type, read without the service."""
        for path in self.state.root.rglob('history.sqlite3'):
            connection = sqlite3.connect(f'file:{path}?mode=ro', uri=True, timeout=5)
            try:
                return dict(connection.execute('SELECT record_type,COUNT(*) FROM records GROUP BY record_type'))
            except sqlite3.Error:
                continue
            finally:
                connection.close()
        return {}

    def finished(self):
        """A run dispatched to its end and recorded as the primary records it (no route given)."""
        context, route_path, orchestration, run_handle = self.open_run()
        dispatched = self.run_child(context, route_path, run_handle)
        observation = self.write('observation.json', {'run_handle': run_handle, 'result_attempts': ACCEPTED})
        record = ('learning-record-host-result', *context, '--result', self.write('result.json', dispatched['result']),
                  '--observation', observation)
        recorded = self.cli(*record)
        self.assertRegex(recorded['host_outcome_digest'], '^[0-9a-f]{64}$')
        return record, recorded

    def check_recordable_after_hand_over(self):
        record, recorded = self.finished()
        self.hand_over()
        before = self.history_counts()
        self.assertTrue(before.get('host_result_admission'))
        code, again = self.attempt(*record)
        self.assertEqual(0, code, again)  # was: exit 2, "host run orchestration is unavailable"
        self.assertEqual(recorded['host_outcome_digest'], again['host_outcome_digest'])
        code, rechecked = self.attempt(*record)  # the primary's recheck
        self.assertEqual(0, code, rechecked)
        self.assertEqual(recorded['host_outcome_digest'], rechecked['host_outcome_digest'])
        # One admission for the committed result: the record and the recheck add none.
        self.assertEqual(before['host_result_admission'], self.history_counts()['host_result_admission'])
        return record

    @requirements('RS-B-B4t-2.1', why_not_scenario=WHY)
    def test_B4t_2_1_a_finished_result_is_recorded_and_rechecked_by_the_successor_service(self):
        self.check_recordable_after_hand_over()

    @requirements('RS-B-B4t-2.1', why_not_scenario=WHY)
    def test_B4t_2_1_another_host_class_is_still_refused_after_the_hand_over(self):
        record = self.check_recordable_after_hand_over()
        before = self.history_counts()
        with mock.patch.dict(os.environ):
            for name in ('CODEX_THREAD_ID', 'CODEX_SESSION_ID'):
                os.environ.pop(name, None)
            os.environ.update(CLAUDECODE='1', CLAUDE_CODE_SESSION_ID='claude-other-primary')
            code, refused = self.attempt(*record)
        self.assertEqual(2, code, refused)
        self.assertEqual('host_client_mismatch', refused.get('reason_code'), refused)
        self.assertEqual(before, self.history_counts())

    @requirements('RS-B-B4t-2.1', why_not_scenario=WHY)
    def test_B4t_2_1_a_run_the_store_never_held_is_still_refused_after_the_hand_over(self):
        record, _ = self.finished()
        self.hand_over()
        before = self.history_counts()
        unknown = self.write('unknown-observation.json', {'run_handle': 'hrn_' + 'e' * 48, 'result_attempts': ACCEPTED})
        arguments = list(record)
        arguments[arguments.index('--observation') + 1] = unknown
        code, refused = self.attempt(*arguments)
        self.assertEqual(2, code, refused)
        self.assertFalse(refused.get('ready'), refused)
        self.assertEqual(before, self.history_counts())

    @requirements('RS-B-B4t-2.1', why_not_scenario=WHY)
    def test_B4t_2_1_the_record_binds_the_route_the_run_was_opened_with_not_the_one_installed_since(self):
        # Decision 485 (a): an update changes the installed package, so the route the command would derive for the
        # same task differs (execution_configuration.package_digest, as the e2e measured); the result is judged
        # against the route it ran under, which the project store kept.
        record, recorded = self.finished()
        self.hand_over()
        original, derived = cli._installed_route, []

        def installed_since(args, task):
            route = original(args, task)
            configuration = route['execution_configuration']
            self.assertIn('package_digest', configuration)
            derived.append(route)
            return {**route, 'execution_configuration': {**configuration, 'package_digest': '0' * 64}}

        before = self.history_counts()
        with mock.patch.object(cli, '_installed_route', installed_since):
            code, again = self.attempt(*record)
            self.assertEqual(0, code, again)  # was: recheck_inputs_mismatch
            self.assertEqual(recorded['host_outcome_digest'], again['host_outcome_digest'])
            code, rechecked = self.attempt(*record)
            self.assertEqual(0, code, rechecked)
        self.assertEqual(recorded['host_outcome_digest'], rechecked['host_outcome_digest'])
        self.assertEqual(before, self.history_counts())
        self.assertEqual([], derived)  # the stored route was used; nothing was derived from the install


class CodexChildRecordAfterHandOverTests(HandOver, DriverHarness):
    """A Codex primary's Codex child."""

    def run_child(self, context, route_path, run_handle):
        self.frames('codex', [{'type': 'turn.completed', 'usage': {'input_tokens': 1}}])
        (self.tools / 'codex-last-message.json').write_text(json.dumps(null_filled(result())))
        dispatched = self.cli('dispatch', *context, '--route', route_path, '--run-handle', run_handle)
        self.assertEqual('result', dispatched['bridge_report']['outcome'])
        return dispatched


class ClaudeChildRecordAfterHandOverTests(HandOver, ClaudeChildHarness):
    """A Codex primary's Claude child (the e2e's provider)."""

    def run_child(self, context, route_path, run_handle):
        self.assertEqual(('claude', 'bridge'), tuple(json.loads(Path(route_path).read_text())[n]
                                                     for n in ('provider', 'dispatch')))
        model = json.loads(Path(route_path).read_text())['model']
        self.frames('claude', [init_frame(model=model), result_frame()])
        dispatched = self.dispatch_claude(context, route_path, run_handle)
        self.assertEqual('result', dispatched['bridge_report']['outcome'])
        return dispatched

