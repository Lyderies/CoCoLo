"""Part 2 of the 0.8.76 split of test_install_claude_upgrade_d.py by test (decision 528; decisions 423/439/490 precedent): the tests moved here run exactly once, verbatim; helpers and the other tests stay in test_install_claude_upgrade_d.py."""
from __future__ import annotations

import json
import shutil
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(1, str(Path(__file__).resolve().parents[1] / "scripts"))
from test_install import (  # noqa: E402
    git, installer,
)
from setup_wizard import steps  # noqa: E402
from test_install_claude_upgrade import (  # noqa: E402
    sha,
)
from test_install_claude_upgrade_d import ClaudeUpgradeTests as _HomeClaudeUpgradeTests  # noqa: E402


class ClaudeUpgradeTests(_HomeClaudeUpgradeTests):
    def test_after_a_kept_rollback_the_advised_steps_make_setup_work_again(self) -> None:
        real_run = installer._run
        pending = self.target / ".claude/claude-agents/install-pending.json"
        lock = self.target / ".claude/claude-agents/install.lock"
        state = {"fail": True}

        def kept_once(script, operation, target, apply, extra):
            report = real_run(script, operation, target, apply, extra)
            if script == installer.CLAUDE_INSTALLER and apply and state["fail"]:
                pending.write_text("{}\n")
                lock.write_text("token\n")
                (self.target / ".claude/agents/claude_agents_planner.md").write_text("half written\n")
                return {"error": "operation_failed", "rollback_state": "pending", "exit_code": 2}
            return report

        self.patch("_run", kept_once)
        first = installer.operate("install", self.target, apply=True, codex_options=self.codex_options)
        self.assertFalse(first["ok"], first)
        state["fail"] = False
        # The kept note says what to do; the wizard shows it.
        (claude,) = [r for r in first["rollback"] if r["package"] == "claude"]
        for advised in (".claude/claude-agents/install-pending.json", ".claude/claude-agents/install.lock",
                        "run setup again"):
            self.assertIn(advised, claude["note"])
        self.assertIn(claude["note"], steps.rollback_notes(first))
        # Run again without following the advice: refused before anything is written, for exactly this reason
        # (the kept files are uncommitted changes under .claude), never for some other known one.
        with self.assertRaises(installer.InstallRefused) as stuck:
            installer.operate("install", self.target, apply=True, codex_options=self.codex_options)
        self.assertEqual("managed paths (.codex, .agents, .claude) have uncommitted changes", str(stuck.exception))
        message, known = steps.installer_refusal(str(stuck.exception).lower(), "manual")
        self.assertTrue(known)
        self.assertTrue(message.startswith("Managed paths (.codex, .agents, .claude) have uncommitted changes"), message)
        # The advised steps: put the package files back from Git and remove the two control files.
        git(self.target, "checkout", "--", ".claude")
        pending.unlink()
        lock.unlink()
        again = installer.operate("install", self.target, apply=True, codex_options=self.codex_options)
        self.assertTrue(again["ok"] and again["applied"], again)

    def test_a_manifest_that_is_a_symlink_is_not_followed(self) -> None:
        outside = self.base / "outside-manifest.json"
        outside.write_text(json.dumps({"files": {".codex/from-outside.txt": "0" * 64}}))
        manifest = self.target / ".codex/orchestration/install-manifest.json"
        manifest.unlink()
        manifest.symlink_to(outside)
        for name, relative in (("codex", ".codex/from-outside.txt"),):
            self.assertNotIn(relative, installer._owned_paths(self.target, name, {}))

    def test_a_users_edit_to_a_package_file_while_the_step_runs_is_left_alone_and_named(self) -> None:
        """Owner fix 1 (r4 HIGH 'observation is not write authority'): an edit made after the package wrote a file,
        before setup looked, is the user's: a later failure leaves it and names it. Fails on 1d359e3b: the
        read-back records the edit as the run's own write, and the undo overwrites it with 0.8.40."""
        planner = self.target / self.PLANNER
        self.during_the_claude_step(lambda: planner.write_text("the user's edit while the update ran\n"))
        self.settings_fail()
        summary = installer.operate("install", self.target, apply=True, codex_options=self.codex_options)
        self.assertFalse(summary["ok"], summary)
        self.assertEqual("the user's edit while the update ran\n", planner.read_text())
        claude = self.claude_entry(summary)
        self.assertFalse(claude["ok"], claude)
        self.assertIn(self.PLANNER, claude["left_alone"])
        self.assertEqual(self.release_file(self.SKILL), (self.target / self.SKILL).read_text())

    def test_a_refused_undo_never_recreates_a_folder_the_user_deleted(self) -> None:
        """Owner fix 3 (r4 MEDIUM, install.py:1272). Fails on 1d359e3b: the undo makes the folder again before it
        finds the file gone, and leaves it behind empty. The folder holds files the update wrote, and it is deleted
        after setup checked the write report (in the failing settings step), so only the undo-time guard can keep
        it from being made again (r5: the earlier version was pruned by the check and never reached the undo)."""
        agents = (self.target / self.PLANNER).parent

        def deletes_then_fails(target, plan):
            shutil.rmtree(agents)
            raise installer.InstallRefused("simulated settings failure")

        self.patch("apply_settings", deletes_then_fails)
        summary = installer.operate("install", self.target, apply=True, codex_options=self.codex_options)
        self.assertFalse(summary["ok"], summary)
        self.assertFalse(agents.exists())
        self.assertIn(self.PLANNER, self.claude_entry(summary)["left_alone"])

    def test_a_reported_new_file_that_was_never_saved_is_left_alone_not_deleted(self) -> None:
        """r5 item 1 (install.py:231-232, :386-389: a before=null path that was not snapshotted was accepted and could
        be deleted by the undo). Fails on d946a683: the user's own agent file is unlinked."""
        mine = self.target / ".claude/agents/my_agent.md"
        mine.write_text("the user's own agent\n")
        self.commit("user agent")
        entry = {"path": ".claude/agents/my_agent.md", "before": None, "after": sha(mine.read_bytes()), "mode": 0o644}
        self.during_the_claude_step(lambda: None, reply=lambda report: {**report, "writes": [*report["writes"], entry]})
        self.settings_fail()
        summary = installer.operate("install", self.target, apply=True, codex_options=self.codex_options)
        self.assertFalse(summary["ok"], summary)
        self.assertEqual("the user's own agent\n", mine.read_text())
        self.assertIn(".claude/agents/my_agent.md", self.claude_entry(summary)["left_alone"])


for _name in dir(_HomeClaudeUpgradeTests):  # every other test of ClaudeUpgradeTests runs in test_install_claude_upgrade_d
    if _name.startswith("test") and _name not in vars(ClaudeUpgradeTests):
        setattr(ClaudeUpgradeTests, _name, None)
del _HomeClaudeUpgradeTests
