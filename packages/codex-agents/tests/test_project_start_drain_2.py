"""Part 2 of the 0.8.76 split of test_project_start_drain.py by test class (decision 528; decisions 423/439/490 precedent): the 1000-project production-interval drain test (19 s alone) moved verbatim; the other classes stay in test_project_start_drain.py."""
from __future__ import annotations

from pathlib import Path
import sqlite3
import sys
import time
from codex_agents import host_commands, project_start
sys.path.insert(0, str(Path(__file__).resolve().parents[3] / 'scripts'))
from test_framework import requirements  # noqa: E402
from tests.test_project_start import (  # the shared scenario base and helpers, defined once
    SCENARIO, StarterBase, bulk_projects,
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
