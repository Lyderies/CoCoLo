"""S1: one-step update and scripted setup, part update_suw (split from test_setup_update by test class, decision 423 precedent).

See setup_update_support.py for the shared helpers; this module runs only the tests defined here.
"""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from setup_update_support import SetupUpdateSupport  # noqa: E402
from test_framework import requirements  # noqa: E402


class SetupUpdateTests(SetupUpdateSupport):

    @requirements("SUW-1", why_not_scenario='Wizard-level terminal text of the update; the strict lifecycle e2e drives the real hand-over, this pins the printed words and commands (SUW, decision 433).')
    def test_SUW_1_update_command_shows_no_unfinished_notice_for_its_own_hand_over(self):
        project = self.installed()
        code, screen = self.update(project, self.takeover_env())
        self.assertEqual(0, code, screen[-1500:])
        self.assert_hand_over_completed(" ".join(screen.split()))


    @requirements("SUW-1", why_not_scenario='Wizard-level terminal text of the update; the strict lifecycle e2e drives the real hand-over, this pins the printed words and commands (SUW, decision 433).')
    def test_SUW_1_update_this_project_menu_shows_no_unfinished_notice_for_its_own_hand_over(self):
        project = self.installed()
        self.attest_count = self.base / "attest.count"
        self.start(project, {**self.takeover_env(), "FAKE_ATTEST": str(self.attest_count)})
        self.expect("Everything looks good")
        self.send("\r")
        self.choose_project()
        self.expect("Update this project (recommended)")
        self.send("\r")
        self.assertEqual(0, self.finish(timeout=60))
        self.assert_hand_over_completed(" ".join(self.plain(self.transcript).split()))


    @requirements("SUW-1", why_not_scenario='Wizard-level terminal text of the update; the strict lifecycle e2e drives the real hand-over, this pins the printed words and commands (SUW, decision 433).')
    def test_SUW_1_configure_update_menu_shows_no_unfinished_notice_for_its_own_hand_over(self):
        project = self.installed()
        self.attest_count = self.base / "attest.count"
        self.start(project, {**self.takeover_env(), "FAKE_ATTEST": str(self.attest_count)})
        self.expect("Everything looks good")
        self.send("\r")
        self.choose_project()
        self.expect("Update this project (recommended)")
        self.send("\x1b[B\r")  # Configure
        self.expect("Update the install and walk through every step")
        self.send("\x1b[B\r")
        for wait in ("Continue", "Keep the existing configuration", "Install now", "Continue"):
            self.expect(wait)
            self.send("\r")
        self.expect("Register now")
        self.send("\r")
        self.expect("Not now")  # the login-start question
        self.send("\x1b[B\r")
        self.expect("Continue")
        self.send("\r")
        self.expect("Start the attestation")
        self.send("\x1b[B\r")
        self.expect("Not chosen")
        self.send("\r")
        self.expect("remove --target")
        self.send("\r")
        self.assertEqual(0, self.finish(timeout=60), self.plain(self.transcript)[-1500:])
        self.assert_hand_over_completed(" ".join(self.plain(self.transcript).split()))


def load_tests(loader, tests, pattern):
    """Only the tests defined here; the inherited terminal tests run in their own modules."""
    names = sorted(name for name in vars(SetupUpdateTests) if name.startswith("test_"))
    return unittest.TestSuite(SetupUpdateTests(name) for name in names)


if __name__ == "__main__":
    unittest.main()
