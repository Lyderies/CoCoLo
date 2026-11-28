"""Umbrella installer tests (test_install.py), part b.

Part of the 0.8.75 split of test_install.py by test (decision 490; decisions 423/439 precedent). Shared helpers stay in test_install.py; this module runs only the tests defined here.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))

from test_install import (  # noqa: E402
    GIT_ENV,
    UmbrellaInstallTestsBase,
    git,
    installer,
    inventory,
)


class UmbrellaInstallTests(UmbrellaInstallTestsBase):

    def test_unmerged_entries_without_a_merge_are_refused(self) -> None:
        blob = git(self.target, "hash-object", "-w", "README.md").stdout.strip()
        entries = "".join(f"100644 {blob} {stage}\tREADME.md\n" for stage in (1, 2, 3))
        subprocess.run(["git", "-C", str(self.target), "update-index", "--index-info"], input=entries,
                       env=GIT_ENV, text=True, check=True)
        with self.assertRaisesRegex(installer.InstallRefused, "unmerged paths"):
            self.install()

    def test_symlinked_claude_directory_refuses_before_codex_writes(self) -> None:
        elsewhere = self.base / "elsewhere"
        elsewhere.mkdir()
        (self.target / ".claude").symlink_to(elsewhere, target_is_directory=True)
        git(self.target, "add", ".")
        git(self.target, "commit", "-qm", "symlinked .claude")
        before = inventory(self.target)
        self.assert_refused_before_any_write(self.install(apply=True), before)
        self.assertEqual(list(elsewhere.iterdir()), [])

    # Python and Git run isolated

    @__import__('test_framework').requirements('S13H-2', why_not_scenario='Bootstrap isolation contract, including historical and negative argv controls.')
    def test_package_installers_run_isolated_in_the_real_interpreter(self) -> None:
        seen: list[list[str]] = []
        real_run = subprocess.run

        def spy(command, *args, **kwargs):
            seen.append([str(part) for part in command])
            return real_run(command, *args, **kwargs)

        with mock.patch.object(installer.subprocess, "run", spy):
            self.install()
        pythons = [command for command in seen if command[0] == installer._python()]
        self.assertEqual(len(pythons), 2)
        for command in pythons:
            self.assertEqual(command[1:6], ["-I", "-B", "-S", "-X", "pycache_prefix=/dev/null"])
        trusted = installer.git_executable([self.target])
        gits = [command for command in seen if os.path.basename(command[0]) == "git"]
        self.assertTrue(gits)
        for command in gits:
            self.assertEqual(command[0], trusted, command)  # never a PATH lookup
            if command[1] == "-C":  # the installer's own calls; git_plumbing's carry its options
                self.assertEqual(command[3:3 + len(installer.GIT_SAFE)], list(installer.GIT_SAFE), command)
        for option in ("core.hooksPath=/dev/null", "core.fsmonitor=false", "commit.gpgSign=false",
                       "tag.gpgSign=false", "gc.auto=0", "maintenance.auto=false"):
            self.assertIn(option, installer.GIT_SAFE)

    def test_partial_clones_and_promisor_remotes_are_refused(self) -> None:
        for key, value in (("extensions.partialClone", "origin"), ("remote.origin.promisor", "true"),
                           ("remote.origin.partialclonefilter", "blob:none")):
            with self.subTest(key=key):
                git(self.target, "config", key, value)
                with self.assertRaisesRegex(installer.InstallRefused, "partial clone or names a promisor"):
                    self.install(apply=True)
                with self.assertRaisesRegex(installer.InstallRefused, "partial clone"):
                    installer.commit_paths(self.target, "m", "d", ["README.md"])
                git(self.target, "config", "--unset", key)

    def test_an_entry_install_added_and_no_longer_wants_is_removed_on_update(self) -> None:
        self.assertTrue(self.install(apply=True)["ok"])
        record = self.owner_record()
        record["deny"].append("Bash(*.codex/orchestration/cli.py retired-command)")
        self.owner_record_path().write_text(json.dumps(record))
        data = self.settings()
        data["permissions"]["deny"].append("Bash(*.codex/orchestration/cli.py retired-command)")
        (self.target / ".claude" / "settings.json").write_text(json.dumps(data))
        git(self.target, "add", ".")
        git(self.target, "commit", "-qm", "install packages")
        # An earlier release generated the retired rule; this one no longer wants it.
        with mock.patch.object(installer, "HISTORICAL_OWNER_ONLY",
                               (*installer.HISTORICAL_OWNER_ONLY, "retired-command")):
            self.assertTrue(self.install(apply=True)["ok"])
        self.assertEqual(self.settings()["permissions"]["deny"], installer.deny_rules())

    def test_an_earlier_versions_project_record_is_migrated_once(self) -> None:
        self.assertTrue(self.install(apply=True)["ok"])
        # Make the install look like an earlier version's: its record in the project only.
        record = self.owner_record()
        self.owner_record_path().unlink()
        legacy = self.legacy_record([*record["deny"], "Bash(curl *)"])
        legacy_data = json.loads(legacy.read_text())
        legacy_data.update(created_settings_file=True, created_permissions=True, created_deny=True)
        legacy.write_text(json.dumps(legacy_data))
        git(self.target, "add", ".")
        git(self.target, "commit", "-qm", "an earlier version's install")
        preview = self.install()
        self.assertIn(installer.LEGACY_RECORD, preview["claude_settings"]["changed_paths"])  # a deletion to commit
        self.assertTrue(self.install(apply=True)["ok"])
        self.assertFalse(legacy.exists())
        self.assertEqual(self.owner_record()["deny"], installer.deny_rules())  # Bash(curl *) never owned
        git(self.target, "add", "-A")
        git(self.target, "commit", "-qm", "migrated")
        self.assertTrue(installer.operate("remove", self.target, apply=True)["ok"])
        self.assertFalse((self.target / ".claude" / "settings.json").exists())

    def test_historical_generated_rules_count_as_the_installers(self) -> None:
        generated = installer.generated_rules()
        self.assertTrue(set(installer.deny_rules()) <= generated)
        for name in installer.HISTORICAL_OWNER_ONLY:
            self.assertIn(f"Bash(*.codex/orchestration/cli.py {name} *)", generated)
        self.assertIn("Edit(/.claude/agent-orchestration-permissions.json)", generated)
        self.assertNotIn("Edit(/.claude/agent-orchestration-permissions.json)", installer.deny_rules())
        self.assertNotIn("Bash(curl *)", generated)

    def test_settings_changed_after_planning_are_never_overwritten(self) -> None:
        plan = installer.plan_settings(self.target, "install")
        settings = self.target / ".claude" / "settings.json"
        settings.parent.mkdir()
        settings.write_text(json.dumps({"permissions": {"deny": ["Bash(rm *)"]}}), encoding="utf-8")
        with self.assertRaisesRegex(installer.InstallRefused, "changed while setup ran"):
            installer.apply_settings(self.target, plan)
        self.assertEqual(json.loads(settings.read_text()), {"permissions": {"deny": ["Bash(rm *)"]}})
        self.assertFalse(self.owner_record_path().exists())
        # Applying replans from the current files, so the edit is kept.
        installer.apply_settings(self.target, installer.plan_settings(self.target, "install"))
        self.assertEqual(self.settings()["permissions"]["deny"][0], "Bash(rm *)")

    def test_a_symlinked_settings_file_is_refused(self) -> None:
        elsewhere = self.base / "elsewhere.json"
        elsewhere.write_text("{}", encoding="utf-8")
        (self.target / ".claude").mkdir()
        (self.target / ".claude" / "settings.json").symlink_to(elsewhere)
        git(self.target, "add", ".")
        git(self.target, "commit", "-qm", "symlinked settings")
        before = inventory(self.target)
        summary = self.install(apply=True)
        self.assertIn("symlink", summary["claude_settings"]["error"])
        self.assert_refused_before_any_write(summary, before)
        self.assertEqual(elsewhere.read_text(), "{}")

    def test_verify_warns_about_hooks_in_the_claude_settings(self) -> None:
        self.assertTrue(self.install(apply=True)["ok"])
        settings = self.target / ".claude" / "settings.json"
        self.assertNotIn("warnings", installer.verify_settings(self.target))
        data = json.loads(settings.read_text())
        data["hooks"] = {"PreToolUse": [{"hooks": [{"type": "command", "command": "true"}]}]}
        settings.write_text(json.dumps(data))
        report = installer.verify_settings(self.target)
        self.assertIn("defines hooks, which the installer did not write", report["warnings"][0])

    def test_verify_reports_missing_deny_rules(self) -> None:
        self.assertTrue(self.install(apply=True)["ok"])
        data = self.settings()
        dropped = data["permissions"]["deny"].pop()
        (self.target / ".claude" / "settings.json").write_text(json.dumps(data))
        git(self.target, "add", ".")
        git(self.target, "commit", "-qm", "install packages")
        verified = installer.operate("verify", self.target)
        self.assertFalse(verified["ready"])
        self.assertEqual(verified["claude_settings"]["missing"], [dropped])
        self.assertIn("required_action", verified["claude_settings"])


if __name__ == "__main__":
    unittest.main()
