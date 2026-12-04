"""S1: one-step update and scripted setup, part setup_update_updfix (split from test_setup_update by test class, decision 423 precedent; split again by test in 0.8.75, decision 490).

See setup_update_support.py for the shared helpers; this module runs only the tests defined here.
"""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from setup_update_support import REGISTERED, SetupUpdateSupport  # noqa: E402


class SetupUpdateTests(SetupUpdateSupport):

    def test_UPDFIX_3_a_check_that_does_not_refuse_leaves_the_update_as_it_was(self):
        project = self.installed()
        for reply in ('{"ready": true, "children_running": true, "would_replace": false, "refused": false}',
                      '{"ready": true, "children_running": false, "would_replace": true, "refused": false}'):
            with self.subTest(reply=reply):
                code, screen = self.update(project, {**REGISTERED, "FAKE_CHILDREN": reply})
                self.assertEqual(0, code, screen[-1500:])
                self.assertNotIn("child_run_active", screen)


    def test_UPDFIX_3_an_interactive_refused_update_leaves_the_remembered_projects_alone(self):
        # Review r1 MED: opening an installed project interactively remembered it before the child check.
        project = self.installed()
        listed = self.home / ".local" / "state" / "codex-agents" / "installer" / "setup-projects"
        listed.write_text("")
        self.attest_count = self.base / "attest.count"
        self.start(project, {**REGISTERED, "FAKE_ATTEST": str(self.attest_count), "FAKE_CHILDREN": self.REFUSED})
        self.expect("Everything looks good")
        self.send("\r")
        self.choose_project()
        self.expect("Update this project (recommended)")
        self.send("\r")
        self.assertEqual(1, self.finish(timeout=60))
        self.assertIn("the running version could not be confirmed", " ".join(self.plain(self.transcript).split()))
        self.assertEqual("", listed.read_text())


def load_tests(loader, tests, pattern):
    """Only the tests defined here; the inherited terminal tests run in their own modules."""
    names = sorted(name for name in vars(SetupUpdateTests) if name.startswith("test_"))
    return unittest.TestSuite(SetupUpdateTests(name) for name in names)


if __name__ == "__main__":
    unittest.main()
