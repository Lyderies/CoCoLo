"""RS-E E2c, part stranded (0.8.75 split of test_project_start by test class, decision 423/439 precedent; (part b)

Part of the 0.8.75 split of test_project_start_stranded.py by test (decision 490; decisions 423/439 precedent). Shared helpers stay in test_project_start_stranded.py; this module runs only the tests defined here.
"""
from __future__ import annotations

import os
from pathlib import Path
import subprocess
import sys
import time
import unittest



sys.path.insert(0, str(Path(__file__).resolve().parents[3] / 'scripts'))
from test_framework import requirements  # noqa: E402
from tests.test_project_start import (  # the shared scenario base and helpers, defined once
    SCENARIO, StarterBase, group_alive, wait_for,
)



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
        # H-110-1: the host's own startup talks to the collector; a collector lost during it ends the host
        # (runtime_unauthorized), and a child that is gone is rightly released. The loss comes once the host serves.
        wait_for(self, lambda: self.serving('alpha'), 20,
                 lambda: f'the host never served: {self.starts("alpha")} {self.events()[-6:]}')
        self.collector.kill()  # lost: no stop step runs
        self.collector.wait(10)
        self.collector = None
        self.assertTrue(group_alive(pid))
        self.assertEqual(attempt, self.starts('alpha')['attempt'])
        self.launch(constants={'START_TIMEOUT_SECONDS': self.TIMEOUT, 'START_BACKOFF_FIRST_SECONDS': 60.0},
                    unserved=str(unserved), store={'WORKER_RESULT_SWEEP_SECONDS': 1.0})
        row = self.assert_kept_until_gone(pid, attempt, 4 * self.TIMEOUT + 15)
        self.assertEqual(('failed', 'start_timeout'), (row['outcome'], row['reason']),
                         f'{row} {self.events()[-8:]}')  # D1745C: CI evidence for a released-then-restarted claim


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


if __name__ == "__main__":
    unittest.main()
