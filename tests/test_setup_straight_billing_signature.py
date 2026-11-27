"""S4 straight set-up tests, part straight_billing_signature (split from test_setup_straight by test class, decision 423 precedent).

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
    def test_S4_3_an_answers_rerun_signs_for_every_signature_that_is_not_current_and_shows_no_private_value(self):
        # Review 040-screens-r1 MED-1 (owner decisions 36 and 37): an expired or unknown state, a signature of a
        # replaced key (status "missing"), an account with no identity, an unavailable status or an observation
        # that is not ready never count as current, so the answers run signs; the current case skips. Every
        # screen is scanned for a fingerprint, key text or passphrase the status reply carries as a sentinel.
        project, checks = self.make_project()
        sentinels = ("SHA256:SENTINELFINGERPRINT0123456789", "AAAASENTINELKEYTEXT", "sentinel-passphrase-value")
        private = ', "owner_key": {"state": "ok", "fingerprint": "%s", "public_key": "%s", "passphrase": "%s"}' % sentinels

        def reply(claude):
            return self.ATTESTED.replace('"claude": {"state": "present"}', '"claude": {"state": "%s"}' % claude) \
                .replace('"provider_attestations"', '"ignored": 1%s, "provider_attestations"' % private)
        not_ready = '{"ready": false, "provider": "claude"}'
        cases = [("current", reply("present"), self.OBSERVED, 0), ("expired", reply("expired"), self.OBSERVED, 1),
                 ("replaced key", reply("missing"), self.OBSERVED, 1),
                 ("no identity", reply("identity_missing"), self.OBSERVED, 1),
                 ("unavailable", reply("unavailable"), self.OBSERVED, 1),
                 ("observation not ready", reply("present"), not_ready, 1)]
        for name, status, observed, runs in cases:
            with self.subTest(name):
                self.attest_count = self.base / "attest.count"
                self.attest_count.unlink(missing_ok=True)
                (self.base / "status.count").unlink(missing_ok=True)
                code, screen = self.scripted(self.answers_for(project, checks), {"FAKE_STATUS_REPLY": status, "FAKE_OBSERVE": observed})
                self.assertEqual(0, code, screen[-1500:])
                self.assertEqual(runs, self.attested())
                self.assertEqual(runs == 0, "already attested" in screen)
                for value in sentinels:
                    self.assertNotIn(value, screen)
                if runs == 0:  # the owner still sees what they need: why nothing was asked, and how to sign again
                    self.assertIn("no passphrase needed", screen)
                    self.assertIn("billing_sign_again", screen)
                self._reap()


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
