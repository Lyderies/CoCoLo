"""Part 2 of the 0.8.76 split of test_setup_update_answers.py by test (decision 528; decisions 423/439/490 precedent): the tests moved here run exactly once, verbatim; helpers and the other tests stay in test_setup_update_answers.py."""

import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_setup_update_answers import SetupUpdateTests as _HomeSetupUpdateTests  # noqa: E402


class SetupUpdateTests(_HomeSetupUpdateTests):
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


for _name in dir(_HomeSetupUpdateTests):  # every other test of SetupUpdateTests runs in test_setup_update_answers
    if _name.startswith("test") and _name not in vars(SetupUpdateTests):
        setattr(SetupUpdateTests, _name, None)
del _HomeSetupUpdateTests
