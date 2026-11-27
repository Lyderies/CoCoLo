"""S4 straight set-up tests, part straight_billing_enter (split from test_setup_straight by test class, decision 423 precedent).

See setup_straight_support.py for the shared helpers; this module runs only the tests defined here.
"""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from setup_straight_support import SetupStraightSupport  # noqa: E402


class SetupStraightTests(SetupStraightSupport):


    def test_S4_3_a_bare_enter_on_a_current_signature_keeps_it(self):
        # Review 040-screens-r1 MED-2 (owner decision 37): signing again is opt-in, never the highlighted default.
        self.walk_through_to_billing({"FAKE_STATUS_REPLY": self.ATTESTED})
        self.assertIn("Sign again", self.screen)
        self.send("\r")
        self.expect("Step 7 of 9")  # on to the next step with nothing signed
        self.assertEqual(0, self.attested())
        self.assertNotIn("attest stub run", self.screen)




    def test_S4_3_straight_set_up_still_signs_when_the_signature_is_not_current(self):
        env = {"FAKE_STATUS_REPLY": self.MISSING, "FAKE_OBSERVE": self.OBSERVED}
        project, code, screen = self.straight_set_up(**env)
        self.assertEqual(0, code, screen[-1500:])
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
