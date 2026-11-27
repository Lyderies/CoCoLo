"""S1: one-step update and scripted setup, part update_updfix (split from test_setup_update by test class, decision 423 precedent).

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


    def test_UPDFIX_3_a_check_that_cannot_tell_refuses_before_anything_is_installed(self):
        # Decision 265: fail closed. A reply that is not a readable answer, or says the ledger is unreadable, refuses.
        project = self.installed()
        for reply in (self.UNREADABLE, "not json at all", "[]", '{"ready": true}'):
            with self.subTest(reply=reply):
                before = self.snapshot(project)
                code, screen = self.update(project, {**REGISTERED, "FAKE_CHILDREN": reply})
                flat = " ".join(screen.split())
                self.assertEqual(1, code, screen[-1500:])
                self.assertIn("could not tell whether a child run is active", flat)
                self.assertIn("nothing was changed", flat)
                self.assertEqual(before, self.snapshot(project))
                self.assertNotIn("Installing", screen)
                self.assertEqual(0, self.attested())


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


    def test_UPDFIX_3_a_refusal_at_the_check_before_the_install_leaves_the_remembered_projects_alone(self):
        # Review r2c: the project was remembered between step 2's check and the one right before --apply, so a refusal
        # at the second changed setup-projects. Both entry paths (the update and the interactive open).
        project = self.installed()
        listed = self.home / ".local" / "state" / "codex-agents" / "installer" / "setup-projects"
        listed.write_text("")
        env = {**REGISTERED, "FAKE_CHILDREN": self.NOT_REFUSED, "FAKE_CHILDREN_LATER": self.REFUSED}
        code, screen = self.update(project, env)
        self.assertEqual(1, code, screen[-1500:])
        self.assertIn("the running version could not be confirmed", " ".join(screen.split()))
        self.assertEqual("", listed.read_text(), "the update path")
        self.attest_count = self.base / "attest.count"
        self.start(project, {**env, "FAKE_ATTEST": str(self.attest_count)})
        self.expect("Everything looks good")
        self.send("\r")
        self.choose_project()
        self.expect("Update this project (recommended)")
        self.send("\r")
        self.assertEqual(1, self.finish(timeout=60))
        self.assertIn("the running version could not be confirmed", " ".join(self.plain(self.transcript).split()))
        self.assertEqual("", listed.read_text(), "the interactive path")


def load_tests(loader, tests, pattern):
    """Only the tests defined here; the inherited terminal tests run in their own modules."""
    names = sorted(name for name in vars(SetupUpdateTests) if name.startswith("test_"))
    return unittest.TestSuite(SetupUpdateTests(name) for name in names)


if __name__ == "__main__":
    unittest.main()
