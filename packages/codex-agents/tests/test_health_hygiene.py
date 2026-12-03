"""HG: health hygiene (DESIGN-0.4.0-health-hygiene.md, decision 799; from the live 0.8.78 check).

Requirements:
- HG-1 A self-restart older than 24 h whose lane is not faulted is history (account_health.info), not attention.
- HG-2 A hold finding whose own text says nothing needs doing is info, not attention, and keeps its finding.
- HG-5 Health with only info lines says "ok, N things to look at"; "degraded" only when something needs action.
- HG-4 The unclosed-orchestration warning gives commands that work. Root cause of history_invalid_request: the
  warning named the orchestration ID (orc:<64 hex>, a one-way keyed digest) where the lifecycle commands need the
  orchestration HANDLE (orc_<48 hex>, a secret the ledger does not keep); the handle cannot be derived from the id.
"""
from contextlib import closing
import time
import unittest
from unittest import mock

from test_framework import requirements
from tests import test_cli_status_client_boundary as status_tests
from tests import test_s35_health_spiral as spiral_tests
from tests.test_health_monitor import Fn, finding

from tests import test_health_holds as holds_tests
from tests.test_project_history import PROJECT_A

from codex_agents import client_runtime, health_holds, health_workspaces
from codex_agents.health_monitor import CheckContext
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
            'at_ms': int(time.time() * 1000) - age_ms, 'mono_ns': 2 ** 62,  # a reading from another boot: wall age only
            'lane': lane, 'cause': 'ingress_cleanup_failed'}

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
        health = self.health()
        self.assertTrue(any('restarted itself at' in line for line in health['attention']))
        self.assertEqual(('degraded', 'degraded'), (health['state'], health['summary']))  # HG-5: ok never carries an alert
        self.last_restart(3 * DAY_MS)
        self.clean = {**self.clean, 'ingress': self.harness.lane(faulted=True, last_failure={
            'cause': 'ingress_cleanup_failed', 'type': 'OSError', 'at_ms': 1_700_000_000_000})}
        health = self.health()
        self.assertEqual('faulted', health['state'])
        self.assertTrue(any('restarted itself at' in line for line in health['attention']), health)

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


class RestartCutTests(unittest.TestCase):
    __why_not_scenario__ = 'The restart classifier is a pure function of the record, the lane notes and two clocks.'
    LANES = {'ingress': {'faulted': False}}
    NOW = 1_800_000_000.0

    def lines(self, last, lanes=None, wall=None, mono_ns=10 ** 18):
        with mock.patch.object(client_runtime.time, 'time', return_value=self.NOW if wall is None else wall), \
                mock.patch.object(client_runtime.time, 'monotonic_ns', return_value=mono_ns):
            return client_runtime._last_restart_lines(last, self.LANES if lanes is None else lanes)

    def record(self, age_ms, mono_ns=2 ** 62):
        return {'at_ms': int(self.NOW * 1000) - age_ms, 'mono_ns': mono_ns, 'lane': 'ingress',
                'cause': 'ingress_cleanup_failed'}

    @requirements('HG-1')
    def test_HG_1_exactly_24_hours_is_attention_one_millisecond_more_is_history(self):
        attention, info = self.lines(self.record(DAY_MS))
        self.assertEqual((1, 0), (len(attention), len(info)))
        attention, info = self.lines(self.record(DAY_MS + 1))
        self.assertEqual((0, 1), (len(attention), len(info)))

    @requirements('HG-1')
    def test_HG_1_a_forward_wall_clock_jump_does_not_demote_a_recent_restart(self):
        # recorded this boot 1 h ago by the monotonic clock; the wall clock now claims 3 days
        mono_now = 10 ** 18
        record = self.record(0, mono_ns=mono_now - 3600 * 10 ** 9)
        attention, info = self.lines(record, wall=self.NOW + 3 * 86400, mono_ns=mono_now)
        self.assertEqual((1, 0), (len(attention), len(info)))
        record = self.record(3 * DAY_MS, mono_ns=mono_now - 3 * 86400 * 10 ** 9)  # both clocks agree: history
        self.assertEqual((0, 1), tuple(map(len, self.lines(record, mono_ns=mono_now))))

    @requirements('HG-1')
    def test_HG_1_an_unknown_lane_or_a_future_time_stays_attention(self):
        self.assertEqual(1, len(self.lines(self.record(3 * DAY_MS), lanes={})[0]))
        self.assertEqual(1, len(self.lines(self.record(-DAY_MS))[0]))

    @requirements('HG-1')
    def test_HG_1_malformed_records_give_one_generic_warning_and_never_vanish_or_raise(self):
        canary = 'SECRET-CANARY'
        base = self.record(3 * DAY_MS)
        for bad in ('unreadable', ['x'], {**base, 'at_ms': 'x' + canary}, {**base, 'at_ms': None},
                    {**base, 'at_ms': 10 ** 40}, {**base, 'at_ms': True}, {**base, 'lane': canary},
                    {**base, 'cause': canary}):
            with self.subTest(bad=str(bad)[:40]):
                attention, info = self.lines(bad)
                self.assertEqual([], info)
                self.assertEqual(1, len(attention))
                self.assertIn('could not be read', attention[0])
                self.assertNotIn(canary, attention[0])
        self.assertEqual(([], []), self.lines(None))


class HoldsClassificationTests(unittest.TestCase):
    __why_not_scenario__ = 'A real project store and the real holds check; the status classifier is the real client code.'

    def setUp(self):
        holds_tests.UnverifiedHoldWorkTests.setUp(self)  # a real unverified update hold, as the owner's install has

    def findings(self):
        with closing(health_holds.open_reader(self.path)) as reader:
            return health_holds.HoldsCheck(None, sweep_interval_seconds=60).check_project(
                reader, PROJECT_A, CheckContext(time.monotonic() + 5, 61_001, 60_000), holds_tests.leases.fixtures.KEY)

    def classify(self, found):
        view = {'last_pass_at_ms': None, 'pass_ms': None, 'summary': 'x', 'checks': [], 'more': 0,
                'findings': [f.shown() for f in found]}
        report = {'health_monitor': client_runtime._status_health_monitor(view),
                  'account_health': {'attention': [], 'state': 'ok'}}
        client_runtime._health_attention(report)
        client_runtime._summarize_health(report)
        return report['account_health']

    @requirements('HG-2', 'HG-5')
    def test_HG_2_the_real_unverified_hold_is_info_and_ok(self):
        found = [f for f in self.findings() if f.reason_code == 'hold_unverified_takeover']
        self.assertEqual(1, len(found))  # (the fixture's bare rows also raise a mismatch: kept apart for this case)
        health = self.classify(found)
        self.assertEqual(([], 'ok', 'ok, 1 thing to look at'), (health['attention'], health['state'], health['summary']))
        self.assertTrue(any('Nothing needs doing' in line for line in health['info']))
        # it still counts as a live hold in the store (the holds summary keeps its count)
        count = self.store._connection.execute(
            "SELECT COUNT(*) FROM project_holds WHERE project_id=? AND state<>'released'", (PROJECT_A,)).fetchone()[0]
        self.assertEqual(1, count)

    @requirements('HG-2', 'HG-5')
    def test_HG_2_a_real_actionable_hold_beside_it_still_degrades(self):
        found = self.findings()  # the fixture's rows also leave a source mismatch: a real actionable finding
        codes = {f.reason_code for f in found}
        self.assertIn('hold_unverified_takeover', codes)
        self.assertIn('hold_source_mismatch', codes)
        health = self.classify(found)
        self.assertEqual(('degraded', 'degraded'), (health['state'], health['summary']))
        self.assertEqual(1, len(health['attention']))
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

    def unclosed(self, orchestration_id):
        db = spiral_tests.ledger_db()
        spiral_tests.orchestrate(db, orchestration_id)
        now = spiral_tests.NOW
        spiral_tests.bind(db, 'run:w', orchestration_id, 'terminal', now - 20 * spiral_tests.MINUTE)
        spiral_tests.bind(db, 'run:v', orchestration_id, 'terminal', now - 15 * spiral_tests.MINUTE)
        _, found = self.ledger_check(db)
        return [f for f in found if f.reason_code.startswith('run_unclosed')]

    @requirements('HG-4')
    def test_HG_4_the_warning_names_the_full_id_and_commands_that_parse(self):
        import re
        import shlex
        from tests.support import ORCHESTRATION_ROOT
        import importlib.util
        spec = importlib.util.spec_from_file_location('cocolo_cli_for_hg', ORCHESTRATION_ROOT / 'cli.py')
        cli = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(cli)
        parser = cli.build_parser()
        orchestration_id = external_id(b'k' * 32, 'orc', 'orc_' + 'cd' * 24)
        findings = self.unclosed(orchestration_id)
        self.assertEqual(['run_unclosed', 'run_unclosed_close'], [f.reason_code for f in findings])
        for item in findings:
            self.assertIn(orchestration_id, item.text)
            self.assertLessEqual(len(item.text), 239)  # never cut by the 240-character limit
            self.assertNotIn('...', item.text)
        values = {'<project>': '/work/project', '<id>': orchestration_id, '<handle>': 'orc_' + 'ab' * 24}
        for item in findings:
            command = re.search(r'(learning-[a-z-]+ .*?)(?: \(|;|$)', item.text).group(1)
            for key, value in values.items():
                command = command.replace(key, value)
            args = parser.parse_args(shlex.split(command))  # the real parser accepts it as written
            self.assertEqual('/work/project', str(args.project_root))
        self.assertEqual(orchestration_id, args_id(parser, findings[0], values))
        self.assertIn('--status completed', findings[1].text)
        self.assertNotIn('learning-orchestration-status', ' '.join(f.text for f in findings))

    @requirements('HG-4')
    def test_HG_4_an_invalid_stored_id_is_never_printed_into_a_command(self):
        canary = 'orc:SECRET-CANARY $(touch x)'
        findings = self.unclosed(canary)
        self.assertEqual(['run_unclosed'], [f.reason_code for f in findings])
        for item in findings:
            self.assertNotIn('CANARY', item.text)
            self.assertNotIn('$(', item.text)
        self.assertNotIn('CANARY', repr(findings[0].subject))


def args_id(parser, item, values):
    import re
    import shlex
    command = re.search(r'(learning-[a-z-]+ .*?)(?: \(|;|$)', item.text).group(1)
    for key, value in values.items():
        command = command.replace(key, value)
    return parser.parse_args(shlex.split(command)).orchestration_id


if __name__ == '__main__':
    unittest.main()
