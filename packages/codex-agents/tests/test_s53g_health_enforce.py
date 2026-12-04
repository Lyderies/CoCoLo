"""S53g EN-7 / EN-8: the health monitor's bypass alarm, and CoCoLo's own children carry no spawn tools (EN-2, V)."""
from __future__ import annotations

import hashlib
import json
import sys
import os
from pathlib import Path
import shutil
import tempfile
import unittest
from unittest import mock

import tests.support  # noqa: F401
from codex_agents import bridge, enforce_guard, health_enforce
from codex_agents import health_monitor as hm
from test_framework import requirements

NOW = 1_900_000_000_000


GUARD_BYTES = b'# a guard file\n'
GUARD_NAME = 'guard-0123456789abcdef.py'
FIXTURE_RECORD = 'hooks-fixture.json'


def record(code, *, at=NOW - 1000, session='aaaa', host='claude', event=None, exception=None, kind=None, parent=None):
    event = event or {'subagent_start': 'subagent-start', 'nested_session': 'session-start',
                      'session_start': 'session-start'}.get(code, 'pre-tool-use')
    item = {'v': 1, 'at_ms': at, 'host': host, 'event': event, 'code': code, 'session': session, 'kind': kind,
            'tool': None, 'exception': exception}
    if parent is not None:
        item['parent'] = parent
    return item


@requirements('EN-7', 'EN-8', why_not_scenario='The real check reads guard log files written in a temporary folder, and one pass '
                                             'runs on a real HealthMonitor (its worker thread); no collector process is started.')
class BypassAlarmTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(os.path.realpath(tempfile.mkdtemp(prefix='s53gh')))
        self.addCleanup(shutil.rmtree, self.root, ignore_errors=True)
        self.folder = self.root / 'enforce'
        # S53g fix round 2: the check inspects the managed policies; never the machine's real ones in a test.
        for name in ('CLAUDE_MANAGED', 'CODEX_MANAGED'):
            patcher = mock.patch.object(health_enforce, name, self.root / ('no-' + name.lower()))
            patcher.start()
            self.addCleanup(patcher.stop)

    def install(self, interpreter=None):
        # S53g fix round 1: an install has the guard file it names (the check now alarms when it is missing).
        # S53g fix round 2: an install also has its log record (log.seq, written by setup) and a project record whose
        # settings hold the guard (an empty inventory is now degraded); every assertion over the fixture is unchanged.
        self.folder.mkdir(mode=0o700)
        (self.folder / GUARD_NAME).write_bytes(GUARD_BYTES)
        (self.folder / enforce_guard.INSTALL_NAME).write_text(json.dumps({
            'format': 1, 'guard': GUARD_NAME, 'sha256': hashlib.sha256(GUARD_BYTES).hexdigest(), 'installed_at_ms': 1,
            'interpreter': interpreter or os.path.realpath(sys.executable)}))
        enforce_guard.write_seq(str(self.folder), enforce_guard.empty_seq())
        project = self.root / 'fixture-project'
        (project / '.claude').mkdir(parents=True)
        command = (f"'/usr/bin/python3' -I -B -S -X pycache_prefix=/dev/null '{self.folder}/{GUARD_NAME}' --host claude "
                   f"--event pre-tool-use --state '{self.folder}' || exit 2")
        (self.folder / FIXTURE_RECORD).write_text(json.dumps({
            'format': 1, 'project': str(project), 'created_file': True, 'created_hooks': True, 'commands': [command]}))
        (project / '.claude' / 'settings.local.json').write_text(json.dumps({'hooks': {'PreToolUse': [
            {'matcher': '*', 'hooks': [{'type': 'command', 'command': command, 'timeout': 10}]}]}}))

    def write(self, *records, name=enforce_guard.LOG_NAME, raw=b''):
        with open(self.folder / name, 'ab') as handle:
            for item in records:
                handle.write(json.dumps(item).encode() + b'\n')
            handle.write(raw)
        self.reseal()

    def reseal(self):
        """Record the log files as the guard would after writing them (S53g fix round 2: log.seq and its chain)."""
        lines, head = enforce_guard.chain_of((self.folder / enforce_guard.LOG_NAME).read_bytes()
                                             if (self.folder / enforce_guard.LOG_NAME).exists() else b'')
        old_lines, old_head = enforce_guard.chain_of((self.folder / enforce_guard.OLD_LOG_NAME).read_bytes()
                                                     if (self.folder / enforce_guard.OLD_LOG_NAME).exists() else b'')
        enforce_guard.write_seq(str(self.folder), {'log': lines, 'old': old_lines, 'head': head, 'old_head': old_head,
                                                   'rebuilt': False})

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
        # S53g fix round 2: the use carries its launch kind (a use with no kind is a legacy record, never matched).
        self.write(record('exception_used', session='s1', at=used, exception='0123456789ab', kind='agent-tool'),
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
        # S53g fix round 2: the unrelated use names a kind (a use with none is a legacy record, reported on its own).
        self.write(record('exception_used', session='p', at=NOW - 1500, kind='git-gate'),
                   record('nested_session', session='n2'))
        # S53g fix round 1: an unrelated exception use (no parent, no kind) no longer excuses a nested session.
        self.assertEqual([('bypass_nested_session', 'session-n1'), ('bypass_nested_session', 'session-n2')],
                         self.codes())
        self.write(record('session_start', session='ok'))
        self.assertEqual([('bypass_nested_session', 'session-n1'), ('bypass_nested_session', 'session-n2')],
                         self.codes())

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

    def test_the_guard_log_past_its_size_limit_rotates_and_keeps_recording(self):
        # Lifetime-cap rule (O0c): LOG_ROTATE_BYTES bounds the log; past it the guard keeps recording into a fresh log,
        # the previous one is kept once (log.1) and anything older is dropped, and the check reads both files.
        self.install()
        sessions = ['r%02d' % number for number in range(12)]
        with mock.patch.object(enforce_guard, 'LOG_ROTATE_BYTES', 400):
            for number, session in enumerate(sessions):
                enforce_guard.append_log(str(self.folder), record('subagent_start', session=session, at=NOW - 1000 + number))
        longest = max(len(json.dumps(record('subagent_start', session=s), separators=(',', ':'))) + 1 for s in sessions)
        self.assertEqual({enforce_guard.INSTALL_NAME, enforce_guard.LOG_NAME, enforce_guard.OLD_LOG_NAME,
                          enforce_guard.SEQ_NAME, GUARD_NAME, FIXTURE_RECORD},
                         {path.name for path in self.folder.iterdir()})
        for name in (enforce_guard.LOG_NAME, enforce_guard.OLD_LOG_NAME):
            self.assertLessEqual((self.folder / name).stat().st_size, 400 + longest, name)
        kept = [line for name in (enforce_guard.OLD_LOG_NAME, enforce_guard.LOG_NAME)
                for line in (self.folder / name).read_bytes().splitlines()]
        self.assertLess(len(kept), len(sessions))  # older records were dropped, not kept for ever
        reported = [subject for code, subject in self.codes() if code == 'bypass_subagent_start']
        self.assertIn('session-' + sessions[-1], reported)  # the newest record, written past the limit, is read
        self.assertEqual(['session-' + json.loads(line)['session'] for line in kept], reported)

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


@requirements('EN-7', why_not_scenario='S53g fix round 1: the check reads guard, hook and log files written in a temporary folder; '
                                     'no collector process is started.')
class EnforcementHealthRound1Tests(unittest.TestCase):
    setUp = BypassAlarmTests.setUp
    install = BypassAlarmTests.install
    write = BypassAlarmTests.write
    reseal = BypassAlarmTests.reseal
    codes = BypassAlarmTests.codes

    def test_a_missing_or_changed_guard_file_is_degraded(self):
        self.install()
        self.assertEqual([], self.codes())
        (self.folder / GUARD_NAME).write_bytes(b'# replaced\n')
        self.assertEqual([('enforcement_guard_changed', 'guard')], self.codes())
        (self.folder / GUARD_NAME).unlink()
        self.assertEqual([('enforcement_guard_missing', 'guard')], self.codes())

    def project(self, settings):
        project = self.root / 'project'
        (project / '.claude').mkdir(parents=True, exist_ok=True)
        command = (f"'/usr/bin/python3' -I -B -S -X pycache_prefix=/dev/null '{self.folder}/{GUARD_NAME}' --host claude "
                   f"--event pre-tool-use --state '{self.folder}' || exit 2")
        (self.folder / 'hooks-0123.json').write_text(json.dumps({
            'format': 1, 'project': str(project), 'created_file': True, 'created_hooks': True, 'commands': [command]}))
        hooks = {'PreToolUse': [{'matcher': '*', 'hooks': [{'type': 'command', 'command': command, 'timeout': 10}]}]}
        (project / '.claude' / 'settings.local.json').write_text(json.dumps(settings(hooks)))
        return project

    def test_hooks_taken_out_or_turned_off_are_degraded(self):
        self.install()
        project = self.project(lambda hooks: {'hooks': hooks})
        self.assertEqual([], self.codes())
        (project / '.claude' / 'settings.json').write_text(json.dumps({'disableAllHooks': True}))
        self.assertEqual(['enforcement_hooks_disabled'], [code for code, _ in self.codes()])
        (project / '.claude' / 'settings.json').unlink()
        self.project(lambda hooks: {'hooks': {}})
        self.assertEqual(['enforcement_hooks_missing'], [code for code, _ in self.codes()])
        self.project(lambda hooks: {'hooks': json.loads(json.dumps(hooks).replace('"timeout"', '"async": true, "timeout"'))})
        self.assertEqual(['enforcement_hooks_missing'], [code for code, _ in self.codes()])

    def test_a_truncated_log_is_degraded(self):
        self.install()
        for number in range(3):
            enforce_guard.append_log(str(self.folder), record('session_start', session='s%d' % number))
        self.assertEqual([], self.codes())
        (self.folder / enforce_guard.LOG_NAME).write_bytes(b'')
        self.assertEqual([('enforcement_log_truncated', 'guard')], self.codes())

    def test_exception_uses_excuse_only_the_matching_nested_session_once(self):
        self.install()
        parent = 'a' * 16
        self.write(record('exception_used', session='p', at=NOW - 3000, kind='git-gate', parent=parent),
                   record('nested_session', session='n1', host='codex', at=NOW - 2900, parent=parent))
        self.assertEqual([('bypass_nested_session', 'session-n1')], self.codes())  # wrong kind
        self.write(record('exception_used', session='p', at=NOW - 2000, kind='codex-launch', parent='b' * 16),
                   record('nested_session', session='n2', host='codex', at=NOW - 1900, parent=parent))
        self.assertEqual(['session-n1', 'session-n2'], [subject for _, subject in self.codes()])  # wrong parent
        self.write(record('exception_used', session='p', at=NOW - 1000, kind='codex-launch', parent=parent),
                   record('nested_session', session='n3', host='codex', at=NOW - 900, parent=parent),
                   record('nested_session', session='n4', host='codex', at=NOW - 800, parent=parent))
        self.assertEqual(['session-n1', 'session-n2', 'session-n4'], [subject for _, subject in self.codes()])

    def test_the_guard_records_the_parent_agent_of_a_nested_session(self):
        chain = [(30, '/bin/sh -c guard'), (31, '/opt/bin/codex exec x'), (32, 'bash'), (33, '/opt/bin/claude')]
        made = enforce_guard.record_event({'session_id': 'x'}, host='codex', event='session-start',
                                          state_dir=str(self.root), now_ms=NOW, ancestry=lambda: chain)
        self.assertEqual(('nested_session', enforce_guard.agent_digest(chain, 2)), (made['code'], made['parent']))
        self.assertEqual(enforce_guard.agent_digest([(1, 'sh'), (33, '/opt/bin/claude')], 1), made['parent'])


@requirements('EN-7', why_not_scenario='S53g fix round 2: the check reads guard, record, hook, managed-policy and log files written in '
                                     'a temporary folder; no collector process is started.')
class EnforcementHealthRound2Tests(unittest.TestCase):
    setUp = BypassAlarmTests.setUp
    install = BypassAlarmTests.install
    write = BypassAlarmTests.write
    reseal = BypassAlarmTests.reseal
    codes = BypassAlarmTests.codes

    def test_the_collector_check_reports_a_lost_guard_folder_where_setup_installed_it(self):
        check = health_enforce.EnforcementCheck(self.root, clock=lambda: NOW, quiet_if_never_installed=True)
        self.assertEqual([], check.run(None))  # never set up here
        (self.root / enforce_guard.INSTALLED_MARKER).write_text('installed\n')
        self.assertEqual(['enforcement_not_installed'], [finding.reason_code for finding in check.run(None)])
        monitor = hm.HealthMonitor()
        health_enforce.register_always(monitor, self.root)
        self.assertEqual(['enforcement'], [item.name for item in monitor._checks])
        source = Path(health_enforce.__file__).with_name('learning_store.py').read_text()
        self.assertIn('health_enforce.register_always(self.health_monitor, self.state.root)', source)

    def test_an_empty_or_unreadable_project_inventory_is_degraded(self):
        self.install()
        (self.folder / FIXTURE_RECORD).unlink()
        self.assertEqual([('enforcement_hooks_none', 'guard')], self.codes())
        (self.folder / 'hooks-broken0000.json').write_text('{"project": 1}')
        self.assertEqual(['enforcement_hooks_unreadable'], [code for code, _ in self.codes()])

    def test_a_missing_rebuilt_or_rewritten_log_record_is_degraded(self):
        self.install()
        for number in range(3):
            enforce_guard.append_log(str(self.folder), record('session_start', session='s%d' % number))
        self.assertEqual([], self.codes())
        log = self.folder / enforce_guard.LOG_NAME
        original = log.read_bytes()
        log.write_bytes(original.replace(b'"s1"', b'"s9"'))  # same length, one record changed
        self.assertEqual([('enforcement_log_truncated', 'guard')], self.codes())
        log.write_bytes(original)
        self.assertEqual([], self.codes())
        (self.folder / enforce_guard.SEQ_NAME).unlink()
        self.assertEqual([('enforcement_log_truncated', 'guard')], self.codes())
        log.write_bytes(b'')  # truncated after the record was deleted: the guard rebuilds it, marked
        enforce_guard.append_log(str(self.folder), record('session_start', session='s4'))
        self.assertTrue(enforce_guard.read_seq(str(self.folder))['rebuilt'])
        self.assertEqual([('enforcement_log_truncated', 'guard')], self.codes())

    def test_a_sub_agent_start_is_excused_only_by_a_use_of_its_kind_and_host(self):
        self.install()
        self.write(record('exception_used', session='s1', at=NOW - 3000, exception='0123456789ab'),
                   record('subagent_start', session='s1', at=NOW - 2900),
                   record('exception_used', session='s2', at=NOW - 2000, exception='0123456789ab', kind='agent-tool',
                          host='codex'),
                   record('subagent_start', session='s2', at=NOW - 1900),
                   record('exception_used', session='s3', at=NOW - 1000, exception='0123456789ab', kind='agent-tool'),
                   record('subagent_start', session='s3', at=NOW - 900))
        self.assertEqual([('bypass_subagent_start', 'session-s1'), ('bypass_subagent_start', 'session-s2'),
                          ('enforcement_legacy_use', 'guard')], self.codes())

    def test_a_managed_policy_that_does_not_hold_the_guard_is_degraded(self):
        self.install()
        managed = self.root / 'managed-settings.json'
        managed.write_text(json.dumps({'allowManagedHooksOnly': True, 'hooks': {}}))
        with mock.patch.object(health_enforce, 'CLAUDE_MANAGED', managed):
            self.assertEqual([('enforcement_managed_missing', 'guard')], self.codes())
            record_ = json.loads((self.folder / enforce_guard.INSTALL_NAME).read_text())
            command = enforce_guard.hook_command(record_['interpreter'], self.folder / GUARD_NAME, self.folder, 'claude',
                                                 'pre-tool-use', record_['sha256'])
            managed.write_text(json.dumps({'allowManagedHooksOnly': True, 'hooks': {'PreToolUse': [
                {'matcher': '*', 'hooks': [{'type': 'command', 'command': command, 'timeout': 10}]}]}}))
            self.assertEqual([], self.codes())


@requirements('EN-2', why_not_scenario='Reads the bridge constants every CoCoLo child launch uses; the per-path launch argv is '
                                     'codex:tests.test_s1_child_launch.')
class ChildSpawnToolsTests(unittest.TestCase):
    def test_cocolo_children_are_started_without_spawn_tools(self):
        # (V) nested spawns: CoCoLo's own read-only children cannot start native children of their own.
        self.assertEqual(('Read', 'Glob', 'Grep'), bridge.CLAUDE_TOOLS)
        self.assertFalse({'Agent', 'Task', 'Bash'} & set(bridge.CLAUDE_TOOLS))
        self.assertTrue({'multi_agent', 'multi_agent_v2', 'hooks'} <= set(bridge.CODEX_DISABLED_FEATURES))
        self.assertIn('disable_native_tools=true', bridge.CODEX_SUBAGENT_TOOLS_SETTING)



@requirements('B0886R2-OFF3', why_not_scenario='The collector wiring (register_always) over a temporary state folder that holds an '
                                               'earlier, broken S53g test install; no collector process is started.')
class NotOfferedHealthTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(os.path.realpath(tempfile.mkdtemp(prefix='s53goff')))
        self.addCleanup(shutil.rmtree, self.root, ignore_errors=True)
        (self.root / enforce_guard.INSTALLED_MARKER).write_text('installed\n')  # an earlier test install ...
        (self.root / health_enforce.FOLDER).mkdir(mode=0o700)
        (self.root / health_enforce.FOLDER / enforce_guard.INSTALL_NAME).write_text('{broken')  # ... now broken

    def test_the_collector_check_is_information_only_while_s53g_is_not_offered(self):
        monitor = hm.HealthMonitor()
        health_enforce.register_always(monitor, self.root)
        monitor.run_pass(now_ms=NOW, mono_ms=1)
        view = monitor.view(None)
        self.assertEqual([], [f for f in view['findings'] if f['check'] == 'enforcement'])
        self.assertEqual([('enforcement', 'ok', 0)], [(c['check'], c['state'], c['findings']) for c in view['checks']])
        self.assertIn('not offered in this release', view['summary'])
        # the dormant check itself still works when called directly
        check = health_enforce.EnforcementCheck(self.root, clock=lambda: NOW, quiet_if_never_installed=True)
        self.assertEqual(['enforcement_not_installed'], [finding.reason_code for finding in check.run(None)])


if __name__ == '__main__':
    unittest.main()
