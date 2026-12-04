"""S4 straight set-up tests, part setup_straight_b (split from test_setup_straight by test class, decision 423 precedent; split again by test in 0.8.75, decision 490).

See setup_straight_support.py for the shared helpers; this module runs only the tests defined here.
"""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from setup_straight_support import REGISTERED, SetupStraightSupport  # noqa: E402


class SetupStraightTests(SetupStraightSupport):

    def test_S4_1_a_fresh_project_offers_set_up_configure_and_quit_and_quit_changes_nothing(self):
        project = self.to_fresh_choice()
        screen = self.plain(self.transcript)
        order = [screen.rindex(label) for label in ("Set up (recommended)", "Configure step by step", "Quit")]
        self.assertEqual(sorted(order), order)
        self.send("\x1b[B\x1b[B\r")  # Quit
        self.finish(timeout=30)
        self.assertFalse((project / ".codex" / "orchestration").exists())


    def test_S4_2_set_up_asks_only_the_owners_choices_and_installs_everything(self):
        project = self.to_fresh_choice()
        self.send("\r")  # Set up
        self.expect("Codex children")
        self.send(" \r")  # Codex children off (a provider choice stays asked)
        self.expect("Looks right")
        self.send("\r")
        self.expect("Commit now")  # commit stays asked
        self.send("\r")
        self.expect("Not now")  # E1 (decision 112 A): the login-start question, once
        self.send("\x1b[B\r")  # Not now
        code = self.finish(timeout=90)
        screen = self.plain(self.transcript)
        self.assertEqual(0, code, screen[-1500:])
        for implied in ("Install now", "Register now", "Start the attestation", "Back to the main menu"):
            self.assertNotIn(implied, screen)  # not offered: done as Set up says
        self.assertTrue((project / ".codex" / "orchestration" / "cli.py").is_file())
        self.assertEqual(1, self.attested())  # attest.py ran (it asks the passphrase itself)


    def test_S4_2_a_failed_step_in_set_up_offers_the_retry_menu_and_going_back_leaves_set_up(self):
        self.set_up_to_commit(FAKE_ATTEST_FAILS="1")
        self.send("\r")  # commit
        self.expect("Not now")  # E1 (decision 112 A): the login-start question, once
        self.send("\x1b[B\r")  # Not now
        self.expect("attest stub run 1")
        self.expect("Try again")  # the retry menu, not update mode's stop
        self.assertIn("Back to the main menu", self.screen)
        self.send("\x1b[B\x1b[B\r")  # Back to the main menu
        self.choose_project()
        self.expect("Update this project (recommended)")
        self.send("\x1b[B\r")  # Configure
        self.expect("Update the install and walk through every step")
        self.send("\x1b[B\r")
        for wait in ("Continue", "Keep the existing configuration"):
            self.expect(wait)
            self.send("\r")
        self.expect("Install now")  # asked again: Set up ended with the attempt


    # Review 040-s4-code: Quit changes nothing; the owner's profile, rule and records choices stay asked.

    def test_S4_1_quit_on_an_installed_project_changes_nothing_in_it(self):
        # Not the remembered list: a project chosen moves to the top of it (test_setup_sh's
        # test_projects_set_up_before_are_offered_in_a_list), an earlier requirement kept.
        import subprocess
        project = self.installed()
        manifest = project / ".codex" / "orchestration" / "install-manifest.json"
        before = manifest.read_bytes()
        self.start(project, REGISTERED)
        self.expect("Everything looks good")
        self.send("\r")
        self.choose_project()
        self.expect("Update this project (recommended)")
        self.send("\x1b[B\x1b[B\r")  # Quit
        self.assertEqual(0, self.finish(timeout=30))
        self.assertEqual(before, manifest.read_bytes())
        status = subprocess.run(["git", "-C", str(project), "status", "--porcelain"],
                                capture_output=True, text=True, env=self.env).stdout
        self.assertEqual("", status)


def load_tests(loader, tests, pattern):
    """Only this module's own tests: the inherited tests run in their own modules."""
    suite = unittest.TestSuite()
    for name in loader.getTestCaseNames(SetupStraightTests):
        if name in SetupStraightTests.__dict__:
            suite.addTest(SetupStraightTests(name))
    return suite


if __name__ == "__main__":
    unittest.main()
