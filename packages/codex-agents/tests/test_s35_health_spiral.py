"""S35 fake durable histories; no transports, processes or provider commands."""
import importlib
import io
import json
import os
from pathlib import Path
import tempfile
import time
import unittest
from unittest.mock import Mock, patch

from tests.support import ORCHESTRATION_ROOT
from test_framework import requirements
from codex_agents.health_monitor import CheckContext, HealthMonitor

NOW = 1_800_000_000_000
MINUTE = 60_000
PROJECT = 'prj_' + 'a' * 32


def review(round_number, severity=2, **changes):
    return dict(branch='fix-1', round=round_number, severity=severity,
                requirements=4, diff_lines=100, fix_round=True, merged=False, **changes)


def run(age=11, **changes):
    return dict(id='run-1', last_step='verify', last_step_ms=NOW - age * MINUTE,
                closed=False, worker_result=False, verifier_result=False,
                refusal=None, waiting_queue='queue-1', **changes)


class SpiralTests(unittest.TestCase):
    __why_not_scenario__ = 'Durable fake histories exercise each signal without opening a transport.'

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name).resolve()
        self.records = self.root / '.orch/records'
        self.spiral = importlib.import_module('codex_agents.health_spiral')
        self.store = importlib.import_module('codex_agents.spiral_records')

    def project(self, **fields):
        record = dict(v=1, steps=[dict(id='S35', merged=False)], reviews=[], runs=[],
                      last_merge_ms=None, usage=None)
        record.update(fields)
        self.store.write_project(self.records, record)
        return record

    def check(self):
        return self.spiral.SpiralCheck(self.records, PROJECT).run(CheckContext(time.monotonic() + 2, NOW, None))

    def reasons(self):
        return [f.reason_code for f in self.check()]

    @requirements('HM-S1')
    def test_HM_S1_fake_reviews_third_round_and_nonfalling_severity(self):
        self.project(reviews=[review(1, 4), review(2, 3)])
        self.assertEqual([], self.reasons())
        self.project(reviews=[review(1, 4), review(2, 3), review(3, 2)])
        self.assertEqual(['review_spiral'], self.reasons())
        self.assertIn('accept and merge, or continue?', self.check()[0].text)
        self.project(reviews=[review(1, 2), review(2, 2)])
        self.assertEqual(['review_spiral'], self.reasons())
        rows = [review(1, 2), review(2, 2)]
        rows[-1]['merged'] = True
        self.project(reviews=rows)
        self.assertEqual([], self.reasons())

    @requirements('HM-S1')
    def test_HM_S1_merge_resets_round_alarm_for_later_work_on_same_branch(self):
        rows = [review(1, 4), dict(review(2, 3), merged=True), review(3, 2)]
        self.project(reviews=rows)
        self.assertEqual([], self.reasons())

    @requirements('HM-S2')
    def test_HM_S2_requirements_or_diff_growth_during_fix(self):
        for field in ('requirements', 'diff_lines'):
            rows = [review(1, 4), review(2, 3)]
            rows[-1][field] += 1
            self.project(reviews=rows)
            self.assertEqual(['scope_growth'], self.reasons())
            rows[-1]['fix_round'] = False
            self.project(reviews=rows)
            self.assertEqual([], self.reasons())

    def launch(self, started=100, ended=None, launch_id='L1', step='S35', checked=True):
        self.store.write_launch(self.records, launch_id=launch_id, step_id=step,
                                started_ms=NOW - started * MINUTE,
                                ended_ms=None if ended is None else NOW - ended * MINUTE,
                                usage_checked=checked)

    @requirements('HM-S3')
    def test_HM_S3_at_Q2_90_minutes_while_running_and_after_merge(self):
        self.project(last_merge_ms=NOW - 91 * MINUTE)
        self.launch()
        self.assertIn('no_merge', self.reasons())
        self.project(last_merge_ms=NOW - 90 * MINUTE)
        self.assertNotIn('no_merge', self.reasons())
        self.project(last_merge_ms=NOW - 10 * MINUTE)
        self.assertNotIn('no_merge', self.reasons())
        self.launch(ended=0)
        self.project(last_merge_ms=NOW - 200 * MINUTE)
        self.assertNotIn('no_merge', self.reasons())

    @requirements('HM-S4')
    def test_HM_S4_uses_existing_automatic_rollover(self):
        from codex_agents.runner import Runner, load_policy
        r = Runner(self.root, load_policy(), out=io.StringIO())
        r.session.ctx = r.policy['hard_tokens']
        self.assertEqual('hard', r.automatic_trigger())
        r.session.ctx = r.policy['soft_tokens']
        r.session.responses = r.policy['min_session_responses']
        r.phase_done = True
        self.assertEqual('soft', r.automatic_trigger())
        self.project()
        self.assertEqual([], self.reasons())

    @requirements('HM-S5')
    def test_HM_S5_70_warning_90_blocks_and_unchecked_launch(self):
        self.project(usage=dict(used_pct=70, checked_ms=NOW, handoff_planned=False))
        self.assertEqual(['usage_warning'], self.reasons())
        self.assertIsNone(self.store.launch_block(self.records, NOW))
        self.project(usage=dict(used_pct=90, checked_ms=NOW, handoff_planned=True))
        self.assertEqual(['usage_limit'], self.reasons())
        self.assertEqual('USAGE LIMIT', self.store.launch_block(self.records, NOW))
        self.project(usage=dict(used_pct=70, checked_ms=NOW, handoff_planned=True))
        self.assertEqual([], self.reasons())
        self.launch(started=1, checked=False)
        self.assertEqual(['launch_usage_unchecked'], self.reasons())

    @requirements('HM-S7')
    def test_HM_S7_11_minutes_alerts_9_and_closed_do_not(self):
        self.project(runs=[run()])
        found = self.check()
        self.assertEqual(['run_stalled'], [f.reason_code for f in found])
        self.assertIn('run-1', found[0].text)
        self.assertIn('verify', found[0].text)
        self.assertIn('11 min', found[0].text)
        self.assertIn('queue-1', found[0].text)
        self.project(runs=[run(age=9)])
        self.assertEqual([], self.reasons())
        row = run()
        row['closed'] = True
        self.project(runs=[row])
        self.assertEqual([], self.reasons())

    @requirements('HM-S8')
    def test_HM_S8_results_without_close_names_refusal_and_offers_closing(self):
        row = run(age=1)
        row.update(worker_result=True, verifier_result=True, refusal='operational_qa_required')
        self.project(runs=[row])
        self.assertEqual(['run_unclosed'], self.reasons())
        self.assertIn('operational_qa_required', self.check()[0].text)
        self.assertIn('close', self.check()[0].text)
        row['closed'] = True
        self.project(runs=[row])
        self.assertEqual([], self.reasons())

    @requirements('S35-LIMITS')
    def test_owner_settings_validated_reloaded_and_all_limits_configurable(self):
        defaults = self.store.read_settings(self.records)
        self.assertEqual((90 * MINUTE, 10 * MINUTE, 3, 70, 90),
                         tuple(defaults[k] for k in ('no_merge_ms', 'stall_ms', 'review_rounds',
                                                    'usage_warn_pct', 'usage_stop_pct')))
        self.project(reviews=[review(1, 4), review(2, 3)], runs=[run(age=9)],
                     usage=dict(used_pct=70, checked_ms=NOW, handoff_planned=False))
        self.store.write_settings(self.records, dict(review_rounds=2, stall_ms=8 * MINUTE,
                                                     usage_warn_pct=60, usage_stop_pct=65))
        self.assertEqual({'review_spiral', 'run_stalled', 'usage_limit'}, set(self.reasons()))
        for bad in (dict(stall_ms=0), dict(review_rounds=True), dict(usage_warn_pct=91),
                    dict(usage_stop_pct=float('nan')), dict(usage_stop_pct=10 ** 400), dict(unknown=3)):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                self.store.write_settings(self.records, bad)

    @requirements('S34b-WRITERS')
    def test_priority_follows_durable_project_record_merge_and_intervals_complete(self):
        from codex_agents import health_spiral_drift as drift
        record = self.project(steps=[dict(id='S34', merged=False), dict(id='S35', merged=False)])
        self.launch(started=40, step='S34')
        self.launch(started=30, ended=0, launch_id='L2')
        self.assertEqual('S34', drift.top_step(drift.read_priority(self.records / 'priority.json')))
        record['steps'][0]['merged'] = True
        self.store.write_project(self.records, record)
        self.assertEqual('S35', drift.top_step(drift.read_priority(self.records / 'priority.json')))
        self.launch(started=40, ended=20, step='S34')
        rows = drift.read_launches(self.records / 'launches.jsonl')
        self.assertEqual(2, len(rows))
        self.assertEqual(NOW - 20 * MINUTE, rows[0]['ended_ms'])

    @requirements('S35-WIRING')
    def test_same_site_registers_S1_to_S8_and_S6_once_per_project(self):
        self.project()
        monitor = HealthMonitor()
        self.spiral.register_project(monitor, self.records, PROJECT)
        self.spiral.register_project(monitor, self.records, PROJECT)
        other = 'prj_' + 'b' * 32
        self.spiral.register_project(monitor, self.records, other)
        self.assertEqual(2, len(monitor._checks))
        self.project(runs=[run()])
        monitor.run_pass(now_ms=NOW)
        self.assertEqual(['run_stalled'], [f['reason_code'] for f in monitor.view(PROJECT)['findings']])
        self.assertEqual([], monitor.view(None)['findings'])

    @requirements('S35-RECORDS')
    def test_bounded_records_invalid_input_and_symlinks_are_not_followed(self):
        self.project()
        outside = self.root / 'outside.json'
        outside.write_text('private')
        (self.records / 'project.json').unlink()
        (self.records / 'project.json').symlink_to(outside)
        self.assertEqual(['spiral_input_invalid'], self.reasons())
        with self.assertRaises((ValueError, OSError)):
            self.project()
        self.assertEqual('private', outside.read_text())
        (self.records / 'project.json').unlink()
        (self.records / 'project.json').write_text('x' * (self.store.MAX_PROJECT_BYTES + 1))
        self.assertEqual(['spiral_input_invalid'], self.reasons())
        (self.records / 'project.json').write_text('{"v":true}')
        self.assertEqual(['spiral_input_invalid'], self.reasons())

    @requirements('S35-RECORDS')
    def test_new_files_survive_runner_backup_restore(self):
        from codex_agents.runner_archive import backup, restore
        self.project(runs=[run()])
        self.store.write_settings(self.records, dict(stall_ms=8 * MINUTE))
        self.launch(started=1)
        archive = self.root / 'backup.json'
        backup(self.root / '.orch', archive)
        self.assertNotIn('records/.spiral.lock', json.loads(archive.read_text())['files'])
        restored = self.root / 'restored'
        restore(archive, restored)
        for name in ('project.json', 'priority.json', 'launches.jsonl', 'spiral-settings.json'):
            self.assertEqual((self.records / name).read_bytes(), (restored / 'records' / name).read_bytes())

    @requirements('S35-RECORDS')
    def test_runtime_inventory_and_inert_imports(self):
        from codex_agents.runtime_files import RUNTIME_FILES
        for name in ('health_spiral', 'spiral_records'):
            self.assertIn('codex_agents/' + name + '.py', RUNTIME_FILES)
            self.assertTrue((ORCHESTRATION_ROOT / 'codex_agents' / (name + '.py')).is_file())
            with patch('builtins.open', side_effect=AssertionError('import I/O')), \
                 patch.object(os, 'open', side_effect=AssertionError('import I/O')), \
                 patch.object(Path, 'read_text', side_effect=AssertionError('import I/O')):
                importlib.reload(importlib.import_module('codex_agents.' + name))

    @requirements('S34b-WRITERS', 'S35-RECORDS')
    def test_launch_retention_past_row_and_byte_limits_retires_only_completed(self):
        self.project()
        from codex_agents import health_spiral_drift as drift
        with patch.object(drift, 'MAX_HISTORY_ROWS', 3):
            self.launch(started=4, launch_id='live')
            for i in range(6):
                self.launch(started=3, ended=1, launch_id='done-' + str(i))
            rows = self.store.read_launches(self.records)
            self.assertEqual(['live', 'done-4', 'done-5'], [r['launch_id'] for r in rows])
        with patch.object(drift, 'MAX_HISTORY_BYTES', 600):
            for i in range(6, 10):
                self.launch(started=3, ended=1, launch_id='done-' + str(i))
            self.assertLessEqual((self.records / 'launches.jsonl').stat().st_size, 600)
            self.assertIn('live', [r['launch_id'] for r in self.store.read_launches(self.records)])

    @requirements('S34b-WRITERS', 'S35-RECORDS')
    def test_launch_completion_cannot_rewrite_identity_or_reopen_ended_interval(self):
        self.launch(started=3, ended=1)
        before = (self.records / 'launches.jsonl').read_bytes()
        for change in (dict(step='S34', ended=1), dict(ended=None), dict(started=4, ended=1)):
            with self.subTest(change=change), self.assertRaises(ValueError):
                self.launch(**dict(dict(started=3), **change))
        self.assertEqual(before, (self.records / 'launches.jsonl').read_bytes())

    @requirements('S35-LIMITS', 'S34b-WRITERS')
    def test_owner_drift_limits_apply_and_priority_projection_repairs_after_interruption(self):
        self.project(steps=[dict(id='S34', merged=False), dict(id='S35', merged=False)])
        self.launch(started=40, ended=0)
        monitor = HealthMonitor()
        check = self.spiral.register_project(monitor, self.records, PROJECT)
        context = CheckContext(time.monotonic() + 2, NOW, None)
        self.assertIn('priority_drift', [f.reason_code for f in check.run(context)])
        self.store.write_settings(self.records, dict(drift_min_total_ms=60 * MINUTE))
        self.assertNotIn('priority_drift', [f.reason_code for f in check.run(context)])
        (self.records / 'priority.json').write_text('{"v":1,"steps":[]}')
        check.run(context)
        self.assertEqual('S34', json.loads((self.records / 'priority.json').read_text())['steps'][0]['id'])

    @requirements('S35-LIMITS', 'S35-RECORDS')
    def test_no_merge_and_scope_limits_change_without_restart_and_bad_settings_block_launch(self):
        self.project(reviews=[review(1, 4), dict(review(2, 3), diff_lines=110)])
        self.launch(started=89)
        self.store.write_settings(self.records, dict(no_merge_ms=88 * MINUTE, scope_growth_ratio=1.2))
        self.assertEqual(['no_merge'], self.reasons())
        (self.records / 'spiral-settings.json').write_text('{"v":1,"limits":{"stall_ms":false}}')
        self.assertEqual(['spiral_input_invalid'], self.reasons())
        self.assertIn('USAGE LIMIT', self.store.launch_block(self.records, NOW))

    @requirements('S35-RECORDS')
    def test_pinned_writer_does_not_follow_directory_or_lock_symlinks(self):
        self.project()
        moved = self.records.with_name('saved')
        self.records.rename(moved)
        self.records.symlink_to(moved, target_is_directory=True)
        from codex_agents.health_spiral_drift import InputInvalid
        with self.assertRaises((ValueError, InputInvalid, OSError)):
            self.store.write_settings(self.records, {})
        self.records.unlink()
        moved.rename(self.records)
        lock = self.records / '.spiral.lock'
        lock.unlink()
        outside = self.root / 'private'
        outside.write_text('secret')
        lock.symlink_to(outside)
        with self.assertRaises(OSError):
            self.store.write_settings(self.records, {})
        self.assertEqual('secret', outside.read_text())

    @requirements('S35-RECORDS')
    def test_project_record_bounds_closed_types_and_settings_bounds(self):
        record = self.project()
        for field, bad in (('v', True), ('runs', [run()] * (self.store.MAX_RUNS + 1)),
                           ('reviews', [review(1)] * (self.store.MAX_REVIEWS + 1)),
                           ('steps', [dict(id='S35', merged=False)] * 4097)):
            with self.subTest(field=field), self.assertRaises(ValueError):
                self.store.write_project(self.records, dict(record, **{field: bad}))
        for field, bad in (('closed', 1), ('refusal', 'private content'), ('last_step_ms', True)):
            with self.subTest(field=field), self.assertRaises(ValueError):
                self.store.write_project(self.records, dict(record, runs=[dict(run(), **{field: bad})]))
        self.store.write_settings(self.records, {})
        (self.records / 'spiral-settings.json').write_text('x' * (self.store.MAX_SETTINGS_BYTES + 1))
        with self.assertRaises(ValueError):
            self.store.read_settings(self.records)

    @requirements('S35-RECORDS')
    def test_disappeared_records_directory_never_falls_back_to_current_directory(self):
        from codex_agents import health_spiral_drift as drift
        with patch.object(drift, 'open_records_dir', return_value=None), \
             patch.object(os, 'open', side_effect=AssertionError('no unpinned open')):
            with self.assertRaises(drift.InputInvalid):
                self.store.write_settings(self.records, {})

    @requirements('S35-RECORDS')
    def test_review_counts_are_bounded_before_arithmetic(self):
        record = self.project()
        for field in ('round', 'requirements', 'diff_lines'):
            with self.subTest(field=field), self.assertRaises(ValueError):
                self.store.write_project(self.records, dict(record, reviews=[dict(review(1), **{field: 10 ** 400})]))


class WiringTests(unittest.TestCase):
    __why_not_scenario__ = 'Real collector/runner boundaries with disposable records and fake adapters, no sockets.'
    setUp = SpiralTests.setUp
    project = SpiralTests.project
    reasons = SpiralTests.reasons
    check = SpiralTests.check

    @requirements('HM-S5', 'S34b-WRITERS')
    def test_runner_usage_readings_feed_monitor_and_mark_unknown_without_zero(self):
        from codex_agents.runner import Runner, load_policy
        r = Runner(self.root, load_policy(), out=io.StringIO(), clock=lambda: NOW / 1000)
        self.project()
        r._note_window(dict(primary=dict(used_percent=75, resets_at=NOW / 1000 + 3600), observed=NOW / 1000))
        self.assertEqual(['usage_warning'], self.reasons())
        self.assertEqual(75, self.store.read_project(self.records)['usage']['used_pct'])
        r._note_window(None)
        self.assertIsNone(self.store.read_project(self.records)['usage'])
    @requirements('S34b-WRITERS', 'HM-S5')
    def test_runner_records_step_and_end_and_usage_gate_precedes_adapter_start(self):
        from codex_agents.runner import Runner, load_policy
        pol = load_policy()
        r = Runner(self.root, pol, out=io.StringIO(), clock=lambda: NOW / 1000)
        r.records.set_step('S35')
        r.weighted_usage = Mock(return_value=False)
        r.validate_selection = Mock()
        r.registry = Mock()
        transport = r.registry.resolve_provider.return_value.open_runner_session.return_value
        transport.close.return_value = True
        transport.unsent.return_value = []
        transport.argv_for.return_value = []
        r.send_first = Mock()
        r.flush_held = Mock()
        r.records.snapshot_git = Mock()
        self.project(usage=dict(used_pct=90, checked_ms=NOW, handoff_planned=False))
        self.assertFalse(r.begin_session(pol['default_provider'], pol['default_model'], pol['default_effort'], 'go'))
        transport.start.assert_not_called()
        self.project(usage=dict(used_pct=20, checked_ms=NOW, handoff_planned=False))
        self.assertTrue(r.begin_session(pol['default_provider'], pol['default_model'], pol['default_effort'], 'go'))
        self.assertEqual('S35', self.store.read_launches(self.records)[0]['step_id'])
        r.clock = lambda: NOW / 1000 + 5
        r.end_session()
        rows = self.store.read_launches(self.records)
        self.assertEqual(1, len(rows))
        self.assertEqual(NOW + 5000, rows[0]['ended_ms'])
        self.assertTrue(rows[0]['usage_checked'])

    @requirements('S35-WIRING')
    def test_collector_registration_uses_active_project_roots_without_sockets(self):
        from codex_agents.learning_store import CollectorServer
        service = object.__new__(CollectorServer)
        service.health_monitor = HealthMonitor()
        service._sweeps_stop = Mock()
        service._sweeps_stop.is_set.return_value = False
        service._spiral_projects = {}
        service._spiral_roots = ((PROJECT, str(self.root)),)
        service._ledger_owner = None
        service.ledger = Mock()
        service.ledger.active_project_roots.return_value = [(PROJECT, str(self.root))]
        service.ledger.active_project_roots.side_effect = AssertionError('health pass must not wait for the ledger')
        service.sweep_error = None
        self.project(runs=[run()])
        with patch('codex_agents.health_monitor.time.time_ns', return_value=NOW * 1_000_000):
            service._run_health_pass()
            service._run_health_pass()
        self.assertEqual(1, len(service.health_monitor._checks))
        self.assertEqual(['run_stalled'], [f['reason_code'] for f in service.health_monitor.view(PROJECT)['findings']])

    @requirements('S35-WIRING')
    def test_project_removal_drops_the_registration_and_other_project_visibility(self):
        monitor = HealthMonitor()
        registered = {}
        self.spiral.reconcile_projects(monitor, [(PROJECT, str(self.root))], registered)
        self.spiral.reconcile_projects(monitor, [], registered)
        self.assertEqual({}, registered)
        self.assertEqual([], monitor._checks)

    @requirements('S34b-WRITERS', 'S35-LIMITS')
    def test_owner_record_commands_publish_project_and_settings(self):
        from codex_agents.runner import main
        record = self.project()
        record['steps'][0]['merged'] = True
        self.assertEqual(0, main(['record', 'project ' + json.dumps(record), '--project', str(self.root)]))
        self.assertEqual([], [s for s in json.loads((self.records / 'priority.json').read_text())['steps'] if not s['merged']])
        self.assertEqual(0, main(['record', 'settings {"review_rounds":5}', '--project', str(self.root)]))
        self.assertEqual(5, self.store.read_settings(self.records)['review_rounds'])

    @requirements('S34b-WRITERS')
    def test_legacy_free_text_step_is_recorded_as_missing_ID_instead_of_preventing_launch(self):
        from codex_agents.runner import Runner, load_policy
        r = Runner(self.root, load_policy(), out=io.StringIO(), clock=lambda: NOW / 1000)
        r.records.set_step('a free text activity')
        r._start_launch_record()
        self.assertIsNone(self.store.read_launches(self.records)[0]['step_id'])

    @requirements('S35-WIRING')
    def test_registration_capacity_error_does_not_suppress_the_existing_health_pass(self):
        from codex_agents.learning_store import CollectorServer
        service = object.__new__(CollectorServer)
        service.health_monitor = Mock()
        service._sweeps_stop = Mock()
        service._spiral_roots = ()
        service._spiral_projects = {}
        with patch.object(self.spiral, 'reconcile_projects', side_effect=ValueError('capacity')):
            service._run_health_pass()
        service.health_monitor.run_pass.assert_called_once()
