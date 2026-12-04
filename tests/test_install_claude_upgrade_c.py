"""The umbrella installer upgrades a project whose Claude package is the previous release (0.8.40).

Part of the 0.8.75 split of test_install_claude_upgrade.py by test (decision 490; decisions 423/439 precedent). Shared helpers stay in test_install_claude_upgrade.py; this module runs only the tests defined here.
"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(1, str(Path(__file__).resolve().parents[1] / "scripts"))

from test_install import (  # noqa: E402
    git, installer,
)

from test_install_claude_upgrade import (  # noqa: E402
    ClaudeUpgradeTestsBase,
)


class ClaudeUpgradeTests(ClaudeUpgradeTestsBase):

    def test_a_package_that_keeps_unfinished_changes_is_left_alone(self) -> None:
        real_run = installer._run
        pending = self.target / ".claude/claude-agents/install-pending.json"
        lock = self.target / ".claude/claude-agents/install.lock"
        edited = self.target / ".claude/agents/claude_agents_planner.md"

        def leaves_a_pending_marker(script, operation, target, apply, extra):
            report = real_run(script, operation, target, apply, extra)
            if script == installer.CLAUDE_INSTALLER and apply:
                pending.write_text("{}\n")
                lock.write_text("token\n")
                edited.write_text("an unknown edit the package kept\n")
                return {"error": "operation_failed", "rollback_state": "pending", "exit_code": 2}
            return report

        self.patch("_run", leaves_a_pending_marker)
        summary = installer.operate("install", self.target, apply=True, codex_options=self.codex_options)
        self.assertFalse(summary["ok"], summary)
        self.assertEqual("{}\n", pending.read_text())
        self.assertEqual("token\n", lock.read_text())
        self.assertEqual("an unknown edit the package kept\n", edited.read_text())
        (claude,) = [r for r in summary["rollback"] if r["package"] == "claude"]
        self.assertFalse(claude["ok"], claude)
        self.assertIn("rollback pending", claude["note"])

    def test_a_user_symlink_under_claude_does_not_block_the_upgrade(self) -> None:
        elsewhere = self.base / "shared-skills"
        elsewhere.mkdir()
        (elsewhere / "SKILL.md").write_text("shared\n")
        (self.target / ".claude" / "skills" / "shared").symlink_to(elsewhere, target_is_directory=True)
        (self.target / ".agents" / "linked.md").symlink_to(elsewhere / "SKILL.md")
        self.commit("user symlinks")
        applied = installer.operate("install", self.target, apply=True, codex_options=self.codex_options)
        self.assertTrue(applied["ok"] and applied["applied"], applied)
        self.assertEqual("shared\n", (elsewhere / "SKILL.md").read_text())

    def test_a_package_reply_without_its_write_report_stops_setup_and_undoes_nothing_of_that_step(self) -> None:
        """Owner fix 1 ('no reply, or a malformed reply, means stop and undo conservatively, never ok'). Fails on
        1d359e3b: the reply is read as success, the later steps run and setup ends ok."""
        calls = []
        real_settings = installer.apply_settings
        self.patch("apply_settings", lambda target, plan: (calls.append(target), real_settings(target, plan))[1])
        self.during_the_claude_step(lambda: None, reply=lambda report: {"result": "applied", "exit_code": 0})
        summary = installer.operate("install", self.target, apply=True, codex_options=self.codex_options)
        self.assertFalse(summary["ok"], summary)
        self.assertFalse(summary["applied"], summary)
        self.assertEqual([], calls)  # stopped at once: the settings step never ran
        self.assertIn("no_write_report", summary["claude"]["error"])
        claude = self.claude_entry(summary)
        self.assertFalse(claude["ok"], claude)
        self.assertIn(self.PLANNER, claude["left_alone"])  # what the step may have written is left, and named
        self.assertNotEqual(self.release_file(self.PLANNER), (self.target / self.PLANNER).read_text())

    def test_a_write_report_that_leaves_out_a_changed_file_stops_setup_and_names_it(self) -> None:
        """r5 item 1 (a truncated report, or writes=[] when the step changed owned files, was accepted as ok). The
        snapshot is compared with the disk: an owned path that changed and is missing from the report stops setup
        at once, is named, and is never undone. Fails on d946a683: the report is accepted and setup ends ok."""
        for case, keep in (("one entry left out", lambda entry: entry["path"] != self.PLANNER),
                           ("writes=[]", lambda entry: False)):
            with self.subTest(case=case):
                self.drop_writes(keep)
                calls = []
                real_settings = installer.apply_settings
                self.patch("apply_settings", lambda target, plan: (calls.append(target), real_settings(target, plan))[1])
                summary = installer.operate("install", self.target, apply=True, codex_options=self.codex_options)
                self.assertFalse(summary["ok"], summary)
                self.assertFalse(summary["applied"], summary)
                self.assertEqual([], calls)
                self.assertIn("no_write_report", summary["claude"]["error"])
                claude = self.claude_entry(summary)
                self.assertFalse(claude["ok"], claude)
                self.assertIn(self.PLANNER, claude["left_alone"])
                self.assertNotEqual(self.release_file(self.PLANNER), (self.target / self.PLANNER).read_text())
                git(self.target, "checkout", "--", ".")

if __name__ == "__main__":
    unittest.main()
