"""S36b goal records: the log roll and failure-class bounds, moved verbatim from tests/test_s36b_goal_records.py
(decision 683: that module ran past its component budget in two full runs; no test or assertion changed)."""
import importlib
from pathlib import Path
import tempfile
import unittest

import tests.support  # noqa: F401
from test_framework import requirements
from tests.goal_support import FakeClock, step


class GoalLogBoundsTests(unittest.TestCase):
    __why_not_scenario__ = 'Record faults and fake-clock cap boundaries require no sessions or sockets.'

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.mod = importlib.import_module('codex_agents.orch_goal')
        self.clock = FakeClock()
        self.store = self.mod.GoalStore(self.root / 'records/goal', self.clock)

    @requirements('GL-19.G1')
    def test_log_rolls_and_failure_classes_are_bounded(self):
        self.store.create('Ship', [step('One')], origin='owner')
        for i in range(61):
            self.store.record_failure('class_' + str(i), step='S-1')
        for i in range(6000):
            self.store.log('row ' + str(i), step='S-1')
        self.assertEqual(50, len(self.store.load()['failures']))
        rows = self.store.log_rows()
        self.assertLessEqual(len(rows), 2000)
        self.assertTrue(any(r.get('summary') for r in rows))
        self.assertEqual('row 5999', rows[-1]['text'])
