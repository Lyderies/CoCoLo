"""S4 straight set-up tests, part straight_billing_answers (split from test_setup_straight by test class, decision 423 precedent).

See setup_straight_support.py for the shared helpers; this module runs only the tests defined here.
"""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from setup_straight_support import REGISTERED, SetupStraightSupport  # noqa: E402


class SetupStraightTests(SetupStraightSupport):



    def test_S4_3_configure_billing_only_always_runs_the_attestation(self):
        project = self.installed()
        self.attest_count = self.base / "attest.count"
        self.start(project, {**REGISTERED, "FAKE_ATTEST": str(self.attest_count),
                             "FAKE_STATUS_REPLY": self.ATTESTED, "FAKE_OBSERVE": self.OBSERVED})
        self.expect("Everything looks good")
        self.send("\r")
        self.choose_project()
        self.expect("Update this project (recommended)")
        self.send("\x1b[B\r")  # Configure
        self.expect("Re-run the billing attestation only")
        self.send("\x1b[B\x1b[B\x1b[B\r")
        self.expect("Start the attestation")
        self.send("\r")
        self.expect("attest stub run 1")



def load_tests(loader, tests, pattern):
    """Only this module's own tests: the inherited tests run in their own modules."""
    suite = unittest.TestSuite()
    for name in loader.getTestCaseNames(SetupStraightTests):
        if name in SetupStraightTests.__dict__:
            suite.addTest(SetupStraightTests(name))
    return suite


if __name__ == "__main__":
    unittest.main()
