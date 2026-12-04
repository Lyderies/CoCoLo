"""Umbrella installer tests (test_install.py), part d.

Part of the 0.8.75 split of test_install.py by test (decision 490; decisions 423/439 precedent). Shared helpers stay in test_install.py; this module runs only the tests defined here.
"""
from __future__ import annotations

import json
import shutil
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))

from test_install import (  # noqa: E402
    PROJECT_CONFIG,
    UmbrellaInstallTestsBase,
    git,
    installer,
    inventory,
)


class UmbrellaInstallTests(UmbrellaInstallTestsBase):

    def test_each_in_progress_operation_is_refused(self) -> None:
        git_dir = self.target / ".git"
        for marker, is_dir in (("CHERRY_PICK_HEAD", False), ("REVERT_HEAD", False), ("REBASE_HEAD", False),
                               ("rebase-merge", True), ("rebase-apply", True), ("sequencer", True),
                               ("BISECT_LOG", False)):
            with self.subTest(marker=marker):
                path = git_dir / marker
                path.mkdir() if is_dir else path.write_text("0" * 40 + "\n")
                with self.assertRaisesRegex(installer.InstallRefused, "in progress"):
                    self.install()
                shutil.rmtree(path) if is_dir else path.unlink()

    def test_failed_second_package_rolls_back_the_first(self) -> None:
        before = inventory(self.target)
        real_run = installer._run

        def failing_claude_apply(script, operation, target, apply, extra):
            if script == installer.CLAUDE_INSTALLER and apply:
                return {"error": "simulated write failure", "exit_code": 2}
            return real_run(script, operation, target, apply, extra)

        installer._run = failing_claude_apply
        self.addCleanup(setattr, installer, "_run", real_run)
        summary = self.install(apply=True)
        self.assertFalse(summary["ok"], summary)
        self.assertEqual(summary["rollback"], [{"package": "codex", "action": "remove", "ok": True}])
        self.assertFalse((self.target / installer.CODEX_MANIFEST).exists())
        after = {path: digest for path, digest in inventory(self.target).items() if path not in PROJECT_CONFIG}
        self.assertEqual(after, before)

    def test_apply_is_refused_when_managed_paths_are_dirty(self) -> None:
        self.install(apply=True)
        git(self.target, "add", ".")
        git(self.target, "commit", "-qm", "install packages")
        managed = self.target / ".claude" / "skills" / "claude-agents" / "SKILL.md"
        managed.write_text(managed.read_text(encoding="utf-8") + "\nlocal edit\n", encoding="utf-8")
        with self.assertRaisesRegex(installer.InstallRefused, "uncommitted changes"):
            installer.operate("remove", self.target, apply=True)

    def test_repository_helper_programs_refuse_before_any_write(self) -> None:
        before = inventory(self.target)
        for key, value in (("filter.planted.clean", "./planted.sh"), ("filter.planted.process", "./p.sh"),
                           ("diff.planted.textconv", "./p.sh"), ("merge.planted.driver", "./p.sh"),
                           ("core.sshCommand", "./p.sh"), ("gpg.program", "./p.sh"),
                           ("gpg.ssh.program", "./p.sh"), ("credential.helper", "./p.sh"),
                           ("core.pager", "./p.sh"), ("sequence.editor", "./p.sh"), ("core.editor", "./p.sh"),
                           ("include.path", "../planted.config"), ("includeIf.gitdir:/.path", "x")):
            with self.subTest(key=key):
                git(self.target, "config", key, value)
                with self.assertRaisesRegex(installer.InstallRefused, "name programs Git would run"):
                    self.install(apply=True)
                self.assertIn(key.lower().split(".")[0], " ".join(installer.repository_helpers(self.target)).lower())
                git(self.target, "config", "--unset", key)
        self.assertEqual(installer.repository_helpers(self.target), [])
        self.assertEqual(inventory(self.target), before)
        # The owner's own hooks path and the settings Git is told to ignore stay allowed.
        git(self.target, "config", "core.hooksPath", ".githooks")
        self.assertEqual(installer.repository_helpers(self.target), [])

    def test_checkout_local_hooks_are_never_committed_and_an_old_tracked_copy_is_untracked(self) -> None:
        installed = self.install(apply=True)
        self.assertTrue(installed["ok"], installed)
        self.assertEqual(installed["codex"]["local_files"], sorted(installer.LOCAL_ONLY))
        hooks = self.target / ".codex" / "hooks.json"
        rendered = hooks.read_bytes()
        self.assertIn(b"/usr/bin/env xcrun_nocache=1", rendered)
        self.assertNotIn(b"git rev-parse", rendered)
        # The rendered hooks and their record are ignored, so they are never a change.
        changed = installer.project_changes(self.target, list(installer.MANAGED_PATHS))
        self.assertNotIn(".codex/hooks.json", changed)
        self.assertNotIn(".codex/orchestration/local-install.json", changed)
        self.assertEqual(installer.commit_paths(self.target, "Install", "x", changed), "committed")
        self.assertEqual(git(self.target, "ls-files", "--", *installer.LOCAL_ONLY).stdout, "")
        self.assertEqual(installer.project_changes(self.target, list(installer.MANAGED_PATHS)), [])
        # Even a missing .gitignore never makes an untracked local file a change.
        (self.target / ".codex" / ".gitignore").rename(self.base / "gitignore")
        self.assertEqual(installer.project_changes(self.target, [".codex/hooks.json"]), [])
        (self.base / "gitignore").rename(self.target / ".codex" / ".gitignore")
        # 0.8.x committed a static hooks file: unchanged, it is no change; once rendered over,
        # the commit takes it out of the index and leaves the file in place.
        hooks.write_text("static\n")
        git(self.target, "add", "-f", ".codex/hooks.json")
        git(self.target, "commit", "-qm", "an earlier release's static hooks")
        self.assertEqual(installer.project_changes(self.target, [".codex/hooks.json"]), [])
        hooks.write_bytes(rendered)
        self.assertEqual(installer.project_changes(self.target, [".codex/hooks.json"]), [".codex/hooks.json"])
        self.assertEqual(installer.commit_paths(self.target, "Untrack", "x", [".codex/hooks.json"]), "committed")
        self.assertEqual(git(self.target, "ls-files", "--", ".codex/hooks.json").stdout, "")
        self.assertEqual(git(self.target, "show", "--name-status", "--format=", "HEAD").stdout.split(),
                         ["D", ".codex/hooks.json"])
        self.assertEqual(hooks.read_bytes(), rendered)
        self.assertEqual(installer.project_changes(self.target, list(installer.MANAGED_PATHS)), [])
        self.assertEqual(git(self.target, "status", "--porcelain").stdout, "")

    def test_install_creates_settings_and_remove_takes_them_away(self) -> None:
        preview = self.install()
        self.assertEqual(preview["claude_settings"]["action"], "create")
        self.assertEqual(preview["claude_settings"]["changed_paths"], [installer.CLAUDE_SETTINGS])
        self.assertFalse((self.target / ".claude" / "settings.json").exists())
        self.assertFalse(self.owner_record_path().exists())
        self.assertTrue(self.install(apply=True)["ok"])
        self.assertEqual(self.settings(), {"permissions": {"deny": installer.deny_rules()}})
        # The record of what install added lives in the owner's state, never in the project.
        self.assertEqual(self.owner_record()["deny"], installer.deny_rules())
        self.assertEqual(oct(self.owner_record_path().stat().st_mode & 0o777), "0o600")
        self.assertEqual(oct(self.owner_record_path().parent.stat().st_mode & 0o777), "0o700")
        self.assertFalse((self.target / installer.LEGACY_RECORD).exists())
        self.assertEqual([path.name for path in self.owner_record_path().parent.iterdir()],
                         [self.owner_record_path().name])  # no staging folder left
        git(self.target, "add", ".")
        git(self.target, "commit", "-qm", "install packages")
        verified = installer.operate("verify", self.target)
        self.assertTrue(verified["claude_settings"]["ready"], verified["claude_settings"])
        removed = installer.operate("remove", self.target, apply=True)
        self.assertTrue(removed["ok"], removed)
        self.assertEqual(removed["claude_settings"]["action"], "remove")
        self.assertFalse((self.target / ".claude" / "settings.json").exists())
        self.assertFalse(self.owner_record_path().exists())

    def test_user_settings_are_kept_and_only_added_entries_are_removed(self) -> None:
        mine = installer.deny_rules()[0]
        user = {
            "model": "opus",
            "permissions": {"allow": ["Bash(npm test *)"], "deny": ["Read(./.env)", mine, 7],
                            "ask": ["Bash(git push *)"]},
            "env": {"FOO": "bar"},
        }
        settings = self.target / ".claude" / "settings.json"
        settings.parent.mkdir()
        settings.write_text(json.dumps(user), encoding="utf-8")
        git(self.target, "add", ".")
        git(self.target, "commit", "-qm", "user settings")
        summary = self.install(apply=True)
        self.assertTrue(summary["ok"], summary)
        self.assertEqual(summary["claude_settings"]["action"], "merge")
        merged = self.settings()
        self.assertEqual(merged["model"], "opus")
        self.assertEqual(merged["env"], {"FOO": "bar"})
        self.assertEqual(merged["permissions"]["allow"], ["Bash(npm test *)"])
        self.assertEqual(merged["permissions"]["ask"], ["Bash(git push *)"])
        self.assertEqual(merged["permissions"]["deny"][:3], ["Read(./.env)", mine, 7])
        self.assertEqual(set(merged["permissions"]["deny"][3:]) | {mine}, set(installer.deny_rules()))
        self.assertNotIn(mine, self.owner_record()["deny"])  # the user had it first, so it stays theirs
        git(self.target, "add", ".")
        git(self.target, "commit", "-qm", "install packages")
        again = self.install(apply=True)  # an update with nothing new changes nothing
        self.assertEqual(again["claude_settings"]["action"], "unchanged")
        removed = installer.operate("remove", self.target, apply=True)
        self.assertTrue(removed["ok"], removed)
        self.assertEqual(json.loads(settings.read_text(encoding="utf-8")), user)

    def test_the_destination_is_compared_again_right_before_the_rename(self) -> None:
        settings = self.target / ".claude" / "settings.json"
        plan = installer.plan_settings(self.target, "install")
        real_write_new = installer._write_new

        def edit_while_staging(directory, name, content, mode):
            real_write_new(directory, name, content, mode)
            if name.startswith(".settings.json."):  # the staged copy now exists; the user edits
                settings.parent.mkdir(exist_ok=True)
                settings.write_text('{"edited": true}', encoding="utf-8")

        with mock.patch.object(installer, "_write_new", edit_while_staging):
            with self.assertRaisesRegex(installer.InstallRefused, "changed while setup ran"):
                installer.apply_settings(self.target, plan)
        self.assertEqual(json.loads(settings.read_text()), {"edited": True})
        self.assertEqual([path.name for path in settings.parent.iterdir()], ["settings.json"])

    def test_an_interrupted_paired_write_recovers(self) -> None:
        plan = installer.plan_settings(self.target, "install")
        self.assertEqual(plan["order"], [installer.OWNER_RECORD, installer.CLAUDE_SETTINGS])
        with mock.patch.object(installer._Project, "publish", side_effect=OSError("simulated failure")):
            with self.assertRaises(OSError):
                installer.apply_settings(self.target, plan)
        # The owner record already claims the entries; the next install adds and owns them.
        self.assertTrue(self.owner_record_path().exists())
        self.assertFalse((self.target / ".claude" / "settings.json").exists())
        installer.apply_settings(self.target, installer.plan_settings(self.target, "install"))
        self.assertEqual(self.settings()["permissions"]["deny"], installer.deny_rules())
        removal = installer.plan_settings(self.target, "remove")
        self.assertEqual(removal["order"], [installer.CLAUDE_SETTINGS, installer.OWNER_RECORD])
        installer.apply_settings(self.target, removal)
        self.assertFalse((self.target / ".claude" / "settings.json").exists())
        self.assertFalse(self.owner_record_path().exists())


if __name__ == "__main__":
    unittest.main()
