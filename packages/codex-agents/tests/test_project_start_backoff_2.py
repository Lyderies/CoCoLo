"""Part 2 of the 0.8.76 split of test_project_start_backoff.py by test (decision 528; decisions 423/439/490 precedent): the tests moved here run exactly once, verbatim; helpers and the other tests stay in test_project_start_backoff.py."""
from __future__ import annotations

import contextlib
import os
from pathlib import Path
import signal
import subprocess
import sys
import time
from codex_agents import project_start
from codex_agents.collector_client import COLLECTOR_RUNTIME_DIGEST, CollectorClient
from codex_agents.learning_contracts import canonical_json
from codex_agents.service_transport import exchange_frame
sys.path.insert(0, str(Path(__file__).resolve().parents[3] / 'scripts'))
from test_framework import requirements  # noqa: E402
from tests.test_project_start import (  # the shared scenario base and helpers, defined once
    SCENARIO, StarterBase, wait_for,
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


class OwnerCommandTests(StarterBase):
    def setUp(self):
        super().setUp()
        from tests.helper_pins import pin_helper_processes
        pin_helper_processes(self)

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
        # The socket is gone before the process is: wait for the process itself, so nothing still writes into the state
        # folder when the test's temporary directory is removed (CI run 4: 'Directory not empty'). Ended by force after 15 s more.
        pattern = 'collector_host.py --state-root ' + str(self.state.root)
        for stage in (None, signal.SIGKILL):
            end = time.monotonic() + 15
            while time.monotonic() < end:
                listed = subprocess.run(['pgrep', '-f', pattern], stdout=subprocess.PIPE, text=True, check=False).stdout.split()
                if not listed:
                    return
                if stage is not None:
                    for pid in listed:
                        with contextlib.suppress(ProcessLookupError):
                            os.kill(int(pid), stage)
                time.sleep(0.1)
