"""S38 native service boundary checks. Fakes only; primary runs these under decision 649."""
import json
import time
from unittest import mock

from test_framework import requirements
from tests.test_project_driver import DriverHarness
from tests.test_bridge import PARENT_GRANT, cli, null_filled, result


class UsageRecoveryLiveTests(DriverHarness):
    __why_not_scenario__ = 'Real CLI and service boundaries exercise host-owned recovery with the existing fake provider harness.'

    def wait_request(self, *, reset_at_ms):
        task = self.write('task.json', self.task())
        route = self.cli('learning-route', '--task', task)
        assignment = self.assignment_for(route)
        orchestration = self.cli('learning-open-orchestration')['orchestration_handle']
        unsatisfied = {'status': 'unsatisfied', 'reason_code': 'no_provider_allowance',
            'cause': 'provider_exhausted', 'providers': {route['provider']: {'next_reset_ms': reset_at_ms}},
            'availability': {'providers': {route['provider']: {'next_reset_ms': reset_at_ms}},
                             'candidates': [{'provider': route['provider'], 'skip': 'usage'}]}}
        with mock.patch.object(cli, '_installed_route', side_effect=cli.RouteUnsatisfied(unsatisfied)):
            waiting = self.cli('learning-open-host-run', '--task', task,
                '--assignment', self.write('assignment.json', assignment),
                '--route', self.write('route.json', route),
                '--parent-grant', self.write('grant.json', PARENT_GRANT),
                '--orchestration-handle', orchestration)
        return waiting, ('--orchestration-handle', orchestration, '--run-handle', waiting['run_handle'])

    @requirements('S38-1', 'S38-5')
    def test_refused_cli_request_is_resent_by_host_after_reset(self):
        self.frames('codex', [{'type': 'turn.completed', 'usage': {'input_tokens': 1}}])
        (self.tools / 'codex-last-message.json').write_text(json.dumps(null_filled(result())))
        waiting, target = self.wait_request(reset_at_ms=int(time.time() * 1000) + 3000)
        self.assertEqual('waiting_for_usage', waiting['state'])
        self.assertEqual([], self.executions())
        self.assertEqual(waiting['reset_at_ms'], self.cli('learning-run-status', *target)['reset_at_ms'])
        self.wait_for(lambda: len(self.executions()) == 1, seconds=40)
        self.wait_for(lambda: self.cli('learning-run-status', *target).get('replacement_run_handle'), seconds=40)
        self.assertEqual(1, len(self.executions()))

    @requirements('S38-4')
    def test_owner_cancels_waiting_request_before_any_provider_launch(self):
        waiting, target = self.wait_request(reset_at_ms=int(time.time() * 1000) + 60000)
        cancelled = self.cli('learning-cancel-run', *target)
        self.assertEqual('cancelled', cancelled['state'])
        self.assertEqual('cancelled', self.cli('learning-run-status', *target)['state'])
        self.assertEqual([], self.executions())


class StoppedUsageRecoveryLiveTests(DriverHarness):
    __why_not_scenario__ = 'Real CLI, registry and stopped project host prove the fixed line without restarting the service or launching providers.'
    wait_request = UsageRecoveryLiveTests.wait_request

    def setUp(self):
        import threading
        self._host_stop = threading.Event()
        original = DriverHarness.start_project_host

        def first(harness, project, stop=None):
            return original(harness, project, stop or self._host_stop)

        with mock.patch.object(DriverHarness, 'start_project_host', first):
            super().setUp()

    @requirements('CAND2-1')
    def test_status_and_cancel_of_stopped_service_print_plain_line_without_restart(self):
        import contextlib
        import io
        import sys
        from codex_agents import project_host_client
        waiting, target = self.wait_request(reset_at_ms=int(time.time() * 1000) + 600000)
        host = next(thread for thread in self.threads if thread.name.startswith('test-project-host-'))
        self._host_stop.set()
        host.join(20)
        self.assertFalse(host.is_alive())
        self.threads.remove(host)
        self.assertFalse(project_host_client.project_host_serving(self.state.root, self.project))
        for command in ('learning-run-status', 'learning-cancel-run'):
            output = io.StringIO()
            argv = ['cli', command, '--state-root', str(self.state.root),
                    '--project-root', str(self.project), *target]
            with self.subTest(command=command), mock.patch.object(sys, 'argv', argv), \
                    mock.patch.object(cli, 'BUNDLE_ROOT', self.bundle), \
                    mock.patch.object(project_host_client, 'ensure_project_host') as start, \
                    contextlib.redirect_stdout(output):
                self.assertEqual(2, cli.main())
                self.assertEqual("CoCoLo's service is stopped; the waiting request resumes when it starts\n",
                                 output.getvalue())
                start.assert_not_called()
            self.assertFalse(project_host_client.project_host_serving(self.state.root, self.project))
        self.assertEqual('waiting_for_usage', waiting['state'])
        self.assertEqual([], self.executions())
