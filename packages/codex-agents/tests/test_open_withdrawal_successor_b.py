"""Slice B3 (W5, driver stopping), part b: the lost-run settlement tests of test_lost_run_settlement_b run again on the stopped-service harness.

0.8.76 (decision 528): split from test_open_withdrawal_successor.py, which ran all three lost-run sets in one module; this
class inherits only the part-b set (and the harness), so each of the three modules stays inside the scenario budget.
"""
from __future__ import annotations

import unittest

import tests.support  # noqa: F401
from tests import test_lost_run_settlement_b as lost_run_part_b
from tests.test_open_withdrawal import WithdrawReads


@__import__('test_framework').requirements('RS-B-5', why_not_scenario='B3 checks the real codec, store, or enrolled service path; direct fault and custody controls expose the withdrawal boundary.')
class SuccessorWithdrawalTests(WithdrawReads, lost_run_part_b.LostRunAfterStopTests):
    """W5 (driver stopping): the lost-run settlement tests of part b on the stopped-service harness."""


def load_tests(loader, tests, pattern):
    suite = unittest.TestSuite()
    suite.addTests(loader.loadTestsFromTestCase(SuccessorWithdrawalTests))
    return suite


if __name__ == '__main__':
    unittest.main()
