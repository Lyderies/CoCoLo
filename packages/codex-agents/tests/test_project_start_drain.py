"""RS-E E2c, part drain (0.8.75 split of test_project_start by test class, decision 423/439 precedent;
tests moved verbatim): drain budgets at production intervals, claim batches, fairness, other runtime versions.

The scenario set-up (real collector and project hosts from protected runtime copies, the launcher seam) is
described in test_project_start.py, whose StarterBase and helpers these tests use.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import threading
import time
import unittest
from unittest import mock

from tests import test_learning_store as store_tests
from tests.support import ORCHESTRATION_ROOT, SHORT_TMP
from tests.test_host_commands import install_package

from codex_agents import host_commands, learning_store, project_start
from codex_agents.collector_client import CollectorClient
from codex_agents.learning_store import (
    authorize_collector_runtime,
)

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / 'scripts'))
from test_framework import requirements  # noqa: E402
from tests.test_project_start import (  # the shared scenario base and helpers, defined once
    SCENARIO, StarterBase, bulk_projects, wait_for,
)


class ProductionIntervalTests(StarterBase):
    """E2c-1/E2c-3 with the product's own intervals (review round 1, HIGH 1 and MED 2)."""
    CONSTANTS = {}

    @requirements('E2c-3', 'E2c-1', why_not_scenario=SCENARIO)
    def test_E2c_3_1000_due_projects_with_launch_records_drain_within_60_seconds(self):
        served = [f'real{index}' for index in range(4)]
        for name in served:
            self.add(name)
        changed = [f'changed{index}' for index in range(6)]
        for name in changed:  # full verification, refused at its last step: the project's runtime changed
            root, _id, _copy = self.add(name)
            installed = root / '.codex' / 'orchestration' / 'codex_agents' / '__init__.py'
            installed.write_bytes(installed.read_bytes() + b'\n# changed\n')

        def missing_copy(root):  # a launch record whose copy is gone (removed since setup)
            digest = format(abs(hash(root)), 'x').rjust(64, '0')[:64]
            return (str(self.home / '.codex' / host_commands.RUNTIME_CONTAINER
                        / host_commands.project_digest(Path(root)) / digest), digest)
        with self.offline() as ledger:
            bulk_projects(ledger, self.projects['real0'][1], 1_000 - len(served) - len(changed), due_ms=1,
                          prefix='d', copy_for=missing_copy)
        self.launch()
        ready = time.monotonic()
        end = ready + 60.0
        query = ('SELECT COUNT(*) FROM projects p LEFT JOIN project_starts s ON s.project_id=p.project_id '
                 'WHERE s.project_id IS NULL OR s.attempt IS NOT NULL OR s.outcome IS NULL')
        while True:
            connection = sqlite3.connect(self.state.database.as_uri() + '?mode=ro', uri=True, timeout=5)
            try:
                left = connection.execute(query).fetchone()[0]
            finally:
                connection.close()
            if left == 0 or time.monotonic() > end:
                break
            time.sleep(0.25)
        drained = time.monotonic() - ready
        self.assertEqual(0, left, f'{left} of 1000 projects not drained in {drained:.1f} s')
        self.assertLess(drained, 60.0)
        for name in served:
            self.assertEqual('started', self.starts(name)['outcome'], name)
            self.assertTrue(self.serving(name), name)
        for name in changed:
            self.assertEqual('install_changed', self.starts(name)['outcome'], name)
        self.assertEqual(4, len(self.events('spawned')))
        holds = [row['seconds'] for row in self.events('claim')]
        self.assertTrue(holds)
        self.assertLess(max(holds), 0.750, holds)
        first = min(row['t'] for row in self.events('begin'))
        # E2c-1 at production intervals: within one STARTER_CHECK_SECONDS (one tick of slack, as T1).
        self.assertLessEqual(first - ready, project_start.STARTER_CHECK_SECONDS + project_start.STARTER_TICK_SECONDS)
        print(f'\nE2c-3 production drain: {drained:.1f} s, {len(holds)} claims, longest {max(holds) * 1000:.1f} ms',
              file=sys.stderr)


class BudgetTests(unittest.TestCase):
    """E2c-3 on a real ledger and a real in-process collector (decision 150's budgets)."""

    def setUp(self):
        self.fixture = store_tests.LearningStoreTests(methodName='runTest')
        with mock.patch.object(store_tests, 'TEMP_ROOT', SHORT_TMP):
            self.fixture.setUp()
        self.addCleanup(self.fixture.tearDown)
        self.ledger = self.fixture.ledger

    def bulk_projects(self, count, *, due_ms, prefix):
        """`count` active projects (as registration writes them) with wake rows due at `due_ms` (None: settled)."""
        bulk_projects(self.ledger, self.fixture.project_a_id, count, due_ms=due_ms, prefix=prefix)

    def timed_claims(self, now_ms):
        durations, claimed = [], 0
        while True:
            began = time.perf_counter()
            batch = self.ledger.claim_due_starts(now_ms=now_ms, limit=64)
            durations.append(time.perf_counter() - began)
            if not batch:
                return durations, claimed
            claimed += len(batch)
            self.assertLessEqual(len(batch), 64)

    @requirements('E2c-10', why_not_scenario='The stranded-claim pass on a real ledger; no process boundary.')
    def test_E2c_10_the_stranded_pass_reaches_every_claim_past_one_page(self):
        import types
        self.bulk_projects(70, due_ms=1, prefix='s')
        claimed = self.ledger.claim_due_starts(now_ms=10, limit=64) + self.ledger.claim_due_starts(now_ms=10, limit=64)
        self.assertEqual(70, len(claimed))  # a dead collector's claims, none with a child
        server = types.SimpleNamespace(ledger=self.ledger, state=self.fixture.state, _sweeps_stop=threading.Event())
        project_start.ProjectStarter(server)._reconcile_stranded()
        self.assertEqual([], self.ledger.outstanding_starts(limit=64))

    @requirements('E2c-4', why_not_scenario='The kept-probation pass on a real ledger; no process boundary.')
    def test_E2c_4_the_probation_pass_reaches_every_probation_past_one_page(self):
        import types
        self.bulk_projects(70, due_ms=1, prefix='p')
        claimed = self.ledger.claim_due_starts(now_ms=10, limit=64) + self.ledger.claim_due_starts(now_ms=10, limit=64)
        self.assertEqual(70, len(claimed))
        for claim in claimed:  # a dead collector's started hosts, each within its probation
            self.ledger.finish_start(claim.project_id, claim.attempt, outcome='started', reason=None, now_ms=10,
                                     child_pid=2, **project_start.start_policy())
        server = types.SimpleNamespace(ledger=self.ledger, state=self.fixture.state, _sweeps_stop=threading.Event())
        starter = project_start.ProjectStarter(server)
        starter._reconcile_probations()
        self.assertEqual({claim.project_id for claim in claimed}, set(starter._foreign))
        self.assertEqual([], self.ledger.claim_due_starts(now_ms=20, limit=64))  # none claimed within probation

    @requirements('E2c-3', 'S13d-4', why_not_scenario='Lock and batch budgets measured on a real ledger.')
    def test_E2c_3_claim_batches_are_short_indexed_and_flat_at_100000_settled_rows(self):
        self.bulk_projects(1_000, due_ms=1, prefix='d')
        plan = ' '.join(str(row[-1]) for row in self.ledger._connection.execute(
            'EXPLAIN QUERY PLAN ' + learning_store.START_CLAIM_SQL, (10, 10, 64)))
        self.assertIn('project_wake_due', plan)
        durations, claimed = self.timed_claims(10)
        self.assertEqual(1_000, claimed)
        self.assertLess(max(durations), 0.050, durations)
        self.bulk_projects(100_000, due_ms=None, prefix='t')
        with self.ledger._lock:
            self.ledger._connection.execute('UPDATE project_starts SET attempt=NULL,claimed_at_ms=NULL')
        settled, claimed = self.timed_claims(10)
        self.assertEqual(1_000, claimed)
        self.assertLess(max(settled), 0.050, settled)
        self.assertLess(sum(settled), 3 * sum(durations) + 0.050)

    @requirements('E2c-3', why_not_scenario='A real collector (in process, its own starter thread) over a real ledger.')
    def test_E2c_3_a_collector_drains_1000_due_projects_within_60_seconds_and_starts_no_later(self):
        self.bulk_projects(1_000, due_ms=1, prefix='d')
        holds = []
        real = self.ledger.claim_due_starts

        def claim(**options):
            began = time.perf_counter()
            try:
                return real(**options)
            finally:
                holds.append(time.perf_counter() - began)
        timings = {}
        for label in ('settled', 'due'):
            if label == 'due':
                with self.ledger._lock:
                    self.ledger._connection.execute('UPDATE project_wake SET due_at_ms=1')
            else:
                with self.ledger._lock:
                    self.ledger._connection.execute("UPDATE project_wake SET due_at_ms=NULL,state='clean_stop',"
                                                    "epoch=1,seq=1,allocated_epoch=1")
            server = learning_store.CollectorServer(self.ledger, client_capabilities=self.fixture.clients)
            # Review round 1 (HIGH 1, MED 2): the product's own intervals, unchanged.
            with mock.patch.object(self.ledger, 'claim_due_starts', side_effect=claim):
                began = time.perf_counter()
                server.start()
                timings[label] = time.perf_counter() - began
                try:
                    if label == 'due':
                        end = time.monotonic() + 60
                        while time.monotonic() < end:
                            with self.ledger._lock:
                                left = self.ledger._connection.execute(
                                    'SELECT COUNT(*) FROM project_wake w LEFT JOIN project_starts s '
                                    'ON s.project_id=w.project_id WHERE w.due_at_ms IS NOT NULL '
                                    'AND (s.project_id IS NULL OR s.attempt IS NOT NULL)').fetchone()[0]
                            if left == 0:
                                break
                            time.sleep(0.1)
                        self.assertEqual(0, left)
                finally:
                    server.stop()
        self.assertLess(timings['due'], timings['settled'] + 0.200, timings)
        self.assertTrue(holds)
        self.assertLess(max(holds), 0.750)


class FairnessTests(unittest.TestCase):
    """E2c-2 round robin on a real ledger with the real starter's claim step (review round 1, HIGH 1)."""

    def setUp(self):
        self.fixture = store_tests.LearningStoreTests(methodName='runTest')
        with mock.patch.object(store_tests, 'TEMP_ROOT', SHORT_TMP):
            self.fixture.setUp()
        self.addCleanup(self.fixture.tearDown)
        self.ledger = self.fixture.ledger
        import types
        self.server = types.SimpleNamespace(ledger=self.ledger, state=self.fixture.state,
                                            _sweeps_stop=threading.Event(), sweep_error=None)

    @requirements('E2c-2', why_not_scenario='The claim order on a real ledger; no process boundary.')
    def test_E2c_2_a_retry_never_goes_ahead_of_a_project_not_yet_tried(self):
        bulk_projects(self.ledger, self.fixture.project_a_id, 200, due_ms=1, prefix='f')
        starter = project_start.ProjectStarter(self.server)
        policy = {**project_start.start_policy(), 'backoff_first_ms': 1, 'backoff_max_ms': 1}
        order = []
        for _ in range(12):
            starter._claim()
            while starter._queue:
                claim = starter._queue.popleft()
                starter._queued.discard(claim.project_id)
                order.append(claim.project_id)
                self.ledger.finish_start(claim.project_id, claim.attempt, outcome='failed', reason='service_ended',
                                         now_ms=time.time_ns() // 1_000_000, **policy)  # due again at once
            time.sleep(0.002)
        due = {row[0] for row in self.ledger._connection.execute(
            'SELECT project_id FROM project_wake WHERE due_at_ms IS NOT NULL')}
        self.assertGreaterEqual(len(order), len(due))
        self.assertEqual(due, set(order[:len(due)]))  # every due project once before any is tried again

    @requirements('E2c-2', why_not_scenario='The starter past its queue and slot limits on a real ledger.')
    def test_E2c_2_past_the_queue_and_slot_limits_every_due_project_is_still_started(self):
        bulk_projects(self.ledger, self.fixture.project_a_id, 200, due_ms=1, prefix='q')
        server = learning_store.CollectorServer(self.ledger, client_capabilities=self.fixture.clients)
        with mock.patch.object(project_start, 'START_QUEUE_LIMIT', 16):
            server.start()
            try:
                end = time.monotonic() + 30
                while time.monotonic() < end:
                    with self.ledger._lock:
                        left = self.ledger._connection.execute(
                            "SELECT COUNT(*) FROM project_wake w LEFT JOIN project_starts s "
                            "ON s.project_id=w.project_id WHERE w.due_at_ms IS NOT NULL "
                            "AND (s.project_id IS NULL OR s.attempt IS NOT NULL OR s.outcome IS NULL)").fetchone()[0]
                    if left == 0:
                        break
                    time.sleep(0.05)
                starter = server._starter
            finally:
                server.stop()
        self.assertEqual(0, left)  # 200 projects through a queue of 16 and 2 slots
        self.assertLessEqual(starter.most_queued, 16)
        self.assertLessEqual(starter.most_busy, project_start.START_SLOTS)
        self.assertEqual(200, self.ledger._connection.execute(
            "SELECT COUNT(*) FROM project_starts WHERE outcome='no_record' AND project_id LIKE 'prj_q%'").fetchone()[0])


class OtherVersionTests(StarterBase):
    def older_runtime(self, version='0.8.1'):
        """This package installed as an earlier release would be: a lower manifest version and one runtime file
        different, so its runtime version and digest are another runtime's."""
        import hashlib
        old = install_package(self.base / 'older').resolve()
        orchestration = old / '.codex' / 'orchestration'
        target = orchestration / 'codex_agents' / '__init__.py'
        target.write_bytes(target.read_bytes() + b'\n# an earlier build\n')
        manifest_path = orchestration / 'install-manifest.json'
        manifest = json.loads(manifest_path.read_text())
        manifest['version'] = version
        manifest['files']['.codex/orchestration/codex_agents/__init__.py'] = hashlib.sha256(
            target.read_bytes()).hexdigest()
        manifest_path.write_text(json.dumps(manifest, indent=2))
        return orchestration

    @requirements('E2c-7', why_not_scenario=SCENARIO)
    def test_E2c_7_a_real_host_of_an_earlier_runtime_is_not_replaced(self):
        """Review round 1, MED 2: the competing host is a real project host process of another runtime."""
        from codex_agents.project_host_client import other_version_host
        # S5 final fix: the account ledger originates under the earlier runtime, as it does before a
        # real update. `self.add` would first open it with this build, whose runtime floor an earlier
        # runtime may never pass (B4t E4); deleting that ledger afterwards leaves the state's
        # "initialized" marker, which every build rightly refuses. So the earlier runtime makes the
        # first owner open and registers the project; this build's copy is installed beside it, as
        # `self.add(record=False)` installs it, and no published floor is lowered.
        root = install_package(self.base / 'alpha').resolve()
        (root / '.git').mkdir()
        older = self.older_runtime()
        self.assertEqual(0, self.state.database.stat().st_size)  # bootstrap pending: no owner opened it yet
        made = subprocess.run([sys.executable, '-I', '-B', '-c',
            'import sys, json; from pathlib import Path; sys.path.insert(0,sys.argv[1]); '
            'from codex_agents.learning_store import LearningLedger,LearningState; '
            'owner=LearningLedger(LearningState(Path(sys.argv[2]))); '
            'print(json.dumps(owner.register_project(Path(sys.argv[3])))); owner.close()',
            str(older), str(self.state.root), str(root)], env={'PATH':os.defpath,'TMPDIR':SHORT_TMP},
            capture_output=True, text=True, timeout=30)
        self.assertEqual(0, made.returncode, made.stderr)
        copy = self.install_copy(root)
        self.projects['alpha'] = (root, json.loads(made.stdout), copy)
        # The earlier runtime was the authorized one when its service started (as before an update).
        self.state.collector_authorization.unlink()
        done = subprocess.run(  # authorized by that runtime's own code, as its registration did
            [sys.executable, '-I', '-B', '-c', 'import sys; sys.path.insert(0, sys.argv[1]); from pathlib import Path; '
             'from codex_agents.learning_store import LearningState, authorize_collector_runtime; '
             'authorize_collector_runtime(LearningState(Path(sys.argv[2]), create=False), Path(sys.argv[1]) / "cli.py")',
             str(older), str(self.state.root)], env={'PATH': os.defpath, 'TMPDIR': SHORT_TMP},
            capture_output=True, text=True, timeout=60)
        self.assertEqual(0, done.returncode, done.stderr[-2000:])
        self.launch(orchestration=older)
        host = subprocess.Popen(
            [sys.executable, '-I', '-B', str(older / 'project_host.py'), '--state-root', str(self.state.root),
             '--project-root', str(root)], env={'PATH': os.defpath, 'TMPDIR': SHORT_TMP},
            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
        self.held.append(host)
        wait_for(self, lambda: other_version_host(self.state.root, root) is not None, 30,
                 lambda: f'the earlier runtime\'s host never served (exit {host.poll()})')
        self.stop_collector()
        # The update: this runtime is authorized and its collector runs; setup records the launch.
        authorize_collector_runtime(self.state, ORCHESTRATION_ROOT / 'cli.py')
        started = self.launch()['started_at_ms']
        CollectorClient(self.state.socket, timeout=30).record_launch(root, str(copy), copy.name)
        # S5 final fix: the launch record names this project's protected copy, whose install binding
        # names its clone (this fixture's `install_copy` binds the project itself as the clone). So the
        # B4m command is the local one, not the "record unavailable" guidance (B4t D2.8 RS-5 line).
        expected = ('recovery: needs update hand-over: Another CoCoLo version (number unavailable) holds the '
                    'project service. In a plain terminal, run:\n'
                    f'cd {root} && ./setup.sh {root}\n'
                    'Then choose Configure, then "Update the install and walk through every step".')
        wait_for(self, lambda: self.status('alpha') == expected, 20, lambda: f'status: {self.status("alpha")}')
        time.sleep(0.75)  # rechecked, still not replaced
        self.assertIsNone(host.poll())  # the earlier runtime's host still serves
        self.assertIsNotNone(other_version_host(self.state.root, root))
        self.assertEqual([], self.events('spawned'))
        self.assertIsNone(self.collector.poll())
        self.assertEqual(started, CollectorClient(self.state.socket, timeout=2).health()['started_at_ms'])  # no stop


if __name__ == '__main__':
    unittest.main()
