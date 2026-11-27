"""S4 straight set-up tests, part straight_billing_answers (split from test_setup_straight by test class, decision 423 precedent).

See setup_straight_support.py for the shared helpers; this module runs only the tests defined here.
"""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from setup_straight_support import REGISTERED, SetupStraightSupport  # noqa: E402
from test_framework import requirements  # noqa: E402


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



    @requirements('TESTSPEED2-1', 'TESTSPEED2-3', why_not_scenario='Test-speed requirement: these are existing tests whose seconds and fixture setup were changed; the requirement is how fast and how cheaply they run, not a new outcome (TESTSPEED2).')
    def test_S4_3_an_answers_file_skips_a_current_signature_signs_when_not_current_or_when_asked(self):
        # Owner decision 37: an answers-file re-run skips the billing statements when this project's
        # attestation is already signed and current, as an update does; `billing_sign_again: true` signs again.
        project, checks = self.make_project()
        current = {"FAKE_STATUS_REPLY": self.ATTESTED, "FAKE_OBSERVE": self.OBSERVED}
        missing = {"FAKE_STATUS_REPLY": self.MISSING, "FAKE_OBSERVE": self.OBSERVED}
        cases = [("current: skipped", {}, current, 0), ("not current: signed", {}, missing, 1),
                 ("current, asked to sign again", {"billing_sign_again": True}, current, 1),
                 ("current, not asked", {"billing_sign_again": False}, current, 0)]
        for name, changes, env, runs in cases:
            with self.subTest(name):
                self.attest_count = self.base / "attest.count"
                self.attest_count.unlink(missing_ok=True)
                (self.base / "status.count").unlink(missing_ok=True)
                code, screen = self.scripted(self.answers_for(project, checks, **changes), env)
                self.assertEqual(0, code, screen[-1500:])
                self.assertEqual(runs, self.attested())
                self.assertEqual(runs == 0, "already attested" in screen)
                self._reap()


def load_tests(loader, tests, pattern):
    """Only this module's own tests: the inherited tests run in their own modules."""
    suite = unittest.TestSuite()
    for name in loader.getTestCaseNames(SetupStraightTests):
        if name in SetupStraightTests.__dict__:
            suite.addTest(SetupStraightTests(name))
    return suite


if __name__ == "__main__":
    unittest.main()
