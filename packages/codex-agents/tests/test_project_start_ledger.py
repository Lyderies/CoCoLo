"""RS-E E2c, part ledger (0.8.75 split of test_project_start, decision 492; decisions 423/439/489/491 precedent).

Tests moved verbatim: the status, stop, ledger start, trust boundary and released-ledger upgrade tests. Shared helpers and StarterBase stay in test_project_start.py.
"""
from __future__ import annotations

import contextlib
import hashlib
import json
import os
from pathlib import Path
import signal
import sqlite3
import subprocess
import sys
import time
import unittest
from unittest import mock

from tests import test_learning_store as store_tests
from tests import test_upgrade_handover as upgrade_tests
from tests.support import SHORT_TMP

from codex_agents import host_commands, learning_store, project_start
from codex_agents.learning_contracts import canonical_json
from codex_agents.learning_store import (
    LearningLedger, LearningState,
)
from codex_agents.service_transport import exchange_frame

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / 'scripts'))
from test_framework import requirements  # noqa: E402
from tests.test_project_start import (  # the shared scenario base and helpers, defined once
    SCENARIO, StarterBase, wait_for,
)


class StatusTests(StarterBase):
    @requirements('E2c-9', why_not_scenario=SCENARIO)
    def test_E2c_9_status_is_the_owner_s_and_learning_status_shows_it(self):
        self.add('broken')
        self.break_store('broken')
        self.launch(constants={'START_BACKOFF_FIRST_SECONDS': 60.0})
        wait_for(self, lambda: (self.status('broken') or '').startswith('recovery: backing off (1 failed: '), 20,
                 f'status: {self.status("broken")}')
        unknown = self.base / 'unknown'
        unknown.mkdir()

        def unsigned(root):
            return exchange_frame(self.state.socket, canonical_json({'protocol': 1, 'op': 'start_status',
                                                                     'project_root': str(root)}),
                                  timeout=2.0, request_limit=65_536, response_limit=16_384)
        replies = {unsigned(self.root('broken')), unsigned(unknown)}
        self.assertEqual(1, len(replies), replies)
        self.assertFalse(json.loads(replies.pop())['ok'])
        code, report = self.cli('learning-status', 'broken')
        self.assertEqual(self.status('broken'), report['recovery'])
        self.assertNotIn('orc_', report['recovery'])  # a plain line, no hold or result content


class StopTests(StarterBase):
    @requirements('E2c-11', why_not_scenario=SCENARIO)
    def test_E2c_11_a_stop_with_the_collector_s_intake_closed_is_not_delayed(self):
        self.add('alpha')
        self.launch()
        wait_for(self, lambda: self.serving('alpha'), 30, 'alpha never served')
        pids = self.host_pids()
        self.assertEqual(1, len(pids))
        self.stop_collector()
        began = time.monotonic()
        os.kill(pids[0], signal.SIGTERM)
        wait_for(self, lambda: not self.host_pids(), 10, 'the host did not stop')
        self.assertLess(time.monotonic() - began, 2.0 + 3.0)


class LedgerStartTests(unittest.TestCase):
    """The claim, backoff and park rules on a real ledger with the product's constants (E2c-2, E2c-4)."""

    def setUp(self):
        self.fixture = store_tests.LearningStoreTests(methodName='runTest')
        with mock.patch.object(store_tests, 'TEMP_ROOT', SHORT_TMP):
            self.fixture.setUp()
        self.addCleanup(self.fixture.doCleanups)  # its pins unwind with this test, not at garbage collection
        self.addCleanup(self.fixture.tearDown)
        self.ledger = self.fixture.ledger
        self.project = self.fixture.project_a_id
        self.ledger.record_launch(self.project, self.copy('a' * 64), 'a' * 64)
        self.ledger.mark_wakes_due([(self.project, str(self.fixture.project_a), None, None)], now_ms=1_000)

    def copy(self, digest):
        return str(Path('/var/empty/owner/.codex/agent-orchestration')
                   / host_commands.project_digest(Path(self.fixture.project_a).resolve()) / digest)

    def fail_once(self, now_ms):
        claims = self.ledger.claim_due_starts(now_ms=now_ms, limit=64)
        self.assertEqual([self.project], [item.project_id for item in claims])
        return self.ledger.finish_start(self.project, claims[0].attempt, outcome='failed',
                                        reason='history_unavailable', now_ms=now_ms, **project_start.start_policy())

    @requirements('E2c-4', why_not_scenario='The ledger rule with the product constants and a controlled clock.')
    def test_E2c_4_backoff_doubles_to_its_cap_and_parks_once_the_streak_is_an_hour_old(self):
        now, waits = 1_000, []
        while True:
            row = self.fail_once(now)
            if row['parked_reason'] is not None:
                break
            waits.append(row['next_start_at_ms'] - now)
            self.assertEqual([], self.ledger.claim_due_starts(now_ms=row['next_start_at_ms'] - 1, limit=64))
            now = row['next_start_at_ms']
        self.assertEqual([30_000, 60_000, 120_000, 240_000, 480_000, 900_000], waits[:6])
        self.assertTrue(all(wait == 900_000 for wait in waits[6:]))
        self.assertGreaterEqual(now - 1_000, 3_600_000)
        self.assertLess(now - 1_000 - waits[-1], 3_600_000)  # the failure before it was inside the hour
        self.assertEqual('history_unavailable', row['parked_reason'])
        later = now + 10 * 3_600_000
        self.assertEqual([], self.ledger.claim_due_starts(now_ms=later, limit=64))
        # A publish (the project reporting again) does not unpark it or reset its failures.
        first = self.ledger.publish_wake(self.project, epoch=None, seq=1, state='pending', next_due_at_ms=None)
        self.ledger.publish_wake(self.project, epoch=first['epoch'], seq=2, state='exact', next_due_at_ms=5)
        self.assertEqual([], self.ledger.claim_due_starts(now_ms=later, limit=64))
        # A new launch digest (setup ran again) unparks it with a fresh streak.
        self.ledger.record_launch(self.project, self.copy('b' * 64), 'b' * 64)
        claims = self.ledger.claim_due_starts(now_ms=later, limit=64)
        self.assertEqual([self.project], [item.project_id for item in claims])
        row = self.ledger.finish_start(self.project, claims[0].attempt, outcome='failed', reason='history_unavailable',
                                       now_ms=later, **project_start.start_policy())
        self.assertEqual((1, later + 30_000, None), (row['failures'], row['next_start_at_ms'], row['parked_reason']))

    @requirements('E2c-4', why_not_scenario='The ledger rule with the product constants and a controlled clock.')
    def test_E2c_4_the_owner_unpark_and_a_lasting_start_end_the_streak(self):
        now, row = 1_000, {'parked_reason': None}
        while row['parked_reason'] is None:
            row = self.fail_once(now)
            now = row['next_start_at_ms'] or now
        self.ledger.unpark_start(self.project, now_ms=now)
        row = self.fail_once(now)
        self.assertEqual((1, None), (row['failures'], row['parked_reason']))
        claims = self.ledger.claim_due_starts(now_ms=row['next_start_at_ms'], limit=64)
        self.ledger.finish_start(self.project, claims[0].attempt, outcome='started', reason=None,
                                 now_ms=row['next_start_at_ms'], **project_start.start_policy())
        row = self.ledger.start_probation(self.project, survived=True, now_ms=row['next_start_at_ms'] + 60_000,
                                          **project_start.start_policy())
        self.assertEqual((0, None), (row['failures'], row['streak_first_ms']))

    @requirements('E2c-2', why_not_scenario='The claim rule on a real ledger.')
    def test_E2c_2_a_claim_is_one_per_project_until_it_ends(self):
        claims = self.ledger.claim_due_starts(now_ms=2_000, limit=64)
        self.assertEqual(1, len(claims))
        self.assertRegex(claims[0].attempt, r'^[0-9a-f]{32}$')
        self.assertEqual([], self.ledger.claim_due_starts(now_ms=3_000, limit=64))  # outstanding
        self.ledger.finish_start(self.project, 'f' * 32, outcome='started', reason=None, now_ms=3_000,
                                 **project_start.start_policy())  # another attempt's end changes nothing
        self.assertEqual([], self.ledger.claim_due_starts(now_ms=3_000, limit=64))


class TrustBoundaryTests(StarterBase):
    @requirements('E2c-6', why_not_scenario=SCENARIO)
    def test_E2c_6_location_refusals_hold_in_the_product_path(self):
        """Review round 1, MED 2: the fixture trusts its temporary home; without that, the product refuses it."""
        root, _project_id, copy = self.add('alpha')
        self.launch(trust_temp=False)  # only the account home is set: temporary directories stay untrusted
        wait_for(self, lambda: self.status('alpha') == 'recovery pending: install changed', 20,
                 lambda: f'status: {self.status("alpha")}')
        self.assertEqual([], self.events('spawned'))
        self.assertEqual([], self.host_pids())
        with mock.patch.object(host_commands, 'account_home', lambda: self.home):
            self.assertIsNotNone(host_commands.launch_target_problem(copy, root, {}))
            inside = root / '.codex-copy' / copy.name  # a copy inside the project itself
            self.assertIsNotNone(host_commands.launch_target_problem(inside, root, {}))


class ReleasedLedgerUpgradeTests(upgrade_tests.Fixture, unittest.TestCase):
    """Review round 2 (decision 243, new HIGH): a ledger the released 0.8.59 runtime created (real processes: a git
    archive of its release commit registers a project and runs its own collector, as tests/test_upgrade_handover.py
    does) opens and works under this build: E2a's launch columns and wake tables and E2c's start table are added by
    an additive, idempotent migration. S2 then adds the machine-local epoch in step 16→17."""

    RELEASED_COMMIT = '4e18a350'  # 0.8.59
    EXPECTED = {
        'projects': {'launch_copy', 'launch_digest'},
        'project_wake': {'project_id', 'allocated_epoch', 'epoch', 'seq', 'state', 'next_due_at_ms', 'body_digest',
                         'due_at_ms', 'refused', 'updated_at_ms'},
        'project_wake_instances': {'project_id', 'instance', 'epoch'},
        'project_starts': {'project_id', 'attempt', 'claimed_at_ms', 'child_pid', 'failures', 'streak_first_ms',
                           'next_start_at_ms', 'parked_reason', 'parked_digest', 'outcome', 'reason', 'outcome_at_ms',
                           'started_at_ms', 'probation_attempt', 'probation_pid', 'probation_until_ms',
                           'updated_at_ms'},
    }

    @requirements('E2a-1', 'E2c-10', why_not_scenario='Real processes of the released runtime and of this build.')
    def test_E2c_10_a_released_0_8_59_ledger_opens_and_works_under_this_build(self):
        top = subprocess.run(['git', '-C', str(Path(__file__).resolve().parent), 'rev-parse', '--show-toplevel'],
                             capture_output=True, text=True).stdout.strip()
        if subprocess.run(['git', '-C', top, 'cat-file', '-e', self.RELEASED_COMMIT + '^{commit}']).returncode:
            self.skipTest('the released commit is not in this repository')
        self.prepare()
        archive = subprocess.run(['git', '-C', top, 'archive', self.RELEASED_COMMIT,
                                  'packages/codex-agents/native-package'], capture_output=True, check=True).stdout
        old = self.base / 'old'
        old.mkdir()
        subprocess.run(['tar', '-x', '-C', str(old)], input=archive, check=True)
        self.assertEqual('0.8.59', (old / 'packages/codex-agents/native-package/VERSION').read_text().strip())
        started = self.run_cli(old / upgrade_tests.CLI_RELATIVE)  # the released setup: its ledger, its collector
        self.assertEqual(0, started.returncode, started.stdout + started.stderr)
        self.stop_collector()
        with contextlib.closing(sqlite3.connect(self.state / 'learning.sqlite3')) as connection:
            tables = {row[0] for row in connection.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            self.assertEqual(16,  # the released fixture's version, before S2's epoch-only upgrade
                             connection.execute('PRAGMA user_version').fetchone()[0])
        self.assertFalse({'project_wake', 'project_starts'} & tables)  # the released schema, before E2a and E2c
        state = LearningState(self.state, create=False)
        for _ in range(2):  # opened twice: the migration is idempotent
            with contextlib.closing(LearningLedger(state, allow_schema_upgrade=True)) as ledger:  # 352: 17 -> 18 is consented
                for table, columns in self.EXPECTED.items():
                    have = {row[1] for row in ledger._connection.execute(f'PRAGMA table_info({table})')}
                    self.assertLessEqual(columns, have, table)
                self.assertEqual(learning_store.LEDGER_SCHEMA_VERSION,
                                 ledger._connection.execute('PRAGMA user_version').fetchone()[0])
        # The starter's ledger steps on the released ledger, with this build's code (this branch keeps the 0.8.59
        # version until the release bookkeeping, so its own setup refuses the 0.8.59-authorized state by design).
        with contextlib.closing(LearningLedger(state)) as ledger:
            project_id = ledger.register_project(self.project)
            now = time.time_ns() // 1_000_000
            ledger.mark_wakes_due([(project_id, str(self.project), None, None)], now_ms=now)
            claims = ledger.claim_due_starts(now_ms=now, limit=64)
            self.assertEqual([project_id], [claim.project_id for claim in claims])
            ledger.set_start_child(project_id, claims[0].attempt, os.getpid())
            ledger.finish_start(project_id, claims[0].attempt, outcome='started', reason=None, now_ms=now,
                                child_pid=os.getpid(), **project_start.start_policy())
            self.assertEqual([project_id], [row['project_id'] for row in ledger.probation_starts()])
            ledger.start_probation(project_id, attempt=claims[0].attempt, survived=True, now_ms=now,
                                   **project_start.start_policy())
            self.assertEqual('started', ledger.start_record(project_id)['outcome'])

    def released_ledger(self):
        """The released 0.8.59 setup's own ledger (real processes), its collector stopped; None when absent."""
        top = subprocess.run(['git', '-C', str(Path(__file__).resolve().parent), 'rev-parse', '--show-toplevel'],
                             capture_output=True, text=True).stdout.strip()
        if subprocess.run(['git', '-C', top, 'cat-file', '-e', self.RELEASED_COMMIT + '^{commit}']).returncode:
            self.skipTest('the released commit is not in this repository')
        self.prepare()
        archive = subprocess.run(['git', '-C', top, 'archive', self.RELEASED_COMMIT,
                                  'packages/codex-agents/native-package'], capture_output=True, check=True).stdout
        old = self.base / 'old'
        old.mkdir()
        subprocess.run(['tar', '-x', '-C', str(old)], input=archive, check=True)
        self.assertEqual('0.8.59', (old / 'packages/codex-agents/native-package/VERSION').read_text().strip())
        started = self.run_cli(old / upgrade_tests.CLI_RELATIVE)
        self.assertEqual(0, started.returncode, started.stdout + started.stderr)
        self.stop_collector()
        return LearningState(self.state, create=False)

    @requirements('E2a-1', why_not_scenario='Real processes of the released runtime, then this build on its ledger.')
    def test_E2a_1_a_released_0_8_59_ledger_backs_up_restores_and_moves_after_the_upgrade(self):
        """0.8.60 full-run fixes: after the additive upgrade, with a launch record, wake, epoch and starter rows
        present, the project's backup keeps its exact earlier format (six project columns, no machine-local table),
        verifies by an isolated restore that matches the current records, and the learning move completes."""
        from codex_agents import learning_migration
        from codex_agents.project_history import ProjectHistory
        from codex_agents.result_contracts import ResultCapacity
        from codex_agents.learning_contracts import content_digest
        from tests.learning_support import event_record, verification_outcome
        state = self.released_ledger()
        # The learning move is offline owner work (no collector, explicit upgrade), as learning-migrate-project runs.
        with contextlib.closing(LearningLedger(state, allow_schema_upgrade=True)) as ledger:
            project_id = ledger.register_project(self.project)
            now = time.time_ns() // 1_000_000
            ledger.append(project_id, event_record('released_upgrade_1', observed_at_ms=now), producer='hook',
                          now_ms=now)
            outcome = verification_outcome('released_upgrade_outcome')  # learning history: the move has rows
            sequence = ledger._connection.execute('SELECT MAX(source_sequence) FROM records WHERE project_id=?',
                                                  (project_id,)).fetchone()[0] + 1
            ledger._connection.execute(
                'INSERT INTO records(project_id,record_id,record_type,source,source_sequence,observed_at_ms,'
                'ingested_at_ms,expires_at_ms,content,content_digest,late) VALUES(?,?,?,?,?,?,?,?,?,?,?)',
                (project_id, outcome['record_id'], 'outcome', 'host', sequence,
                 outcome.get('observed_at_ms', now), now, None,
                 canonical_json(outcome), content_digest(outcome), 0))
            ledger._connection.commit()
            canonical = ledger._connection.execute('SELECT canonical_root FROM projects WHERE project_id=?',
                                                   (project_id,)).fetchone()[0]
            folder = hashlib.sha256(canonical.encode()).hexdigest()[:12]
            digest = 'e' * 64
            ledger.record_launch(project_id, str(Path('/var/empty/owner/.codex/agent-orchestration') / folder
                                                 / digest), digest)
            published = ledger.publish_wake(project_id, epoch=None, seq=1, state='pending',
                                            next_due_at_ms=now + 60_000, now_ms=now, instance='a' * 32)
            ledger.mark_wakes_due([(project_id, canonical, published['epoch'], 1)], now_ms=now + 1)
            self.assertEqual([project_id], [c.project_id for c in ledger.claim_due_starts(now_ms=now + 1, limit=64)])
            for table in learning_store.LOCAL_TABLE_COLUMNS:
                self.assertEqual(1, ledger._connection.execute(
                    f'SELECT COUNT(*) FROM {table} WHERE project_id=?', (project_id,)).fetchone()[0], table)
            backup = ledger.create_sanitized_backup(project_id, file_id='released_upgrade',
                                                    expires_at_ms=now + 600_000)
            verified = ledger.verify_sanitized_backup(project_id, file_id='released_upgrade')
            self.assertEqual(learning_store.LEDGER_SCHEMA_VERSION, verified['ledger_schema_version'])
            self.assertEqual('ok', verified['isolated_restore_integrity'])
            with contextlib.closing(sqlite3.connect(f'file:{backup}?mode=ro', uri=True)) as kept:
                self.assertEqual(list(learning_store._BACKUP_PROJECT_COLUMNS),
                                 [row[1] for row in kept.execute('PRAGMA table_info(projects)')])
                names = {row[0] for row in kept.execute("SELECT name FROM sqlite_master WHERE type='table'")}
                self.assertFalse(names & set(learning_store.LOCAL_TABLE_COLUMNS))
                self.assertEqual(2, kept.execute('SELECT COUNT(*) FROM records WHERE project_id=?',
                                                 (project_id,)).fetchone()[0])
            directory = self.base / 'moved-history'
            directory.mkdir(mode=0o700)
            with contextlib.closing(ProjectHistory(directory, project_id, result_key=state.digest_key(),
                                                   result_capacity=ResultCapacity(2, 2 * 1_048_576, 120_000,
                                                                                  120_000),
                                                   allow_schema_upgrade=True)) as history:
                report = learning_migration.migrate_project(ledger, history, project_id, now_ms=now)
                self.assertEqual('complete', report['state'])
            self.assertTrue(ledger.learning_moved(project_id))
            # A fresh ledger of this build has exactly the upgraded layout (the migration is additive, never an
            # in-place change of a released CREATE statement).
            fresh_root = self.base / 'fresh-state'
            fresh_root.mkdir(mode=0o700)
            with contextlib.closing(LearningLedger(LearningState(fresh_root))) as fresh:
                def layout(connection):
                    return {kind + ':' + name: ' '.join(sql.replace('"', '').split()) for kind, name, sql in
                            connection.execute("SELECT type,name,sql FROM sqlite_master WHERE sql IS NOT NULL "
                                               "AND type IN ('table','index')")}
                # Triggers are left out: the collector adds and drops cleanup_host_binding_with_event while it runs
                # (also in 0.8.59), and the released collector here was stopped, not closed.
                self.assertEqual(layout(fresh._connection), layout(ledger._connection))
            # The machine-local rows stay with this machine's ledger, untouched by the move.
            self.assertEqual((str(Path('/var/empty/owner/.codex/agent-orchestration') / folder / digest), digest),
                             ledger.launch_record(project_id))


if __name__ == '__main__':
    unittest.main()
