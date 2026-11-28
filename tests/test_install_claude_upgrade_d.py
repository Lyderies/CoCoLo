"""The umbrella installer upgrades a project whose Claude package is the previous release (0.8.40).

Part of the 0.8.75 split of test_install_claude_upgrade.py by test (decision 490; decisions 423/439 precedent). Shared helpers stay in test_install_claude_upgrade.py; this module runs only the tests defined here.
"""

from __future__ import annotations

import json
import os
import shutil
import signal
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(1, str(Path(__file__).resolve().parents[1] / "scripts"))

from test_install import (  # noqa: E402
    git, installer, inventory,
)

from setup_wizard import steps  # noqa: E402


from test_install_claude_upgrade import (  # noqa: E402
    ClaudeUpgradeTestsBase,
    failed_with_writes,
    sha,
)


class ClaudeUpgradeTests(ClaudeUpgradeTestsBase):

    def test_a_claude_update_that_applied_and_then_reported_failure_is_restored(self) -> None:
        before = inventory(self.target)
        real_run = installer._run

        def applies_then_fails(script, operation, target, apply, extra):
            report = real_run(script, operation, target, apply, extra)
            if script == installer.CLAUDE_INSTALLER and apply:
                return failed_with_writes(report, error="operation_failed")
            return report

        self.patch("_run", applies_then_fails)
        summary = installer.operate("install", self.target, apply=True, codex_options=self.codex_options)
        self.assert_stays_on_the_previous_install(summary, before)

    def test_an_owned_folder_swapped_for_a_symlink_is_refused_and_nothing_outside_is_touched(self) -> None:
        outside = self.base / "outside"
        (outside / "agents").mkdir(parents=True)
        sentinel = outside / "agents" / "claude_agents_planner.md"
        sentinel.write_text("outside content\n")
        stray = outside / "stray.txt"
        stray.write_text("stray\n")
        real_run = installer._run

        def swaps_the_folder_then_fails(script, operation, target, apply, extra):
            report = real_run(script, operation, target, apply, extra)
            if script == installer.CLAUDE_INSTALLER and apply:
                (self.target / ".claude").rename(self.base / "claude-moved")
                (self.target / ".claude").symlink_to(outside, target_is_directory=True)
                return failed_with_writes(report, error="operation_failed")
            return report

        self.patch("_run", swaps_the_folder_then_fails)
        summary = installer.operate("install", self.target, apply=True, codex_options=self.codex_options)
        self.assertFalse(summary["ok"], summary)
        self.assertEqual("outside content\n", sentinel.read_text())
        self.assertEqual("stray\n", stray.read_text())
        self.assertEqual({"agents/claude_agents_planner.md", "stray.txt"},
                         {p.relative_to(outside).as_posix() for p in outside.rglob("*") if p.is_file()})
        (claude,) = [r for r in summary["rollback"] if r["package"] == "claude"]
        self.assertFalse(claude["ok"], claude)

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

    def test_a_special_file_at_an_owned_path_is_refused_without_being_opened(self) -> None:
        (self.target / ".claude/agents").mkdir(exist_ok=True)
        fifo = self.target / ".claude/agents/claude_agents_extra.md"
        os.mkfifo(fifo)

        def alarm(signum, frame):
            raise AssertionError("the snapshot blocked on a FIFO")

        previous = signal.signal(signal.SIGALRM, alarm)
        self.addCleanup(signal.signal, signal.SIGALRM, previous)
        signal.alarm(10)
        self.addCleanup(signal.alarm, 0)
        with self.assertRaises(installer.InstallRefused) as caught:
            installer._snapshot(self.target, "claude", {"changed_paths": [".claude/agents/claude_agents_extra.md"]})
        self.assertIn("not a regular file", str(caught.exception))
        message, known = steps.installer_refusal(str(caught.exception).lower(), "manual")
        self.assertTrue(known, message)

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

    def test_an_update_that_wrote_nothing_never_undoes_a_change_made_while_it_ran(self) -> None:
        """Owner fix 1 (r4: 'an already-current update ... creates a false journal entry'): the package reports no
        write, so nothing of its is undone. Fails on 1d359e3b: the read-back sees the user's edit and undoes it."""
        done = installer.operate("install", self.target, apply=True, codex_options=self.codex_options)
        self.assertTrue(done["ok"], done)
        self.commit("current release")
        planner = self.target / self.PLANNER
        self.during_the_claude_step(lambda: planner.write_text("the user's edit\n"))
        calls = self.settings_fail()
        summary = installer.operate("install", self.target, apply=True, codex_options=self.codex_options)
        self.assertFalse(summary["ok"], summary)
        self.assertEqual("the user's edit\n", planner.read_text())
        # r5 item 1: a changed owned path the report leaves out stops setup at once and is named, never ok.
        self.assertEqual([], calls)
        claude = self.claude_entry(summary)
        self.assertFalse(claude["ok"], claude)
        self.assertIn(self.PLANNER, claude["left_alone"])

    def test_a_project_folder_that_changes_identity_during_a_step_stops_setup_at_once(self) -> None:
        """Owner fix 2 (r4 MEDIUM: a failed read-back was swallowed and later steps ran to ok=True, install.py:1449,
        :1466). Fails on 1d359e3b: the settings step runs on the replacement folder and setup ends ok."""
        moved = self.base / "target-before-the-swap"

        def replace_the_project_folder() -> None:
            self.target.rename(moved)
            shutil.copytree(moved, self.target, symlinks=True)

        calls = []
        real_settings = installer.apply_settings
        self.patch("apply_settings", lambda target, plan: (calls.append(target), real_settings(target, plan))[1])
        self.during_the_claude_step(replace_the_project_folder)
        summary = installer.operate("install", self.target, apply=True, codex_options=self.codex_options)
        self.assertFalse(summary["ok"], summary)
        self.assertFalse(summary["applied"], summary)
        self.assertEqual([], calls)
        self.assertIn("unsafe_or_unavailable_path", summary["claude"]["error"])
        self.assertIn("project_folder_changed", summary["claude"]["error"])  # r5 item 5: its own remedy
        self.assertFalse(self.claude_entry(summary)["ok"])
        self.assertTrue(steps.rollback_incomplete(summary))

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

    def test_the_pending_marker_is_never_undone_while_a_lock_is_held(self) -> None:
        """GUARD of owner fix 4 (r4 MEDIUM 'control cleanup can erase the pending marker before discovering an
        unsafe lock', install.py:1249). The package never reports its marker as a write to undo, so no operate
        flow reaches this. It passes on 1d359e3b only because that journal format never matches a digest."""
        pending, lock = installer.CLAUDE_CONTROL
        for case in ("lock changed by another run", "lock held by another run"):
            with self.subTest(case=case):
                snapshot = installer._snapshot(self.target, "claude", {"changed_paths": []})
                marker, token = b'{"marker": 1}\n', b"our token\n"
                (self.target / pending).write_bytes(marker)
                (self.target / lock).write_bytes(b"another run's token\n")
                entries = {pending: (None, sha(marker))}
                if case == "lock changed by another run":
                    entries[lock] = (None, sha(token))
                ok, left = installer._undo(self.target, "claude", snapshot,
                                           {"entries": entries, "created": [], "left": []})
                self.assertFalse(ok)
                self.assertEqual(marker, (self.target / pending).read_bytes())
                self.assertIn(pending, left)
                (self.target / pending).unlink()
                (self.target / lock).unlink()


if __name__ == "__main__":
    unittest.main()
