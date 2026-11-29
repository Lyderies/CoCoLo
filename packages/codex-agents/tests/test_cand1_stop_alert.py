"""CAND1-ALERT-1: the 'could not be stopped' alert stays through a retried stop until the stop is confirmed."""
from tests.test_container_stop import ContainerStopCase
from codex_agents import launch_journal
from test_framework import requirements


class RetriedStopAlertTests(ContainerStopCase):
    def failed(self):
        self.podman.stop_does_nothing = self.podman.rm_fails = True
        run = self.bridge_run().start()
        run.supervisor.request_stop('work_silence')
        run.join()
        return run

    def alerts(self):
        return [line for line in launch_journal.container_holds(self.journal.directory)['attention'] if self.name() in line]

    @requirements('CAND1-ALERT-1', why_not_scenario='A journal entry through its stop states checks the status line; no client scenario is involved.')
    def test_CAND1_ALERT_1_the_alert_stays_while_a_failed_stop_is_retried(self):
        self.failed()
        self.assertEqual(1, len(self.alerts()))
        self.journal.stopping(self.token, 'work_silence')  # The retry writes this before each attempt.
        holds = launch_journal.container_holds(self.journal.directory)
        self.assertEqual(1, holds['counts']['stopping'])
        [line] = self.alerts()
        self.assertIn('could not be stopped', line)
        self.assertIn('trying again', line)
        self.assertIn('podman rm --force ' + self.name(), line)

    @requirements('CAND1-ALERT-1', why_not_scenario='A journal entry through its stop states checks the status line; no client scenario is involved.')
    def test_CAND1_ALERT_1_the_first_stop_attempt_and_a_confirmed_stop_show_no_alert(self):
        self.journal.stopping(self.token, 'work_silence')  # A first attempt: nothing has failed yet.
        self.assertEqual([], self.alerts())
        self.journal.stopped(self.token, True, 'gone')
        self.assertEqual([], self.alerts())
        self.assertEqual(1, launch_journal.container_holds(self.journal.directory)['counts']['gone'])

    @requirements('CAND1-ALERT-1', why_not_scenario='A journal entry through its stop states checks the status line; no client scenario is involved.')
    def test_CAND1_ALERT_1_the_alert_ends_when_a_retried_stop_is_confirmed(self):
        self.failed()
        self.journal.stopping(self.token, 'work_silence')
        self.assertEqual(1, len(self.alerts()))
        self.journal.stopped(self.token, True, 'gone')
        self.assertEqual([], self.alerts())
