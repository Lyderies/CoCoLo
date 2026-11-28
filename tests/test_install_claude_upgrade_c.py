"""The umbrella installer upgrades a project whose Claude package is the previous release (0.8.40).

Part of the 0.8.75 split of test_install_claude_upgrade.py by test (decision 490; decisions 423/439 precedent). Shared helpers stay in test_install_claude_upgrade.py; this module runs only the tests defined here.
"""

from __future__ import annotations

import json
import os
import stat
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
    MANIFEST,
    canonical,
    failed_with_writes,
)


class ClaudeUpgradeTests(ClaudeUpgradeTestsBase):

    def test_preview_and_apply_upgrade_the_previous_claude_release(self) -> None:
        preview = installer.operate("install", self.target, codex_options=self.codex_options)
        self.assertTrue(preview["ok"], preview)
        self.assertEqual("preview", preview["claude"]["result"])
        self.assertEqual("update", preview["claude"]["operation"])
        applied = installer.operate("install", self.target, apply=True, codex_options=self.codex_options)
        self.assertTrue(applied["ok"] and applied["applied"], applied)
        git(self.target, "add", ".")
        git(self.target, "commit", "-qm", "upgrade")
        verified = installer.operate("verify", self.target)
        self.assertEqual("verified", verified["claude"]["result"], verified)

    def test_files_the_user_changes_while_an_update_fails_survive_the_rollback(self) -> None:
        other = self.target / ".claude" / "skills" / "mine" / "SKILL.md"
        other.parent.mkdir(parents=True)
        other.write_text("mine v1\n")
        notes = self.target / ".agents" / "notes.md"
        notes.parent.mkdir(parents=True, exist_ok=True)
        notes.write_text("notes v1\n")
        self.commit("user files")
        real_run = installer._run

        def user_edits_then_fails(script, operation, target, apply, extra):
            report = real_run(script, operation, target, apply, extra)
            if script == installer.CLAUDE_INSTALLER and apply:
                other.write_text("mine v2\n")
                notes.write_text("notes v2\n")
                (self.target / ".claude" / "agents" / "my_agent.md").write_text("a new user agent\n")
                return failed_with_writes(report, error="operation_failed")
            return report

        self.patch("_run", user_edits_then_fails)
        summary = installer.operate("install", self.target, apply=True, codex_options=self.codex_options)
        self.assertFalse(summary["ok"], summary)
        self.assertEqual("mine v2\n", other.read_text())
        self.assertEqual("notes v2\n", notes.read_text())
        self.assertEqual("a new user agent\n", (self.target / ".claude/agents/my_agent.md").read_text())
        planner = self.target / ".claude/agents/claude_agents_planner.md"
        self.assertNotIn("model: sonnet", planner.read_text())  # the package's own file is back to 0.8.40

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

    def test_the_obsolete_files_of_the_installed_claude_manifest_are_owned_too(self) -> None:
        manifest = json.loads((self.target / MANIFEST).read_text())
        manifest["files"][".claude/agents/claude_agents_retired.md"] = "0" * 64
        (self.target / MANIFEST).write_bytes(canonical(manifest))
        owned = installer._owned_paths(self.target, "claude", {"changed_paths": []})
        self.assertIn(".claude/agents/claude_agents_retired.md", owned)

    @unittest.skipIf(os.geteuid() == 0, "a read-only folder does not stop root, so the write would not fail")
    def test_an_update_that_fails_partway_leaves_no_marker_or_lock_and_can_be_retried(self) -> None:
        """GUARD (passes on 1d359e3b too: the package undoes its own partial write). A real failure inside the
        package; afterwards no control file is left, and once the folder is writable again setup really retries
        and upgrades."""
        folder = self.make_read_only_for_the_last_change()
        summary = installer.operate("install", self.target, apply=True, codex_options=self.codex_options)
        self.assertFalse(summary["ok"], summary)
        for control in (".claude/claude-agents/install-pending.json", ".claude/claude-agents/install.lock"):
            self.assertFalse((self.target / control).exists(), control)
        self.assertEqual("operation_failed", summary["claude"]["error"])
        folder.chmod(0o755)
        again = installer.operate("install", self.target, apply=True, codex_options=self.codex_options)
        self.assertTrue(again["ok"] and again["applied"], again)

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

    def test_a_mode_change_made_while_the_step_ran_is_left_alone_and_named(self) -> None:
        """r5 item 4 (install.py:167-168, :384: the after-check compared bytes only, so the undo replaced a file whose
        mode someone changed). Fails on d946a683: the file is undone and the user's mode is lost."""
        planner = self.target / self.PLANNER
        self.during_the_claude_step(lambda: planner.chmod(0o600))
        self.settings_fail()
        summary = installer.operate("install", self.target, apply=True, codex_options=self.codex_options)
        self.assertFalse(summary["ok"], summary)
        self.assertEqual(0o600, stat.S_IMODE(planner.stat().st_mode))
        self.assertNotEqual(self.release_file(self.PLANNER), planner.read_text())
        self.assertIn(self.PLANNER, self.claude_entry(summary)["left_alone"])


if __name__ == "__main__":
    unittest.main()
