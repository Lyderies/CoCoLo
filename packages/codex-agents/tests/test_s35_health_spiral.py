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

from tests.runner_owner_support import exercise_owner_run, owner_runner
from tests.support import ORCHESTRATION_ROOT
from test_framework import requirements
from codex_agents.health_monitor import CheckContext, HealthMonitor

NOW = 1_800_000_000_000
MINUTE = 60_000
PROJECT = 'prj_' + 'a' * 32
PROV = 'prov-a'  # a fake provider identifier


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
        base = Path(self.tmp.name).resolve()
        self.root = base / 'project'
        self.root.mkdir()
        self.records = self.root / '.orch/records'
        self.spiral = importlib.import_module('codex_agents.health_spiral')
        self.store = importlib.import_module('codex_agents.spiral_records')
        self.state = base / 'account-state'
        self.state.mkdir(mode=0o700)

    def user_settings(self, **values):
        (self.state / 'user-settings.json').write_text(json.dumps(values))

    def settings(self):
        from codex_agents import user_settings
        return lambda: user_settings.load(self.state)

    def project(self, **fields):
        record = dict(v=1, steps=[dict(id='S35', merged=False)], reviews=[], runs=[],
                      last_merge_ms=None, usage=None)
        record.update(fields)
        self.store.write_project(self.records, record)
        return record

    def check(self):
        return self.spiral.SpiralCheck(self.records, PROJECT, settings=self.settings()).run(
            CheckContext(time.monotonic() + 2, NOW, None))

    def reasons(self):
        return [f.reason_code for f in self.check()]

    @requirements('HM-S5', 'S35-LIMITS')
    def test_explicit_full_allowance_preserves_default_stop_and_other_settings(self):
        from codex_agents import user_settings
        self.assertEqual(90, user_settings.load(self.state).usage_stop_percent)
        for stop in (90, 99, 100):
            self.user_settings(usage_stop_percent=stop, run_stall_ms=8 * MINUTE)
            settings = user_settings.load(self.state)
            self.assertIsNone(settings.warning)
            self.assertEqual((stop, 8 * MINUTE), (settings.usage_stop_percent, settings.run_stall_ms))
            limits = self.store.limits(settings)
            for provider in ('codex', 'claude'):
                for used in (89.99, 90, 92, 99.99, 100):
                    with self.subTest(stop=stop, provider=provider, used=used):
                        self.store.note_usage(self.records, provider,
                            dict(primary=dict(used_percent=used), observed=NOW / 1000), NOW)
                        refusal = self.store.launch_block(self.records, NOW, provider, limits)
                        self.assertEqual(used >= stop, refusal is not None)
                        if refusal:
                            self.assertTrue(refusal.startswith('USAGE LIMIT'))
        for bad in (101, True, 100.0, -1):
            self.user_settings(usage_stop_percent=bad)
            loaded = user_settings.load(self.state)
            self.assertEqual((90, user_settings.WARNING), (loaded.usage_stop_percent, loaded.warning))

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
        self.assertIn('no_merge', self.reasons())  # decision 641 LOW-1: exactly 90:00 alerts
        self.project(last_merge_ms=NOW - 89 * MINUTE)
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
        self.project(usage={PROV: dict(used_pct=70, checked_ms=NOW - 2 * MINUTE, handoff_planned=False)})
        self.assertEqual(['usage_warning'], self.reasons())
        self.assertIsNone(self.store.launch_block(self.records, NOW, PROV))
        self.project(usage={PROV: dict(used_pct=90, checked_ms=NOW - MINUTE, handoff_planned=True)})
        self.assertEqual(['usage_limit'], self.reasons())
        self.assertTrue(self.store.launch_block(self.records, NOW, PROV).startswith('USAGE LIMIT'))
        self.project(usage={PROV: dict(used_pct=70, checked_ms=NOW, handoff_planned=True)})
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
        from codex_agents import user_settings
        defaults = self.store.limits(user_settings.load(self.state))
        self.assertEqual((90 * MINUTE, 10 * MINUTE, 3, 70, 90),
                         tuple(defaults[k] for k in ('no_merge_ms', 'stall_ms', 'review_rounds',
                                                    'usage_warn_pct', 'usage_stop_pct')))
        self.project(reviews=[review(1, 4), review(2, 3)], runs=[run(age=9)],
                     usage={PROV: dict(used_pct=70, checked_ms=NOW, handoff_planned=False)})
        self.user_settings(review_round_limit=2, run_stall_ms=8 * MINUTE, usage_warning_percent=60,
                           usage_stop_percent=65)
        self.assertEqual({'review_spiral', 'run_stalled', 'usage_limit'}, set(self.reasons()))
        for bad in (dict(run_stall_ms=0), dict(review_round_limit=True), dict(usage_warning_percent=91),
                    dict(usage_stop_percent=float('nan')), dict(usage_stop_percent=10 ** 400), dict(unknown=3)):
            with self.subTest(bad=bad):
                self.user_settings(**bad)
                self.assertEqual(user_settings.WARNING, user_settings.load(self.state).warning)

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
        self.store.note_usage(self.records, PROV, dict(primary=dict(used_percent=5), observed=NOW / 1000), NOW)
        self.store.write_review(self.records, review_id='r1', step_id='S35', ended_ms=NOW, severity=1)
        self.launch(started=1)
        archive = self.root / 'backup.json'
        backup(self.root / '.orch', archive)
        self.assertNotIn('records/.spiral.lock', json.loads(archive.read_text())['files'])
        restored = self.root / 'restored'
        restore(archive, restored)
        for name in ('project.json', 'priority.json', 'launches.jsonl', 'usage.json', 'reviews.jsonl'):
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
        check = self.spiral.register_project(monitor, self.records, PROJECT, settings=self.settings())
        context = CheckContext(time.monotonic() + 2, NOW, None)
        self.assertIn('priority_drift', [f.reason_code for f in check.run(context)])
        self.user_settings(drift_min_total_ms=60 * MINUTE)
        self.assertNotIn('priority_drift', [f.reason_code for f in check.run(context)])
        (self.records / 'priority.json').write_text('{"v":1,"steps":[]}')
        check.run(context)
        self.assertEqual('S34', json.loads((self.records / 'priority.json').read_text())['steps'][0]['id'])

    @requirements('S35-LIMITS', 'S35-RECORDS')
    def test_no_merge_and_scope_limits_change_without_restart_and_bad_settings_block_launch(self):
        self.project(reviews=[review(1, 4), dict(review(2, 3), diff_lines=110)])
        self.launch(started=89)
        self.user_settings(no_merge_warning_ms=88 * MINUTE, scope_growth_percent=120)
        self.assertEqual(['no_merge'], self.reasons())
        # Decision 641 HIGH-4: one shared settings rule; an invalid file puts the decided defaults in force.
        (self.state / 'user-settings.json').write_text('{"run_stall_ms":false}')
        self.assertEqual(['scope_growth'], self.reasons())
        self.assertIsNone(self.store.launch_block(self.records, NOW, PROV, self.store.limits()))

    @requirements('S35-RECORDS')
    def test_pinned_writer_does_not_follow_directory_or_lock_symlinks(self):
        self.project()
        moved = self.records.with_name('saved')
        self.records.rename(moved)
        self.records.symlink_to(moved, target_is_directory=True)
        from codex_agents.health_spiral_drift import InputInvalid
        with self.assertRaises((ValueError, InputInvalid, OSError)):
            self.store.write_review(self.records, review_id='r1', step_id=None, ended_ms=NOW, severity=0)
        self.records.unlink()
        moved.rename(self.records)
        lock = self.records / '.spiral.lock'
        lock.unlink()
        outside = self.root / 'private'
        outside.write_text('secret')
        lock.symlink_to(outside)
        with self.assertRaises(OSError):
            self.store.write_review(self.records, review_id='r1', step_id=None, ended_ms=NOW, severity=0)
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
        from codex_agents import user_settings
        (self.state / 'user-settings.json').write_text('x' * (user_settings.SETTINGS_BYTES + 1))
        self.assertEqual(user_settings.WARNING, user_settings.load(self.state).warning)

    @requirements('S35-RECORDS')
    def test_disappeared_records_directory_never_falls_back_to_current_directory(self):
        from codex_agents import health_spiral_drift as drift
        with patch.object(drift, 'open_records_dir', return_value=None), \
             patch.object(os, 'open', side_effect=AssertionError('no unpinned open')):
            with self.assertRaises(drift.InputInvalid):
                self.store.write_review(self.records, review_id='r1', step_id=None, ended_ms=NOW, severity=0)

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
    settings = SpiralTests.settings
    user_settings = SpiralTests.user_settings

    @requirements('HM-S5', 'S34b-WRITERS')
    def test_runner_usage_readings_feed_monitor_and_mark_unknown_without_zero(self):
        from codex_agents.runner import Runner, load_policy
        r = Runner(self.root, load_policy(), out=io.StringIO(), clock=lambda: NOW / 1000)
        r.session.provider = PROV
        self.project()
        r._note_window(dict(primary=dict(used_percent=75, resets_at=NOW / 1000 + 3600), observed=NOW / 1000))
        self.assertEqual(['usage_warning'], self.reasons())
        self.assertEqual(75, self.store.read_usage(self.records)[PROV]['used_pct'])
        r._note_window(None)
        # Decision 641 HIGH-2: unknown is noted, never a cleared (0%) value.
        self.assertEqual(75, self.store.read_usage(self.records)[PROV]['used_pct'])
        self.assertEqual(NOW, self.store.read_usage(self.records)[PROV]['unknown_ms'])
    @requirements('S34b-WRITERS', 'HM-S5')
    def test_runner_records_step_and_end_and_usage_gate_precedes_adapter_start(self):
        from codex_agents.runner import load_policy
        pol = load_policy()
        r = owner_runner(self.root, pol, self.state, out=io.StringIO(), clock=lambda: NOW / 1000)
        self.records = r.records.dir

        def exercise():
            r.records.set_step('S35')
            r.weighted_usage = Mock(return_value=False)
            r.validate_selection = Mock()
            r.registry = Mock()
            transport = r.registry.resolve_provider.return_value.open_runner_session.return_value
            transport.close.return_value = True
            transport.unsent.return_value = []
            transport.argv_for.return_value = []
            transport.metered = True
            transport.is_alive.return_value = False
            r.send_first = Mock()
            r.flush_held = Mock()
            r.records.snapshot_git = Mock()
            provider = pol['default_provider']
            self.project(usage={provider: dict(used_pct=90, checked_ms=NOW - MINUTE, handoff_planned=False)})
            self.assertFalse(r.begin_session(pol['default_provider'], pol['default_model'], pol['default_effort'], 'go'))
            transport.start.assert_not_called()
            self.project(usage={provider: dict(used_pct=20, checked_ms=NOW, handoff_planned=False)})
            self.assertTrue(r.begin_session(pol['default_provider'], pol['default_model'], pol['default_effort'], 'go'))
            self.assertEqual('S35', self.store.read_launches(self.records)[0]['step_id'])
            r.clock = lambda: NOW / 1000 + 5
            r.end_session()
            rows = self.store.read_launches(self.records)
            self.assertEqual(1, len(rows))
            self.assertEqual(NOW + 5000, rows[0]['ended_ms'])
            self.assertTrue(rows[0]['usage_checked'])

        exercise_owner_run(r, exercise)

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
        # Decision 641 HIGH-4: settings are not an orch record; the watched primary cannot change them.
        with self.assertRaises(SystemExit), patch('sys.stderr', io.StringIO()):
            main(['record', 'settings {"review_rounds":5}', '--project', str(self.root)])
        self.assertEqual(3, self.store.limits()['review_rounds'])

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


# ---- Round 2 (decision 641): one test per review finding, each reproducing the reviewer's scenario ----------

PROV_A, PROV_B = 'prov-a', 'prov-b'  # fake provider identifiers: no provider name is written in code


def reading(pct, resets_in_s=3600, observed_ms=NOW):
    return dict(primary=dict(used_percent=pct, resets_at=observed_ms / 1000 + resets_in_s), observed=observed_ms / 1000)


class FakeOwner:
    """The collector's ledger owner, over one disposable SQLite database with the real ledger schema."""

    def __init__(self, connection):
        self.ledger = Mock()
        self.ledger._connection = connection
        self.callers = []

    def call(self, operation, *, caller='ledger', contain_errors=False, **_):
        self.callers.append(caller)
        return operation()


def ledger_db():
    import sqlite3
    from codex_agents.learning_store import _BACKUP_RESTORE_SCHEMA
    db = sqlite3.connect(':memory:', check_same_thread=False, isolation_level=None)
    db.row_factory = sqlite3.Row
    db.executescript(_BACKUP_RESTORE_SCHEMA)
    return db


def bind(db, run_id, orchestration_id, state, progress_ms, project=PROJECT):
    db.execute("INSERT INTO host_run_bindings(project_id,handle_digest,run_id,assignment_digest,task_digest,route_digest,"
               "configuration_digest,client_version,created_at_ms,expires_at_ms,orchestration_id,binding_state,"
               "last_progress_at_ms) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
               (project, 'h' + run_id, run_id, 'a', 't', 'r', 'c', 'v', progress_ms, NOW + 3_600_000,
                orchestration_id, state, progress_ms))


def orchestrate(db, orchestration_id, status='active', project=PROJECT):
    db.execute("INSERT INTO orchestrations(project_id,orchestration_id,handle_digest,client_version,status,"
               "started_at_ms,expires_at_ms) VALUES (?,?,?,?,?,?,?)",
               (project, orchestration_id, 'h' + orchestration_id, 'v', status, NOW - 60 * MINUTE, NOW + 3_600_000))


class Round2Tests(unittest.TestCase):
    __why_not_scenario__ = 'Decision 641 fixes: disposable records, a disposable git repository and a fake ledger owner.'

    def setUp(self):
        SpiralTests.setUp(self)

    project = SpiralTests.project

    def user_settings(self, **values):
        (self.state / 'user-settings.json').write_text(json.dumps(values))

    def runner(self, clock=None, *, owner=False):
        from codex_agents.runner import Runner, load_policy
        pol = load_policy()
        kw = {'settings_root': self.state} if 'settings_root' in Runner.__init__.__code__.co_varnames else {}
        if owner:
            r = owner_runner(self.root, pol, self.state, out=io.StringIO(), clock=clock or (lambda: NOW / 1000))
            self.records = r.records.dir
        else:
            r = Runner(self.root, pol, out=io.StringIO(), clock=clock or (lambda: NOW / 1000), **kw)
            r.records.set_step('S35')
        r.weighted_usage = Mock(return_value=False)
        r.validate_selection = Mock()
        r.registry = Mock()
        transport = r.registry.resolve_provider.return_value.open_runner_session.return_value
        transport.close.return_value = True
        transport.unsent.return_value = []
        transport.argv_for.return_value = []
        if owner:
            transport.metered = True
            transport.is_alive.return_value = False
        r.send_first = Mock()
        r.flush_held = Mock()
        r.records.snapshot_git = Mock()
        return r, pol, transport

    def start(self, r, pol, provider):
        started = r.begin_session(provider, pol['default_model'], pol['default_effort'], 'go')
        if started:
            r.end_session()
        return started

    def check(self, **kw):
        from codex_agents import user_settings
        try:
            check = self.spiral.SpiralCheck(self.records, PROJECT, settings=lambda: user_settings.load(self.state), **kw)
        except TypeError:
            check = self.spiral.SpiralCheck(self.records, PROJECT)
        return check.run(CheckContext(time.monotonic() + 2, NOW, None))

    def reasons(self, **kw):
        return [f.reason_code for f in self.check(**kw)]

    # HIGH-1 ---------------------------------------------------------------------------------------------------
    @requirements('S35-R2-H1')
    def test_R2_H1_one_provider_at_90_stops_only_its_own_launches(self):
        r, pol, transport = self.runner(owner=True)

        def exercise():
            r.records.set_step('S35')
            self.project()
            r.session.provider = PROV_A
            r._note_window(reading(95))
            self.assertFalse(r.begin_session(PROV_A, pol['default_model'], pol['default_effort'], 'go'))
            transport.start.assert_not_called()
            self.assertTrue(r.begin_session(PROV_B, pol['default_model'], pol['default_effort'], 'go'))
            transport.start.assert_called_once()

        exercise_owner_run(r, exercise)

    # HIGH-2 ---------------------------------------------------------------------------------------------------
    @requirements('S35-R2-H2')
    def test_R2_H2_unknown_reading_and_project_snapshot_never_clear_a_known_90(self):
        from codex_agents.runner import main
        r, pol, transport = self.runner()
        record = self.project()
        r.session.provider = PROV_A
        r._note_window(reading(95))
        r._note_window(None)  # the next rollout had no rate_limits
        self.assertFalse(self.start(r, pol, PROV_A))
        self.assertEqual(0, main(['record', 'project ' + json.dumps(record), '--project', str(self.root)]))
        self.assertFalse(self.start(r, pol, PROV_A))
        transport.start.assert_not_called()

    @requirements('S35-R2-H2')
    def test_R2_H2_unknown_is_the_cautious_two_launch_rule_never_zero(self):
        limits = self.store.limits()
        self.assertIsNone(self.store.launch_block(self.records, NOW, PROV_A, limits, live_on_provider=1))
        self.assertIn('USAGE UNKNOWN', self.store.launch_block(self.records, NOW, PROV_A, limits, live_on_provider=2))
        self.store.note_usage(self.records, PROV_A, reading(20), NOW)
        self.assertIsNone(self.store.launch_block(self.records, NOW, PROV_A, limits, live_on_provider=5))

    @requirements('S35-R2-H2')
    def test_R2_H2_newer_runner_reading_survives_an_older_published_snapshot_and_reset_ends_a_stop(self):
        r, pol, transport = self.runner(owner=True)

        def exercise():
            r.records.set_step('S35')
            r.session.provider = PROV_A
            r._note_window(reading(95, resets_in_s=60))
            record = self.project(usage={PROV_A: dict(used_pct=10, checked_ms=NOW - MINUTE, handoff_planned=True)})
            self.assertEqual(95, self.store.read_usage(self.records)[PROV_A]['used_pct'])
            self.assertTrue(self.store.read_usage(self.records)[PROV_A]['handoff_planned'])
            self.assertEqual(record['usage'], self.store.read_project(self.records)['usage'])
            self.assertFalse(self.start(r, pol, PROV_A))
            r.clock = lambda: NOW / 1000 + 61  # the window reset: the stop ends, the value is no longer current
            self.assertTrue(self.start(r, pol, PROV_A))

        exercise_owner_run(r, exercise)

    # HIGH-3 ---------------------------------------------------------------------------------------------------
    @requirements('S35-R2-H3')
    def test_R2_H3_child_stall_and_unclosed_run_come_from_the_ledger_without_any_published_run(self):
        from codex_agents.learning_store import CollectorServer
        db = ledger_db()
        bind(db, 'run:stalled', 'orc:one', 'pending', NOW - 11 * MINUTE)
        bind(db, 'run:fresh', 'orc:one', 'pending', NOW - 9 * MINUTE)
        orchestrate(db, 'orc:two')
        bind(db, 'run:worker', 'orc:two', 'terminal', NOW - 20 * MINUTE)
        bind(db, 'run:verifier', 'orc:two', 'terminal', NOW - 15 * MINUTE)
        orchestrate(db, 'orc:three', status='completed')
        bind(db, 'run:w3', 'orc:three', 'terminal', NOW - 20 * MINUTE)
        bind(db, 'run:v3', 'orc:three', 'terminal', NOW - 15 * MINUTE)
        bind(db, 'run:other', 'orc:x', 'pending', NOW - 50 * MINUTE, project='prj_' + 'b' * 32)
        self.project()  # the primary publishes no runs at all
        service = object.__new__(CollectorServer)
        service.health_monitor = HealthMonitor()
        service._sweeps_stop = Mock()
        service._sweeps_stop.is_set.return_value = False
        service._spiral_projects = {}
        service._spiral_roots = ((PROJECT, str(self.root)),)
        service._ledger_owner = FakeOwner(db)
        service.sweep_error = None
        with patch('codex_agents.health_monitor.time.time_ns', return_value=NOW * 1_000_000):
            service._run_health_pass()
        found = {(f['reason_code'], f['subject']) for f in service.health_monitor.view(PROJECT)['findings']}
        self.assertEqual({('run_stalled', 'run:stalled'), ('run_unclosed', 'orc:two')}, found)
        text = ' '.join(f['text'] for f in service.health_monitor.view(PROJECT)['findings'])
        self.assertIn('11 min', text)
        self.assertIn('orc:one', text)  # the orchestration waiting on the stalled run is named
        self.assertIn('close', text)

    def settings_fn(self):
        from codex_agents import user_settings
        return lambda: user_settings.load(self.state)

    def ledger_check(self, db, check=None):
        from codex_agents import user_settings
        check = check or self.spiral.SpiralCheck(self.records, PROJECT, settings=lambda: user_settings.load(self.state),
                                                 ledger=self.spiral.ledger_reader(FakeOwner(db)))
        return check, check.run(CheckContext(time.monotonic() + 2, NOW, None))

    @requirements('S35-R2-H3')
    def test_R2_H3_missing_or_invalid_local_records_do_not_hide_the_ledger_evidence(self):
        """Review P8 HIGH: the ledger check runs whatever the runner records are."""
        db = ledger_db()
        bind(db, 'run:stalled', 'orc:one', 'pending', NOW - 11 * MINUTE)
        self.assertFalse(self.records.exists())  # no runner records at all
        _, found = self.ledger_check(db)
        self.assertEqual([('run_stalled', 'run:stalled')], [(f.reason_code, f.subject) for f in found])
        self.project()
        for path in self.records.iterdir():
            if path.is_file():
                path.write_text('{ not json')
        _, found = self.ledger_check(db)
        self.assertEqual({'spiral_input_invalid', 'run_stalled'}, {f.reason_code for f in found})

    @requirements('S35-R2-H3')
    def test_R2_H3_more_than_one_page_of_orchestrations_and_stalled_runs_are_all_reported(self):
        """Review P8 MED: eligibility is applied before the page limit, and the page moves on each pass, so sixteen
        older ineligible orchestrations never hide a qualifying seventeenth, and 20 stalled runs are all reported."""
        db = ledger_db()
        for i in range(16):  # older, active, nothing finished: not eligible
            orchestrate(db, 'orc:idle%02d' % i)
        orchestrate(db, 'orc:done')
        bind(db, 'run:w', 'orc:done', 'terminal', NOW - 20 * MINUTE)
        bind(db, 'run:v', 'orc:done', 'terminal', NOW - 15 * MINUTE)
        for i in range(20):
            bind(db, 'run:s%02d' % i, 'orc:idle00', 'pending', NOW - (30 + i) * MINUTE)
        check, found = self.ledger_check(db)
        seen = {(f.reason_code, f.subject) for f in found}
        for _ in range(3):  # the details rotate through the monitor's cut (round 2), so look over a few passes
            check, found = self.ledger_check(db, check)
            seen |= {(f.reason_code, f.subject) for f in found}
        self.assertIn(('run_unclosed', 'orc:done'), seen)
        stalled = {subject for reason, subject in seen if reason == 'run_stalled'}
        self.assertEqual({'run:s%02d' % i for i in range(20)}, stalled)
        db.execute("UPDATE host_run_bindings SET binding_state='terminal' WHERE run_id='run:s19'")
        seen = set()
        for _ in range(4):
            check, found = self.ledger_check(db, check)
            seen |= {f.subject for f in found if f.reason_code == 'run_stalled'}
        self.assertNotIn('run:s19', seen)
        self.assertEqual(19, len(seen))

    def visible(self, check, db, passes):
        """What the monitor shows per pass: its own per-check cut applied to the check's findings."""
        from codex_agents.health_monitor import HealthMonitor
        shown = []
        for _ in range(passes):
            _, found = self.ledger_check(db, check)
            shown.append(HealthMonitor._checked(check.name, found)[1])
        return shown

    @requirements('S35-R2-H3')
    def test_R2_H3_findings_beyond_the_monitors_cut_rotate_into_view_with_the_outstanding_count(self):
        """Review P8 round 2 MED: 20 stalled runs; the monitor keeps 16 per check, so the check pages its details and
        every pass says how many more are outstanding. All 20 appear over repeated passes."""
        db = ledger_db()
        for i in range(20):
            bind(db, 'run:s%02d' % i, 'orc:one', 'pending', NOW - (30 + i) * MINUTE)
        check = self.spiral.SpiralCheck(self.records, PROJECT, settings=self.settings_fn(),
                                        ledger=self.spiral.ledger_reader(FakeOwner(db)))
        passes = self.visible(check, db, 6)
        seen = {f.subject for shown in passes for f in shown if f.reason_code == 'run_stalled'}
        self.assertEqual({'run:s%02d' % i for i in range(20)}, seen)
        for shown in passes:
            self.assertLessEqual(len(shown), 16)
            more = [f for f in shown if f.reason_code == 'run_findings_more']
            self.assertEqual(1, len(more))
            self.assertIn('20 need attention', more[0].text)

    @requirements('S35-R2-H3')
    def test_R2_H3_more_than_the_kept_bound_is_reported_as_a_total_and_still_rotates_into_view(self):
        """Review P8 round 2 MED: 96 eligible orchestrations (above the 64 kept): never a silent drop; the total is stated
        and every one is shown over repeated passes."""
        db = ledger_db()
        for i in range(96):
            orchestrate(db, 'orc:%03d' % i)
            bind(db, 'w%03d' % i, 'orc:%03d' % i, 'terminal', NOW - 20 * MINUTE)
            bind(db, 'v%03d' % i, 'orc:%03d' % i, 'terminal', NOW - 15 * MINUTE)
        check = self.spiral.SpiralCheck(self.records, PROJECT, settings=self.settings_fn(),
                                        ledger=self.spiral.ledger_reader(FakeOwner(db)))
        passes = self.visible(check, db, 40)
        seen = {f.subject for shown in passes for f in shown if f.reason_code == 'run_unclosed'}
        self.assertEqual({'orc:%03d' % i for i in range(96)}, seen)
        self.assertTrue(all('96 need attention' in f.text for shown in passes for f in shown
                            if f.reason_code == 'run_findings_more'))
        self.assertLessEqual(max(len(check._ledger_state['unclosed']), len(check._ledger_state['stalled'])), 64)

    @requirements('S35-R2-H3')
    def test_R2_H3_a_stalled_primary_triggers_S7_from_the_runner_records(self):
        from codex_agents import runner_records
        runner_records.Records(self.records, clock=lambda: NOW / 1000 - 11 * 60).set_step('S35')
        self.store.write_launch(self.records, launch_id='L-primary', step_id='S35', started_ms=NOW - 30 * MINUTE,
                                usage_checked=True)
        found = [f for f in self.check() if f.reason_code == 'run_stalled']
        self.assertEqual(['primary'], [f.subject for f in found])
        self.assertIn('11 min', found[0].text)
        self.assertIn('S35', found[0].text)
        runner_records.Records(self.records, clock=lambda: NOW / 1000 - 9 * 60).set_step('S35')
        self.assertNotIn('run_stalled', self.reasons())

    @requirements('S35-R2-H3')
    def test_R2_H3_a_named_release_branch_takes_its_merges_from_history_not_the_snapshot(self):
        history = {'release': NOW - 100 * MINUTE}
        merges = lambda root, branch, deadline: history.get(branch)  # noqa: E731
        self.store.write_launch(self.records, launch_id='L1', step_id='S35', started_ms=NOW - 120 * MINUTE,
                                usage_checked=True)
        self.project(release_branch='release', last_merge_ms=NOW - MINUTE)  # a claim the history does not support
        self.assertIn('no_merge', self.reasons(merges=merges))
        history['release'] = NOW - 10 * MINUTE
        self.project(release_branch='release', last_merge_ms=None)  # the primary never publishes a merge
        self.assertNotIn('no_merge', self.reasons(merges=merges))
        self.project(release_branch='gone', last_merge_ms=NOW)
        self.assertEqual({'no_merge', 'merge_history_unreadable'}, set(self.reasons(merges=merges)))

    @requirements('S35-R2-H3')
    def test_R2_H3_review_rounds_come_from_the_review_runner_records(self):
        import tests.test_review_runner as rr
        from codex_agents import review_runner, runner_records

        class Cli(rr.FakeCli):
            severity = 'HIGH'

            def __call__(self, name, *args):
                reply = super().__call__(name, *args)
                if name == 'dispatch':
                    reply['result']['evidence'] = [{'criterion_id': 'a', 'details': 'Severity: ' + self.severity}]
                return reply
        runner_records.Records(self.records, clock=lambda: NOW / 1000).set_step('S35')
        spec = {'id': 'rev1', 'summary': 'a review', 'packet': 'reviews/x', 'context': ['reviews/x/README.md'],
                'objective': 'review it', 'verify_objective': 'check it', 'expected_output': 'findings',
                'evidence': [{'id': 'a', 'description': 'point a'}],
                'task': {'type': 'code_review', 'risk': 'medium', 'reason': '', 'prior_findings': []}}  # S46r: specs name their job type
        (self.root / 'reviews' / 'x').mkdir(parents=True)
        outside = tempfile.TemporaryDirectory()
        self.addCleanup(outside.cleanup)
        state = Path(outside.name).resolve() / 'state'
        state.mkdir(mode=0o700)
        key = state / 'digest.key'
        key.write_bytes(bytes(range(32)))
        key.chmod(0o600)
        self.project()
        for number in (1, 2):
            work = Path(outside.name).resolve() / ('work%d' % number)
            cli = Cli(verdicts=('ready', 'pass'))
            # A4D-4: the review record is written in `finish` (after both stage bindings verified), never in `verify`.
            for step in ('worker', 'verify', 'finish'):
                review_runner.run(step, dict(spec, id='rev%d' % number), work, self.root, cli=cli, state_root=state)
        found = [f for f in self.check() if f.reason_code == 'review_spiral']
        self.assertEqual(['S35'], [f.subject for f in found])  # round 2 at HIGH did not fall from HIGH
        self.assertIn('accept and merge, or continue?', found[0].text)

    # HIGH-4 ---------------------------------------------------------------------------------------------------
    @requirements('S35-R2-H4')
    def test_R2_H4_limits_live_in_the_shared_user_settings_validated_and_shown(self):
        from codex_agents import user_settings
        loaded = user_settings.load(self.state)
        self.assertEqual((90 * MINUTE, 10 * MINUTE, 3, 70, 90),
                         (loaded.no_merge_warning_ms, loaded.run_stall_ms, loaded.review_round_limit,
                          loaded.usage_warning_percent, loaded.usage_stop_percent))
        self.user_settings(run_stall_ms=8 * MINUTE)
        self.project()
        from codex_agents import runner_records
        runner_records.Records(self.records, clock=lambda: NOW / 1000 - 9 * 60).set_step('S35')
        self.store.write_launch(self.records, launch_id='L1', step_id='S35', started_ms=NOW - 30 * MINUTE,
                                usage_checked=True)
        self.assertIn('run_stalled', self.reasons())
        for bad in ({'no_merge_warning_ms': 3_999_999_999_999}, {'run_stall_ms': 3_999_999_999_999},
                    {'review_round_limit': 10 ** 12}, {'usage_stop_percent': 101}, {'usage_warning_percent': 95},
                    {'run_stall_ms': True}):
            with self.subTest(bad=bad):
                self.user_settings(**bad)
                loaded = user_settings.load(self.state)
                self.assertEqual(user_settings.WARNING, loaded.warning)
                self.assertEqual((90 * MINUTE, 10 * MINUTE, 3, 90), (loaded.no_merge_warning_ms, loaded.run_stall_ms,
                                 loaded.review_round_limit, loaded.usage_stop_percent))
        self.user_settings(no_merge_warning_ms=120 * MINUTE)
        monitor = HealthMonitor()
        self.spiral.register_limits(monitor, self.state)
        summary = monitor.view(PROJECT)['summary']
        self.assertIn('no merge 120 min', summary)
        self.assertIn('stall 10 min', summary)
        self.assertIn('1 changed', summary)
        self.assertLessEqual(len(summary), 200)

    @requirements('S35-R2-H4')
    def test_R2_H4_the_watched_primary_cannot_change_the_limits_through_orch(self):
        from codex_agents.runner import main
        self.project()
        with self.assertRaises(SystemExit), patch('sys.stderr', io.StringIO()):
            main(['record', 'settings {"review_rounds":1000000,"stall_ms":3999999999999}', '--project', str(self.root)])
        self.assertFalse((self.records / 'spiral-settings.json').exists())
        self.assertFalse((self.state / 'user-settings.json').exists())

    # MED ------------------------------------------------------------------------------------------------------
    @requirements('S35-R2-M1')
    def test_R2_M1_a_held_lock_is_waited_for_not_a_failed_launch_or_false_drift(self):
        import fcntl
        import threading
        self.project(steps=[dict(id='S34', merged=False), dict(id='S35', merged=False)])
        fd = os.open(self.records / '.spiral.lock', os.O_RDWR)
        fcntl.flock(fd, fcntl.LOCK_EX)
        threading.Timer(0.2, lambda: os.close(fd)).start()
        self.store.write_launch(self.records, launch_id='L1', step_id='S35', started_ms=NOW - MINUTE, usage_checked=True)
        self.assertEqual(['L1'], [r['launch_id'] for r in self.store.read_launches(self.records)])
        fd = os.open(self.records / '.spiral.lock', os.O_RDWR)
        fcntl.flock(fd, fcntl.LOCK_EX)
        self.addCleanup(lambda: os.close(fd))
        monitor = HealthMonitor()
        check = self.spiral.register_project(monitor, self.records, PROJECT)
        self.assertNotIn('drift_input_invalid', [f.reason_code for f in check.run(CheckContext(time.monotonic() + 2, NOW, None))])

    @requirements('S35-R2-M2')
    def test_R2_M2_a_crashed_runners_open_interval_gives_no_permanent_no_merge(self):
        dead = 2 ** 31 - 2  # no such process
        with self.assertRaises(ProcessLookupError):
            os.kill(dead, 0)
        self.project(last_merge_ms=NOW - 91 * MINUTE)
        launch = dict(launch_id='L-2', step_id='S35', started_ms=NOW - 100 * MINUTE, usage_checked=True)
        try:
            self.store.write_launch(self.records, **launch, runner_pid=dead)
        except TypeError:
            self.store.write_launch(self.records, **launch)
        self.assertNotIn('no_merge', self.reasons())
        r, pol, transport = self.runner()
        r.acquire_lock()
        self.addCleanup(lambda: os.close(r._lock_fd))
        r._close_orphan_launches()
        self.assertIsNotNone(self.store.read_launches(self.records)[0]['ended_ms'])

    @requirements('S35-R2-M3')
    def test_R2_M3_a_launch_after_idle_minutes_within_the_window_is_checked(self):
        r, pol, transport = self.runner(owner=True)

        def exercise():
            r.records.set_step('S35')
            self.project()
            r.session.provider = PROV_A
            r._note_window(reading(40, resets_in_s=5 * 3600, observed_ms=NOW - 30 * MINUTE))
            self.assertTrue(self.start(r, pol, PROV_A))
            self.assertTrue(self.store.read_launches(self.records)[-1]['usage_checked'])
            self.assertNotIn('launch_usage_unchecked', self.reasons())

        exercise_owner_run(r, exercise)

    # LOW ------------------------------------------------------------------------------------------------------
    @requirements('S35-R2-L1')
    def test_R2_L1_exactly_ten_and_exactly_ninety_minutes_alert(self):
        self.project(runs=[run(age=10)], last_merge_ms=NOW - 90 * MINUTE)
        self.store.write_launch(self.records, launch_id='L1', step_id='S35', started_ms=NOW - 100 * MINUTE,
                                usage_checked=True)
        self.assertEqual({'run_stalled', 'no_merge'}, set(self.reasons()))
        texts = ' '.join(f.text for f in self.check())
        self.assertIn('run_stall_ms', texts)  # LOW-3: the limit and the setting that changes it are named
        self.assertIn('no_merge_warning_ms', texts)

    @requirements('S35-R2-L4')
    def test_R2_L4_crash_leftover_temporary_files_are_swept_and_never_backed_up(self):
        from codex_agents.runner_archive import backup
        self.project()
        leftover = self.records / ('.spiral-' + 'ab' * 12 + '.tmp')
        leftover.write_text('half')
        self.store.write_launch(self.records, launch_id='L1', step_id='S35', started_ms=NOW - MINUTE, usage_checked=True)
        self.assertFalse(leftover.exists())
        leftover.write_text('half')
        archive = self.root / 'backup.json'
        backup(self.root / '.orch', archive)
        self.assertNotIn('records/' + leftover.name, json.loads(archive.read_text())['files'])

    @requirements('S35-RECORDS', 'S35-R2-H1')
    def test_R2_provider_entries_past_the_limit_retire_the_oldest_reading(self):
        with patch.object(self.store, 'MAX_PROVIDERS', 3):
            for number in range(5):
                self.store.note_usage(self.records, 'prov-%d' % number, reading(10, observed_ms=NOW + number), NOW)
            self.assertEqual(['prov-2', 'prov-3', 'prov-4'], sorted(self.store.read_usage(self.records)))
            self.project(usage={'prov-9': dict(used_pct=5, checked_ms=NOW + 9, handoff_planned=False)})
            self.assertEqual(['prov-3', 'prov-4', 'prov-9'], sorted(self.store.read_usage(self.records)))

    @requirements('S35-RECORDS', 'S35-R2-H3')
    def test_R2_review_records_past_the_row_and_byte_limits_keep_the_newest_rounds(self):
        with patch.object(self.store, 'MAX_REVIEW_ROWS', 3):
            for number in range(5):
                self.store.write_review(self.records, review_id='r%d' % number, step_id='S35', ended_ms=NOW + number,
                                        severity=1)
            self.assertEqual(['r2', 'r3', 'r4'], [r['review_id'] for r in self.store.read_reviews(self.records)])
        with patch.object(self.store, 'MAX_REVIEW_BYTES', 300):
            for number in range(5, 9):
                self.store.write_review(self.records, review_id='r%d' % number, step_id='S35', ended_ms=NOW + number,
                                        severity=1)
            self.assertLessEqual((self.records / 'reviews.jsonl').stat().st_size, 300)
            self.assertEqual('r8', self.store.read_reviews(self.records)[-1]['review_id'])

    @requirements('S35-R2-H4', 'S35-WIRING')
    def test_R2_H4_the_collector_status_shows_the_limits_once_for_many_projects(self):
        from codex_agents import user_settings
        self.user_settings(run_stall_ms=20 * MINUTE)
        monitor = HealthMonitor()
        registered = {}
        projects = [(PROJECT, str(self.root)), ('prj_' + 'b' * 32, str(self.root / 'b'))]
        self.spiral.reconcile_projects(monitor, projects, registered, settings=lambda: user_settings.load(self.state))
        summary = monitor.view(PROJECT)['summary']
        self.assertEqual(1, summary.count('Spiral:'))
        self.assertIn('stall 20 min', summary)
        self.spiral.reconcile_projects(monitor, projects[1:], registered, settings=lambda: user_settings.load(self.state))
        self.assertEqual(1, monitor.view(None)['summary'].count('Spiral:'))
