"""The umbrella installer upgrades a project whose Claude package is the previous release (0.8.40).

Part of the 0.8.75 split of test_install_claude_upgrade.py by test (decision 490; decisions 423/439 precedent). Shared helpers stay in test_install_claude_upgrade.py; this module runs only the tests defined here.
"""

from __future__ import annotations

import os
import shutil
import signal
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(1, str(Path(__file__).resolve().parents[1] / "scripts"))

from test_install import (  # noqa: E402
    installer, inventory,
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
