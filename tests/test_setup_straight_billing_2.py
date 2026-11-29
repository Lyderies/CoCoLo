"""S4 straight set-up tests, part straight_billing_2 (split from test_setup_straight by test class, decision 423 precedent).

See setup_straight_support.py for the shared helpers; this module runs only the tests defined here.
"""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from setup_straight_support import SetupStraightSupport  # noqa: E402
from test_framework import requirements  # noqa: E402


class SetupStraightTests(SetupStraightSupport):


    @requirements('TESTSPEED2-1', 'TESTSPEED2-3', why_not_scenario='Test-speed requirement: these are existing tests whose seconds and fixture setup were changed; the requirement is how fast and how cheaply they run, not a new outcome (TESTSPEED2).')
    @requirements('TESTSPEED2-1', 'TESTSPEED2-3', why_not_scenario='Test-speed requirement: these are existing tests whose seconds and fixture setup were changed; the requirement is how fast and how cheaply they run, not a new outcome (TESTSPEED2).')
    def test_S4_3_update_skips_billing_when_attested_and_runs_it_otherwise_part_2(self):
        # Cases 3 and 4 of six; the body is SetupStraightSupport.check_billing_update_cases (decision 782).
        self.check_billing_update_cases(('identity missing', 'status malformed'))


def load_tests(loader, tests, pattern):
    """Only this module's own tests: the inherited tests run in their own modules."""
    suite = unittest.TestSuite()
    for name in loader.getTestCaseNames(SetupStraightTests):
        if name in SetupStraightTests.__dict__:
            suite.addTest(SetupStraightTests(name))
    return suite


if __name__ == "__main__":
    unittest.main()
