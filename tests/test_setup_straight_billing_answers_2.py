"""Part 2 of the 0.8.76 split of test_setup_straight_billing_answers.py by test (decision 528; decisions 423/439/490 precedent): the tests moved here run exactly once, verbatim; helpers and the other tests stay in test_setup_straight_billing_answers.py."""

import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_framework import requirements  # noqa: E402
from test_setup_straight_billing_answers import SetupStraightTests as _HomeSetupStraightTests  # noqa: E402


class SetupStraightTests(_HomeSetupStraightTests):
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


for _name in dir(_HomeSetupStraightTests):  # every other test of SetupStraightTests runs in test_setup_straight_billing_answers
    if _name.startswith("test") and _name not in vars(SetupStraightTests):
        setattr(SetupStraightTests, _name, None)
del _HomeSetupStraightTests
