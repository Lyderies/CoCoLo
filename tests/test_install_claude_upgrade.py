"""The umbrella installer upgrades a project whose Claude package is the previous release (0.8.40)."""

from __future__ import annotations

import atexit
import hashlib
import json
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(1, str(Path(__file__).resolve().parents[1] / "scripts"))

from test_install import (  # noqa: E402
    git, installed_base, installer, inventory, make_target,
)


PACKAGE = Path(__file__).resolve().parents[1] / "packages" / "claude-agents"
MANIFEST = ".claude/claude-agents/install-manifest.json"


# TESTSPEED-2 (as test_setup_straight): the installers this module starts use one bytecode cache
# instead of recompiling the same modules in every process (the production flags keep bytecode off).
_BYTECODE = tempfile.mkdtemp(prefix="claude-upgrade-pyc")
atexit.register(shutil.rmtree, _BYTECODE, True)


_REAL_OWNER_ONLY = installer.owner_only_commands
_OWNER_ONLY: dict = {}


def _owner_only_commands_once(*args):
    """The owner-only command list reads the orchestrator's source (an AST walk, ~55 ms) on every plan;
    the repository's own source does not change inside this module, so it is read once per process."""

    if args not in _OWNER_ONLY:
        _OWNER_ONLY[args] = _REAL_OWNER_ONLY(*args)
    return list(_OWNER_ONLY[args])


def fast_installers(test: unittest.TestCase) -> None:
    for patcher in (
        mock.patch.object(installer.attest, "PYTHON_FLAGS", ("-I", "-S", "-X", "pycache_prefix=" + _BYTECODE)),
        mock.patch.object(installer, "owner_only_commands", _owner_only_commands_once),
    ):
        patcher.start()
        test.addCleanup(patcher.stop)


def canonical(value: dict) -> bytes:
    return (json.dumps(value, sort_keys=True, separators=(",", ":")) + "\n").encode()


def sha(content: bytes) -> str:
    return hashlib.sha256(content).hexdigest()


def failed_with_writes(report: dict, **fields) -> dict:
    """A failure reply that still carries the real step's own write report (the package protocol since the
    write-report fix): the step really wrote what it reports, then failed."""
    carried = {key: report[key] for key in ("writes", "folders_created", "folders_removed") if key in report}
    return {**carried, "exit_code": 2, **fields}
class ClaudeUpgradeTestsBase(unittest.TestCase):
    def setUp(self) -> None:
        # The install and the previous release's files are built once per process and restored by copy.
        fast_installers(self)
        self.base, self.codex_options = installed_base(self, "claude-upgrade", self.build_previous_release,
                                                        initialized=True)
        self.target = self.base / "target"

    def build_previous_release(self, base: Path) -> list[str]:
        target, codex_options = make_target(base)
        done = installer.operate("install", target, apply=True, codex_options=codex_options)
        self.assertTrue(done["ok"], done)
        # Put the previous release's Claude files and manifest in place of the new ones.
        release = json.loads((PACKAGE / "previous-releases.json").read_text())["releases"][0]
        files = dict(release["files"])
        manifest = {"schema_version": 1, "namespace": "claude-agents",
                    "package_version": release["package_version"], "provider_execution_enabled": False,
                    "native_discovery_verified": False, "model_isolation": "not_provided",
                    "files": {p: hashlib.sha256(c.encode()).hexdigest() for p, c in sorted(files.items())}}
        manifest["bundle_sha256"] = hashlib.sha256(canonical(manifest)).hexdigest()
        files[MANIFEST] = canonical(manifest).decode()
        for path, content in files.items():
            (target / path).write_text(content)
        git(target, "add", ".")
        git(target, "commit", "-qm", "claude package 0.8.40")
        return codex_options

    def patch(self, name: str, value) -> None:
        original = getattr(installer, name)
        setattr(installer, name, value)
        self.addCleanup(setattr, installer, name, original)

    def assert_stays_on_the_previous_install(self, summary: dict, before: dict) -> None:
        self.assertFalse(summary["ok"], summary)
        self.assertFalse(summary["applied"], summary)
        self.assertEqual(before, inventory(self.target))

    def commit(self, message: str) -> None:
        git(self.target, "add", "-A")
        git(self.target, "commit", "-qm", message)

    def make_read_only_for_the_last_change(self) -> None:
        """Make the package's own write fail partway: the last file it would change cannot be written."""
        preview = installer.operate("install", self.target, codex_options=self.codex_options)
        changed = [p for p in preview["claude"]["changed_paths"] if p != MANIFEST]
        self.assertGreaterEqual(len(changed), 2, changed)
        folder = (self.target / sorted(changed)[-1]).parent
        folder.chmod(0o555)
        self.addCleanup(folder.chmod, 0o755)
        return folder


    # --- the package's own write report is the journal (owner fix 1-4) ----------------------------------

    PLANNER = ".claude/agents/claude_agents_planner.md"
    SKILL = ".claude/skills/claude-agents/SKILL.md"

    def release_file(self, path: str) -> str:
        return json.loads((PACKAGE / "previous-releases.json").read_text())["releases"][0]["files"][path]

    def during_the_claude_step(self, action, reply=None) -> None:
        """Run the real package step, then `action` (another writer, while setup is still running), then hand
        back the real reply, or `reply(real_reply)`."""
        real_run = installer._run

        def run(script, operation, target, apply, extra):
            report = real_run(script, operation, target, apply, extra)
            if script == installer.CLAUDE_INSTALLER and apply:
                action()
                return reply(report) if reply else report
            return report

        self.patch("_run", run)

    def settings_fail(self) -> list:
        calls = []

        def failing_settings(target, plan):
            calls.append(target)
            raise installer.InstallRefused("simulated settings failure")

        self.patch("apply_settings", failing_settings)
        return calls

    def claude_entry(self, summary: dict) -> dict:
        (claude,) = [r for r in summary["rollback"] if r["package"] == "claude"]
        return claude

    def swap_once_when_undoing(self, relative: str, content: str) -> None:
        """Another writer saves `relative` as a new file (new inode) right after the undo has read it, before the
        undo acts on it: the window the owner's fix 3 closes with a descriptor identity check."""
        real_read, real_undo = installer._read_file, installer._undo
        state = {"armed": False, "done": False}

        def undo(*args, **kwargs):
            state["armed"] = True
            return real_undo(*args, **kwargs)

        def read(folder, name, *args, **kwargs):
            result = real_read(folder, name, *args, **kwargs)
            if state["armed"] and not state["done"] and name == relative.rsplit("/", 1)[-1]:
                state["done"] = True
                path = self.target / relative
                fresh = path.with_name(".editor-save")
                fresh.write_text(content)
                os.replace(fresh, path)
            return result

        self.patch("_undo", undo)
        self.patch("_read_file", read)

    def drop_writes(self, keep) -> None:
        """The real Claude step runs; its reply keeps only the write entries `keep` accepts (a truncated report)."""
        def reply(report):
            return {**report, "writes": [entry for entry in report["writes"] if keep(entry)]}
        self.during_the_claude_step(lambda: None, reply=reply)


class ClaudeUpgradeTests(ClaudeUpgradeTestsBase):

    @__import__('test_framework').requirements('L11.2', why_not_scenario='Competing project access at each real undo boundary.')
    def test_project_stays_locked_through_both_package_rollbacks(self):
        import fcntl
        before = inventory(self.target)
        original = installer._undo
        seen = []

        def undo(target, package, *args):
            fd = os.open(target, os.O_DIRECTORY | os.O_RDONLY)
            try:
                try:
                    fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                except BlockingIOError:
                    seen.append(package)
            finally:
                os.close(fd)
            return original(target, package, *args)

        self.patch("_undo", undo)
        self.patch("apply_settings", mock.Mock(side_effect=installer.InstallRefused("settings failed")))
        summary = installer.operate("install", self.target, apply=True, codex_options=self.codex_options)
        self.assert_stays_on_the_previous_install(summary, before)
        self.assertEqual(["claude", "codex"], seen)

    def test_a_failed_settings_step_after_the_claude_update_restores_the_previous_install(self) -> None:
        before = inventory(self.target)

        def failing_settings(target, plan):
            raise installer.InstallRefused("simulated settings failure")

        self.patch("apply_settings", failing_settings)
        summary = installer.operate("install", self.target, apply=True, codex_options=self.codex_options)
        self.assertEqual(["claude", "codex"], [r["package"] for r in summary["rollback"]])
        self.assertTrue(all(r["ok"] for r in summary["rollback"]), summary["rollback"])
        self.assert_stays_on_the_previous_install(summary, before)

    def test_a_symlinked_claude_folder_is_refused_before_anything_changes(self) -> None:
        moved = self.base / "claude-real"
        (self.target / ".claude").rename(moved)
        (self.target / ".claude").symlink_to(moved, target_is_directory=True)
        git(self.target, "add", "-A")
        git(self.target, "commit", "-qm", "symlinked .claude")
        before = inventory(self.target)
        outside_before = {p.relative_to(moved).as_posix(): p.read_bytes() for p in moved.rglob("*") if p.is_file()}
        summary = installer.operate("install", self.target, apply=True, codex_options=self.codex_options)
        self.assertFalse(summary["ok"], summary)
        self.assertFalse(summary["applied"], summary)
        self.assertEqual(before, inventory(self.target))
        self.assertEqual(outside_before, {p.relative_to(moved).as_posix(): p.read_bytes()
                                          for p in moved.rglob("*") if p.is_file()})

    def test_a_failure_without_the_structured_field_is_undone_even_when_the_text_says_pending(self) -> None:
        before = inventory(self.target)
        real_run = installer._run

        def says_pending_in_words(script, operation, target, apply, extra):
            report = real_run(script, operation, target, apply, extra)
            if script == installer.CLAUDE_INSTALLER and apply:
                return failed_with_writes(report, error="rollback_pending")
            return report

        self.patch("_run", says_pending_in_words)
        summary = installer.operate("install", self.target, apply=True, codex_options=self.codex_options)
        self.assert_stays_on_the_previous_install(summary, before)

    def test_the_structured_field_alone_keeps_a_package_whatever_the_error_text(self) -> None:
        real_run = installer._run
        pending = self.target / ".claude/claude-agents/install-pending.json"

        def pending_by_field(script, operation, target, apply, extra):
            report = real_run(script, operation, target, apply, extra)
            if script == installer.CLAUDE_INSTALLER and apply:
                pending.write_text("{}\n")
                return {"error": "something else entirely", "rollback_state": "pending", "exit_code": 2}
            return report

        self.patch("_run", pending_by_field)
        summary = installer.operate("install", self.target, apply=True, codex_options=self.codex_options)
        self.assertTrue(pending.is_file())
        (claude,) = [r for r in summary["rollback"] if r["package"] == "claude"]
        self.assertFalse(claude["ok"], claude)

    def test_an_unrelated_special_file_does_not_block_the_upgrade(self) -> None:
        os.mkfifo(self.target / ".claude/unrelated.fifo")
        applied = installer.operate("install", self.target, apply=True, codex_options=self.codex_options)
        self.assertTrue(applied["ok"] and applied["applied"], applied)


if __name__ == "__main__":
    unittest.main()
