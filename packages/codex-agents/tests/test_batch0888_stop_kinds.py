"""BATCH-0888-1 (docs/requirements/batch0888/MERGE-BRIEF.md): the two ways a project service is asked to stop meet in
one serve loop, and neither weakens the other.

- learning-restart-service's stop (UNFREEZE, `service.stop_for_restart`): the service's journal closes its launch gate
  only if nothing moved on since the command's proof; the stop begins at the serve loop only while that gate's window
  is open (`commit_restart_stop`), else it is withdrawn and the service serves on.
- the update hand-over's idle-only stop (UPD-0888-8/13, `service.stop_for_update` without lose_running): granted only
  while the last pass held no work, decided at the act point under the stop gate (held work cancels it, otherwise it is
  committed and nothing more is admitted); the consented lose_running stop is acted on as granted.

The serve loop's one act point (`service_stop_due`) decides the update's stop first, under the stop gate every update
grant and admission takes, and only then acts on the restart's stop through its own window. A restart request neither
cancels nor commits an update grant; an update grant neither opens nor closes the restart's launch gate.
"""
import os
import threading
import time
from types import SimpleNamespace
import unittest
from unittest import mock

from test_framework import requirements

import tests.support  # noqa: F401  (the native package import path)

from codex_agents.history_api import HistoryRequest, history_request_digest
from codex_agents.history_contracts import HistoryError
from codex_agents.hosts import CODEX_HOST_CLIENT, OWNER_CLIENT
from codex_agents.service_host import ProjectServiceHost

DIGEST = 'b' * 64


class StopKindsTests(unittest.TestCase):
    """The service host's own stop gate and act point, on a host built without sockets or a store; the launch journal
    is a stand-in whose restart decision and window the test sets."""

    def host(self, *, restart_window_open=True, restart_accepted=True):
        host = ProjectServiceHost.__new__(ProjectServiceHost)
        host._pid, host._thread, host._closed = os.getpid(), threading.current_thread(), False
        host._stop_gate, host._work_seen, host._update_stop_requested = threading.Lock(), False, False
        host._frontend, host._runtime = mock.Mock(), mock.Mock()
        host._driver = mock.Mock()
        host._driver.close_for_restart.return_value = restart_accepted
        host._driver.commit_restart_stop.return_value = restart_window_open
        host.held = False
        host.work_held = lambda: host.held
        return host

    @staticmethod
    def request(host, operation, payload, client):
        request_id = {'service.stop_for_update': 'update-stop', 'service.stop_for_restart': 'restart-stop'}.get(
            operation, 'read')
        request = HistoryRequest(1, operation, request_id, 'prj_' + '1' * 32, 'a' * 64, payload)
        enrolled = SimpleNamespace(role='host', host_client=client, request_digest=history_request_digest(request))
        host._frontend.context.return_value = SimpleNamespace(kind='project', enrolled=enrolled)
        return host._authorize_history(request, 'token')

    def update_stop(self, host, payload=None):
        return self.request(host, 'service.stop_for_update', payload or {}, OWNER_CLIENT)

    def restart_stop(self, host):
        payload = {'proof_digest': DIGEST, 'decide_by_ms': time.time_ns() // 1_000_000 + 10_000}
        return self.request(host, 'service.stop_for_restart', payload, OWNER_CLIENT)

    def admit(self, host):
        return self.request(host, 'history.read_record', {'record_id': 'rec_' + '1' * 32}, CODEX_HOST_CLIENT)

    @requirements('BATCH-0888-1')
    def test_a_restart_request_neither_cancels_nor_commits_a_waiting_idle_only_update_grant(self):
        host = self.host()
        self.assertIsNotNone(self.update_stop(host))
        self.assertEqual('if_idle', host._update_stop_requested)
        self.assertTrue(self.restart_stop(host).restart_stop)
        host._driver.close_for_restart.assert_called_once()
        self.assertEqual('if_idle', host._update_stop_requested, 'the restart request decided the update grant')
        self.assertTrue(host._restart_stop_requested)

    @requirements('BATCH-0888-1')
    def test_held_work_cancels_the_update_grant_and_the_restart_stop_begins_by_its_own_window(self):
        host = self.host()
        self.update_stop(host)
        self.restart_stop(host)
        host.held = True  # the stuck runs a restart clears: held, no child
        self.assertTrue(host.service_stop_due(), 'the accepted restart did not begin inside its window')
        self.assertIs(False, host._update_stop_requested, 'the idle-only update grant survived held work')
        host._driver.commit_restart_stop.assert_called_once_with()

    @requirements('BATCH-0888-1')
    def test_past_the_restart_window_both_are_withdrawn_and_the_service_serves_on(self):
        host = self.host(restart_window_open=False)
        self.update_stop(host)
        self.restart_stop(host)
        host.held = True
        self.assertFalse(host.service_stop_due(), 'a stop was acted on past its own checks')
        self.assertIs(False, host._update_stop_requested)
        self.assertFalse(host._restart_stop_requested, 'the restart stop was not withdrawn past its window')
        self.assertIsNotNone(self.admit(host), 'the service no longer admits work')
        self.assertFalse(host.service_stop_due())

    @requirements('BATCH-0888-1')
    def test_an_idle_service_commits_the_update_stop_by_its_own_check_with_a_restart_pending(self):
        host = self.host()
        self.update_stop(host)
        self.restart_stop(host)
        self.assertTrue(host.service_stop_due())
        self.assertEqual('idle', host._update_stop_requested)
        self.assertIsNone(self.admit(host), 'a service committed to its update stop admitted work')

    @requirements('BATCH-0888-1')
    def test_a_pending_restart_does_not_make_the_idle_only_update_stop_easier(self):
        host = self.host()
        self.restart_stop(host)
        host._work_seen = True  # the last pass held work (the stuck runs)
        with self.assertRaises(HistoryError) as refused:
            self.update_stop(host)
        self.assertEqual('history_orchestration_pending', refused.exception.reason_code)
        self.assertIs(False, host._update_stop_requested)
        # The consented lose_running stop is acted on as granted, as without a restart.
        self.assertIsNotNone(self.update_stop(host, {'lose_running': True}))
        host.held = True
        self.assertTrue(host.service_stop_due())

    @requirements('BATCH-0888-1')
    def test_a_restart_refused_by_its_journal_leaves_the_update_grant_to_its_own_check(self):
        host = self.host(restart_accepted=False)
        self.update_stop(host)
        self.assertFalse(self.restart_stop(host).restart_stop)
        self.assertFalse(getattr(host, '_restart_stop_requested', False))
        host.held = True
        self.assertFalse(host.service_stop_due())
        host._driver.commit_restart_stop.assert_not_called()
        self.assertIs(False, host._update_stop_requested)

    @requirements('BATCH-0888-1')
    def test_the_restart_stop_is_acted_on_only_after_the_update_grant_is_decided_under_the_stop_gate(self):
        """No idle-only update grant can arrive between the update's decision and the restart's act and then be acted
        on undecided: the restart's act runs with the stop gate (which every grant takes) held, and sees the update
        grant already decided."""
        host = self.host()
        seen = []
        host._driver.commit_restart_stop.side_effect = lambda: seen.append(
            (host._stop_gate.locked(), host._update_stop_requested)) or True
        self.update_stop(host)
        self.restart_stop(host)
        host.held = True
        self.assertTrue(host.service_stop_due())
        self.assertEqual([(True, False)], seen)

    @requirements('BATCH-0888-1')
    def test_the_update_act_point_alone_still_never_acts_on_a_restart(self):
        """`update_stop_due` keeps its accepted meaning (the update's stop only); the restart's stop is acted on at the
        serve loop's act point, `service_stop_due`."""
        host = self.host()
        self.restart_stop(host)
        self.assertFalse(host.update_stop_due())
        host._driver.commit_restart_stop.assert_not_called()
        self.assertTrue(host.service_stop_due())


if __name__ == '__main__':
    unittest.main()
