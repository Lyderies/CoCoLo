"""Umbrella installer tests (test_install.py), part c.

Part of the 0.8.75 split of test_install.py by test (decision 490; decisions 423/439 precedent). Shared helpers stay in test_install.py; this module runs only the tests defined here.
"""
from __future__ import annotations

import errno
import json
import os
import subprocess
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))

from test_install import (  # noqa: E402
    PROJECT_CONFIG,
    UmbrellaInstallTestsBase,
    git,
    installed_base,
    installer,
    interpreter_trusted,
    inventory,
    make_target,
    outside_temporary_folders,
    own_owner_state,
    sys,
)


@unittest.skipUnless(interpreter_trusted(), "this machine's Python cannot be named by the Codex rule")
class OwnerCommandsFromThisCheckoutTests(unittest.TestCase):
    """Owner commands run from this checkout's package with --project-root behave as the
    project's own copy would, and install-codex-rule copies exactly this checkout's runtime."""

    def setUp(self) -> None:
        self.enterContext(own_owner_state())  # D1712
        outside = outside_temporary_folders()
        if outside is None:
            self.skipTest("no folder outside the temporary roots is available")
        self.base, _ = installed_base(self, "installed-packages-owner", self.build_installed,
                                      prefix="agent-orch-test-", directory=outside, initialized=True)
        self.home = self.base / "home"
        self.target = self.base / "target"
        self.installed_cli = self.target / ".codex" / "orchestration" / "cli.py"

    def build_installed(self, base: Path) -> None:
        target, codex_options = make_target(base)
        installed = installer.operate("install", target, apply=True, codex_options=codex_options)
        self.assertTrue(installed["ok"], installed)
        git(target, "add", "-A")
        git(target, "commit", "-qm", "install packages")

    def run_cli(self, cli: Path, *args: str) -> dict:
        # Without CODEX_THREAD_ID, so host-command never reads real Codex session records
        # when the tests themselves run inside a Codex session.
        environment = {key: value for key, value in os.environ.items() if key != "CODEX_THREAD_ID"}
        completed = subprocess.run([os.path.realpath(sys.executable), "-I", "-B", "-S", "-X",
                                    "pycache_prefix=/dev/null", str(cli), *args],
                                   capture_output=True, text=True, stdin=subprocess.DEVNULL,
                                   env=environment)
        return json.loads(completed.stdout)

    def test_host_command_matches_and_the_rule_lifecycle_copies_this_checkout(self) -> None:
        clone = installer.attest.clone_cli()
        root = ["--project-root", str(self.target)]
        # Under a test HOME both copies answer alike: the runtime's account-home check refuses it.
        before = self.run_cli(clone, "host-command", *root)
        self.assertEqual(before, self.run_cli(self.installed_cli, "host-command", *root))
        self.assertEqual(before["codex_rule"], "unsupported")
        self.assertIn("HOME is not this account's home folder", before["reason"])
        # The real rule lifecycle, in process, with the account's home pointed at the test home.
        from codex_agents import host_commands
        from codex_agents.runtime_files import RUNTIME_FILES
        environ = {"HOME": str(self.home)}
        with mock.patch.object(host_commands, "account_home", return_value=self.home):
            self.assertEqual(host_commands.rule_status(self.target, environ), "missing")
            written = host_commands.install_rule(self.target, environ)
            self.assertEqual(written["codex_rule"], "created", written)
            copy = Path(written["runtime_copy"])
            self.assertTrue(str(copy).startswith(str(self.home / ".codex" / "agent-orchestration")))
            for relative in RUNTIME_FILES:  # the copy is exactly this checkout's runtime
                self.assertEqual((copy / ".codex/orchestration" / relative).read_bytes(),
                                 (installer.ORCHESTRATION / relative).read_bytes(), relative)
            self.assertEqual(host_commands.rule_status(self.target, environ), "installed")
            self.assertEqual(host_commands.argv_prefix(self.target, environ=environ)[-1],
                             str(copy / ".codex" / "orchestration" / "cli.py"))
            removed = host_commands.remove_rule(self.target, environ)
            self.assertIn(str(host_commands.rule_path(self.target, environ)), removed)
            self.assertFalse(copy.exists())
            self.assertEqual(host_commands.rule_status(self.target, environ), "missing")

    def test_configure_owner_key_writes_the_same_record_from_either_copy(self) -> None:
        key = self.base / "throwaway"
        subprocess.run(["/usr/bin/ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-f", str(key)],
                       check=True, capture_output=True)
        records = []
        for name, cli in (("clone", installer.attest.clone_cli()), ("installed", self.installed_cli)):
            state = self.base / f"state-{name}"
            report = self.run_cli(cli, "learning-configure-owner-key", "--public-key", f"{key}.pub",
                                  "--state-root", str(state))
            self.assertTrue(report["ready"], report)
            records.append((state / "owner-allowed-signers").read_bytes())
        self.assertEqual(records[0], records[1])
        self.assertRegex(records[0].decode(), r"^codex-agents-owner ssh-ed25519 [A-Za-z0-9+/=]+\n$")


class UmbrellaInstallTests(UmbrellaInstallTestsBase):

    def test_install_verify_and_remove_restore_unmanaged_files(self) -> None:
        before = inventory(self.target)
        installed = self.install(apply=True)
        self.assertTrue(installed["ok"] and installed["applied"], installed)
        git(self.target, "add", ".")
        git(self.target, "commit", "-qm", "install packages")
        verified = installer.operate("verify", self.target)
        self.assertEqual(verified["claude"]["result"], "verified", verified)
        self.assertTrue(verified["codex"]["package_ready"], verified)
        # The Codex package's Claude skill sits beside the Claude package's files.
        self.assertTrue((self.target / ".claude/skills/agent-orchestration/SKILL.md").is_file())
        self.assertTrue((self.target / ".claude/skills/claude-agents/SKILL.md").is_file())
        removed = installer.operate("remove", self.target, apply=True)
        self.assertTrue(removed["ok"] and removed["applied"], removed)
        after = {path: digest for path, digest in inventory(self.target).items() if path not in PROJECT_CONFIG}
        self.assertEqual(after, before)

    def test_committed_claude_collision_refuses_before_codex_writes(self) -> None:
        collision = self.target / ".claude" / "agents" / "claude_agents_researcher.md"
        collision.parent.mkdir(parents=True)
        collision.write_text("project-owned agent\n", encoding="utf-8")
        git(self.target, "add", ".")
        git(self.target, "commit", "-qm", "project agent")
        before = inventory(self.target)
        self.assert_refused_before_any_write(self.install(apply=True), before)

    def test_linked_worktree_target_previews(self) -> None:
        linked = self.base / "linked"
        git(self.target, "worktree", "add", "-q", str(linked))
        summary = self.install(target=linked)
        self.assertTrue(summary["ok"], summary)
        self.assertEqual(len(summary["claude"]["changed_paths"]), 10)

    def test_a_planted_clean_filter_never_runs(self) -> None:
        marker = self.base / "filter-ran"
        script = self.base / "filter.sh"
        script.write_text(f"#!/bin/sh\ntouch '{marker}'\ncat\n")
        script.chmod(0o755)
        git(self.target, "config", "filter.planted.clean", str(script))
        (self.target / ".git" / "info").mkdir(exist_ok=True)
        (self.target / ".git" / "info" / "attributes").write_text("* filter=planted\n")
        with self.assertRaises(installer.InstallRefused):
            self.install(apply=True)
        self.assertFalse(marker.exists())

    def test_every_owner_git_process_has_no_transport_and_no_lazy_fetch(self) -> None:
        seen: list[tuple[list[str], dict]] = []
        real_run = subprocess.run

        def spy(command, *args, **kwargs):
            seen.append(([str(part) for part in command], kwargs.get("env") or {}))
            return real_run(command, *args, **kwargs)

        with mock.patch.object(installer.subprocess, "run", spy):
            self.assertTrue(self.install(apply=True)["ok"])
            git(self.target, "add", ".")
            git(self.target, "commit", "-qm", "install packages")
            installer.project_changes(self.target, list(installer.MANAGED_PATHS))
        trusted = installer.git_executable([self.target])
        gits = [(command, env) for command, env in seen if command[0] == trusted]  # not this test's own git
        self.assertTrue(gits)
        for command, env in gits:
            self.assertEqual(env.get("GIT_ALLOW_PROTOCOL"), "", command)
            self.assertEqual(env.get("GIT_NO_LAZY_FETCH"), "1", command)
            for porcelain in ("status", "add", "commit", "diff", "checkout"):
                self.assertNotIn(porcelain, command[3 + len(installer.GIT_SAFE):][:2], command)

    def test_a_plumbing_commit_takes_only_its_paths_and_runs_no_project_program(self) -> None:
        ran = self.base / "ran"
        hooks = self.base / "githooks"
        hooks.mkdir()
        for name in ("pre-commit", "commit-msg", "post-commit", "reference-transaction", "post-index-change"):
            (hooks / name).write_text(f"#!/bin/sh\necho {name} >> '{ran}'\n")
            (hooks / name).chmod(0o755)
        (self.target / "README.md").write_text("# Staged by the user\n")
        git(self.target, "add", "README.md")
        (self.target / ".codex").mkdir()
        (self.target / ".codex" / "a").write_text("a\n")
        head = git(self.target, "rev-parse", "HEAD").stdout.strip()
        git(self.target, "config", "core.hooksPath", str(hooks))
        git(self.target, "config", "commit.gpgSign", "true")  # never honoured: commits are never signed
        self.assertEqual(installer.commit_paths(self.target, "Install", "Details", [".codex/a"]), "committed")
        self.assertFalse(ran.exists(), "a project hook ran")
        git(self.target, "config", "--unset", "core.hooksPath")
        self.assertEqual(git(self.target, "rev-parse", "HEAD^").stdout.strip(), head)
        self.assertEqual(git(self.target, "show", "--name-only", "--format=%s", "HEAD").stdout.split(),
                         ["Install", ".codex/a"])
        self.assertNotIn("gpgsig", git(self.target, "cat-file", "commit", "HEAD").stdout)
        # The user's own staged change is still staged, and the committed path is clean.
        self.assertEqual(git(self.target, "status", "--porcelain").stdout.splitlines(), ["M  README.md"])
        self.assertEqual(installer.commit_paths(self.target, "Again", "x", [".codex/a"]), "nothing")

    def test_a_plumbing_commit_refuses_when_the_branch_moved(self) -> None:
        (self.target / ".codex").mkdir()
        (self.target / ".codex" / "a").write_text("a\n")
        real = installer._git_run

        def move_branch_first(target, *args, **kwargs):
            if args and args[0] == "update-ref":
                git(self.target, "commit", "-q", "--allow-empty", "-m", "moved meanwhile")
            return real(target, *args, **kwargs)

        with mock.patch.object(installer, "_git_run", move_branch_first):
            with self.assertRaisesRegex(installer.InstallRefused, "branch moved"):
                installer.commit_paths(self.target, "Install", "Details", [".codex/a"])
        self.assertEqual(git(self.target, "log", "-1", "--format=%s").stdout.strip(), "moved meanwhile")

    def test_git_never_runs_a_planted_fsmonitor(self) -> None:
        marker = self.base / "fsmonitor-ran"
        monitor = self.base / "monitor.sh"
        monitor.write_text(f"#!/bin/sh\ntouch '{marker}'\nexit 1\n")
        monitor.chmod(0o755)
        git(self.target, "config", "core.fsmonitor", str(monitor))
        installer.check_target(self.target, mutating=True)
        self.assertFalse(marker.exists())
        git(self.target, "status", "--porcelain")  # the same setting does run for plain git
        self.assertTrue(marker.exists())

    def test_a_record_planted_in_the_project_never_deletes_a_users_rule(self) -> None:
        settings = self.target / ".claude" / "settings.json"
        self.assertTrue(self.install(apply=True)["ok"])
        git(self.target, "add", ".")
        git(self.target, "commit", "-qm", "install packages")
        # The user also wants a generated rule of their own, and an agent plants a record
        # claiming it for the installer (and an unrelated rule).
        data = self.settings()
        data["permissions"]["deny"] = ["Bash(curl *)", *data["permissions"]["deny"]]
        settings.write_text(json.dumps(data), encoding="utf-8")
        owned = self.owner_record()
        owned["deny"].remove("Edit(/.git/**)")
        owned["created_settings_file"] = False
        self.owner_record_path().write_text(json.dumps(owned))  # the user's own Edit(/.git/**)
        self.legacy_record(["Bash(curl *)", "Edit(/.git/**)"])
        git(self.target, "add", ".")
        git(self.target, "commit", "-qm", "planted record")
        removed = installer.operate("remove", self.target, apply=True)
        self.assertTrue(removed["ok"], removed)
        self.assertNotIn("Edit(/.git/**)", removed["claude_settings"]["removed"])
        self.assertEqual(self.settings()["permissions"]["deny"], ["Bash(curl *)", "Edit(/.git/**)"])
        self.assertFalse((self.target / installer.LEGACY_RECORD).exists())

    def test_settings_are_staged_outside_the_project_and_renamed_into_place(self) -> None:
        renames: list[tuple[int, int]] = []
        real_rename = installer.os.rename

        def spy(source, destination, *, src_dir_fd=None, dst_dir_fd=None):
            renames.append((src_dir_fd, dst_dir_fd))
            return real_rename(source, destination, src_dir_fd=src_dir_fd, dst_dir_fd=dst_dir_fd)

        with mock.patch.object(installer.os, "rename", spy):
            installer.apply_settings(self.target, installer.plan_settings(self.target, "install"))
        self.assertEqual(self.settings(), {"permissions": {"deny": installer.deny_rules()}})
        # One rename publishes the settings from a different (owner) folder; one stores the record.
        self.assertEqual(len(renames), 2)
        self.assertEqual(sum(1 for source, destination in renames if source != destination), 1)
        self.assertEqual([path.name for path in (self.target / ".claude").iterdir()], ["settings.json"])

    def test_another_file_system_falls_back_to_a_random_name_beside_the_settings(self) -> None:
        real_rename = installer.os.rename

        def cross_device(source, destination, *, src_dir_fd=None, dst_dir_fd=None):
            if src_dir_fd != dst_dir_fd:
                raise OSError(errno.EXDEV, "simulated other file system")
            return real_rename(source, destination, src_dir_fd=src_dir_fd, dst_dir_fd=dst_dir_fd)

        with mock.patch.object(installer.os, "rename", cross_device):
            installer.apply_settings(self.target, installer.plan_settings(self.target, "install"))
        self.assertEqual(self.settings(), {"permissions": {"deny": installer.deny_rules()}})
        self.assertEqual([path.name for path in (self.target / ".claude").iterdir()], ["settings.json"])


if __name__ == "__main__":
    unittest.main()
