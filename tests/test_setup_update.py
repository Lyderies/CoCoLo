"""S1: one-step update and scripted setup, part update (split from test_setup_update by test class, decision 423 precedent).

See setup_update_support.py for the shared helpers; this module runs only the tests defined here.
"""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from setup_update_support import REGISTERED, SetupUpdateSupport  # noqa: E402


class SetupUpdateTests(SetupUpdateSupport):

    def test_U1_an_installed_project_is_updated_with_no_menu_and_only_the_attestation_asks(self):
        project = self.installed()
        commits = self.commit_count(project)
        code, screen = self.update(project)
        self.assertEqual(0, code, screen[-1500:])
        self.assertNotIn("Enter select", screen)  # no menu was shown
        self.assertNotIn("Press Enter to continue", screen)
        self.assertEqual(1, self.attested())  # attest.py ran once: the only prompt is its own
        for step in ("Checks", "Project", "Providers", "Install", "Collector", "Billing"):
            self.assertRegex(screen, rf"OK\s+\d\. {step}:", step)
        self.assertEqual(commits, self.commit_count(project))  # nothing changed, so nothing committed


    def test_U1_the_update_reuses_the_projects_provider_choices(self):
        project = self.installed()
        routing = project / ".codex" / "orchestration" / "provider-routing.json"
        before = routing.read_bytes()
        code, screen = self.update(project)
        self.assertEqual(0, code, screen[-1500:])
        self.assertEqual(before, routing.read_bytes())
        self.assertIn("Keeping the existing provider configuration", screen)


    def test_U1_a_project_without_an_install_is_refused_before_anything_changes(self):
        project, _ = self.make_project()
        code, screen = self.update(project)
        self.assertEqual(1, code)
        self.assertIn("has no COCOLO install to update", screen)
        self.assertFalse((project / ".codex" / "orchestration" / "install-manifest.json").exists())
        self.assertEqual(0, self.attested())


    def test_U2_the_menu_entry_update_this_project_does_the_same(self):
        project = self.installed()
        self.attest_count = self.base / "attest.count"
        self.start(project, {**REGISTERED, "FAKE_ATTEST": str(self.attest_count)})
        self.expect("Everything looks good")
        self.send("\r")
        self.choose_project()
        self.expect("Update this project")
        self.send("\r")  # the first entry
        code = self.finish(timeout=60)
        screen = self.plain(self.transcript)
        self.assertEqual(0, code, screen[-1500:])
        self.assertEqual(1, self.attested())
        self.assertNotIn("Keep the existing configuration", screen)  # no further question


    def test_U2_update_from_the_menu_after_continuing_past_a_failed_check_stops(self):
        project = self.installed()
        (self.fakes / "claude").write_text(
            '#!/bin/sh\necho \'{"loggedIn": false, "subscriptionType": "max", "authMethod": "x"}\'\n')
        manifest = project / ".codex" / "orchestration" / "install-manifest.json"
        before = manifest.read_bytes()
        self.attest_count = self.base / "attest.count"
        self.start(project, {**REGISTERED, "FAKE_ATTEST": str(self.attest_count)})
        self.expect("Continue anyway")
        self.send("\x1b[B\r")  # Continue anyway
        self.choose_project()
        self.expect("Update this project")
        self.send("\r")
        code = self.finish(timeout=60)
        screen = self.plain(self.transcript)
        self.assertEqual(1, code)
        self.assertIn("every check passed", screen)
        self.assertEqual(before, manifest.read_bytes())
        self.assertEqual(0, self.attested())


def load_tests(loader, tests, pattern):
    """Only the tests defined here; the inherited terminal tests run in their own modules."""
    names = sorted(name for name in vars(SetupUpdateTests) if name.startswith("test_"))
    return unittest.TestSuite(SetupUpdateTests(name) for name in names)


if __name__ == "__main__":
    unittest.main()
