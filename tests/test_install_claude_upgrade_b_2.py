"""Part 2 of the 0.8.76 split of test_install_claude_upgrade_b.py by test (decision 528; decisions 423/439/490 precedent): the tests moved here run exactly once, verbatim; helpers and the other tests stay in test_install_claude_upgrade_b.py."""
from __future__ import annotations

import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(1, str(Path(__file__).resolve().parents[1] / "scripts"))
from test_install import (  # noqa: E402
    git, installer,
)
from test_install_claude_upgrade import (  # noqa: E402
    failed_with_writes,
)
from test_install_claude_upgrade_b import ClaudeUpgradeTests as _HomeClaudeUpgradeTests  # noqa: E402


class ClaudeUpgradeTests(_HomeClaudeUpgradeTests):
    def test_a_tampered_previous_file_is_refused_at_preview(self) -> None:
        path = self.target / ".claude/agents/claude_agents_planner.md"
        path.write_text(path.read_text() + "\nextra\n")
        git(self.target, "commit", "-qam", "tamper")
        preview = installer.operate("install", self.target, codex_options=self.codex_options)
        self.assertFalse(preview["ok"], preview)
        self.assertEqual("managed_file_modified", preview["claude"]["error"])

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


for _name in dir(_HomeClaudeUpgradeTests):  # every other test of ClaudeUpgradeTests runs in test_install_claude_upgrade_b
    if _name.startswith("test") and _name not in vars(ClaudeUpgradeTests):
        setattr(ClaudeUpgradeTests, _name, None)
del _HomeClaudeUpgradeTests
