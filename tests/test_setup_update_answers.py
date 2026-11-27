"""S1: one-step update and scripted setup, part update_answers (split from test_setup_update by test class, decision 423 precedent).

See setup_update_support.py for the shared helpers; this module runs only the tests defined here.
"""
import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from setup_update_support import SetupUpdateSupport  # noqa: E402


class SetupUpdateTests(SetupUpdateSupport):

    def test_U6_uncommitted_managed_files_stop_the_update_and_change_nothing(self):
        project = self.installed()
        manifest = project / ".codex" / "orchestration" / "install-manifest.json"
        changed = project / ".codex" / "orchestration" / "operational-checks.json"
        changed.write_text(changed.read_text() + "\n")
        before = manifest.read_bytes()
        code, screen = self.update(project)
        self.assertEqual(1, code)
        self.assertIn("managed_files_uncommitted", screen)
        self.assertEqual(before, manifest.read_bytes())
        self.assertEqual(0, self.attested())


    def test_U3_a_fresh_project_is_installed_from_an_answers_file_with_no_menu(self):
        project, checks = self.make_project()
        code, screen = self.scripted(self.answers_for(project, checks))
        self.assertEqual(0, code, screen[-1500:])
        self.assertNotIn("Enter select", screen)
        self.assertTrue((project / ".codex" / "orchestration" / "install-manifest.json").is_file())
        routing = json.loads((project / ".codex" / "orchestration" / "provider-routing.json").read_text())
        self.assertIn("claude-sonnet-5-5", json.dumps(routing))
        self.assertEqual(1, self.attested())
        self.assertEqual(2, self.commit_count(project))  # the project's own commit, then the install


    def test_U3_commit_false_leaves_the_install_uncommitted(self):
        project, checks = self.make_project()
        code, screen = self.scripted(self.answers_for(project, checks, commit=False))
        # Uncommitted files cannot be verified, so the run ends 1 (every step ok is 0), saying why.
        self.assertEqual(1, code, screen[-1500:])
        self.assertIn("not committed (you chose to commit yourself)", screen)
        self.assertIn("must be committed and clean", screen)
        self.assertEqual(1, self.commit_count(project))


    def test_U3_a_missing_unknown_or_invalid_answer_is_refused_naming_it_before_anything_changes(self):
        project, checks = self.make_project()
        cases = {"commit": {"commit": None}, "colour": {"colour": "blue"}, "mode": {"mode": "install"},
                 "move_records": {"move_records": None}, "upgrade_records": {"upgrade_records": None},
                 "operational_checks": {"operational_checks": ""},
                 "providers.codex": {"providers": {"codex": "maybe", "claude": "on",
                                                   "claude_models": "claude-sonnet-5-5", "bridge": "off"}},
                 "commands_rule": {"commands_rule": "yes"},
                 "billing_sign_again": {"billing_sign_again": "yes"}}
        for named, changes in cases.items():
            with self.subTest(named=named):
                code, screen = self.scripted(self.answers_for(project, checks, **changes))
                self.assertEqual(2, code)
                self.assertIn(f"answers file: {named}", screen)
                self.assertFalse((project / ".codex").exists())
                self.assertEqual(0, self.attested())


    def test_U3_records_that_need_a_choice_follow_the_answer(self):
        upgrade = {"FAKE_REGISTER": "", "FAKE_UPGRADE": '{"ready": true, "state_moved": null}'}
        project, checks = self.make_project()
        code, screen = self.scripted(self.answers_for(project, checks), upgrade)  # upgrade_records false
        # Declined as answered: skipped as chosen (exit 0), never upgraded, and the summary says so.
        self.assertEqual(0, code, screen[-1500:])
        self.assertNotIn("--upgrade-ledger", (self.base / "register.log").read_text())
        self.assertIn("The records were not upgraded", screen)
        self.assertRegex(screen, r"SKIP\s+5\. Collector: records not upgraded")
        self._reap()
        project2, checks2 = self.make_project("second")
        code, screen = self.scripted(self.answers_for(project2, checks2, upgrade_records=True), upgrade)
        self.assertEqual(0, code, screen[-1500:])
        self.assertIn("--upgrade-ledger", (self.base / "register.log").read_text())


    def test_U6_a_refused_project_is_not_remembered(self):
        project = self.installed()
        listed = self.home / ".local" / "state" / "codex-agents" / "installer" / "setup-projects"
        listed.write_text("")
        changed = project / ".codex" / "orchestration" / "operational-checks.json"
        changed.write_text(changed.read_text() + "\n")
        code, _ = self.update(project)
        self.assertEqual(1, code)
        self.assertEqual("", listed.read_text())


def load_tests(loader, tests, pattern):
    """Only the tests defined here; the inherited terminal tests run in their own modules."""
    names = sorted(name for name in vars(SetupUpdateTests) if name.startswith("test_"))
    return unittest.TestSuite(SetupUpdateTests(name) for name in names)


if __name__ == "__main__":
    unittest.main()
