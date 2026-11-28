"""Part 2 of the 0.8.76 split of test_install_claude_upgrade_c.py by test (decision 528; decisions 423/439/490 precedent): the tests moved here run exactly once, verbatim; helpers and the other tests stay in test_install_claude_upgrade_c.py."""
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
    MANIFEST,
    canonical,
    failed_with_writes,
)
from test_install_claude_upgrade_c import ClaudeUpgradeTests as _HomeClaudeUpgradeTests  # noqa: E402


class ClaudeUpgradeTests(_HomeClaudeUpgradeTests):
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


for _name in dir(_HomeClaudeUpgradeTests):  # every other test of ClaudeUpgradeTests runs in test_install_claude_upgrade_c
    if _name.startswith("test") and _name not in vars(ClaudeUpgradeTests):
        setattr(ClaudeUpgradeTests, _name, None)
del _HomeClaudeUpgradeTests
