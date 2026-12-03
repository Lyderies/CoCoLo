"""HG: health hygiene (DESIGN-0.4.0-health-hygiene.md, decision 799; from the live 0.8.78 check).

Requirements:
- HG-1 A self-restart older than 24 h whose lane is not faulted is history (account_health.info), not attention.
- HG-2 A hold finding whose own text says nothing needs doing is info, not attention, and keeps its finding.
- HG-5 Health with only info lines says "ok, N things to look at"; "degraded" only when something needs action.
- HG-4 The unclosed-orchestration warning gives commands that work. Root cause of history_invalid_request: the
  warning named the orchestration ID (orc:<64 hex>, a one-way keyed digest) where the lifecycle commands need the
  orchestration HANDLE (orc_<48 hex>, a secret the ledger does not keep); the handle cannot be derived from the id.
"""
import json
import time
import unittest
from unittest import mock

from test_framework import requirements
from tests import test_cli_status_client_boundary as status_tests
from tests import test_s35_health_spiral as spiral_tests
from tests.test_health_monitor import Fn, finding

from tests import test_b4t_takeover_store as b4t

from codex_agents import client_runtime, health_workspaces
from codex_agents.history_contracts import HistoryError
from codex_agents.learning_contracts import external_id
from codex_agents.orchestration_api import OrchestrationRequest, OrchestrationScope

DAY_MS = 24 * 3600 * 1000
OTHER_BOOT = 'ffffffff-ffff-ffff-ffff-ffffffffffff'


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
            'at_ms': int(time.time() * 1000) - age_ms, 'mono_ns': 5, 'boot': OTHER_BOOT,  # a restart from an earlier boot session
            'lane': lane, 'cause': 'ingress_cleanup_failed'}

    def proven(self):
        """Whether this machine's uptime (monotonic, not wall time) proves a restart from an earlier boot over 24 h old."""
        return time.monotonic_ns() / 1e6 > DAY_MS + 60_000

    @requirements('HG-1', 'HG-5')
    def test_HG_1_an_old_resolved_restart_is_history_only_when_its_age_is_proven(self):
        self.last_restart(3 * DAY_MS)
        health = self.health()
        where, other = ('info', 'attention') if self.proven() else ('attention', 'info')
        self.assertTrue(any('restarted itself at' in line for line in health[where]), health)
        self.assertEqual([], health[other])
        self.assertEqual('ok' if where == 'info' else 'degraded', health['state'])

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

    @requirements('HG-1')
    def test_HG_1_an_unreadable_record_reaches_status_as_the_generic_warning(self):
        self.harness.collector.account_restart_last = 'unreadable'
        health = self.health()
        self.assertEqual(1, len(health['attention']), health)
        self.assertIn('needs inspection', health['attention'][0])
        self.assertNotIn('restart the collector', health['attention'][0])

    @requirements('HG-5')
    def test_HG_5_something_needing_action_is_still_degraded_and_info_does_not_hide_it(self):
        self.last_restart(3 * DAY_MS)
        self.monitor.register(Fn('thing_check', lambda context: [finding(
            'thing_check', scope='project', project_id=self.harness.project_id, subject='thing_7',
            reason_code='thing_stuck', text='Thing 7 is stuck.')]))
        self.harness.collector._run_health_pass()
        health = self.health()
        self.assertEqual(('degraded', 'degraded'), (health['state'], health['summary']))
        self.assertEqual(1 if self.proven() else 0, len(health['info']))


class RestartCutTests(unittest.TestCase):
    __why_not_scenario__ = 'The restart classifier is a pure function of the record, the lane notes, the boot identity and the clocks.'
    LANES = {'ingress': {'faulted': False}}
    NOW = 1_800_000_000.0
    HERE = 'aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa'
    THERE = 'bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb'
    UPTIME = 40 * 86400 * 10 ** 9  # this boot began 40 days ago (monotonic)

    def lines(self, last, lanes=None, wall=None, mono_ns=UPTIME, boot='default'):
        boot = self.HERE if boot == 'default' else boot
        with mock.patch.object(client_runtime.time, 'time', return_value=self.NOW if wall is None else wall), \
                mock.patch.object(client_runtime.time, 'monotonic_ns', return_value=mono_ns), \
                mock.patch('codex_agents.account_restart.boot_identity', return_value=boot):
            return client_runtime._last_restart_lines(last, self.LANES if lanes is None else lanes)

    def record(self, age_ms, boot='default', mono_ns=None):
        return {'at_ms': int(self.NOW * 1000) - age_ms, 'lane': 'ingress', 'cause': 'ingress_cleanup_failed',
                'mono_ns': self.UPTIME - age_ms * 10 ** 6 if mono_ns is None else mono_ns,
                **({} if boot is None else {'boot': self.HERE if boot == 'default' else boot})}

    def kinds(self, result):
        return tuple(map(len, result))

    @requirements('HG-1')
    def test_HG_1_exactly_24_hours_is_attention_one_millisecond_more_is_history(self):
        self.assertEqual((1, 0), self.kinds(self.lines(self.record(DAY_MS))))
        self.assertEqual((0, 1), self.kinds(self.lines(self.record(DAY_MS + 1))))

    @requirements('HG-1')
    def test_HG_1_a_wall_clock_jump_forward_of_3_days_does_not_demote_a_1_hour_old_restart(self):
        record = self.record(3600 * 1000)
        self.assertEqual((1, 0), self.kinds(self.lines(record, wall=self.NOW + 3 * 86400)))
        # and the wall clock corrected the other way never makes an old one current
        self.assertEqual((0, 1), self.kinds(self.lines(self.record(3 * DAY_MS), wall=self.NOW - 3600)))

    @requirements('HG-1')
    def test_HG_1_a_different_boot_is_bounded_by_uptime_and_counters_are_not_compared(self):
        # recorded in another boot session with a counter that looks recent: only the uptime bounds it (40 days here)
        other = self.record(3 * DAY_MS, boot=self.THERE, mono_ns=self.UPTIME - 1)
        self.assertEqual((0, 1), self.kinds(self.lines(other)))
        # rebooted an hour ago: a 3-day-old restart is not provably old
        self.assertEqual((1, 0), self.kinds(self.lines(other, mono_ns=3600 * 10 ** 9)))

    @requirements('HG-1')
    def test_HG_1_a_record_without_an_identity_is_proven_a_different_boot_only_by_a_counter_ahead_of_this_boot(self):
        legacy = self.record(3 * DAY_MS, boot=None, mono_ns=self.UPTIME - 3 * DAY_MS * 10 ** 6)
        self.assertEqual((1, 0), self.kinds(self.lines(legacy)))  # could be this boot: unproven
        ahead = self.record(3 * DAY_MS, boot=None, mono_ns=self.UPTIME + 1)  # counters never run backwards in a boot
        self.assertEqual((0, 1), self.kinds(self.lines(ahead)))
        self.assertEqual((1, 0), self.kinds(self.lines(ahead, mono_ns=5 * 10 ** 9)))  # only seconds of uptime: not proven old

    @requirements('HG-1')
    def test_HG_1_an_unreadable_current_identity_or_bad_counters_stay_attention(self):
        self.assertEqual((1, 0), self.kinds(self.lines(self.record(3 * DAY_MS), boot=None)))
        for bad in (-1, True, None, 'x', 1.5, self.UPTIME + 5):
            with self.subTest(mono=bad):
                self.assertEqual((1, 0), self.kinds(self.lines({**self.record(3 * DAY_MS), 'mono_ns': bad})))

    @requirements('HG-1')
    def test_HG_1_an_unknown_lane_or_a_future_time_stays_attention(self):
        self.assertEqual(1, len(self.lines(self.record(3 * DAY_MS), lanes={})[0]))
        self.assertEqual(1, len(self.lines(self.record(-DAY_MS))[0]))

    @requirements('HG-1')
    def test_HG_1_the_record_keeps_the_boot_identity_and_older_records_still_read(self):
        import tempfile
        from pathlib import Path
        from codex_agents import account_restart
        with tempfile.TemporaryDirectory() as root:
            self.assertTrue(account_restart.record_restart(Path(root), lane='ingress', cause='ingress_cleanup_failed',
                                                           now_ms=5, mono_ns=6, boot=self.HERE))
            self.assertEqual(self.HERE, account_restart.last_restart(Path(root))['boot'])
            self.assertTrue(account_restart.record_restart(Path(root), lane='ingress', cause='ingress_cleanup_failed',
                                                           now_ms=5, mono_ns=6))
            self.assertNotIn('boot', account_restart.last_restart(Path(root)))
        self.assertIsNotNone(account_restart.boot_identity())  # this machine can tell its boot session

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
                self.assertIn('needs inspection', attention[0])
                self.assertNotIn('restart the collector', attention[0])
                self.assertNotIn(canary, attention[0])
        self.assertEqual(([], []), self.lines(None))


def classify(found):
    view = {'last_pass_at_ms': None, 'pass_ms': None, 'summary': 'x', 'checks': [], 'more': 0,
            'findings': [f.shown() for f in found]}
    report = {'health_monitor': client_runtime._status_health_monitor(view),
              'account_health': {'attention': [], 'state': 'ok'}}
    client_runtime._health_attention(report)
    client_runtime._summarize_health(report)
    return report['account_health']


class RealHoldsTests(b4t.ChainedOutboxTests):
    """A real adopted store (the archived 0.8.66 fixture, as the owner's install has): one run's hold the takeover left
    unverified (harmless), another store with a real overdue (actionable) hold. No finding is filtered out."""
    __why_not_scenario__ = 'The archived 0.8.66 fixture builds authentic custody; the real holds check and reports run on it.'

    def codes(self, root):
        return {code for code in self.holds_codes(root)}

    @requirements('HG-2', 'HG-5')
    def test_HG_2_a_real_harmless_hold_is_info_only_and_still_counted_and_takes_no_capacity(self):
        from codex_agents import project_capacity_report, project_holds_report
        history, root, run = self.unverified_case(corrupt=True)
        found = list(self.holds_codes(root).values())
        self.assertEqual(['hold_unverified_takeover'], [f.reason_code for f in found])
        health = classify(found)
        self.assertEqual(([], 'ok', 'ok, 1 thing to look at'), (health['attention'], health['state'], health['summary']))
        counts = project_holds_report.holds_report(history)
        self.assertIn('releasing', json.dumps(counts))  # the holds summary still counts it
        free = project_capacity_report.capacity_report(history)
        # the fixture's two real runs are the only in-flight results: the unverified hold adds no slot of its own
        self.assertEqual(2, free['results_in_flight']['live'])

    @requirements('HG-2', 'HG-5')
    def test_HG_2_a_real_actionable_hold_is_attention_and_degraded(self):
        history, root, run = self.unverified_case(corrupt=False)  # intact but overdue: hold_overdue
        found = list(self.holds_codes(root).values())
        self.assertEqual(['hold_overdue'], [f.reason_code for f in found])
        health = classify(found)
        self.assertEqual(('degraded', 'degraded', []), (health['state'], health['summary'], health['info']))
        self.assertEqual(1, len(health['attention']))


for _name in [n for n in dir(b4t.ChainedOutboxTests) if n.startswith('test') and n not in vars(RealHoldsTests)]:
    setattr(RealHoldsTests, _name, None)  # only this class's own tests run, not the fixture class's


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
    def test_HG_4_an_invalid_stored_id_is_never_printed_or_named_and_gives_no_command(self):
        handle = 'orc_' + 'ab' * 24  # a real, secret-shaped handle in the id column
        for bad in ('orc:SECRET-CANARY $(touch x)', handle):
            with self.subTest(bad=bad[:12]):
                findings = self.unclosed(bad)
                self.assertEqual(['run_unclosed'], [f.reason_code for f in findings])
                self.assertEqual('orchestration', findings[0].subject)
                text = findings[0].text
                for canary in ('CANARY', '$(', handle, 'ab' * 24):
                    self.assertNotIn(canary, text + findings[0].subject)
                self.assertNotIn('learning-', text)  # no command that could fail to parse

    @requirements('HG-4')
    def test_HG_4_rotation_keeps_each_read_close_pair_together_and_counts_orchestrations(self):
        db = spiral_tests.ledger_db()
        ids = [external_id(b'k' * 32, 'orc', 'orc_%048x' % n) for n in range(6)]
        for orchestration_id in ids:
            spiral_tests.orchestrate(db, orchestration_id)
            spiral_tests.bind(db, 'w' + orchestration_id[4:12], orchestration_id, 'terminal',
                              spiral_tests.NOW - 20 * spiral_tests.MINUTE)
            spiral_tests.bind(db, 'v' + orchestration_id[4:12], orchestration_id, 'terminal',
                              spiral_tests.NOW - 15 * spiral_tests.MINUTE)
        check, shown = None, set()
        for _ in range(4):
            check, found = self.ledger_check(db, check)
            by_subject = {}
            for item in found:
                if item.reason_code.startswith('run_unclosed'):
                    by_subject.setdefault(item.subject, []).append(item.reason_code)
            self.assertTrue(all(codes == ['run_unclosed', 'run_unclosed_close'] for codes in by_subject.values()),
                            by_subject)  # a pair is never split
            more = [f for f in found if f.reason_code == 'run_findings_more']
            self.assertEqual(1, len(more))
            self.assertIn('6 need attention', more[0].text)
            self.assertIn(f'{len(by_subject)} are shown', more[0].text)  # entities, not rows
            shown |= set(by_subject)
        self.assertEqual(set(ids), shown)  # all of them, in turn


def args_id(parser, item, values):
    import re
    import shlex
    command = re.search(r'(learning-[a-z-]+ .*?)(?: \(|;|$)', item.text).group(1)
    for key, value in values.items():
        command = command.replace(key, value)
    return parser.parse_args(shlex.split(command)).orchestration_id


if __name__ == '__main__':
    unittest.main()
