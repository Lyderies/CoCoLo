"""S1: one-step update and scripted setup, part update_failures (split from test_setup_update by test class, decision 423 precedent).

See setup_update_support.py for the shared helpers; this module runs only the tests defined here.
"""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from setup_update_support import SetupUpdateSupport  # noqa: E402


class SetupUpdateTests(SetupUpdateSupport):

    def test_U6_a_client_that_is_not_signed_in_stops_the_update_and_changes_nothing(self):
        project = self.installed()
        manifest = project / ".codex" / "orchestration" / "install-manifest.json"
        before = manifest.read_bytes()
        (self.fakes / "claude").write_text(
            '#!/bin/sh\necho \'{"loggedIn": false, "subscriptionType": "max", "authMethod": "x"}\'\n')
        code, screen = self.update(project)
        self.assertEqual(1, code)
        self.assertIn("claude: installed but not signed in", screen)
        self.assertEqual(before, manifest.read_bytes())
        self.assertEqual(0, self.attested())


    def test_U6_records_that_need_the_owners_choice_stop_the_update(self):
        project = self.installed()
        code, screen = self.update(project, {"FAKE_REGISTER": "", "FAKE_UPGRADE": '{"ready": true}'})
        self.assertEqual(1, code)
        self.assertIn("records_need_owner_choice", screen)
        self.assertIn("Update the install and walk through every step", screen)
        self.assertEqual(0, self.attested())



    # Review 040-s1-update ---------------------------------------------------------------------------

    def test_U6_the_update_stops_at_the_first_failed_step_and_runs_nothing_after_it(self):
        project = self.installed()
        self.make_newer(project)
        commits = self.commit_count(project)
        code, screen = self.update(project, {"FAKE_FAIL": "1"})  # the install's apply fails
        self.assertEqual(1, code)
        self.assertIn("The update stopped", screen)
        self.assertNotIn('Update the install and walk through every step', screen)
        self.assertEqual(0, self.attested())  # no billing, profile or commands after the failure
        self.assertNotRegex(screen, r"OK\s+\d\. Collector:")
        self.assertEqual(commits, self.commit_count(project))


    def test_U6_a_step_marked_failed_ends_the_update_with_exit_1(self):
        project, checks = self.make_project()  # in a temporary folder: the commands step fails
        code, screen = self.scripted(self.answers_for(project, checks, providers={
            "codex": "on", "claude": "on", "claude_models": "claude-sonnet-5-5", "bridge": "off"}))
        self.assertEqual(1, code)
        self.assertRegex(screen, r"FAIL\s+\d\. Commands: project in a temporary folder")


def load_tests(loader, tests, pattern):
    """Only the tests defined here; the inherited terminal tests run in their own modules."""
    names = sorted(name for name in vars(SetupUpdateTests) if name.startswith("test_"))
    return unittest.TestSuite(SetupUpdateTests(name) for name in names)


if __name__ == "__main__":
    unittest.main()
