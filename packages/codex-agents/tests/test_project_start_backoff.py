"""RS-E E2c, part backoff (0.8.75 split of test_project_start by test class, decision 423/439 precedent;
tests moved verbatim): the crash-loop backoff and park, probations and their deadline, the owner start command.

The scenario set-up (real collector and project hosts from protected runtime copies, the launcher seam) is
described in test_project_start.py, whose StarterBase and helpers these tests use.
"""
from __future__ import annotations

import os
from pathlib import Path
import signal
import sys
import time
import unittest


from codex_agents.collector_client import CollectorClient

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / 'scripts'))
from test_framework import requirements  # noqa: E402
from tests.test_project_start import (  # the shared scenario base and helpers, defined once
    SCENARIO, StarterBase, update_ledger, wait_for,
)


class ProbationTests(StarterBase):
    """Review round 1, HIGH 4: a started host's probation is kept with its attempt and child."""

    @requirements('E2c-4', why_not_scenario=SCENARIO)
    def test_E2c_4_a_serving_recheck_never_replaces_an_active_probation(self):
        self.add('alpha')
        self.launch(constants={'START_PROBATION_SECONDS': 30.0, 'START_BACKOFF_FIRST_SECONDS': 60.0})
        wait_for(self, lambda: (self.starts('alpha') or {}).get('outcome') == 'started'
                 and self.starts('alpha')['attempt'] is None, 30, lambda: f'never started: {self.starts("alpha")}')
        # The project falls due again while its host serves (a hold of its falls due): a serving recheck.
        update_ledger(self, 'UPDATE project_wake SET due_at_ms=? WHERE project_id=?',
                      (self.now_ms() - 1_000, self.projects['alpha'][1]))
        time.sleep(0.75)
        self.assertEqual('started', self.starts('alpha')['outcome'])
        self.assertTrue(self.status('alpha').startswith('recovery: started '), self.status('alpha'))
        for pid in self.host_pids('alpha'):
            os.kill(pid, signal.SIGKILL)  # it ends within its probation
        row = wait_for(self, lambda: self.starts('alpha')['failures'] == 1 and self.starts('alpha'), 20,
                       lambda: f'the early end was not counted: {self.starts("alpha")}')
        self.assertEqual('service_ended_early', row['reason'])

    @requirements('E2c-4', 'E2c-10', why_not_scenario=SCENARIO)
    def test_E2c_4_a_probation_is_kept_across_a_collector_restart(self):
        self.add('lasts')
        root, _project_id, copy = self.add('dies', record=False)
        # S13G-3: the policy clock is driven by the test (was: a 10 s probation and real waits of 6 s and 4.5 s).
        # The same order: 'dies' starts 36 of 60 probation seconds after 'lasts'; the restart comes after the end of
        # 'lasts' probation (+0.5 s) and more than 2 s before the end of 'dies' probation.
        constants = {'START_PROBATION_SECONDS': 60.0, 'START_BACKOFF_FIRST_SECONDS': 60.0}
        clock = self.start_clock()
        self.launch(constants=constants, clock=clock)
        self.sync_clock_to_due('lasts')

        def started(name):
            row = self.starts(name) or {}
            return row.get('outcome') == 'started' and row.get('attempt') is None and row

        lasts = wait_for(self, lambda: started('lasts'), 30, lambda: f'never started: {self.starts("lasts")}')
        self.assertIsNotNone(lasts['probation_pid'])
        self.advance(max(self.clock_ms(), lasts['started_at_ms'] + 36_000))
        CollectorClient(self.state.socket, timeout=30).record_launch(root, str(copy), copy.name)
        # A claim of 'dies' before its record was written backs off one RECHECK on the policy clock; step past it.
        self.advance(self.clock_ms() + 1_000)
        dies = wait_for(self, lambda: started('dies'), 30, lambda: f'never started: {self.starts("dies")}')
        self.stop_collector()  # both hosts are within their probation and keep serving
        for pid in self.host_pids('dies'):
            os.kill(pid, signal.SIGKILL)  # ended while no collector watched it
        # 'lasts' had a failure streak before this start; its probation ends while no collector runs.
        update_ledger(self, 'UPDATE project_starts SET failures=2,streak_first_ms=? WHERE project_id=?',
                      (self.clock_ms() - 60_000, self.projects['lasts'][1]))
        self.advance(lasts['probation_until_ms'] + 500)
        self.assertLess(self.clock_ms(), dies['probation_until_ms'] - 2_000)
        self.launch(constants=constants, clock=clock)
        row = wait_for(self, lambda: self.starts('dies')['failures'] == 1 and self.starts('dies'), 20,
                       lambda: f'the early end was not counted after the restart: {self.starts("dies")}')
        self.assertEqual('service_ended_early', row['reason'])
        row = wait_for(self, lambda: self.starts('lasts')['failures'] == 0 and self.starts('lasts'), 20,
                       lambda: f'the served-out probation did not end the streak: {self.starts("lasts")}')
        self.assertEqual((None, None), (row['streak_first_ms'], row['probation_attempt']))
        self.assertTrue(self.serving('lasts'))


class ProbationDeadlineTests(StarterBase):
    @requirements('E2c-4', 'E2c-10', why_not_scenario=SCENARIO)
    def test_E2c_4_a_host_that_died_early_is_failed_when_the_restart_comes_after_its_deadline(self):
        """Review round 2 (decision 243, HIGH 4): survival needs the host alive at or after its probation's end."""
        self.add('dies')
        # S13G-3: the probation is measured on the starter's policy clock, which the test moves past the deadline
        # (was: 3 s probation and a real wait of its remainder plus 1 s). A long probation keeps the first collector's
        # own monotonic watch from ending it before the test stops that collector.
        constants = {'START_PROBATION_SECONDS': 60.0, 'START_BACKOFF_FIRST_SECONDS': 60.0}
        clock = self.start_clock()
        self.launch(constants=constants, clock=clock)
        self.sync_clock_to_due('dies')
        row = wait_for(self, lambda: (self.starts('dies') or {}).get('outcome') == 'started'
                       and self.starts('dies')['attempt'] is None and self.starts('dies'), 30,
                       lambda: f'never started: {self.starts("dies")}')
        self.assertIsNotNone(row['probation_pid'])
        self.stop_collector()  # within its probation
        for pid in self.host_pids('dies'):
            os.kill(pid, signal.SIGKILL)  # it ends early, while no collector watches it
        wait_for(self, lambda: not self.host_pids('dies'), 10, 'the host did not end')
        self.advance(row['probation_until_ms'] + 1_000)
        self.launch(constants=constants, clock=clock)  # after its probation's deadline
        after = wait_for(self, lambda: self.starts('dies')['probation_attempt'] is None and self.starts('dies'), 20,
                         lambda: f'the kept probation was never reconciled: {self.starts("dies")}')
        self.assertEqual((1, 'service_ended_early'), (after['failures'], after['reason']))


if __name__ == '__main__':
    unittest.main()
