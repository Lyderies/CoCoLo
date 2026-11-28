"""The umbrella installer upgrades a project whose Claude package is the previous release (0.8.40).

Part of the 0.8.75 split of test_install_claude_upgrade.py by test (decision 490; decisions 423/439 precedent). Shared helpers stay in test_install_claude_upgrade.py; this module runs only the tests defined here.
"""

from __future__ import annotations

import json
import os
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(1, str(Path(__file__).resolve().parents[1] / "scripts"))

from test_install import (  # noqa: E402
    git, installer, inventory,
)

from test_install_claude_upgrade import (  # noqa: E402
    ClaudeUpgradeTestsBase,
    MANIFEST,
    PACKAGE,
    canonical,
    failed_with_writes,
    sha,
)


class ClaudeUpgradeTests(ClaudeUpgradeTestsBase):

    def test_a_tampered_previous_file_is_refused_at_preview(self) -> None:
        path = self.target / ".claude/agents/claude_agents_planner.md"
        path.write_text(path.read_text() + "\nextra\n")
        git(self.target, "commit", "-qam", "tamper")
        preview = installer.operate("install", self.target, codex_options=self.codex_options)
        self.assertFalse(preview["ok"], preview)
        self.assertEqual("managed_file_modified", preview["claude"]["error"])

    def test_an_unknown_claude_manifest_is_refused_at_preview(self) -> None:
        path = self.target / MANIFEST
        manifest = json.loads(path.read_text())
        manifest["bundle_sha256"] = "0" * 64
        path.write_bytes(canonical(manifest))
        git(self.target, "commit", "-qam", "unknown")
        preview = installer.operate("install", self.target, codex_options=self.codex_options)
        self.assertFalse(preview["ok"], preview)
        self.assertEqual("untrusted_manifest", preview["claude"]["error"])

    def test_a_failed_update_leaves_the_project_able_to_upgrade_again(self) -> None:
        real_run = installer._run
        failures = []

        def applies_then_fails_once(script, operation, target, apply, extra):
            report = real_run(script, operation, target, apply, extra)
            if script == installer.CLAUDE_INSTALLER and apply and not failures:
                failures.append(1)
                return failed_with_writes(report, error="operation_failed")
            return report

        self.patch("_run", applies_then_fails_once)
        self.assertFalse(installer.operate("install", self.target, apply=True,
                                           codex_options=self.codex_options)["ok"])
        again = installer.operate("install", self.target, apply=True, codex_options=self.codex_options)
        self.assertTrue(again["ok"] and again["applied"], again)

    @unittest.skipIf(os.geteuid() == 0, "a read-only folder does not stop root, so the package's write would not fail")
    def test_an_update_that_fails_partway_leaves_the_previous_install_and_no_markers(self) -> None:
        before = inventory(self.target)
        self.make_read_only_for_the_last_change()
        summary = installer.operate("install", self.target, apply=True, codex_options=self.codex_options)
        self.assert_stays_on_the_previous_install(summary, before)
        self.assertIn("error", summary["claude"], summary)
        self.assertTrue(all(r["ok"] for r in summary["rollback"]), summary["rollback"])

    # --- one boundary: only what this run wrote is ever undone --------------------------------

    def test_a_package_file_the_user_edits_after_the_update_is_left_alone(self) -> None:
        planner = self.target / ".claude/agents/claude_agents_planner.md"
        skill = self.target / ".claude/skills/claude-agents/SKILL.md"

        def user_edits_then_settings_fail(target, plan):
            planner.write_text("the user's own edit after the update\n")
            raise installer.InstallRefused("simulated settings failure")

        self.patch("apply_settings", user_edits_then_settings_fail)
        summary = installer.operate("install", self.target, apply=True, codex_options=self.codex_options)
        self.assertFalse(summary["ok"], summary)
        self.assertEqual("the user's own edit after the update\n", planner.read_text())
        (claude,) = [r for r in summary["rollback"] if r["package"] == "claude"]
        self.assertFalse(claude["ok"], claude)
        self.assertEqual([".claude/agents/claude_agents_planner.md"], claude["left_alone"])
        release = json.loads((PACKAGE / "previous-releases.json").read_text())["releases"][0]
        self.assertEqual(release["files"][".claude/skills/claude-agents/SKILL.md"], skill.read_text())

    def test_a_project_folder_replaced_after_the_snapshot_is_refused(self) -> None:
        """GUARD (green on 1d359e3b, whose journal shape never matches a digest; r4 test finding: the decoy did not
        match the journal, so content alone refused the undo). The
        decoy now holds exactly the journal's after-state, so only the project-folder identity check (and, for
        a symlink, the no-follow open) stops the undo from deleting it."""
        preview = {"changed_paths": [".claude/agents/claude_agents_planner.md"]}
        for swap in ("symlink", "folder"):
            with self.subTest(swap=swap):
                snapshot = installer._snapshot(self.target, "claude", preview)
                moved = self.base / f"target-moved-{swap}"
                decoy = self.base / f"decoy-{swap}"
                (decoy / ".claude/agents").mkdir(parents=True)
                victim = decoy / ".claude/agents/claude_agents_planner.md"
                victim.write_text("decoy\n")
                self.target.rename(moved)
                if swap == "symlink":
                    self.target.symlink_to(decoy, target_is_directory=True)
                else:
                    decoy.rename(self.target)
                    victim = self.target / ".claude/agents/claude_agents_planner.md"
                journal = {"entries": {".claude/agents/claude_agents_planner.md": (None, sha(b"decoy\n"))},
                           "created": [], "left": []}
                try:
                    ok, _ = installer._undo(self.target, "claude", snapshot, journal)
                    self.assertFalse(ok)
                    self.assertEqual("decoy\n", victim.read_text())
                finally:
                    if self.target.is_symlink():
                        self.target.unlink()
                    else:
                        self.target.rename(decoy)
                    moved.rename(self.target)

    def test_an_unknown_rollback_state_is_never_read_as_none(self) -> None:
        """Owner fix 4 (rollback_state is a structured field): a value that is neither 'none' nor 'pending' makes the
        reply unusable, so nothing of that package is undone. Fails on 1d359e3b: anything but 'pending' counts as
        'none' and the package's files are rolled back."""
        self.during_the_claude_step(lambda: None, reply=lambda report: failed_with_writes(
            report, error="operation_failed", rollback_state="PENDING"))
        summary = installer.operate("install", self.target, apply=True, codex_options=self.codex_options)
        self.assertFalse(summary["ok"], summary)
        self.assertFalse(self.claude_entry(summary)["ok"])
        self.assertNotEqual(self.release_file(self.PLANNER), (self.target / self.PLANNER).read_text())

    def test_an_undo_never_replaces_a_file_swapped_in_after_it_was_checked(self) -> None:
        """Owner fix 3 (r4 HIGH 'undo comparison and mutation are separate operations', install.py:1278, :1293): the
        rename happens only if the entry is still the one whose content was checked. Fails on 1d359e3b: the undo
        renames 0.8.40 over the user's save."""
        self.swap_once_when_undoing(self.PLANNER, "the user's save\n")
        self.settings_fail()
        summary = installer.operate("install", self.target, apply=True, codex_options=self.codex_options)
        self.assertFalse(summary["ok"], summary)
        self.assertEqual("the user's save\n", (self.target / self.PLANNER).read_text())
        self.assertIn(self.PLANNER, self.claude_entry(summary)["left_alone"])

    def test_a_path_with_a_nul_or_that_does_not_encode_is_no_write_report(self) -> None:
        """r5 item 3 (install.py:41, :136, :613-619: such a path raised ValueError past every handler). It stops setup
        as no_write_report and setup still returns its summary. Fails on d946a683: ValueError escapes, or the
        reply is accepted and setup ends ok."""
        bad = (".claude/agents/x\x00y.md", ".claude/agents/x\udc80y.md")
        for field, path in [("writes", p) for p in bad] + [("folders_created", p) for p in bad]:
            with self.subTest(field=field, path=repr(path)):
                if field == "writes":
                    extra = {"path": path, "before": None, "after": "0" * 64, "mode": 0o644}
                else:
                    extra = {"path": path, "device": 1, "inode": 1}
                self.during_the_claude_step(
                    lambda: None, reply=lambda report, field=field, extra=extra: {**report, field: [*report[field], extra]})
                summary = installer.operate("install", self.target, apply=True, codex_options=self.codex_options)
                self.assertFalse(summary["ok"], summary)
                self.assertIn("no_write_report", summary["claude"]["error"])
                git(self.target, "checkout", "--", ".")


if __name__ == "__main__":
    unittest.main()
