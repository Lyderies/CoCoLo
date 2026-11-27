"""S4 straight set-up tests, part straight_billing_without (split from test_setup_straight by test class, decision 423 precedent).

See setup_straight_support.py for the shared helpers; this module runs only the tests defined here.
"""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from setup_straight_support import SetupStraightSupport  # noqa: E402


class SetupStraightTests(SetupStraightSupport):



    def test_S4_3_an_update_without_answers_tells_the_owner_how_to_sign_again(self):
        project = self.installed()
        code, screen = self.update(project, {"FAKE_STATUS_REPLY": self.ATTESTED, "FAKE_OBSERVE": self.OBSERVED})
        self.assertEqual(0, code, screen[-1500:])
        self.assertIn("already attested", screen)
        self.assertIn("Re-run the billing attestation only", screen)





    def test_S4_3_choosing_sign_again_on_a_current_signature_signs(self):
        self.walk_through_to_billing({"FAKE_STATUS_REPLY": self.ATTESTED})
        self.send("\x1b[B\r")  # Keep the current signature is first; Sign again is the second entry
        self.expect("attest stub run 1")
        self.assertEqual(1, self.attested())


def load_tests(loader, tests, pattern):
    """Only this module's own tests: the inherited tests run in their own modules."""
    suite = unittest.TestSuite()
    for name in loader.getTestCaseNames(SetupStraightTests):
        if name in SetupStraightTests.__dict__:
            suite.addTest(SetupStraightTests(name))
    return suite


if __name__ == "__main__":
    unittest.main()
