"""HG: health hygiene (DESIGN-0.4.0-health-hygiene.md, decision 799; from the live 0.8.78 check).

Requirements:
- HG-1 A self-restart older than 24 h whose lane is not faulted is history (account_health.info), not attention.
- HG-2 A hold finding whose own text says nothing needs doing is info, not attention, and keeps its finding.
- HG-5 Health with only info lines says "ok, N things to look at"; "degraded" only when something needs action.
- HG-4 The unclosed-orchestration warning gives commands that work. Root cause of history_invalid_request: the
  warning named the orchestration ID (orc:<64 hex>, a one-way keyed digest) where the lifecycle commands need the
  orchestration HANDLE (orc_<48 hex>, a secret the ledger does not keep); the handle cannot be derived from the id.
"""
import time
import unittest
from unittest import mock

from test_framework import requirements
from tests import test_cli_status_client_boundary as status_tests
from tests import test_s35_health_spiral as spiral_tests
from tests.test_health_monitor import Fn, finding

from codex_agents import health_holds, health_workspaces
from codex_agents.health_monitor import HealthMonitor
from codex_agents.history_contracts import HistoryError
from codex_agents.learning_contracts import external_id
from codex_agents.orchestration_api import OrchestrationRequest, OrchestrationScope

DAY_MS = 24 * 3600 * 1000


class StatusHygieneTests(unittest.TestCase):
    __why_not_scenario__ = 'The real status command runs against a real collector and ledger; only the monitor check is a stub.'

    def setUp(self):
        self.enterContext(mock.patch.object(health_workspaces.WorkspaceCheck, '_container_path', lambda check: None))
        self.harness = status_tests.StatusCliClientBoundaryTests(methodName='runTest')
        self.addCleanup(self.harness.doCleanups)
        self.harness.setUp()
        self.monitor = self.harness.collector.health_monitor
        self.clean = {name: self.harness.lane() for name in ('signature', 'claims', 'observations', 'ingress',
                                                              'billing', 'probe_worker')}
        self.harness.collector.account_lanes = lambda: self.clean

    def health(self):
        code, stdout, stderr = self.harness.command()
        self.assertIn(code, (0, 1), stdout + stderr)
        import json
        return json.loads(stdout)['account_health']

    def last_restart(self, age_ms, lane='ingress'):
        self.harness.collector.account_restart_last = {
            'at_ms': int(time.time() * 1000) - age_ms, 'mono_ns': 1, 'lane': lane, 'cause': 'ingress_cleanup_failed'}

    @requirements('HG-1', 'HG-5')
    def test_HG_1_an_old_resolved_restart_is_history_and_health_stays_ok(self):
        self.last_restart(3 * DAY_MS)
        health = self.health()
        self.assertEqual([], health['attention'])
        self.assertTrue(any('restarted itself at' in line for line in health['info']), health)
        self.assertEqual('ok', health['state'])
        self.assertEqual('ok, 1 thing to look at', health['summary'])

    @requirements('HG-1')
    def test_HG_1_a_recent_restart_or_a_faulted_lane_stays_attention(self):
        self.last_restart(DAY_MS // 2)
        self.assertTrue(any('restarted itself at' in line for line in self.health()['attention']))
        self.last_restart(3 * DAY_MS)
        self.clean = {**self.clean, 'ingress': self.harness.lane(faulted=True, last_failure={
            'cause': 'ingress_cleanup_failed', 'type': 'OSError', 'at_ms': 1_700_000_000_000})}
        health = self.health()
        self.assertEqual('faulted', health['state'])
        self.assertTrue(any('restarted itself at' in line for line in health['attention']), health)

    @requirements('HG-2', 'HG-5')
    def test_HG_2_a_harmless_hold_is_info_and_still_listed(self):
        self.monitor.register(Fn('holds', lambda context: [finding(
            'holds', scope='project', project_id=self.harness.project_id, subject='holds', outcome='reported',
            reason_code='hold_unverified_takeover', text=health_holds.UNVERIFIED_TEXT)]))
        self.harness.collector._run_health_pass()
        code, stdout, stderr = self.harness.command()
        import json
        report = json.loads(stdout)
        health = report['account_health']
        self.assertEqual([], health['attention'])
        self.assertEqual('ok', health['state'])
        self.assertEqual('ok, 1 thing to look at', health['summary'])
        self.assertTrue(any('Nothing needs doing' in line for line in health['info']), health)
        self.assertIn('hold_unverified_takeover', [f['reason_code'] for f in report['health_monitor']['findings']])

    @requirements('HG-5')
    def test_HG_5_something_needing_action_is_still_degraded_and_info_does_not_hide_it(self):
        self.last_restart(3 * DAY_MS)
        self.monitor.register(Fn('thing_check', lambda context: [finding(
            'thing_check', scope='project', project_id=self.harness.project_id, subject='thing_7',
            reason_code='thing_stuck', text='Thing 7 is stuck.')]))
        self.harness.collector._run_health_pass()
        health = self.health()
        self.assertEqual(('degraded', 'degraded'), (health['state'], health['summary']))
        self.assertEqual(1, len(health['info']))


class UnclosedWarningTests(unittest.TestCase):
    __why_not_scenario__ = 'The real ledger schema and the real spiral check; the ledger owner is the suite-wide fake.'

    def setUp(self):
        spiral_tests.Round2Tests.setUp(self)

    ledger_check = spiral_tests.Round2Tests.ledger_check
    project = spiral_tests.SpiralTests.project

    def unclosed_text(self, orchestration_id):
        db = spiral_tests.ledger_db()
        spiral_tests.orchestrate(db, orchestration_id)
        now = spiral_tests.NOW
        spiral_tests.bind(db, 'run:w', orchestration_id, 'terminal', now - 20 * spiral_tests.MINUTE)
        spiral_tests.bind(db, 'run:v', orchestration_id, 'terminal', now - 15 * spiral_tests.MINUTE)
        _, found = self.ledger_check(db)
        [item] = [f for f in found if f.reason_code == 'run_unclosed']
        return item.text

    @requirements('HG-4')
    def test_HG_4_root_cause_the_id_is_not_a_handle_and_cannot_become_one(self):
        handle = 'orc_' + 'ab' * 24
        orchestration_id = external_id(b'k' * 32, 'orc', handle)
        scope = OrchestrationScope('prj_' + 'a' * 32, 'primary', 'a' * 64, 'supervisor', 1)
        OrchestrationRequest(1, 'orchestration.status', 'cli-orc-1', scope, {'orchestration_handle': handle})
        with self.assertRaises(HistoryError) as refused:  # what the owner saw with the id as the "handle"
            OrchestrationRequest(1, 'orchestration.status', 'cli-orc-1', scope,
                                 {'orchestration_handle': orchestration_id})
        self.assertEqual('history_invalid_request', refused.exception.reason_code)
        self.assertNotEqual(handle, orchestration_id)

    @requirements('HG-4')
    def test_HG_4_the_warning_names_the_full_id_and_commands_that_work(self):
        orchestration_id = external_id(b'k' * 32, 'orc', 'orc_' + 'cd' * 24)
        text = self.unclosed_text(orchestration_id)
        self.assertIn(orchestration_id, text)  # the full id, not a shortened one
        self.assertNotIn('...', text)
        self.assertIn('learning-orchestration-report --orchestration-id', text)  # takes the id; works
        self.assertIn('learning-close-orchestration --orchestration-handle <orc_ handle>', text)
        self.assertNotIn('learning-orchestration-status', text)  # that command takes the handle, not the id
        self.assertLessEqual(len(text), 240)


if __name__ == '__main__':
    unittest.main()
