"""S4 straight set-up tests, part setup_straight_billing_signature_b (split from test_setup_straight by test class, decision 423 precedent; split again by test in 0.8.75, decision 490).

See setup_straight_support.py for the shared helpers; this module runs only the tests defined here.
"""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from setup_straight_support import SetupStraightSupport  # noqa: E402


class SetupStraightTests(SetupStraightSupport):





    def test_S4_3_straight_set_up_keeps_a_current_signature_without_signing(self):
        # Review 040-screens-r2 MED-1 (owner decision 37): a current signature is kept by default, never silently
        # re-signed, on the straight Set up path too (there is no menu there, so the default must be Keep).
        env = {"FAKE_STATUS_REPLY": self.ATTESTED, "FAKE_OBSERVE": self.OBSERVED}
        project, code, screen = self.straight_set_up(**env)
        self.assertEqual(0, code, screen[-1500:])
        self.assertEqual(0, self.attested())
        self.assertNotIn("attest stub run", screen)
        self.assertIn("already attested", screen)


def load_tests(loader, tests, pattern):
    """Only this module's own tests: the inherited tests run in their own modules."""
    suite = unittest.TestSuite()
    for name in loader.getTestCaseNames(SetupStraightTests):
        if name in SetupStraightTests.__dict__:
            suite.addTest(SetupStraightTests(name))
    return suite


if __name__ == "__main__":
    unittest.main()
