"""RS-E E2c, part stranded (0.8.75 split of test_project_start by test class, decision 423/439 precedent;
tests moved verbatim): stranded and unrecorded children, ownership, slot holding and start timeouts.

The scenario set-up (real collector and project hosts from protected runtime copies, the launcher seam) is
described in test_project_start.py, whose StarterBase and helpers these tests use.
"""
from __future__ import annotations

import os
from pathlib import Path
import signal
import sqlite3
import subprocess
import sys
import threading
import time
import unittest

from tests.support import ORCHESTRATION_ROOT, SHORT_TMP

from codex_agents.collector_client import CollectorClient

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / 'scripts'))
from test_framework import requirements  # noqa: E402
from tests.test_project_start import (  # the shared scenario base and helpers, defined once
    SCENARIO, StarterBase, group_alive, wait_for,
)


class StrandedTests(StarterBase):
    @requirements('E2c-10', why_not_scenario=SCENARIO)
    def test_E2c_10_claims_left_by_a_dead_collector_are_reconciled(self):
        self.add('dead_child')
        self.add('live_child')
        finished = subprocess.Popen(['/bin/sh', '-c', 'exit 0'])
        finished.wait()
        survivor = subprocess.Popen(['/bin/sleep', '60'], start_new_session=True)
        self.held.append(survivor)
        now = self.now_ms()
        with self.offline() as ledger:
            ledger.mark_wakes_due([(self.projects[name][1], str(self.root(name)), None, None)
                                   for name in ('dead_child', 'live_child')], now_ms=now)
            claims = {item.project_id: item for item in ledger.claim_due_starts(now_ms=now, limit=64)}
            self.assertEqual({self.projects['dead_child'][1], self.projects['live_child'][1]}, set(claims))
            ledger.set_start_child(self.projects['dead_child'][1], claims[self.projects['dead_child'][1]].attempt,
                                   finished.pid)
            ledger.set_start_child(self.projects['live_child'][1], claims[self.projects['live_child'][1]].attempt,
                                   survivor.pid)
        kept = self.starts('live_child')['attempt']
        self.launch(constants={'START_TIMEOUT_SECONDS': 30.0, 'START_BACKOFF_FIRST_SECONDS': 0.2},
                    store={'WORKER_RESULT_SWEEP_SECONDS': 0.2})
        wait_for(self, lambda: self.serving('dead_child'), 30, 'the dead child\'s claim was never released')
        time.sleep(0.75)
        self.assertEqual(kept, self.starts('live_child')['attempt'])  # its surviving child keeps it
        self.assertEqual('recovery: starting', self.status('live_child'))
        survivor.kill()
        survivor.wait(5)
        wait_for(self, lambda: self.serving('live_child'), 30, 'never started once its child ended')

    @requirements('E2c-10', why_not_scenario=SCENARIO)
    def test_E2c_10_a_host_that_does_not_serve_in_time_is_killed_at_twice_the_timeout(self):
        self.add('slow')
        self.launch(constants={'START_TIMEOUT_SECONDS': 0.02, 'START_BACKOFF_FIRST_SECONDS': 60.0})
        row = wait_for(self, lambda: (self.starts('slow') or {}).get('outcome') == 'failed' and self.starts('slow'),
                       20, f'never failed: {self.starts("slow")}')
        self.assertEqual('start_timeout', row['reason'])
        pid = self.events('spawned')[0]['pid']
        with self.assertRaises(ProcessLookupError):
            os.killpg(pid, 0)  # its whole process group is gone
        self.assertEqual([], self.host_pids())

    @requirements('E2c-10', why_not_scenario=SCENARIO)
    def test_E2c_10_a_killed_service_starts_and_a_restart_keeps_the_backoff(self):
        from tests.test_e2a_wake_wire import KILLER
        self.add('killed', record=False)
        self.add('broken')
        self.break_store('broken')
        # A short probation, served out before the kill below: a host killed within its probation counts failed
        # (E2c-4, kept across the restart since review round 1), and this test is about an unknown project.
        constants = {'START_BACKOFF_FIRST_SECONDS': 300.0, 'START_PROBATION_SECONDS': 1.0}
        self.launch(constants=constants)
        root, project_id, copy = self.projects['killed']
        done = subprocess.run([sys.executable, *self.python_flags('-I'), '-c', KILLER, str(ORCHESTRATION_ROOT), str(self.state.root),
                               str(root), project_id, 'after_commit'], capture_output=True, text=True, timeout=60,
                              env={'PATH': os.defpath, 'TMPDIR': SHORT_TMP})
        self.assertEqual(-signal.SIGKILL, done.returncode, done.stderr)
        # The killer's hold is a bare test row no real service can settle (E2a removes it the same way); the
        # ledger keeps the killed service's `pending` wake, due at its hold's time.
        connection = sqlite3.connect(str(self.state.root / 'projects' / project_id / 'history.sqlite3'))
        with connection:
            connection.execute("DELETE FROM project_holds WHERE identity='orc_kill'")
        connection.close()
        self.assertEqual(('pending', 123_456), (self.wake('killed')['state'], self.wake('killed')['due_at_ms']))
        CollectorClient(self.state.socket, timeout=30).record_launch(root, str(copy), copy.name)
        wait_for(self, lambda: self.serving('killed'), 30,
                 lambda: f'the killed service was never started: {self.starts("killed")} {self.wake("killed")}')
        before = wait_for(self, lambda: (self.starts('broken') or {}).get('failures') == 1 and self.starts('broken'),
                          20, 'no failure counted')
        wait_for(self, lambda: self.starts('killed')['started_at_ms'] is not None
                 and self.starts('killed')['attempt'] is None and self.starts('killed')['probation_attempt'] is None,
                 20, lambda: f'the probation never ended: {self.starts("killed")}')
        self.stop_collector()  # first, so no probation watcher sees the kill below
        for pid in self.host_pids():
            os.kill(pid, signal.SIGKILL)  # its state is now unknown (exact, not serving)
        self.launch(constants=constants)
        wait_for(self, lambda: self.serving('killed'), 30,
                 lambda: f'the unknown project was not reconciled and started: {self.starts("killed")} '
                 f'{self.wake("killed")}')
        after = self.starts('broken')
        self.assertEqual((1, before['next_start_at_ms'], before['streak_first_ms']),
                         (after['failures'], after['next_start_at_ms'], after['streak_first_ms']))
        self.assertTrue(self.status('broken').startswith('recovery: backing off (1 failed: '))


class RecordRefusedTests(StarterBase):
    """Review round 2 (decision 243, HIGH 2): a spawned child is never lost. While the ledger refuses its pid record,
    the claim stays until the child is proven gone, through a clean stop and through the collector's loss."""

    TIMEOUT = 2.0

    def spawn_unrecorded(self):
        self.add('alpha')
        unserved = self.base / 'unserved'
        unserved.touch()  # the host runs but the starter does not see it serve: it stays a starting child
        self.launch(constants={'START_TIMEOUT_SECONDS': self.TIMEOUT, 'START_BACKOFF_FIRST_SECONDS': 60.0},
                    fail={'set_start_child': 10 ** 6}, unserved=str(unserved))
        spawned = wait_for(self, lambda: self.events('spawned'), 20, 'alpha was never spawned')
        wait_for(self, lambda: self.events('refused'), 10, lambda: f'the pid record was not refused: {self.events()[-6:]}')
        time.sleep(0.5)  # well past the pid record's first tries
        row = self.starts('alpha')
        self.assertIsNotNone(row['attempt'])
        self.assertIsNone(row['child_pid'])  # refused: the ledger does not know the child
        self.assertTrue(group_alive(spawned[0]['pid']))
        return spawned[0]['pid'], row['attempt'], unserved

    def assert_kept_until_gone(self, pid, attempt, seconds):
        """Until the claim `attempt` ends, the child's group may live; once it ended, the child is gone."""
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            alive = group_alive(pid)
            row = self.starts('alpha')
            if row['attempt'] != attempt:
                self.assertFalse(alive and group_alive(pid),
                                 f'the claim ended while its child still ran: {row} {self.events()[-6:]}')
                return row
            time.sleep(0.02)
        self.fail(f'the claim never ended: {self.starts("alpha")}')

    @requirements('E2c-10', why_not_scenario=SCENARIO)
    def test_E2c_10_a_clean_stop_never_releases_an_unrecorded_live_child_s_claim(self):
        pid, attempt, _unserved = self.spawn_unrecorded()
        self.stop_collector()
        row = self.starts('alpha')
        if row['attempt'] == attempt:
            return  # kept: a later collector reconciles it
        self.assertFalse(group_alive(pid), f'released while its child still runs: {row}')
        self.assertEqual([], self.host_pids())

    @requirements('E2c-10', why_not_scenario=SCENARIO)
    def test_E2c_10_after_the_collector_s_loss_an_unrecorded_child_keeps_its_claim_until_it_is_gone(self):
        pid, attempt, unserved = self.spawn_unrecorded()
        self.collector.kill()  # lost: no stop step runs
        self.collector.wait(10)
        self.collector = None
        self.assertTrue(group_alive(pid))
        self.assertEqual(attempt, self.starts('alpha')['attempt'])
        self.launch(constants={'START_TIMEOUT_SECONDS': self.TIMEOUT, 'START_BACKOFF_FIRST_SECONDS': 60.0},
                    unserved=str(unserved), store={'WORKER_RESULT_SWEEP_SECONDS': 1.0})
        row = self.assert_kept_until_gone(pid, attempt, 4 * self.TIMEOUT + 15)
        self.assertEqual(('failed', 'start_timeout'), (row['outcome'], row['reason']))


class OwnershipTests(StarterBase):
    """Review round 1, HIGH 2: a spawned child stays its start's until it ends; ledger refusals end no worker."""

    @requirements('E2c-10', why_not_scenario=SCENARIO)
    def test_E2c_10_a_child_whose_pid_record_is_refused_is_still_timed_killed_and_reaped(self):
        self.add('slow')
        self.launch(constants={'START_TIMEOUT_SECONDS': 0.02, 'START_BACKOFF_FIRST_SECONDS': 60.0},
                    fail={'set_start_child': 1000})
        row = wait_for(self, lambda: (self.starts('slow') or {}).get('outcome') == 'failed' and self.starts('slow'),
                       20, lambda: f'never failed: {self.starts("slow")} {self.events()[-6:]}')
        self.assertEqual('start_timeout', row['reason'])
        self.assertTrue(self.events('refused'))
        spawned = self.events('spawned')
        self.assertEqual(1, len(spawned), spawned)  # its slot was held: no second start beside it
        with self.assertRaises(ProcessLookupError):
            os.killpg(spawned[0]['pid'], 0)  # killed and reaped (a zombie would still answer)
        self.assertEqual([], self.host_pids())
        ended = self.events('end', 'slow')
        self.assertEqual(1, len(ended))

    @requirements('E2c-2', why_not_scenario=SCENARIO)
    def test_E2c_2_refused_ledger_steps_are_retried_and_no_worker_ends(self):
        names = ('alpha', 'bravo', 'charlie', 'delta')
        for name in names:
            self.add(name, record=False)
        self.launch(fail={'finish_start': 4, 'release_start': 4})
        for name in names:
            wait_for(self, lambda: (self.starts(name) or {}).get('outcome') == 'no_record'
                     and self.starts(name)['attempt'] is None, 20, lambda: f'{name}: {self.starts(name)}')
        self.assertGreaterEqual(len(self.events('refused')), 4)
        # Both workers still run: every project is looked at again after its recheck time.
        for name in names:
            wait_for(self, lambda: len(self.events('begin', name)) >= 2, 20,
                     lambda: f'{name} was never looked at again: {self.events()[-8:]}')


class TimeoutSlotTests(StarterBase):
    @requirements('E2c-2', 'E2c-10', why_not_scenario=SCENARIO)
    def test_E2c_2_a_surviving_child_s_slot_is_freed_only_once_it_is_killed_and_gone(self):
        """Review round 2 (decision 243, HIGH 3): never more than START_SLOTS live started children, also when a
        surviving stranded child reaches twice the start timeout."""
        for name in ('one', 'two', 'fresh'):
            self.add(name)
        survivors, exits = {}, {}
        for name in ('one', 'two'):
            survivors[name] = subprocess.Popen(['/bin/sleep', '60'], start_new_session=True)
            self.held.append(survivors[name])

            def reap(name=name):  # as the system reaps an orphan: a killed survivor leaves no zombie behind
                survivors[name].wait()
                exits[name] = time.monotonic()
            threading.Thread(target=reap, daemon=True).start()
        now = self.now_ms()
        with self.offline() as ledger:
            ledger.mark_wakes_due([(self.projects[name][1], str(self.root(name)), None, None)
                                   for name in ('one', 'two')], now_ms=now)
            claims = {item.project_id: item for item in ledger.claim_due_starts(now_ms=now, limit=64)}
            for name in ('one', 'two'):
                ledger.set_start_child(self.projects[name][1], claims[self.projects[name][1]].attempt,
                                       survivors[name].pid)
        self.launch(constants={'START_TIMEOUT_SECONDS': 1.0, 'START_BACKOFF_FIRST_SECONDS': 60.0},
                    store={'WORKER_RESULT_SWEEP_SECONDS': 1.0})
        begun = wait_for(self, lambda: self.events('begin', 'fresh'), 20, 'no start once the survivors timed out')
        for name in ('one', 'two'):
            self.assertIn(name, exits, f'{name} still ran when fresh began: a third live child')
            self.assertLessEqual(exits[name], begun[0]['t'])
            self.assertEqual(('failed', 'start_timeout'), (self.starts(name)['outcome'], self.starts(name)['reason']))
        wait_for(self, lambda: self.serving('fresh'), 30, 'fresh never served')


class SlotTests(StarterBase):
    @requirements('E2c-2', 'E2c-10', why_not_scenario=SCENARIO)
    def test_E2c_2_surviving_stranded_children_hold_their_slots(self):
        """Review round 1, HIGH 3: never more than START_SLOTS starts across a collector restart."""
        for name in ('one', 'two', 'fresh'):
            self.add(name)
        survivors = {}
        for name in ('one', 'two'):
            survivors[name] = subprocess.Popen(['/bin/sleep', '60'], start_new_session=True)
            self.held.append(survivors[name])
        now = self.now_ms()
        with self.offline() as ledger:
            ledger.mark_wakes_due([(self.projects[name][1], str(self.root(name)), None, None)
                                   for name in ('one', 'two')], now_ms=now)
            claims = {item.project_id: item for item in ledger.claim_due_starts(now_ms=now, limit=64)}
            self.assertEqual({self.projects['one'][1], self.projects['two'][1]}, set(claims))
            for name in ('one', 'two'):
                ledger.set_start_child(self.projects[name][1], claims[self.projects[name][1]].attempt,
                                       survivors[name].pid)
        self.launch(constants={'START_TIMEOUT_SECONDS': 30.0, 'START_BACKOFF_FIRST_SECONDS': 60.0},
                    store={'WORKER_RESULT_SWEEP_SECONDS': 0.2})
        time.sleep(1.0)
        self.assertEqual([], self.events('begin'))  # both slots are held by the surviving children
        self.assertEqual('recovery: starting', self.status('one'))
        survivors['one'].kill()
        survivors['one'].wait(5)
        wait_for(self, lambda: self.events('begin', 'fresh'), 10, 'no start once a slot was free')
        wait_for(self, lambda: self.serving('fresh'), 30, 'fresh never served')
        self.assertEqual(('failed', 'service_ended'), (self.starts('one')['outcome'], self.starts('one')['reason']))
        self.assertEqual('recovery: starting', self.status('two'))
        self.assertEqual(['fresh'], [self.name_of(row['project']) for row in self.events('begin')])


if __name__ == '__main__':
    unittest.main()
