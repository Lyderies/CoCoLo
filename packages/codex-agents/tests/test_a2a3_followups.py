"""A2/A3 follow-ups (docs/requirements/a2a3-followups/REQUIREMENTS.md, decision 1047).

A CoCoLo child session cannot run the primary-host commands through the protected runtime copy, and app-server
children never load the owner's rules (A2M2-1); future-dated usage readings are refused and can never freeze later
readings (A3X3-1); corrupt or duplicate stored records are reported, never silently dropped or overwritten
(A3X4-1); a runner refusal copies no runner text into the receipt refusal (A3X5-1).
"""
from __future__ import annotations

import argparse
import json
import os
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

import tests.support  # noqa: F401
from test_framework import requirements
from tests.support import TEMP_ROOT
from tests.test_test_receipt import Candidate

NOW = 1_800_000_000_000
HOUR = 3_600_000
DAY = 24 * HOUR
PROV = 'prov-a'
WHY = 'Real stores in disposable folders and the real child boundary; each finding is exercised where it lives.'
PRIVATE = 'PRIVATE-runtime-text-marker-41c9'


def fixture_codex_home_accepted():
    """Fixture only (D1679, 109-B): these tests build launch environments around placeholder homes ('/fixture-home',
    '/isolated/...') that do not exist. S47E-R2 correctly refuses a Codex home it cannot lstat, and that refusal has its
    own tests (test_s47e_personal_refusal); here the personal-instructions check is set aside so the marker contract
    is exercised on its own."""
    return mock.patch('codex_agents.child_launch.check_codex_personal_instructions', new=lambda *a, **k: None)


def sr():
    from codex_agents import spiral_records as module
    return module


def launch_profile():
    from codex_agents import child_launch as module
    return module


# A2M2-1 -------------------------------------------------------------------------------------------------------------

class ChildSessionMarkerTests(unittest.TestCase):
    __why_not_scenario__ = WHY

    CHILD_PATHS = {
        'restricted': (['codex', 'exec', '-'], {}),
        'bridge': (['codex', 'exec', '--ignore-user-config', '--ignore-rules', '-'], {}),
        'container': (['codex', 'exec', '--sandbox', 'read-only', '--json', '-'], {}),
        'gate': (['codex', 'app-server', '--listen', 'stdio://'], {'CODEX_HOME': '/isolated/codex-home'}),
        'billing': (['codex', 'exec', '--ignore-user-config', '--ignore-rules', '-'], {}),
    }

    def container_home(self, path):
        """Fixture (D1679, 109-B): the container path must name its login home (S20); a private empty folder."""
        if path != 'container':
            return {}
        folder = tempfile.mkdtemp(prefix='a2a3-codex-home-')
        os.chmod(folder, 0o700)
        return {'container_home': folder}

    @requirements('A2M2-1', why_not_scenario=WHY)
    @fixture_codex_home_accepted()
    def test_every_codex_child_that_is_not_the_primary_carries_the_marker(self):
        module = launch_profile()
        marker = module.CHILD_SESSION_MARKER
        for path, (argv, extra) in self.CHILD_PATHS.items():
            with self.subTest(path=path):
                given = {'HOME': '/fixture-home', 'PATH': '/usr/bin', **extra}
                home = self.container_home(path)
                built = module.child_launch('codex', argv, given, path=path, **home)
                self.assertEqual('1', built.environment.get(marker))
                self.assertNotIn(marker, given, 'the caller environment is not changed')
                self.assertEqual(built, module.child_launch('codex', built.argv, built.environment, path=path, **home))
        # The runner drives the primary session itself: it is not a child.
        runner = module.child_launch('codex', ['codex', 'exec', '--json', '-'], {'HOME': '/fixture-home'},
                                     path='runner')
        self.assertNotIn(marker, runner.environment)
        # Diagnostics and observation run no turn and keep their exact contracts.
        for argv, path, purpose in ((['codex', '--version'], 'restricted', 'diagnostic'),
                                    (['codex', 'app-server', '--listen', 'stdio://'], 'observation', 'model')):
            built = module.child_launch('codex', argv, {'HOME': '/fixture-home'}, path=path, purpose=purpose)
            self.assertEqual({'HOME': '/fixture-home'}, built.environment)

    @requirements('A2M2-1', why_not_scenario=WHY)
    @fixture_codex_home_accepted()
    def test_the_observation_path_builds_only_the_fixed_read_only_listener(self):
        """Fix round A3X3-r1 (verifier MED): the `observation` label never buys an unmarked, unrestricted Codex model
        child. On that path child_launch builds only `codex app-server --listen stdio://` (the session that sends
        only the allow-listed rate-limit reads); an exec child or any other app-server argv is refused."""
        module = launch_profile()
        for argv in (['codex', 'exec', '-'], ['codex', 'exec', '--json', '-'],
                     ['codex', 'app-server', '--listen', 'stdio://', '-c', 'x'],
                     ['codex', 'app-server', '--listen', 'ws://127.0.0.1:1'], ['codex', 'app-server']):
            with self.subTest(argv=argv), self.assertRaises(ValueError):
                module.child_launch('codex', argv, {'HOME': '/fixture-home'}, path='observation')
        fixed = module.child_launch('codex', ['/fake/codex', 'app-server', '--listen', 'stdio://'],
                                    {'HOME': '/fixture-home'}, path='observation')
        self.assertEqual(['/fake/codex', 'app-server', '-c', 'project_doc_max_bytes=0', '--listen', 'stdio://'], fixed.argv)

    def protected_cli(self):
        import cli
        stack = [mock.patch.object(cli, 'PROTECTED_RUNTIME', True),
                 mock.patch.object(cli, '_RUNTIME_BINDING_ERROR', None),
                 mock.patch.object(cli, '_BINDING', None),
                 mock.patch.object(cli, 'runtime_copy_problem', return_value=None),
                 mock.patch.object(cli, 'check_current_session', return_value=None)]
        for patcher in stack:
            patcher.start()
            self.addCleanup(patcher.stop)
        return cli

    @requirements('A2M2-1', why_not_scenario=WHY)
    def test_the_protected_copy_refuses_every_primary_host_command_from_a_child(self):
        cli = self.protected_cli()
        from codex_agents.host_commands import PRIMARY_HOST_COMMANDS
        marker = launch_profile().CHILD_SESSION_MARKER
        for value in ('1', '', '0'):
            with mock.patch.dict(os.environ, {marker: value}):
                for command in PRIMARY_HOST_COMMANDS:
                    with self.subTest(command=command, value=value), \
                            self.assertRaises(cli.HostCommandError) as raised:
                        cli._require_protected_runtime(argparse.Namespace(command=command))
                    self.assertIn('child session', str(raised.exception))
                    self.assertNotIn('/', str(raised.exception))
        # The primary (no marker) still runs every primary-host command through the copy.
        environment = {key: value for key, value in os.environ.items() if key != marker}
        with mock.patch.dict(os.environ, environment, clear=True):
            for command in ('learning-review', 'learning-cancel-run', 'learning-record-host-result'):
                self.assertIsNone(cli._require_protected_runtime(argparse.Namespace(command=command)))

    @requirements('A2M2-1', why_not_scenario=WHY)
    @fixture_codex_home_accepted()
    def test_app_server_children_never_load_the_owners_rules_or_config(self):
        module = launch_profile()
        app = ['codex', 'app-server', '--listen', 'stdio://']
        # codex app-server 0.169 has no --ignore-rules / --ignore-user-config (REQUIREMENTS.md probe): a model turn
        # through app-server runs only on the gate path with an isolated CODEX_HOME (whose rules layer the gate refuses).
        for environment in ({'HOME': '/fixture-home'},
                            {'HOME': '/fixture-home', 'CODEX_HOME': '/fixture-home/.codex'},
                            {'HOME': '/fixture-home', 'CODEX_HOME': '/fixture-home/.codex/'},
                            {'HOME': '/fixture-home', 'CODEX_HOME': 'relative/home'},
                            {'HOME': '/fixture-home', 'CODEX_HOME': ''}):
            with self.subTest(environment=environment), self.assertRaises(ValueError):
                module.child_launch('codex', app, environment, path='gate')
        built = module.child_launch('codex', app, {'HOME': '/fixture-home', 'CODEX_HOME': '/isolated'}, path='gate')
        self.assertEqual('app-server', built.argv[1])
        for path in ('restricted', 'runner', 'container', 'bridge', 'billing'):
            with self.subTest(path=path), self.assertRaises(ValueError):
                module.child_launch('codex', app + ['--ignore-rules'] if path == 'bridge' else app,
                                    {'HOME': '/fixture-home', 'CODEX_HOME': '/isolated'}, path=path)
        # Every exec child off the bridge still gets both switches (the bridge carries them itself).
        for path in ('restricted', 'runner', 'container'):
            argv = module.child_launch('codex', ['codex', 'exec', '-'], {}, path=path, **self.container_home(path)).argv
            self.assertIn('--ignore-rules', argv)
            self.assertIn('--ignore-user-config', argv)


# A3X3-1 -------------------------------------------------------------------------------------------------------------

class SpiralCase(unittest.TestCase):
    __why_not_scenario__ = WHY

    def setUp(self):
        temp = tempfile.TemporaryDirectory(dir=TEMP_ROOT)
        self.addCleanup(temp.cleanup)
        self.root = Path(os.path.realpath(temp.name))
        self.records = self.root / 'project' / '.orch' / 'records'
        self.state = self.root / 'account-state'
        self.state.mkdir(mode=0o700)
        self.records.parent.parent.mkdir()
        # Real-clock record tests need an existing project and isolated account lookup.
        # Never let the developer's registry or prior U16 admission fixtures decide it.
        self.enterContext(mock.patch('codex_agents.collector_paths.default_state_root', return_value=self.state))

    def note(self, used, observed_ms=NOW, now_ms=NOW, **options):
        sr().note_usage(self.records, PROV, dict(primary=dict(used_percent=used, resets_at=(now_ms + HOUR) / 1000),
                                                 observed=observed_ms / 1000), now_ms, **options)

    def block(self, now_ms=NOW, live=0):
        return sr().launch_block(self.records, now_ms, PROV, sr().limits(), live, seal_root=self.state)

    def snapshot(self, used, checked_ms):
        return dict(v=1, steps=[], reviews=[], runs=[], last_merge_ms=None,
                    usage={PROV: dict(used_pct=used, checked_ms=checked_ms, handoff_planned=False)})

    def entry(self):
        return sr().read_usage(self.records).get(PROV)


class FutureUsageTests(SpiralCase):
    @requirements('A3X3-1', why_not_scenario=WHY)
    def test_a_future_observed_reading_is_refused_by_note_usage(self):
        self.note(10, observed_ms=NOW + HOUR, seal_root=self.state)
        entry = self.entry()
        self.assertIsNone(entry['checked_ms'], entry)
        self.assertEqual(NOW, entry['unknown_ms'])
        # Within the small skew a reading is still taken.
        self.note(10, observed_ms=NOW + sr().USAGE_CLOCK_SKEW_MS, seal_root=self.state)
        self.assertEqual(NOW + sr().USAGE_CLOCK_SKEW_MS, self.entry()['checked_ms'])

    @requirements('A3X3-1', why_not_scenario=WHY)
    def test_a_future_snapshot_is_refused_by_write_project(self):
        for seal in (None, self.state):
            with self.subTest(sealed=seal is not None):
                self.setUp()
                if seal is not None:
                    self.note(10, seal_root=seal)
                before = self.entry()
                sr().write_project(self.records, self.snapshot(50, NOW + HOUR), seal_root=seal, now_ms=NOW)
                after = self.entry()
                self.assertEqual(None if before is None else before['checked_ms'], after['checked_ms'])
                self.assertNotEqual(50, after['used_pct'])
                # A current, newer snapshot is still taken.
                sr().write_project(self.records, self.snapshot(50, NOW + 1000), seal_root=seal, now_ms=NOW + 1000)
                self.assertEqual((50, NOW + 1000), (self.entry()['used_pct'], self.entry()['checked_ms']))

    @requirements('A3X3-1', why_not_scenario=WHY)
    def test_a_stored_future_reading_never_freezes_a_later_stop_reading(self):
        # A snapshot dated a day ahead (written before this fix, or by a caller without a clock) at the same level.
        self.note(10, seal_root=self.state)
        sr().write_project(self.records, self.snapshot(10, NOW + DAY), seal_root=self.state)
        self.assertEqual(NOW + DAY, self.entry()['checked_ms'])
        later = NOW + 1000
        self.note(99, observed_ms=later, now_ms=later, seal_root=self.state)
        reason = self.block(now_ms=later)
        self.assertIsNotNone(reason)
        self.assertTrue(reason.startswith('USAGE LIMIT'), reason)
        # The same through a snapshot with a clock.
        self.setUp()
        self.note(10, seal_root=self.state)
        sr().write_project(self.records, self.snapshot(10, NOW + DAY), seal_root=self.state)
        sr().write_project(self.records, self.snapshot(99, later), seal_root=self.state, now_ms=later)
        self.assertTrue((self.block(now_ms=later) or '').startswith('USAGE LIMIT'))

    @requirements('A3X3-1', why_not_scenario=WHY)
    def test_a_future_stop_entry_stops_even_when_its_reset_has_passed(self):
        """Fix round A3X3-r1: the requirement's 'whatever its reset time' includes a reset at or before now."""
        limits = sr().limits()
        for resets in (NOW, NOW - HOUR, NOW - DAY):
            entry = dict(used_pct=99, checked_ms=NOW + HOUR, handoff_planned=False, resets_ms=resets, unknown_ms=None)
            with self.subTest(resets=resets):
                self.assertEqual('stop', sr().usage_state(entry, limits, NOW))
                self.assertEqual('unknown', sr().usage_state(dict(entry, used_pct=10), limits, NOW))
        # A current (not future) reading whose reset has passed is still unknown.
        entry = dict(used_pct=99, checked_ms=NOW - HOUR, handoff_planned=False, resets_ms=NOW, unknown_ms=None)
        self.assertEqual('unknown', sr().usage_state(entry, limits, NOW))

    def record_project(self, used, checked_ms, *extra):
        import io
        from codex_agents.runner import main
        snapshot = dict(v=1, steps=[], reviews=[], runs=[], last_merge_ms=None,
                        usage={PROV: dict(used_pct=used, checked_ms=checked_ms, handoff_planned=False)})
        # S26 U7 (D1215): the runner store needs an existing project folder; the fixture now creates it.
        self.records.parent.parent.mkdir(parents=True, exist_ok=True)
        with mock.patch('sys.stderr', io.StringIO()):
            return main(['record', 'project ' + json.dumps(snapshot), '--project', str(self.records.parent.parent),
                         *extra])

    @requirements('A3X3-1', why_not_scenario=WHY)
    def test_the_runner_record_command_refuses_a_future_snapshot_by_the_real_clock(self):
        """Fix round A3X3-r1: the product writer (`orch record project`) passes the production clock, so a snapshot
        dated beyond now + skew never enters usage.json; a current one still does."""
        for extra in ((), ('--state-root', str(self.state))):
            with self.subTest(state_root=bool(extra)):
                self.setUp()
                now = int(time.time() * 1000)
                self.assertEqual(0, self.record_project(50, now + DAY, *extra))
                entry = self.entry()
                self.assertIsNone(None if entry is None else entry['checked_ms'], entry)
                self.assertNotEqual(50, None if entry is None else entry['used_pct'])
                current = int(time.time() * 1000) - 1000
                self.assertEqual(0, self.record_project(50, current, *extra))
                self.assertEqual((50, current), (self.entry()['used_pct'], self.entry()['checked_ms']))

    @requirements('A3X3-1', why_not_scenario=WHY)
    def test_a_future_entry_is_unknown_or_stop_whatever_its_reset(self):
        limits = sr().limits()
        for resets in (None, NOW + 2 * HOUR):
            entry = dict(used_pct=10, checked_ms=NOW + HOUR, handoff_planned=False, resets_ms=resets, unknown_ms=None)
            with self.subTest(resets=resets):
                self.assertEqual('unknown', sr().usage_state(entry, limits, NOW))
                self.assertEqual('stop', sr().usage_state(dict(entry, used_pct=99), limits, NOW))
        # A current reading is unchanged.
        entry = dict(used_pct=10, checked_ms=NOW, handoff_planned=False, resets_ms=NOW + HOUR, unknown_ms=None)
        self.assertEqual('known', sr().usage_state(entry, limits, NOW))


# A3X4-1 -------------------------------------------------------------------------------------------------------------

class LaunchHistoryTests(SpiralCase):
    def launch(self, launch_id, started, ended=None, **extra):
        sr().write_launch(self.records, launch_id=launch_id, step_id='S35', started_ms=started, ended_ms=ended, **extra)

    def history(self):
        return self.records / 'launches.jsonl'

    def assert_reported(self):
        from codex_agents import health_spiral
        from codex_agents.health_monitor import CheckContext
        found = health_spiral.SpiralCheck(self.records, 'prj_' + 'a' * 32).run(
            CheckContext(time.monotonic() + 2, NOW, None))
        self.assertIn('spiral_input_invalid', [f.reason_code for f in found])

    @requirements('A3X4-1', why_not_scenario=WHY)
    def test_corrupt_or_duplicate_launch_rows_are_refused_and_never_rewritten(self):
        self.launch('L1', NOW - HOUR, NOW - 1000)
        self.launch('L2', NOW - 1000, runner_pid=999_999)
        good = self.history().read_bytes()
        first = good.splitlines(keepends=True)[0]
        bad_rows = (b'not json\n', first,
                    json.dumps(dict(v=1, launch_id='L9', step_id='S35', started_ms=NOW, ended_ms=None,
                                    usage_checked=False, provider='NOT A PROVIDER', runner_pid=None)).encode() + b'\n',
                    json.dumps(dict(v=1, launch_id='L8', step_id='S35', started_ms=NOW, ended_ms=None,
                                    usage_checked=False, provider=None, runner_pid=-4)).encode() + b'\n',
                    json.dumps(dict(v=1, launch_id='L7', step_id='S35', started_ms=NOW, ended_ms=None,
                                    usage_checked='yes', provider=None, runner_pid=None)).encode() + b'\n',
                    json.dumps(dict(v=2, launch_id='L6', step_id='S35', started_ms=NOW, ended_ms=None)).encode() + b'\n')
        for bad in bad_rows:
            with self.subTest(bad=bad[:40]):
                self.history().write_bytes(good + bad)
                before = self.history().read_bytes()
                with self.assertRaises(ValueError):
                    sr().read_launches(self.records)
                with self.assertRaises(ValueError):
                    self.launch('L3', NOW)
                with self.assertRaises(ValueError):
                    sr().close_orphans(self.records, os.getpid(), NOW)
                self.assertEqual(before, self.history().read_bytes(), 'the corrupt history is kept as evidence')
                self.assert_reported()
        self.history().write_bytes(good)
        self.assertEqual(['L1', 'L2'], [row['launch_id'] for row in sr().read_launches(self.records)])

    @requirements('A3X4-1', why_not_scenario=WHY)
    def test_older_rows_and_bounded_truncation_still_read(self):
        self.records.mkdir(parents=True, mode=0o700)
        # An S34 row without the later optional fields (upgrade) reads with their defaults.
        old = json.dumps(dict(v=1, launch_id='L1', step_id='S35', started_ms=NOW - HOUR, ended_ms=NOW)) + '\n'
        self.history().write_text(old)
        os.chmod(self.history(), 0o600)
        (row,) = sr().read_launches(self.records)
        self.assertEqual((False, None, None), (row['usage_checked'], row['provider'], row['runner_pid']))
        from codex_agents import health_spiral_drift as drift
        with mock.patch.object(drift, 'MAX_HISTORY_BYTES', 600):
            for number in range(10):
                self.launch('done-%d' % number, NOW - HOUR, NOW - 1000)
            self.assertLessEqual(self.history().stat().st_size, 600)
            self.assertTrue(sr().read_launches(self.records))

    @requirements('A3X4-1', why_not_scenario=WHY)
    def test_a_corrupt_runner_state_is_not_read_as_absent(self):
        self.records.mkdir(parents=True, mode=0o700)
        self.assertIsNone(sr().read_runner_state(self.records))
        state = self.records / 'state.json'
        state.write_text(json.dumps({'updated': '2027-01-15T08:00:00', 'step': 'S35'}))
        self.assertEqual('S35', sr().read_runner_state(self.records)[1])
        for bad in ('not json', '[]', json.dumps({'updated': 5}), json.dumps({'updated': 'yesterday'})):
            with self.subTest(bad=bad):
                state.write_text(bad)
                with self.assertRaises(ValueError):
                    sr().read_runner_state(self.records)
                self.assert_reported()


class RecordingStatusTests(unittest.TestCase):
    __why_not_scenario__ = WHY

    @requirements('A3X4-1', why_not_scenario=WHY)
    def test_a_lease_binding_failure_is_counted_not_hidden(self):
        from codex_agents import project_result_contexts as contexts
        from codex_agents import service_record
        from codex_agents.history_contracts import HistoryError
        history = mock.Mock(project_id='p')
        history._connection.execute.return_value.fetchall.return_value = [('run-1', 1, 'committed', 'd' * 64),
                                                                           ('run-2', 1, 'recorded', 'e' * 64)]
        authority = mock.Mock()
        with mock.patch.object(contexts, '_row', return_value=object()), \
                mock.patch.object(contexts, '_lease_binding', side_effect=HistoryError('history_conflict')):
            for handle in (None, 'orch-1'):
                with self.subTest(orchestration=handle):
                    status = service_record.recording_status(history, authority, handle)
                    self.assertEqual({'binding_unreadable': 2}, status['unrecordable'])
                    self.assertTrue(any('2 finished result(s) cannot be recorded' in line
                                        and 'binding' in line for line in status['lines']), status['lines'])
        authority.check.assert_not_called()


class TamperedReceiptTests(Candidate):
    @requirements('A3X4-1', why_not_scenario=WHY)
    def test_a_tampered_stored_receipt_is_kept_aside_and_reported(self):
        self.edit('src/app.py', b'def add(a, b):\n    return b + a\n')
        envelope = self.envelope()
        key = self.good(self.ensure(envelope)).body['key']
        path = self.store_root / (key + '.json')
        raw = json.loads(path.read_bytes())
        raw['exit_code'] = 7
        tampered = json.dumps(raw, sort_keys=True, separators=(',', ':')).encode()
        path.write_bytes(tampered)
        fresh = self.good(self.ensure(envelope))
        self.assertEqual('receipt_tampered', fresh.replaced_unsound)
        aside = sorted(self.store_root.glob(key + '.unsound-*'))
        self.assertEqual(1, len(aside))
        self.assertEqual(tampered, aside[0].read_bytes(), 'the tampered bytes are kept as evidence')
        self.assertTrue(self.store().load(key).ok)
        self.assertIsNone(self.good(self.ensure(envelope)).replaced_unsound)  # a sound receipt is simply reused
        # The evidence is bounded: when it is full nothing is overwritten and no receipt is issued.
        from codex_agents import test_receipt
        for number in range(test_receipt.MAX_UNSOUND_KEPT - 1):
            filler = self.store_root / ('%s.unsound-%016x' % ('c' * 64, number))
            filler.write_bytes(b'{}')
            os.chmod(filler, 0o600)
        path.write_bytes(tampered)
        self.refused(self.ensure(envelope), 'receipt_not_stored')
        self.assertEqual(tampered, path.read_bytes())
        self.assertEqual(test_receipt.MAX_UNSOUND_KEPT, len(list(self.store_root.glob('*.unsound-*'))))


class KeptReceiptsCommandTests(Candidate):
    """A3X4-2: the owner's way out of a full set of kept receipts: `cli.py kept-receipts` lists them with why each was
    kept and moves them (never deletes) after confirmation; the refusal names it; nothing is removed automatically."""

    def kept_store(self):
        """A store with one really tampered receipt (set aside by ensure_receipt), one unsafe one (a 0644 copy) and
        fillers up to MAX_UNSOUND_KEPT; returns (envelope, the tampered receipt's path, its tampered bytes)."""
        from codex_agents import test_receipt
        self.edit('src/app.py', b'def add(a, b):\n    return b + a\n')
        envelope = self.envelope()
        key = self.good(self.ensure(envelope)).body['key']
        path = self.store_root / (key + '.json')
        raw = json.loads(path.read_bytes())
        raw['exit_code'] = 7
        tampered = json.dumps(raw, sort_keys=True, separators=(',', ':')).encode()
        path.write_bytes(tampered)
        self.assertEqual('receipt_tampered', self.good(self.ensure(envelope)).replaced_unsound)
        os.chmod(path, 0o644)
        self.assertEqual('receipt_unsafe', self.good(self.ensure(envelope)).replaced_unsound)
        for number in range(test_receipt.MAX_UNSOUND_KEPT - 2):
            filler = self.store_root / ('%s.unsound-%016x' % ('c' * 64, number))
            filler.write_bytes(b'{}')
            os.chmod(filler, 0o600)
        path.write_bytes(tampered)
        return envelope, path, tampered

    def kept(self):
        return {p.name: p.read_bytes() for p in self.store_root.glob('*.unsound-*')}

    def cli(self, *arguments, answer=None):
        import contextlib
        import io
        import sys
        import cli
        out, asked = io.StringIO(), []

        def ask(prompt=''):
            asked.append(prompt)
            if answer is None:
                raise EOFError
            return answer
        with mock.patch.object(sys, 'argv', ['cli.py', 'kept-receipts', '--store', str(self.store_root),
                                             '--state-root', str(self.state), *arguments]), \
                mock.patch('builtins.input', ask), contextlib.redirect_stdout(out):
            code = cli.main()
        return code, out.getvalue(), asked

    @requirements('A3X4-2', why_not_scenario=WHY)
    def test_the_full_store_refusal_names_the_owner_command(self):
        envelope, path, tampered = self.kept_store()
        refused = self.refused(self.ensure(envelope), 'receipt_not_stored')
        self.assertIn('kept-receipts', refused.message)
        self.assertIn('nothing is deleted', refused.message)
        self.assertNotIn(os.path.expanduser('~'), refused.message)
        self.assertEqual(tampered, path.read_bytes(), 'nothing is overwritten')

    @requirements('A3X4-2', why_not_scenario=WHY)
    def test_the_owner_command_lists_each_kept_receipt_with_why_and_changes_nothing(self):
        self.kept_store()
        before = self.kept()
        code, out, asked = self.cli()
        self.assertEqual(0, code, out)
        self.assertEqual([], asked, 'listing asked for a confirmation')
        self.assertEqual(before, self.kept(), 'listing changed the kept receipts')
        lines = {name: line for name in before for line in out.splitlines() if name in line}
        self.assertEqual(set(before), set(lines), out)
        reasons = sorted(line.split(name, 1)[1] for name, line in lines.items())
        self.assertEqual(1, sum('unsafe' in r and 'not a private regular file' in r for r in reasons), out)
        self.assertEqual(len(before) - 1, sum('tampered' in r for r in reasons), out)
        self.assertIn('--move', out)

    @requirements('A3X4-2', why_not_scenario=WHY)
    def test_the_owner_command_moves_them_only_after_confirmation_and_never_deletes(self):
        envelope, path, tampered = self.kept_store()
        before = self.kept()
        receipts = sorted(p.name for p in self.store_root.iterdir() if not p.name.count('.unsound-'))
        for answer in (None, 'no', ''):
            with self.subTest(answer=answer):
                code, out, asked = self.cli('--move', answer=answer)
                self.assertNotEqual(0, code, out)
                self.assertEqual(1, len(asked))
                self.assertIn('Nothing was moved', out)
                self.assertEqual(before, self.kept())
        code, out, asked = self.cli('--move', answer='yes')
        self.assertEqual(0, code, out)
        self.assertEqual({}, self.kept(), 'kept receipts were left in the store')
        (dated,) = (self.state / 'kept-receipts').iterdir()          # a dated folder under the owner state
        self.assertRegex(dated.name, r'^\d{4}-\d{2}-\d{2}-\d{6}$')
        self.assertEqual(before, {p.name: p.read_bytes() for p in dated.iterdir()}, 'a moved file changed')
        self.assertIn(str(dated), out)
        self.assertEqual(receipts, sorted(p.name for p in self.store_root.iterdir()), 'other store files changed')
        # The way out works: the next tampered receipt is kept aside and a fresh receipt is issued.
        self.assertEqual('receipt_tampered', self.good(self.ensure(envelope)).replaced_unsound)

    @requirements('A3X4-2', why_not_scenario=WHY)
    def test_a_file_created_in_the_destination_during_the_move_is_never_overwritten(self):
        """Part B review (race, 05-seams-r3.diff:393-397): a file that appears in the destination after any check
        and before the move is never replaced; that receipt stays in the store and is named."""
        from codex_agents import test_receipt
        self.kept_store()
        before = self.kept()
        chosen = self.root / 'owner-chosen'
        chosen.mkdir()
        real_link, real_rename, raced = os.link, os.rename, []

        def plant(target):
            target = Path(target)
            if target.parent == chosen and not raced:
                target.write_bytes(b'owner file')
                raced.append(target.name)

        def link(source, target, *args, **kwargs):
            plant(target)
            return real_link(source, target, *args, **kwargs)

        def rename(source, target, *args, **kwargs):
            plant(target)
            return real_rename(source, target, *args, **kwargs)
        with mock.patch.object(test_receipt.os, 'link', link), mock.patch.object(test_receipt.os, 'rename', rename):
            code, out, asked = self.cli('--move', '--to', str(chosen), '--yes')
        (name,) = raced
        self.assertEqual(b'owner file', (chosen / name).read_bytes(), 'a file created during the move was overwritten')
        self.assertEqual({name: before[name]}, self.kept(), 'the raced receipt must stay in the store')
        self.assertNotEqual(0, code, out)
        self.assertIn(name, out)
        self.assertEqual({n: b for n, b in before.items() if n != name},
                         {p.name: p.read_bytes() for p in chosen.iterdir() if p.name != name})

    @requirements('A3X4-2', why_not_scenario=WHY)
    def test_a_destination_on_another_disk_stops_plainly_and_moves_nothing(self):
        """Part B verifier (EXDEV): a destination on another filesystem than the store cannot take a no-replace
        move; the command says so in one plain line and every kept receipt stays in the store."""
        import errno
        from codex_agents import test_receipt
        self.kept_store()
        before = self.kept()

        def link(*args, **kwargs):
            raise OSError(errno.EXDEV, 'Cross-device link')

        def rename(*args, **kwargs):
            raise OSError(errno.EXDEV, 'Cross-device link')
        with mock.patch.object(test_receipt.os, 'link', link), mock.patch.object(test_receipt.os, 'rename', rename):
            code, out, asked = self.cli('--move', '--yes')
        self.assertNotEqual(0, code, out)
        self.assertIn('same disk', out)
        self.assertEqual(before, self.kept(), 'a kept receipt left the store')

    @requirements('A3X4-2', why_not_scenario=WHY)
    def test_an_owner_chosen_folder_is_used_and_nothing_there_is_overwritten(self):
        self.kept_store()
        before = self.kept()
        chosen = self.root / 'owner-chosen'
        chosen.mkdir()
        clash = sorted(before)[0]
        (chosen / clash).write_bytes(b'owner file')
        code, out, asked = self.cli('--move', '--to', str(chosen), '--yes')
        self.assertEqual([], asked, '--yes is the confirmation')
        self.assertNotEqual(0, code, out)                        # one file could not be moved
        self.assertEqual(b'owner file', (chosen / clash).read_bytes(), 'an owner file was overwritten')
        self.assertEqual({clash: before[clash]}, self.kept(), 'the clashing receipt must stay in the store')
        self.assertIn(clash, out)
        self.assertEqual({n: b for n, b in before.items() if n != clash},
                         {p.name: p.read_bytes() for p in chosen.iterdir() if p.name != clash})
        self.assertFalse((self.state / 'kept-receipts').exists())
        code, out, asked = self.cli('--move', '--to', str(self.store_root / 'inside'), '--yes')
        self.assertNotEqual(0, code, out)
        self.assertFalse((self.store_root / 'inside').exists())
        self.assertEqual({clash: before[clash]}, self.kept())


# A3X5-1 -------------------------------------------------------------------------------------------------------------

class RefusingRunner:
    def __init__(self, reason):
        self.reason, self.requests = reason, []

    def run(self, request):
        from codex_agents import container_runtime as cr
        self.requests.append(request)
        return cr.Refusal(self.reason, 'podman said: %s/private/run.log %s token=sk-%s' % (
            os.path.expanduser('~'), PRIVATE, 'Q' * 24))


class RefusalTextTests(Candidate):
    @requirements('A3X5-1', why_not_scenario=WHY)
    def test_a_runner_refusal_copies_no_runner_text(self):
        from codex_agents import test_receipt
        self.edit('src/app.py', b'def add(a, b):\n    return b + a\n')
        for reason, shown in (('podman_failed', 'podman_failed'), ('journal_missing', 'journal_missing'),
                              ('made_up_reason', 'other'), ('x' * 300, 'other')):
            with self.subTest(reason=reason[:20]):
                self.assertEqual(reason in test_receipt.RUNNER_REFUSAL_CODES, shown == reason)
                refused = self.refused(self.ensure(runner=RefusingRunner(reason)), 'test_run_refused')
                for text in (PRIVATE, os.path.expanduser('~'), 'sk-', 'podman said'):
                    self.assertNotIn(text, refused.message)
                self.assertIn('(' + shown + ')', refused.message)
                self.assertNotIn('made_up_reason', refused.message)


if __name__ == '__main__':
    unittest.main()
