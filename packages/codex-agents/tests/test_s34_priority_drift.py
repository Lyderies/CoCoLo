"""S34 HM-S6: priority drift. Fake launch histories in temporary folders; no provider, network or plan file is read."""
import importlib
import json
import os
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

import tests.support  # noqa: F401
from tests.support import ORCHESTRATION_ROOT, TEMP_ROOT
from codex_agents import health_spiral_drift as drift
from codex_agents.health_monitor import Check, CheckContext, Finding, HealthMonitor
from codex_agents import runtime_files
from test_framework import requirements

HOUR = 3_600_000
NOW = 1_000 * HOUR
PROJECT = 'prj_' + '0' * 32


def launch(launch_id, step, start_h_ago, hours, **extra):
    """A launch that began start_h_ago hours before NOW and ran for `hours` (None: still running)."""
    row = {'v': 1, 'launch_id': launch_id, 'step_id': step, 'started_ms': NOW - int(start_h_ago * HOUR),
           'ended_ms': None if hours is None else NOW - int(start_h_ago * HOUR) + int(hours * HOUR)}
    row.update(extra)
    return row


def plan(*pairs):
    return {'v': 1, 'steps': [{'id': step, 'merged': merged} for step, merged in pairs]}


class DriftCase(unittest.TestCase):
    __why_not_scenario__ = 'Fake launch histories in temporary folders; no sockets, providers or plan files.'

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(dir=TEMP_ROOT)
        self.addCleanup(self._tmp.cleanup)
        self.dir = Path(self._tmp.name)

    def write(self, rows, steps='default'):
        text = ''.join((r if isinstance(r, str) else json.dumps(r)) + '\n' for r in rows)
        (self.dir / 'launches.jsonl').write_text(text)
        if steps == 'default':
            steps = plan(('S34', False), ('S35', False))
        if steps is not None:
            (self.dir / 'priority.json').write_text(steps if isinstance(steps, str) else json.dumps(steps))

    def run_check(self, project_id=None, **options):
        check = drift.PriorityDriftCheck(self.dir, project_id=project_id, **options)
        return check.run(CheckContext(deadline=time.monotonic() + 5, now_ms=NOW, since_last_pass_ms=None))


class DriftReportTests(DriftCase):
    @requirements('S34-1')
    def test_most_time_off_the_top_unmerged_step_is_reported(self):
        self.write([launch('L1', 'S34', 6, 1), launch('L2', 'S35', 5, 2), launch('L3', 'S35', 3, 1)])
        found = self.run_check()
        self.assertEqual(['priority_drift'], [f.reason_code for f in found])
        finding = found[0]
        self.assertEqual(('priority_drift', 'machine', 'S34', 'reported'),
                         (finding.check, finding.scope, finding.subject, finding.outcome))
        self.assertIn('75%', finding.text)
        self.assertIn('S34', finding.text)

    @requirements('S34-1')
    def test_a_running_launch_counts_up_to_now_and_the_window_clips_old_time(self):
        # 2 h running off the top step (ended_ms null) beats 1 h on it; a 30 h old launch is outside the 24 h window.
        self.write([launch('L1', 'S34', 3, 1), launch('L2', 'S35', 2, None), launch('L3', 'S35', 40, 5)])
        found = self.run_check()
        self.assertEqual(['priority_drift'], [f.reason_code for f in found])
        self.assertIn('67%', found[0].text)
        # a launch that began before the window counts only the part inside it
        self.write([launch('L1', 'S34', 3, 1), launch('L2', 'S35', 25, 2.5)])
        self.assertEqual(['priority_drift'], [f.reason_code for f in self.run_check()])  # 1.5 h inside vs 1 h on top

    @requirements('S34-1')
    def test_project_scope_when_a_project_is_given(self):
        self.write([launch('L1', 'S35', 5, 3)])
        found = self.run_check(project_id=PROJECT)
        self.assertEqual(('project', PROJECT), (found[0].scope, found[0].project_id))

    @requirements('S34-2')
    def test_time_on_the_top_step_gives_nothing(self):
        self.write([launch('L1', 'S34', 6, 3), launch('L2', 'S34', 3, 1), launch('L3', 'S35', 2, 1)])
        self.assertEqual([], self.run_check())

    @requirements('S34-2')
    def test_exactly_at_the_share_limit_gives_nothing(self):
        self.write([launch('L1', 'S34', 6, 1), launch('L2', 'S35', 4, 1)])
        self.assertEqual([], self.run_check())

    @requirements('S34-3')
    def test_a_launch_without_a_step_id_is_reported_and_counted_off_the_top(self):
        for missing in (None, ''):
            self.write([launch('L1', 'S34', 6, 3), launch('L2', missing, 3, 1)])
            found = self.run_check()
            self.assertEqual(['launch_without_step'], [f.reason_code for f in found])
            self.assertIn('1 launch', found[0].text)
        # the key absent altogether is the same
        row = launch('L2', None, 3, 1)
        del row['step_id']
        self.write([launch('L1', 'S34', 6, 3), row])
        self.assertEqual(['launch_without_step'], [f.reason_code for f in self.run_check()])
        # and its time counts as drift when it is most of it
        self.write([launch('L1', 'S34', 6, 1), launch('L2', None, 5, 3), launch('L3', None, 2, 1)])
        found = self.run_check()
        self.assertEqual({'launch_without_step', 'priority_drift'}, {f.reason_code for f in found})
        self.assertIn('2 launches', [f for f in found if f.reason_code == 'launch_without_step'][0].text)

    @requirements('S34-3')
    def test_a_launch_without_a_step_is_reported_even_when_every_step_is_merged(self):
        self.write([launch('L1', None, 3, 1)], steps=plan(('S34', True)))
        self.assertEqual(['launch_without_step'], [f.reason_code for f in self.run_check()])

    @requirements('S34-4')
    def test_top_step_merged_means_no_drift(self):
        self.write([launch('L1', 'S34', 6, 1), launch('L2', 'S35', 4, 3)], steps=plan(('S34', True), ('S35', True)))
        self.assertEqual([], self.run_check())

    @requirements('S34-4')
    def test_the_top_step_is_the_first_unmerged_one_not_the_first_listed(self):
        self.write([launch('L1', 'S34', 6, 3), launch('L2', 'S35', 3, 1)], steps=plan(('S34', True), ('S35', False)))
        found = self.run_check()  # S35 is the top: 3 h of 4 h is off it
        self.assertEqual([('priority_drift', 'S35')], [(f.reason_code, f.subject) for f in found])

    @requirements('S34-5')
    def test_nothing_recorded_gives_nothing(self):
        self.assertEqual([], self.run_check())  # neither file exists
        self.write([])  # empty history
        self.assertEqual([], self.run_check())
        self.write([launch('L1', 'S35', 50, 2)])  # wholly outside the window
        self.assertEqual([], self.run_check())
        self.write([launch('L1', 'S35', 3, 1)], steps=None)
        (self.dir / 'priority.json').unlink(missing_ok=True)
        self.assertEqual([], self.run_check())  # no priority record: nothing to drift from

    @requirements('S34-5')
    def test_too_little_agent_time_cannot_trip_the_share(self):
        self.write([launch('L1', 'S35', 1, 0.1)])  # six minutes, all off the top step
        self.assertEqual([], self.run_check())
        self.assertEqual(['priority_drift'], [f.reason_code for f in self.run_check(min_total_ms=1)])

    @requirements('S34-1')
    def test_options_are_explicit_inputs(self):
        self.write([launch('L1', 'S34', 6, 2), launch('L2', 'S35', 3, 1)])  # 33% off
        self.assertEqual([], self.run_check())
        self.assertEqual(['priority_drift'], [f.reason_code for f in self.run_check(share_limit=0.3)])
        self.assertEqual([], self.run_check(share_limit=0.3, window_ms=HOUR // 2))  # nothing inside half an hour


class DriftRefusalTests(DriftCase):
    @requirements('S34-6')
    def test_malformed_launch_rows_are_skipped_not_counted(self):
        good = launch('L1', 'S34', 6, 3)
        bad = ['not json', '[]', '"x"', '{"v":1}', json.dumps(launch('L2', 'S35', 3, 1, v=2)),
               json.dumps(launch('L3', 'S35', 3, 1, started_ms='x')), json.dumps(launch('L4', 'S35', 3, 1, started_ms=True)),
               json.dumps(launch('L5', 'S35', 3, 1, ended_ms=NOW - 10 * HOUR)),  # ended before it started
               json.dumps(launch('L6', 'S 35/../x', 3, 1)), json.dumps(dict(launch('L7', 'S35', 3, 1), launch_id=7)),
               json.dumps(launch('L8', 5, 3, 1)), json.dumps(launch('L9', 'S35', 3, 1, started_ms=-1)),
               json.dumps(launch('L10', 'S35', 3, 1, started_ms=10 ** 30)), '\x00\x01\xff', '{"v":1,"launch_id":',
               json.dumps(launch('L11', 'S35', 3, 1, ended_ms=1.5))]
        self.write([good] + bad)
        self.assertEqual([], self.run_check())  # only the good row counts: all on the top step
        # a duplicate launch id is counted once (the first row)
        self.write([good, launch('L1', 'S35', 3, 5)])
        self.assertEqual([], self.run_check())

    @requirements('S34-6')
    def test_binary_and_non_utf8_history_does_not_raise(self):
        (self.dir / 'priority.json').write_text(json.dumps(plan(('S34', False))))
        (self.dir / 'launches.jsonl').write_bytes(b'\xff\xfe\x00{"v":1\n' + os.urandom(64) + b'\n')
        self.assertEqual([], self.run_check())

    @requirements('S34-6')
    def test_a_bad_priority_record_is_reported_once_and_makes_no_drift(self):
        bad = ['not json', '[]', '{"v":2,"steps":[]}', '{"v":1}', '{"v":1,"steps":"x"}', '{"v":1,"steps":[1]}',
               '{"v":1,"steps":[{"id":"S34"}]}', '{"v":1,"steps":[{"id":"S34","merged":"no"}]}',
               '{"v":1,"steps":[{"id":"S 34","merged":false}]}',
               json.dumps(plan(('S34', False), ('S34', True))),  # duplicate step id
               '\xff']
        for text in bad:
            self.write([launch('L1', 'S35', 5, 3)], steps=text)
            found = self.run_check()
            self.assertEqual(['drift_input_invalid'], [f.reason_code for f in found], text)
            self.assertEqual('reported', found[0].outcome)

    @requirements('S34-6')
    def test_an_empty_step_list_is_valid_and_quiet(self):
        self.write([launch('L1', 'S35', 5, 3)], steps=plan())
        self.assertEqual([], self.run_check())

    @requirements('S34-6')
    def test_a_launch_history_that_is_not_a_regular_file_is_reported_not_read(self):
        self.write([])
        (self.dir / 'launches.jsonl').unlink()
        (self.dir / 'launches.jsonl').mkdir()  # a directory in its place
        self.assertEqual(['drift_input_invalid'], [f.reason_code for f in self.run_check()])

    @requirements('S34-7')
    def test_symlinked_records_are_not_followed(self):
        outside = self.dir / 'outside.json'
        outside.write_text(json.dumps(plan(('S34', False))))
        self.write([launch('L1', 'S35', 5, 3)], steps=None)
        os.symlink(outside, self.dir / 'priority.json')
        self.assertEqual(['drift_input_invalid'], [f.reason_code for f in self.run_check()])
        (self.dir / 'priority.json').unlink()
        self.write([launch('L1', 'S35', 5, 3)])
        real = self.dir / 'real.jsonl'
        (self.dir / 'launches.jsonl').rename(real)
        os.symlink(real, self.dir / 'launches.jsonl')
        self.assertEqual(['drift_input_invalid'], [f.reason_code for f in self.run_check()])

    @requirements('S34-7')
    def test_the_history_is_read_from_its_end_within_the_byte_bound(self):
        old = [launch('O%d' % i, 'S35', 20, 0.001) for i in range(10)]
        newest = launch('NEW', 'S34', 2, 1)
        self.write(old + [newest])
        size = (self.dir / 'launches.jsonl').stat().st_size
        seen = []
        real_read = os.read

        def spy(fd, count):
            data = real_read(fd, count)
            seen.append(len(data))
            return data
        with mock.patch.object(drift, 'MAX_HISTORY_BYTES', 200), mock.patch.object(drift.os, 'read', spy):
            self.assertLess(200, size)
            rows = drift.read_launches(self.dir / 'launches.jsonl', NOW)
        self.assertLessEqual(sum(seen), 200)
        ids = [r['launch_id'] for r in rows]
        self.assertIn('NEW', ids)  # the newest row is kept
        self.assertNotIn('O0', ids)  # the oldest is not read

    @requirements('S34-7')
    def test_a_huge_history_is_cut_by_rows_and_bytes_and_stays_fast(self):
        rows = [launch('L%d' % i, 'S34', 3, 0.0001) for i in range(drift.MAX_HISTORY_ROWS + 500)]
        self.write(rows)
        started = time.monotonic()
        parsed = drift.read_launches(self.dir / 'launches.jsonl', NOW)
        self.assertLessEqual(len(parsed), drift.MAX_HISTORY_ROWS)
        self.assertLess(time.monotonic() - started, 5)
        self.assertEqual('L%d' % (drift.MAX_HISTORY_ROWS + 499), parsed[-1]['launch_id'])
        # one enormous line is dropped, never parsed
        (self.dir / 'launches.jsonl').write_text(json.dumps(launch('B', 'S34', 3, 1, pad='x' * (2 * drift.MAX_HISTORY_BYTES))) + '\n')
        self.assertEqual([], drift.read_launches(self.dir / 'launches.jsonl', NOW))

    @requirements('S34-7')
    def test_an_oversized_or_overlong_priority_record_is_refused(self):
        big = {'v': 1, 'steps': [{'id': 'S%d' % i, 'merged': True} for i in range(drift.MAX_STEPS + 1)]}
        self.write([launch('L1', 'S35', 5, 3)], steps=big)
        self.assertEqual(['drift_input_invalid'], [f.reason_code for f in self.run_check()])
        self.write([launch('L1', 'S35', 5, 3)], steps='{"v":1,"steps":[],"pad":"' + 'x' * drift.MAX_PRIORITY_BYTES + '"}')
        self.assertEqual(['drift_input_invalid'], [f.reason_code for f in self.run_check()])


class DriftWiringTests(DriftCase):
    @requirements('S34-8')
    def test_import_does_no_io(self):
        with mock.patch('builtins.open', side_effect=AssertionError('open')), \
                mock.patch('os.open', side_effect=AssertionError('os.open')), \
                mock.patch('os.stat', side_effect=AssertionError('stat')), \
                mock.patch('os.listdir', side_effect=AssertionError('listdir')), \
                mock.patch('sqlite3.connect', side_effect=AssertionError('sqlite')):
            importlib.reload(drift)

    @requirements('S34-8')
    def test_it_is_a_registered_health_check_with_closed_findings(self):
        monitor = HealthMonitor()
        check = drift.register(monitor, self.dir, project_id=PROJECT)
        self.assertIsInstance(check, Check)
        self.assertEqual('priority_drift_' + '0' * 32, check.name)
        with self.assertRaises(ValueError):
            drift.register(monitor, self.dir, project_id=PROJECT)  # registered once per project
        self.write([launch('L1', 'S35', 5, 3), launch('L2', None, 5, 1)])
        found = check.run(CheckContext(deadline=time.monotonic() + 5, now_ms=NOW, since_last_pass_ms=None))
        self.assertTrue(found)
        for finding in found:
            self.assertIsInstance(finding, Finding)
            self.assertEqual('priority_drift_' + '0' * 32, finding.check)

    @requirements('S34-8')
    def test_a_pass_through_the_monitor_shows_the_finding_to_its_project_only(self):
        monitor = HealthMonitor()
        drift.register(monitor, self.dir, project_id=PROJECT)
        self.write([launch('L1', 'S35', 5, 3)])
        monitor.run_pass(now_ms=NOW)
        mine = [f['reason_code'] for f in monitor.view(PROJECT)['findings']]
        self.assertEqual(['priority_drift'], mine)
        self.assertEqual([], monitor.view('prj_' + '1' * 32)['findings'])
        self.assertEqual([], monitor.view(None)['findings'])

    @requirements('S34-8')
    def test_it_is_in_the_installed_runtime_files(self):
        self.assertIn('codex_agents/health_spiral_drift.py', runtime_files.RUNTIME_FILES)
        self.assertTrue((ORCHESTRATION_ROOT / 'codex_agents' / 'health_spiral_drift.py').is_file())

    @requirements('S34-8')
    def test_no_plan_path_is_hardcoded(self):
        source = (ORCHESTRATION_ROOT / 'codex_agents' / 'health_spiral_drift.py').read_text()
        for needle in ('PLAN-0.4.0', '/Users/', 'orchestrator-child-liveness', 'expanduser', 'Path.home'):
            self.assertNotIn(needle, source)


def _line(row):
    return json.dumps(row, separators=(',', ':'))


class Round2Tests(DriftCase):
    """Codex review round 1 (reviews/040-s34-build): five MEDs and the per-project LOW."""

    def ids(self, rows):
        self.write(rows)
        return [r['launch_id'] for r in drift.read_launches(self.dir / 'launches.jsonl')]

    # MED 1: the records directory itself
    @requirements('S34-7', 'S34-9')
    def test_a_symlinked_records_directory_is_refused(self):
        real = self.dir / 'real'
        real.mkdir(mode=0o700)
        (real / 'launches.jsonl').write_text(_line(launch('L1', 'S35', 5, 3)) + '\n')
        (real / 'priority.json').write_text(json.dumps(plan(('S34', False))))
        link = self.dir / 'link'
        os.symlink(real, link)
        check = drift.PriorityDriftCheck(link, project_id=PROJECT)
        found = check.run(CheckContext(deadline=time.monotonic() + 5, now_ms=NOW, since_last_pass_ms=None))
        self.assertEqual(['drift_input_invalid'], [f.reason_code for f in found])
        self.assertEqual(['records'], [f.subject for f in found])

    @requirements('S34-7', 'S34-9')
    def test_a_records_directory_swapped_for_a_symlink_after_registering_is_refused(self):
        mine = self.dir / 'mine'
        other = self.dir / 'other'
        for folder in (mine, other):
            folder.mkdir(mode=0o700)
            (folder / 'priority.json').write_text(json.dumps(plan(('S34', False))))
        (mine / 'launches.jsonl').write_text(_line(launch('L1', 'S34', 5, 3)) + '\n')
        (other / 'launches.jsonl').write_text(_line(launch('L1', 'S35', 5, 3)) + '\n')  # would be drift
        check = drift.PriorityDriftCheck(mine, project_id=PROJECT)
        context = CheckContext(deadline=time.monotonic() + 5, now_ms=NOW, since_last_pass_ms=None)
        self.assertEqual([], check.run(context))
        mine.rename(self.dir / 'mine-moved')
        os.symlink(other, mine)
        self.assertEqual(['drift_input_invalid'], [f.reason_code for f in check.run(context)])

    @requirements('S34-7', 'S34-9', 'GL-STORE-11')
    def test_records_are_read_through_the_pinned_directory_descriptor(self):
        mine = self.dir / 'mine'
        other = self.dir / 'other'
        for folder, step in ((mine, 'S34'), (other, 'S35')):
            folder.mkdir(mode=0o700)
            (folder / 'launches.jsonl').write_text(_line(launch('L1', step, 5, 3)) + '\n')
        fd = drift.open_records_dir(mine)
        try:
            rows = drift.read_launches(mine / 'launches.jsonl', dir_fd=fd)
            self.assertEqual(['S34'], [r['step_id'] for r in rows])
            mine.rename(self.dir / 'mine-moved')
            os.symlink(other, mine)  # swapped after the descriptor was taken
            with self.assertRaises(drift.InputInvalid):
                drift.read_launches(mine / 'launches.jsonl', dir_fd=fd)
        finally:
            os.close(fd)

    @requirements('S34-7', 'S34-9')
    def test_a_records_directory_others_can_write_is_refused(self):
        self.write([launch('L1', 'S34', 5, 3)])
        os.chmod(self.dir, 0o777)
        self.addCleanup(os.chmod, self.dir, 0o700)
        self.assertEqual(['drift_input_invalid'], [f.reason_code for f in self.run_check()])

    @requirements('S34-5')
    def test_a_missing_records_directory_gives_nothing(self):
        check = drift.PriorityDriftCheck(self.dir / 'absent')
        self.assertEqual([], check.run(CheckContext(deadline=time.monotonic() + 5, now_ms=NOW, since_last_pass_ms=None)))

    # MED 2 and 4: each malformed row alone, with a duration that would make drift if it were accepted
    @requirements('S34-6')
    def test_each_malformed_row_alone_is_refused(self):
        good = launch('G', 'S34', 6, 1)
        wide = launch('B', 'S35', 5, 4)  # 4 h off the top step: drift if this row were counted
        no_end = dict(wide)
        del no_end['ended_ms']
        cases = {
            'version 2': dict(wide, v=2), 'version true': dict(wide, v=True), 'version 1.0': dict(wide, v=1.0),
            'version string': dict(wide, v='1'), 'version missing': {k: x for k, x in wide.items() if k != 'v'},
            'ended_ms missing (not running)': no_end,
            'reversed interval': dict(wide, started_ms=NOW - 2 * HOUR, ended_ms=NOW - 5 * HOUR),
            'started bool': dict(wide, started_ms=True), 'ended float': dict(wide, ended_ms=float(wide['ended_ms'])),
            'launch id int': dict(wide, launch_id=7), 'launch id odd': dict(wide, launch_id='a b'),
            'step id int': dict(wide, step_id=5), 'step id odd': dict(wide, step_id='S 35'),
            'negative start': dict(wide, started_ms=-1), 'far future': dict(wide, started_ms=10 ** 30),
        }
        for label, row in cases.items():
            with self.subTest(label):
                self.assertEqual(['G'], self.ids([good, row]))
                self.assertEqual([], self.run_check())

    @requirements('S34-6')
    def test_a_duplicate_launch_id_is_counted_once(self):
        good = launch('G', 'S34', 6, 1)
        dup = launch('G', 'S35', 5, 4)
        self.assertEqual(['G'], self.ids([good, dup]))
        self.assertEqual([], self.run_check())

    @requirements('S34-6')
    def test_a_priority_record_version_must_be_the_integer_one(self):
        for version in ('true', '1.0', '"1"', '2'):
            with self.subTest(version):
                self.write([launch('L1', 'S35', 5, 3)], steps='{"v":%s,"steps":[{"id":"S34","merged":false}]}' % version)
                self.assertEqual(['drift_input_invalid'], [f.reason_code for f in self.run_check()])

    @requirements('S34-6')
    def test_an_explicit_null_end_is_a_running_launch(self):
        self.write([launch('G', 'S34', 6, 1), launch('R', 'S35', 4, None)])  # running 4 h: drift
        self.assertEqual(['priority_drift'], [f.reason_code for f in self.run_check()])

    # MED 3: clipping and the minimum
    @requirements('S34-1')
    def test_a_launch_that_began_before_the_window_counts_only_its_inside_part(self):
        # 1.5 h started 25 h ago: 0.5 h inside. Clipped: 0.5 of 1.5 h = 33% (nothing); unclipped it would be 60%.
        self.write([launch('L1', 'S34', 6, 1), launch('L2', 'S35', 25, 1.5)])
        self.assertEqual([], self.run_check())

    @requirements('S34-1')
    def test_a_launch_end_in_the_future_counts_only_up_to_now(self):
        # off the top step 1 h so far, planned end 5 h ahead. Clipped: 1 of 3 h = 33% (nothing); unclipped 6 of 8 h.
        self.write([launch('L1', 'S34', 6, 2), launch('L2', 'S35', 1, 6)])
        self.assertEqual([], self.run_check())

    @requirements('S34-1')
    def test_a_launch_that_starts_after_now_counts_nothing(self):
        self.write([launch('L1', 'S34', 6, 2), launch('L2', 'S35', -1, 3)])
        self.assertEqual([], self.run_check())

    @requirements('S34-5')
    def test_exactly_ten_minutes_of_agent_time_is_enough(self):
        ten = 10 * 60_000
        row = launch('L1', 'S35', 1, 0)
        row['ended_ms'] = row['started_ms'] + ten
        self.write([row])
        self.assertEqual(['priority_drift'], [f.reason_code for f in self.run_check()])
        row['ended_ms'] -= 1
        self.write([row])
        self.assertEqual([], self.run_check())

    # MED 5: the row cap, with a valid row
    @requirements('S34-7')
    def test_a_valid_row_over_the_row_cap_is_refused_and_one_at_the_cap_is_read(self):
        base = launch('B', 'S35', 5, 4)
        base['pad'] = ''
        room = drift.MAX_ROW_BYTES - len(_line(base))
        at_cap = dict(base, pad='x' * room)
        over = dict(base, pad='x' * (room + 1))
        self.assertEqual(drift.MAX_ROW_BYTES, len(_line(at_cap)))
        self.assertEqual(drift.MAX_ROW_BYTES + 1, len(_line(over)))
        self.assertEqual(['B'], self.ids([_line(at_cap)]))
        self.assertEqual([], self.ids([_line(over)]))
        big = dict(base, pad='x' * 500_000)  # valid JSON, well inside the 1 MiB tail
        self.assertEqual([], self.ids([_line(big)]))
        self.assertEqual([], self.run_check())

    # LOW: one registration per project
    @requirements('S34-9')
    def test_each_project_has_its_own_registration(self):
        monitor = HealthMonitor()
        other = 'prj_' + '1' * 32
        first = drift.register(monitor, self.dir, project_id=PROJECT)
        second = drift.register(monitor, self.dir, project_id=other)
        self.assertNotEqual(first.name, second.name)
        self.assertRegex(first.name, r'[a-z][a-z0-9_]{1,47}')
        with self.assertRaises(ValueError):
            drift.register(monitor, self.dir, project_id=PROJECT)
        self.write([launch('L1', 'S35', 5, 3)])
        monitor.run_pass(now_ms=NOW)
        self.assertEqual(1, len(monitor.view(PROJECT)['findings']))
        self.assertEqual(1, len(monitor.view(other)['findings']))
        self.assertEqual([], monitor.view(None)['findings'])


if __name__ == '__main__':
    unittest.main()
