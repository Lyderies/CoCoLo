"""S53g EN-7 / EN-8: the health monitor's bypass alarm, and CoCoLo's own children carry no spawn tools (EN-2, V)."""
from __future__ import annotations

import json
import sys
import os
from pathlib import Path
import shutil
import tempfile
import unittest

import tests.support  # noqa: F401
from codex_agents import bridge, enforce_guard, health_enforce
from codex_agents import health_monitor as hm
from test_framework import requirements

NOW = 1_900_000_000_000


def record(code, *, at=NOW - 1000, session='aaaa', host='claude', event=None, exception=None):
    event = event or {'subagent_start': 'subagent-start', 'nested_session': 'session-start',
                      'session_start': 'session-start'}.get(code, 'pre-tool-use')
    return {'v': 1, 'at_ms': at, 'host': host, 'event': event, 'code': code, 'session': session, 'kind': None,
            'tool': None, 'exception': exception}


@requirements('EN-7', 'EN-8', why_not_scenario='The real check reads guard log files written in a temporary folder, and one pass '
                                             'runs on a real HealthMonitor (its worker thread); no collector process is started.')
class BypassAlarmTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(os.path.realpath(tempfile.mkdtemp(prefix='s53gh')))
        self.addCleanup(shutil.rmtree, self.root, ignore_errors=True)
        self.folder = self.root / 'enforce'

    def install(self, interpreter=None):
        self.folder.mkdir(mode=0o700)
        (self.folder / enforce_guard.INSTALL_NAME).write_text(json.dumps({
            'format': 1, 'guard': 'guard-0123456789abcdef.py', 'sha256': '0' * 64, 'installed_at_ms': 1,
            'interpreter': interpreter or os.path.realpath(sys.executable)}))

    def write(self, *records, name=enforce_guard.LOG_NAME, raw=b''):
        with open(self.folder / name, 'ab') as handle:
            for item in records:
                handle.write(json.dumps(item).encode() + b'\n')
            handle.write(raw)

    def codes(self):
        check = health_enforce.EnforcementCheck(self.root, clock=lambda: NOW)
        return [(finding.reason_code, finding.subject) for finding in check.run(None)]

    def test_an_unexcused_sub_agent_start_is_one_bypass_alarm_per_session(self):
        self.install()
        self.write(record('subagent_start', session='s1'), record('subagent_start', session='s1', at=NOW - 500),
                   record('subagent_start', session='s2'))
        self.assertEqual([('bypass_subagent_start', 'session-s1'), ('bypass_subagent_start', 'session-s2')],
                         self.codes())

    def test_an_exception_use_in_the_same_session_excuses_a_sub_agent_start(self):
        self.install()
        used = NOW - 3 * health_enforce.RECONCILE_MS
        self.write(record('exception_used', session='s1', at=used, exception='0123456789ab'),
                   record('subagent_start', session='s1', at=used + 1000),
                   record('subagent_start', session='s2', at=used + 1000))
        self.assertEqual([('bypass_subagent_start', 'session-s2')], self.codes())
        # Past the reconcile window the same session's next start is unexcused again.
        self.write(record('subagent_start', session='s1', at=used + health_enforce.RECONCILE_MS + 1))
        self.assertEqual([('bypass_subagent_start', 'session-s2'), ('bypass_subagent_start', 'session-s1')],
                         self.codes())

    def test_a_nested_session_is_an_alarm_unless_an_exception_was_used_just_before(self):
        self.install()
        self.write(record('nested_session', session='n1', host='codex', at=NOW - 3 * health_enforce.RECONCILE_MS))
        self.assertEqual([('bypass_nested_session', 'session-n1')], self.codes())
        self.write(record('exception_used', session='p', at=NOW - 1500), record('nested_session', session='n2'))
        self.assertEqual([('bypass_nested_session', 'session-n1')], self.codes())
        self.write(record('session_start', session='ok'))
        self.assertEqual([('bypass_nested_session', 'session-n1')], self.codes())

    def test_refused_attempts_in_the_last_day_are_one_finding_with_the_count(self):
        self.install()
        self.write(record('launch_refused'), record('grant_invalid'), record('owner_tool'),
                   record('launch_refused', at=NOW - health_enforce.LOOKBACK_MS - 1))
        check = health_enforce.EnforcementCheck(self.root, clock=lambda: NOW)
        findings = check.run(None)
        self.assertEqual(['bypass_attempt_refused'], [finding.reason_code for finding in findings])
        self.assertIn('refused 3 agent launch', findings[0].text)

    def test_missing_install_interpreter_and_unreadable_lines_are_degraded_never_clean(self):
        self.assertEqual([('enforcement_not_installed', 'guard')], self.codes())
        self.install(interpreter=str(self.root / 'gone' / 'python3'))
        self.write(raw=b'{not json}\n' + json.dumps({**record('launch_refused'), 'code': 'invented_code'}).encode()
                   + b'\n')
        codes = [code for code, _ in self.codes()]
        self.assertEqual(['enforcement_interpreter_missing', 'enforcement_log_unreadable'], codes)

    def test_findings_survive_a_restart_and_read_the_rotated_log(self):
        self.install()
        self.write(record('subagent_start', session='old'), name=enforce_guard.OLD_LOG_NAME)
        self.write(record('subagent_start', session='new'))
        first = self.codes()
        self.assertEqual(first, self.codes())  # a new check over the same files: the file is the store
        self.assertEqual({'session-old', 'session-new'}, {subject for _, subject in first})

    def test_the_guard_writes_what_the_check_reads(self):
        self.install()
        enforce_guard.append_log(str(self.folder), enforce_guard.record_event(
            {'session_id': 'x'}, host='codex', event='subagent-start', state_dir=str(self.folder), now_ms=NOW - 10))
        self.assertEqual(['bypass_subagent_start'], [code for code, _ in self.codes()])

    def test_the_collector_registers_the_check_once_setup_made_the_folder(self):
        monitor = hm.HealthMonitor()
        self.assertFalse(health_enforce.register_if_installed(monitor, self.root))
        self.install()
        self.assertTrue(health_enforce.register_if_installed(monitor, self.root))
        self.assertEqual(['enforcement'], [check.name for check in monitor._checks])
        monitor.run_pass(now_ms=NOW, mono_ms=1)
        self.assertEqual([], [f for f in monitor.view(None)['findings'] if f['check'] == 'enforcement'])


@requirements('EN-2', why_not_scenario='Reads the bridge constants every CoCoLo child launch uses; the per-path launch argv is '
                                     'codex:tests.test_s1_child_launch.')
class ChildSpawnToolsTests(unittest.TestCase):
    def test_cocolo_children_are_started_without_spawn_tools(self):
        # (V) nested spawns: CoCoLo's own read-only children cannot start native children of their own.
        self.assertEqual(('Read', 'Glob', 'Grep'), bridge.CLAUDE_TOOLS)
        self.assertFalse({'Agent', 'Task', 'Bash'} & set(bridge.CLAUDE_TOOLS))
        self.assertTrue({'multi_agent', 'multi_agent_v2', 'hooks'} <= set(bridge.CODEX_DISABLED_FEATURES))
        self.assertIn('disable_native_tools=true', bridge.CODEX_SUBAGENT_TOOLS_SETTING)


if __name__ == '__main__':
    unittest.main()
