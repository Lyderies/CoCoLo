"""S4 straight set-up tests, part straight_billing (split from test_setup_straight by test class, decision 423 precedent).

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
    def test_S4_3_update_skips_billing_when_attested_and_runs_it_otherwise(self):
        project = self.installed()
        identity = self.ATTESTED.replace('"claude": {"state": "present"}', '"claude": {"state": "identity_missing"}')
        malformed = '{"ready": true, "collector_runtime_version": "0.0.0", "provider_attestations": []}'
        not_ready = self.ATTESTED.replace('{"ready": true', '{"ready": false', 1)
        cases = [("attested", {"FAKE_STATUS_REPLY": self.ATTESTED, "FAKE_OBSERVE": self.OBSERVED}, 0),
                 ("missing", {"FAKE_STATUS_REPLY": self.MISSING, "FAKE_OBSERVE": self.OBSERVED}, 1),
                 ("identity missing", {"FAKE_STATUS_REPLY": identity, "FAKE_OBSERVE": self.OBSERVED}, 1),
                 ("status malformed", {"FAKE_STATUS_REPLY": malformed, "FAKE_OBSERVE": self.OBSERVED}, 1),
                 ("status not ready", {"FAKE_STATUS_REPLY": not_ready, "FAKE_STATUS_REPLY_FROM": "2",
                                       "FAKE_OBSERVE": self.OBSERVED}, 1),
                 ("observe refused", {"FAKE_STATUS_REPLY": self.ATTESTED}, 1)]
        for name, env, runs in cases:
            with self.subTest(name):
                self.attest_count = self.base / "attest.count"
                self.attest_count.unlink(missing_ok=True)
                (self.base / "status.count").unlink(missing_ok=True)
                code, screen = self.update(project, env)
                self.assertEqual(0, code, screen[-1500:])
                self.assertEqual(runs, self.attested())
                self.assertEqual(runs == 0, "already attested" in screen)
                self._reap()
        # Only the enabled provider (Claude; Codex is off) is observed, for this project, by this clone's CLI.
        observes = [line for line in (self.base / "register.log").read_text().splitlines() if "provider-observe" in line]
        self.assertTrue(observes)
        for line in observes:
            self.assertIn("--provider claude", line)
            self.assertIn(f"--project-root {project}", line)


def load_tests(loader, tests, pattern):
    """Only this module's own tests: the inherited tests run in their own modules."""
    suite = unittest.TestSuite()
    for name in loader.getTestCaseNames(SetupStraightTests):
        if name in SetupStraightTests.__dict__:
            suite.addTest(SetupStraightTests(name))
    return suite


if __name__ == "__main__":
    unittest.main()
