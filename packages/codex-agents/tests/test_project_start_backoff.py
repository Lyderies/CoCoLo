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


from codex_agents import project_start
from codex_agents.collector_client import COLLECTOR_RUNTIME_DIGEST, CollectorClient
from codex_agents.learning_contracts import canonical_json
from codex_agents.service_transport import exchange_frame

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / 'scripts'))
from test_framework import requirements  # noqa: E402
from tests.test_project_start import (  # the shared scenario base and helpers, defined once
    SCENARIO, StarterBase, update_ledger, wait_for,
)


class BackoffTests(StarterBase):
    @requirements('E2c-4', 'S13d-4', why_not_scenario=SCENARIO)
    def test_E2c_4_a_crash_loop_parks_and_only_the_owner_unparks(self):
        self.add('broken')
        self.break_store('broken')
        clock = self.base / 'starter-clock'
        def advance(now):
            staged = clock.with_suffix('.new')
            staged.write_text(str(now))
            staged.replace(clock)  # child threads never read a partial clock
        advance(self.now_ms())
        self.launch(constants={'START_BACKOFF_FIRST_SECONDS': 0.3, 'START_BACKOFF_MAX_SECONDS': 0.6,
                               'START_PARK_AFTER_SECONDS': 1.5}, clock=str(clock))
        # The collector marks the stopped project due on its own real clock once it is up; the policy clock
        # starts there (no earlier frozen time can ever reach that due mark).
        due = wait_for(self, lambda: (self.wake('broken') or {}).get('due_at_ms'), 30, 'never marked due')
        advance(max(int(clock.read_text()), due))
        rows = []
        while not rows or rows[-1]['parked_reason'] is None:
            previous = len(rows)
            row = wait_for(self, lambda: (self.starts('broken') or {}).get('failures', 0) > previous
                           and self.starts('broken'), 30, 'failure was not recorded')
            self.assertEqual(previous + 1, row['failures'])
            rows.append(row)
            if row['next_start_at_ms'] is not None:
                # S13d fix: one tick before the retry deadline the starter must NOT claim or attempt (a starter
                # that retries early, or hands the ledger a future timestamp, is caught here); at the deadline it does.
                early = row['next_start_at_ms'] - 1
                seen, began = len(self.events('claim')), len(self.events('begin', 'broken'))
                advance(early)
                wait_for(self, lambda: any(event['now_ms'] >= early for event in self.events('claim')[seen:]), 30,
                         'no claim pass one tick before the retry deadline')
                self.assertEqual([], [event for event in self.events('claim')[seen:] if event['claimed']],
                                 'a project was claimed before its retry deadline')
                self.assertEqual(began, len(self.events('begin', 'broken')), 'a start began before its retry deadline')
                self.assertEqual(previous + 1, self.starts('broken')['failures'])
                advance(row['next_start_at_ms'])
        line = wait_for(self, lambda: (self.status('broken') or '').startswith('recovery failed: ')
                        and self.status('broken'), 30, f'never parked: {self.status("broken")}')
        row = self.starts('broken')
        self.assertEqual(f'recovery failed: {row["parked_reason"]}; stopped trying after an hour of failed starts: '
                         + self.command('broken'), line)
        self.assertGreaterEqual(row['failures'], 3)
        waits = [row['next_start_at_ms'] - row['outcome_at_ms'] for row in rows[:-1]]
        self.assertGreater(waits[1], waits[0])  # the backoff grows (exact waits: LedgerStartTests)
        self.assertEqual([300, 600, 600], waits)
        attempts = len(self.events('begin', 'broken'))
        # The project reports again: still parked.
        accepted = self.publish('broken', {'epoch': None, 'seq': 1, 'state': 'pending', 'next_due_at_ms': None})
        self.publish('broken', {'epoch': accepted['epoch'], 'seq': 2, 'state': 'exact',
                                'next_due_at_ms': self.now_ms() - 1})
        later = rows[-1]['outcome_at_ms'] + 20_000
        advance(later)
        wait_for(self, lambda: any(event['now_ms'] == later and event['claimed'] == 0
                                  for event in self.events('claim')), 30, 'no post-publication claim pass')
        self.assertEqual(attempts, len(self.events('begin', 'broken')))
        self.assertTrue(self.status('broken').startswith('recovery failed: '))
        # The owner's start command unparks it (and its streak starts afresh).
        parked = self.starts('broken')
        advance(later + 1)
        self.cli('learning-start-project-service', 'broken')
        advance(max(later + 1, self.now_ms()))  # owner's real-time due mark has now committed
        wait_for(self, lambda: len(self.events('begin', 'broken')) > attempts, 20, 'never tried again')
        # A fresh streak; the policy clock stays fixed until this assertion.
        fresh = self.starts('broken')['streak_first_ms']
        self.assertTrue(fresh is None or fresh > parked['outcome_at_ms'], (parked, self.starts('broken')))

    @requirements('E2c-4', why_not_scenario=SCENARIO)
    def test_E2c_4_an_early_exit_counts_failed_and_a_lasting_start_ends_the_streak(self):
        self.add('alpha')
        self.break_store('alpha')
        self.launch(constants={'START_BACKOFF_FIRST_SECONDS': 0.3, 'START_BACKOFF_MAX_SECONDS': 0.6,
                               'START_PROBATION_SECONDS': 4.0}, store={'WORKER_RESULT_SWEEP_SECONDS': 1.0})
        wait_for(self, lambda: (self.starts('alpha') or {}).get('failures', 0) >= 2, 20, 'no failures counted')
        self.mend_store('alpha')
        wait_for(self, lambda: self.serving('alpha'), 30, 'the mended project never served')
        failures = self.starts('alpha')['failures']
        for pid in self.host_pids():
            os.kill(pid, signal.SIGKILL)  # ended within its probation
        wait_for(self, lambda: self.starts('alpha')['failures'] == failures + 1, 20,
                 f'early exit not counted: {self.starts("alpha")}')
        wait_for(self, lambda: self.serving('alpha'), 30, 'not started again after the early exit')
        row = wait_for(self, lambda: self.starts('alpha')['failures'] == 0 and self.starts('alpha'), 20,
                       f'streak never ended: {self.starts("alpha")}')
        self.assertIsNone(row['streak_first_ms'])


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


class OwnerCommandTests(StarterBase):
    @requirements('E2c-4', why_not_scenario=SCENARIO)
    def test_E2c_4_the_owner_start_command_unparks_with_the_collector_down(self):
        """Review round 1, MED 1: the compatible collector first, then the owner-signed unpark, then the start."""
        self.add('broken')
        self.break_store('broken')
        project_id = self.projects['broken'][1]
        with self.offline() as ledger:  # parked by the ledger's own rule while no collector runs
            now = self.now_ms() - 2 * 3_600_000
            ledger.mark_wakes_due([(project_id, str(self.root('broken')), None, None)], now_ms=now)
            while True:
                claims = ledger.claim_due_starts(now_ms=now, limit=64)
                self.assertEqual([project_id], [item.project_id for item in claims])
                row = ledger.finish_start(project_id, claims[0].attempt, outcome='failed', reason='history_unavailable',
                                          now_ms=now, **project_start.start_policy())
                if row['parked_reason'] is not None:
                    break
                now = row['next_start_at_ms']
        parked_failures = row['failures']
        self.addCleanup(self.stop_cli_collector)
        with self.assertRaises(Exception):
            CollectorClient(self.state.socket, timeout=2).health()  # the collector is down
        self.cli('learning-start-project-service', 'broken')
        row = self.starts('broken')
        self.assertIsNone(row['parked_reason'], row)
        self.assertLess(row['failures'], parked_failures, row)  # its streak ended; any failure since is a new one

    def stop_cli_collector(self):
        """The collector the CLI started (not this test's launcher): its own drained stop, then wait for it."""
        for extra in ({'runtime_digest': COLLECTOR_RUNTIME_DIGEST}, {}):
            try:
                exchange_frame(self.state.socket, canonical_json({'protocol': 1, 'op': 'shutdown_if_drained', **extra}),
                               timeout=3.0, request_limit=4096, response_limit=16_384)
            except Exception:
                pass
        end = time.monotonic() + 15
        while self.state.socket.exists() and time.monotonic() < end:
            time.sleep(0.1)


if __name__ == '__main__':
    unittest.main()
