"""The umbrella installer upgrades a project whose Claude package is the previous release (0.8.40). (part e)

Part of the 0.8.75 split of test_install_claude_upgrade.py by test (decision 490; decisions 423/439 precedent). Shared helpers stay in test_install_claude_upgrade.py; this module runs only the tests defined here.
"""

from __future__ import annotations

import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(1, str(Path(__file__).resolve().parents[1] / "scripts"))

from test_install import (  # noqa: E402
    PROJECT_CONFIG, installer, inventory, isolate_home, isolate_initialized_home, make_target,
)

from setup_wizard import steps  # noqa: E402

from test_install_claude_upgrade import (  # noqa: E402
    failed_with_writes,
    fast_installers,
)


class FreshInstallFailureTests(unittest.TestCase):
    def setUp(self) -> None:
        fast_installers(self)
        self.base = Path(tempfile.mkdtemp(dir=os.path.realpath(tempfile.gettempdir())))
        self.addCleanup(shutil.rmtree, self.base, ignore_errors=True)
        # Git builds the repository before the fresh install being tested.
        # Keep the permanent process guard active and the install home empty.
        isolate_initialized_home(self, self.base / "fixture-home")
        self.target, self.codex_options = make_target(self.base)
        isolate_home(self, self.base / "home")
        self.assertEqual([], list((self.base / "home").iterdir()))

    def patch_run(self, reply: dict, damage=None, carry_writes: bool = False) -> None:
        real_run = installer._run

        def run(script, operation, target, apply, extra):
            report = real_run(script, operation, target, apply, extra)
            if script == installer.CLAUDE_INSTALLER and apply:
                if damage:
                    damage()
                return failed_with_writes(report, **reply) if carry_writes else reply
            return report

        original = installer._run
        installer._run = run
        self.addCleanup(setattr, installer, "_run", original)

    def test_a_failed_fresh_install_is_undone_and_says_so(self) -> None:
        before = {p: d for p, d in inventory(self.target).items() if p not in PROJECT_CONFIG}
        self.patch_run({"error": "operation_failed", "exit_code": 2}, carry_writes=True)
        summary = installer.operate("install", self.target, apply=True, codex_options=self.codex_options)
        self.assertFalse(summary["ok"], summary)
        (claude,) = [r for r in summary["rollback"] if r["package"] == "claude"]
        self.assertTrue(claude["ok"], claude)
        self.assertEqual(before, {p: d for p, d in inventory(self.target).items() if p not in PROJECT_CONFIG})

    def test_a_failed_fresh_install_that_cannot_be_undone_is_reported_incomplete(self) -> None:
        planner = self.target / ".claude/agents/claude_agents_planner.md"
        self.patch_run({"error": "operation_failed", "rollback_state": "pending", "exit_code": 2},
                       damage=lambda: (self.target / ".claude/claude-agents/install-pending.json").write_text("{}\n"))
        summary = installer.operate("install", self.target, apply=True, codex_options=self.codex_options)
        self.assertFalse(summary["ok"], summary)
        self.assertTrue(steps.rollback_incomplete(summary))
        message, known = steps.installer_refusal(steps.raw(summary), "manual", steps.rollback_incomplete(summary))
        self.assertNotIn("Nothing was changed", message)
        self.assertTrue(planner.exists())  # kept for the owner to inspect, never silently deleted


    def claude_entry(self, summary: dict) -> dict:
        (claude,) = [r for r in summary["rollback"] if r["package"] == "claude"]
        return claude

    def test_a_folder_the_run_created_that_now_holds_a_users_file_is_kept_and_named(self) -> None:
        """Owner fix 3 (r4: folder cleanup failures were swallowed, install.py:1256, :1260). Fails on 1d359e3b: the
        rmdir failure is ignored and the rollback says ok."""
        notes = self.target / ".claude/skills/claude-agents/notes.md"
        self.patch_run({"error": "operation_failed"}, damage=lambda: notes.write_text("mine\n"), carry_writes=True)
        summary = installer.operate("install", self.target, apply=True, codex_options=self.codex_options)
        self.assertEqual("mine\n", notes.read_text())
        claude = self.claude_entry(summary)
        self.assertFalse(claude["ok"], claude)
        self.assertIn(".claude/skills/claude-agents", claude["left_alone"])

    def test_a_folder_the_run_created_and_the_user_replaced_is_not_removed(self) -> None:
        """Owner fix 3 (folder cleanup by identity, r4 MEDIUM install.py:1224, :1259). Fails on 1d359e3b: the empty
        folder the user put in its place is removed by name."""
        folder = self.target / ".claude/skills/claude-agents"

        def replace_folder() -> None:
            folder.rename(self.base / "moved-skill")
            folder.mkdir()

        self.patch_run({"error": "operation_failed"}, damage=replace_folder, carry_writes=True)
        summary = installer.operate("install", self.target, apply=True, codex_options=self.codex_options)
        self.assertTrue(folder.is_dir())
        self.assertIn(".claude/skills/claude-agents", self.claude_entry(summary)["left_alone"])

    def test_an_undo_never_removes_a_file_swapped_in_after_it_was_checked(self) -> None:
        """Owner fix 3 (unlink by descriptor identity, install.py:1284). Fails on 1d359e3b: the undo unlinks the
        user's new file by name."""
        planner = ".claude/agents/claude_agents_planner.md"
        real_read, real_undo = installer._read_file, installer._undo
        state = {"armed": False, "done": False}

        def undo(*args, **kwargs):
            state["armed"] = True
            return real_undo(*args, **kwargs)

        def read(folder, name, *args, **kwargs):
            result = real_read(folder, name, *args, **kwargs)
            if state["armed"] and not state["done"] and name == "claude_agents_planner.md":
                state["done"] = True
                fresh = self.target / ".claude/agents/.editor-save"
                fresh.write_text("the user's save\n")
                os.replace(fresh, self.target / planner)
            return result

        for name, value in (("_undo", undo), ("_read_file", read)):
            self.addCleanup(setattr, installer, name, getattr(installer, name))
            setattr(installer, name, value)
        self.patch_run({"error": "operation_failed"}, carry_writes=True)
        summary = installer.operate("install", self.target, apply=True, codex_options=self.codex_options)
        self.assertEqual("the user's save\n", (self.target / planner).read_text())
        self.assertIn(planner, self.claude_entry(summary)["left_alone"])

    def test_a_folder_this_run_did_not_create_is_never_removed(self) -> None:
        """Owner fix 3, on the real Claude producer report (r5: the earlier version supplied folders_created itself,
        so the folder survived by construction): .claude and .claude/skills exist (empty) before a fresh install
        that fails; the undo removes the folders the package made and keeps those. GUARD: green on 1d359e3b
        too, which inferred folders by reading back."""
        keep = self.target / ".claude/skills"
        keep.mkdir(parents=True)
        self.patch_run({"error": "operation_failed"}, carry_writes=True)
        summary = installer.operate("install", self.target, apply=True, codex_options=self.codex_options)
        claude = self.claude_entry(summary)
        self.assertTrue(claude["ok"], claude)
        self.assertTrue(keep.is_dir())
        self.assertFalse((self.target / ".claude/skills/claude-agents").exists())
        self.assertFalse((self.target / ".claude/agents").exists())

    @unittest.skipIf(os.geteuid() == 0, "root is not refused a folder search, so the stat would not fail")
    def test_a_folder_that_cannot_be_examined_is_named_and_the_rollback_goes_on(self) -> None:
        """r5 item 2 (install.py:439: a stat error other than FileNotFoundError escaped and aborted the rollback). A
        folder the run created sits in a folder that can be read but not searched. Fails on d946a683:
        PermissionError escapes operate; on 1d359e3b the folder is not named."""
        skills = self.target / ".claude/skills"

        def unsearchable() -> None:
            skills.chmod(0o444)

        self.addCleanup(lambda: skills.exists() and skills.chmod(0o755))
        self.patch_run({"error": "operation_failed"}, damage=unsearchable, carry_writes=True)
        summary = installer.operate("install", self.target, apply=True, codex_options=self.codex_options)
        claude = self.claude_entry(summary)
        self.assertFalse(claude["ok"], claude)
        self.assertIn(".claude/skills/claude-agents", claude["left_alone"])
        self.assertFalse((self.target / ".claude/agents/claude_agents_planner.md").exists())  # the rest was undone
        self.assertEqual(["claude", "codex"], [entry["package"] for entry in summary["rollback"]])

    @unittest.skipIf(os.geteuid() == 0, "a read-only folder does not stop root, so the package's write would not fail")
    def test_a_real_codex_failure_partway_is_undone_from_the_packages_own_report(self) -> None:
        """Owner fix 1 and 6, a real mid-step failure through the package (no faked reply): the Codex package writes
        its .agents files, then cannot create .codex/agents; setup undoes exactly what it reports. Fails on
        1d359e3b only at the write report (the reply has none); the undo itself worked there too, because
        nothing else writes while the step runs."""
        before = inventory(self.target)
        # S13H-U2 publishes .codex/orchestration/.cocolo-bytecode first, so a read-only .codex would fail before any
        # write. The read-only folder is now .codex/agents (an existing folder the package cannot write into): the
        # bytecode folder and the .agents files are written, then the agent files fail.
        codex_agents = self.target / ".codex/agents"
        codex_agents.mkdir(parents=True)
        codex_agents.chmod(0o555)
        self.addCleanup(codex_agents.chmod, 0o755)
        summary = installer.operate("install", self.target, apply=True, codex_options=self.codex_options)
        self.assertFalse(summary["ok"], summary)
        self.assertIn("error", summary["codex"])
        self.assertTrue(summary["codex"].get("writes"), summary["codex"])  # it really wrote before failing
        self.assertEqual([{"package": "codex", "action": "restore", "ok": True}], summary["rollback"])
        self.assertEqual(before, inventory(self.target))
        self.assertFalse((self.target / ".agents").exists())


if __name__ == "__main__":
    unittest.main()
