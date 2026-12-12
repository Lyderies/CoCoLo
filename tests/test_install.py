from __future__ import annotations

import atexit
import contextlib
import hashlib
import io
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

_SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "install.py"
_SPEC = importlib.util.spec_from_file_location("umbrella_install", _SCRIPT)
installer = importlib.util.module_from_spec(_SPEC)
sys.modules[_SPEC.name] = installer
_SPEC.loader.exec_module(installer)

GIT_ENV = {
    **os.environ,
    "GIT_CONFIG_NOSYSTEM": "1",
    "GIT_CONFIG_GLOBAL": os.devnull,
    "GIT_AUTHOR_NAME": "Tests",
    "GIT_AUTHOR_EMAIL": "tests@example.invalid",
    "GIT_COMMITTER_NAME": "Tests",
    "GIT_COMMITTER_EMAIL": "tests@example.invalid",
    # No automatic maintenance (FLAKES.md F2): `git commit` would otherwise start a detached
    # `git maintenance run --auto` that can outlive the call and pack and prune loose objects while
    # installed_base copies the folder. The installer's own Git runs with the same two settings.
    "GIT_CONFIG_COUNT": "2",
    "GIT_CONFIG_KEY_0": "gc.auto", "GIT_CONFIG_VALUE_0": "0",
    "GIT_CONFIG_KEY_1": "maintenance.auto", "GIT_CONFIG_VALUE_1": "false",
}
# Project-owned configuration the Codex installer writes and deliberately keeps on removal.
PROJECT_CONFIG = {
    ".codex/orchestration/project-agent-routing.json",
    ".codex/orchestration/operational-checks.json",
}


def hook_python() -> str | None:
    """A Python the Codex package installer, a subprocess, may name in the learning hooks.

    The package installer renders .codex/hooks.json with the interpreter it runs under, and
    refuses one outside the trusted installation folders, such as CI's toolcache Python; a
    mock in this process cannot reach it, so a system or Homebrew Python is looked for.
    """

    check = ("import sys; sys.path.insert(0, sys.argv[1]); from pathlib import Path\n"
             "if sys.version_info < (3, 14): sys.exit(2)\n"
             "from codex_agents.host_commands import interpreter_path\n"
             "from codex_agents.hook_config import interpreter_problem\n"
             "sys.exit(1 if interpreter_problem(Path(interpreter_path()), Path('/nonexistent-project')) else 0)")
    for candidate in (os.environ.get("COCOLO_TEST_PYTHON", ""), sys.executable, "/opt/homebrew/bin/python3", "/usr/local/bin/python3",
                      "/Library/Frameworks/Python.framework/Versions/Current/bin/python3", "/usr/bin/python3"):
        real = os.path.realpath(candidate)
        if os.path.isfile(real) and subprocess.run(
                [real, "-I", "-B", "-S", "-X", "pycache_prefix=/dev/null", "-c", check, str(installer.ORCHESTRATION)],
                capture_output=True, stdin=subprocess.DEVNULL, check=False).returncode == 0:
            return real
    return None


HOOK_PYTHON = hook_python()


def outside_temporary_folders() -> Path | None:
    """An existing folder outside every temporary root (the Codex rule step refuses those)."""

    candidates = []
    if sys.platform == "darwin":
        candidates.append(subprocess.run(["/usr/bin/getconf", "DARWIN_USER_CACHE_DIR"], capture_output=True,
                                         text=True, check=False).stdout.strip())
    candidates += [os.environ.get("XDG_RUNTIME_DIR") or "", str(Path(__file__).resolve().parents[1])]
    temporary = [Path(os.path.realpath(path)) for path in
                 ("/tmp", "/var/tmp", tempfile.gettempdir(), os.environ.get("TMPDIR") or "/tmp")]
    for candidate in candidates:
        real = Path(os.path.realpath(candidate)) if candidate else None
        if real and real.is_dir() and not any(real == root or root in real.parents for root in temporary):
            return real
    return None


def git(cwd: Path, *args: str, check: bool = True) -> subprocess.CompletedProcess:
    return subprocess.run(["git", "-C", str(cwd), *args], env=GIT_ENV, capture_output=True,
                          text=True, check=check)


def inventory(root: Path) -> dict[str, str]:
    files = {}
    for path in root.rglob("*"):
        relative = path.relative_to(root).as_posix()
        if relative.split("/")[0] != ".git" and path.is_file() and not path.is_symlink():
            files[relative] = hashlib.sha256(path.read_bytes()).hexdigest()
    return files


def make_target(base: Path) -> tuple[Path, list[str]]:
    """A committed Git project and the Codex installer's required project inputs."""

    target = base / "target"
    target.mkdir()
    git(target, "init", "-q")
    (target / "README.md").write_text("# Target\n", encoding="utf-8")
    qa = target / "qa-check"
    qa.write_text("#!/usr/bin/python3\nraise SystemExit(0)\n", encoding="utf-8")
    qa.chmod(0o700)
    git(target, "add", ".")
    git(target, "commit", "-qm", "initial")
    inputs = base / "inputs"
    inputs.mkdir()
    routing = inputs / "project-agent-routing.json"
    routing.write_text(json.dumps({"version": 1, "roles": {}, "verifiers": {}}), encoding="utf-8")
    check = {
        "driver": "python-wrapper",
        "argv": ["./qa-check"],
        "executable_sha256": hashlib.sha256(qa.read_bytes()).hexdigest(),
        "interpreter_sha256": hashlib.sha256(Path("/usr/bin/python3").read_bytes()).hexdigest(),
        "runtime_tree": None,
        "timeout_seconds": 5,
    }
    checks = inputs / "operational-checks.json"
    checks.write_text(json.dumps({
        "version": 1,
        "deterministic_checks": [{"check_id": "tests", **check}],
        "security_checks": [{"check_id": "security", **check}],
    }), encoding="utf-8")
    return target, ["--project-agent-routing", str(routing), "--operational-checks", str(checks)]


def assert_state_inside(test: unittest.TestCase, home: Path) -> None:
    """Guard: the learning state the owner tools would use lies inside this test's home.

    The runtime places it by the account database's home unless XDG_STATE_HOME names a
    folder, so a test that forgot to set XDG_STATE_HOME would write the real
    ~/.local/state/codex-agents; this stops the test first.
    """

    state = Path(os.path.realpath(installer.attest.default_state_root()))
    test.assertTrue(state.is_relative_to(os.path.realpath(home)), "the learning state is outside the test home")


def isolate_home(test: unittest.TestCase, home: Path) -> None:
    """Point HOME at a test folder (remove runs remove-codex-rule, which reads ~/.codex), and
    XDG_STATE_HOME below it: the ownership record lives in the learning state, which the
    runtime may place by the account's own home folder unless XDG_STATE_HOME names one."""

    home.mkdir(mode=0o700, exist_ok=True)
    # Both canonical: the runtime refuses an XDG_STATE_HOME that is not, and on macOS a temporary
    # folder under /var is really under /private/var.
    home = Path(os.path.realpath(home))
    environment = {key: value for key, value in os.environ.items() if key not in ("CODEX_HOME", "XDG_STATE_HOME")}
    # The installer's plumbing commit needs an identity; CI runners have no Git identity.
    identity = {"GIT_AUTHOR_NAME": "Tests", "GIT_AUTHOR_EMAIL": "tests@example.invalid",
                "GIT_COMMITTER_NAME": "Tests", "GIT_COMMITTER_EMAIL": "tests@example.invalid"}
    patcher = mock.patch.dict(os.environ, {**environment, **identity, "HOME": str(home),
                                           "XDG_STATE_HOME": str(home / ".local" / "state")}, clear=True)
    patcher.start()
    test.addCleanup(patcher.stop)
    assert_state_inside(test, home)
    # A CI toolcache Python sits outside the trusted installation folders; the rule itself is
    # tested in test_attest, so here this test's own interpreter counts as installed.
    if installer.attest.python_location_problem(Path(os.path.realpath(sys.executable))) is not None:
        trusted = mock.patch.object(installer.attest.host_paths, "install_location_problem", return_value=None)
        trusted.start()
        test.addCleanup(trusted.stop)
    # The package installers run in a Python the learning hooks may name (hook_python).
    if HOOK_PYTHON is None:
        test.skipTest("no Python here may be named in the learning hooks")
    if HOOK_PYTHON != os.path.realpath(sys.executable):
        python = mock.patch.object(installer, "_python", lambda: HOOK_PYTHON)
        python.start()
        test.addCleanup(python.stop)


_SNAPSHOTS: dict[object, tuple[Path, Path, object]] = {}


def installed_base(test: unittest.TestCase, key: object, build, *, prefix: str = "tmp",
                   directory: Path | None = None) -> tuple[Path, object]:
    """A test's base folder with its home isolated, holding what `build(base)` made: built once per
    process for `key`, then restored by copying a snapshot of it to the same path for every later test.

    An install of both packages costs about 2 s of process starts; the tests that begin from one used to
    repeat it in every setUp. The snapshot keeps every file's mode and time, and the folder keeps its path
    (the install records paths), so a test sees what a fresh build gives. `build` returns whatever the
    test also needs (the installer's options); it is returned again for every test. The folder is removed
    when the test ends, as before."""
    directory = directory or Path(os.path.realpath(tempfile.gettempdir()))
    entry = _SNAPSHOTS.get(key)
    if entry is None:
        base = Path(tempfile.mkdtemp(prefix=prefix, dir=directory))
        test.addCleanup(shutil.rmtree, base, ignore_errors=True)
        isolate_home(test, base / "home")
        built = build(base)
        snapshot = base.with_name(base.name + ".snapshot")
        shutil.copytree(base, snapshot, symlinks=True)
        atexit.register(shutil.rmtree, snapshot, True)
        _SNAPSHOTS[key] = (base, snapshot, built)
        return base, built
    base, snapshot, built = entry
    shutil.rmtree(base, ignore_errors=True)
    shutil.copytree(snapshot, base, symlinks=True)
    test.addCleanup(shutil.rmtree, base, ignore_errors=True)
    isolate_home(test, base / "home")
    return base, built
class UmbrellaInstallTestsBase(unittest.TestCase):
    def setUp(self) -> None:
        self.base = Path(tempfile.mkdtemp(dir=os.path.realpath(tempfile.gettempdir())))
        self.addCleanup(shutil.rmtree, self.base, ignore_errors=True)
        isolate_home(self, self.base / "home")
        self.target, self.codex_options = make_target(self.base)

    def install(self, target: Path | None = None, apply: bool = False) -> dict:
        return installer.operate("install", target or self.target, apply=apply,
                                 codex_options=self.codex_options)

    def assert_refused_before_any_write(self, summary: dict, before: dict[str, str]) -> None:
        self.assertFalse(summary["ok"], summary)
        self.assertFalse(summary["applied"])
        self.assertFalse((self.target / installer.CODEX_MANIFEST).exists())
        self.assertEqual(inventory(self.target), before)

    def settings(self) -> dict:
        return json.loads((self.target / ".claude" / "settings.json").read_text(encoding="utf-8"))

    def owner_record_path(self) -> Path:
        return installer.attest.default_state_root() / "installer" / installer.OwnerState.record_name(self.target)

    def owner_record(self) -> dict:
        return json.loads(self.owner_record_path().read_text())

    def legacy_record(self, deny: list[str]) -> Path:
        record = self.target / installer.LEGACY_RECORD
        record.parent.mkdir(exist_ok=True)
        record.write_text(json.dumps({"format": 1, "created_settings_file": False, "created_permissions": False,
                                      "created_deny": False, "deny": deny}))
        return record


class UmbrellaInstallTests(UmbrellaInstallTestsBase):

    def test_preview_reports_both_packages_and_changes_nothing(self) -> None:
        before = inventory(self.target)
        summary = self.install()
        self.assertTrue(summary["ok"], summary)
        self.assertFalse(summary["applied"])
        self.assertNotIn("error", summary["codex"])
        self.assertEqual(len(summary["claude"]["changed_paths"]), 10)
        self.assertEqual(inventory(self.target), before)

    def test_existing_install_is_adopted_without_changes(self) -> None:
        self.install(apply=True)
        git(self.target, "add", ".")
        git(self.target, "commit", "-qm", "install packages")
        before = inventory(self.target)
        again = installer.operate("install", self.target, apply=True)
        self.assertTrue(again["ok"], again)
        self.assertEqual(again["codex"]["action"], "update")
        self.assertEqual(again["claude"]["changed_paths"], [])
        self.assertEqual(inventory(self.target), before)

    def test_merge_in_progress_is_refused(self) -> None:
        git(self.target, "switch", "-q", "-c", "other")
        (self.target / "README.md").write_text("# Other\n", encoding="utf-8")
        git(self.target, "commit", "-qam", "other")
        git(self.target, "switch", "-q", "-")
        (self.target / "README.md").write_text("# Main\n", encoding="utf-8")
        git(self.target, "commit", "-qam", "main")
        self.assertNotEqual(git(self.target, "merge", "other", check=False).returncode, 0)
        with self.assertRaisesRegex(installer.InstallRefused, "a merge is in progress"):
            self.install()

    def test_subdirectory_target_is_refused(self) -> None:
        nested = self.target / "nested"
        nested.mkdir()
        with self.assertRaisesRegex(installer.InstallRefused, "top of its working tree"):
            self.install(target=nested)

    def test_changes_are_found_with_plumbing_as_status_reports_them(self) -> None:
        codex = self.target / ".codex"
        codex.mkdir()
        for name in ("kept", "edited", "gone", "staged", "renamed", "mode"):
            (codex / name).write_text(f"{name}\n")
        (self.target / ".gitignore").write_text(".codex/ignored\n")
        git(self.target, "add", ".")
        git(self.target, "commit", "-qm", "files")
        self.assertEqual(installer.project_changes(self.target, [".codex"]), [])
        (codex / "edited").write_text("changed\n")
        (codex / "gone").unlink()
        (codex / "staged").write_text("staged change\n")
        git(self.target, "add", ".codex/staged")
        git(self.target, "mv", ".codex/renamed", ".codex/moved")
        (codex / "mode").chmod(0o755)
        (codex / "untracked").write_text("new\n")
        (codex / "ignored").write_text("ignored\n")
        (codex / "kept").touch()  # a newer time alone is no change
        self.assertEqual(installer.project_changes(self.target, [".codex"]),
                         [".codex/edited", ".codex/gone", ".codex/mode", ".codex/moved", ".codex/renamed",
                          ".codex/staged", ".codex/untracked"])
        reported = git(self.target, "status", "--porcelain", "--untracked-files=all", "--", ".codex").stdout
        self.assertEqual(len(reported.splitlines()), 6)  # status shows the rename as one line

    def test_an_unusable_state_location_refuses_with_its_plain_message(self) -> None:
        outside = str(Path(os.path.realpath(self.base)) / "elsewhere")
        with mock.patch.dict(os.environ, {"XDG_STATE_HOME": outside}):
            summary = self.install()
            self.assertFalse(summary["ok"])
            self.assertIn("XDG_STATE_HOME must be inside a hidden folder", summary["claude_settings"]["error"])
            printed = io.StringIO()
            with contextlib.redirect_stdout(printed):
                code = installer.main(["install", "--target", str(self.target), *self.codex_options])
            self.assertEqual(code, 2)
            report = json.loads(printed.getvalue())
            self.assertIn("XDG_STATE_HOME must be inside a hidden folder", report["claude_settings"]["error"])
            self.assertNotIn(outside, printed.getvalue())

    # .claude/settings.json deny rules

    def test_deny_rules_cover_every_owner_command_and_no_primary_command(self) -> None:
        orchestration = installer.ORCHESTRATION
        parsed = installer._parser_commands(orchestration / "cli.py")
        primary = installer._primary_commands(orchestration / "codex_agents" / "host_commands.py")
        self.assertEqual(len(primary), 29)  # UNF-1b added learning-restart-service
        self.assertIn("dispatch-preflight", primary)
        self.assertIn("learning-review", primary)
        self.assertIn("learning-restart-service", primary)
        owner = installer.owner_only_commands()
        self.assertEqual(set(owner), (set(parsed) - set(primary)) | {"install-codex-rule", "remove-codex-rule"})
        for name in ("learning-register", "learning-record-billing-attestation", "learning-configure-owner-key",
                     "learning-create-grant-request", "learning-attach-grant-signature",
                     "learning-delete-project", "learning-backup-project", "learning-verify-backup",
                     "learning-promote", "learning-rollback", "learning-start-canary",
                     "learning-complete-canary", "learning-serve", "learning-prepare-upgrade-reconciliation",
                     "learning-commit-upgrade-reconciliation", "install-codex-rule", "remove-codex-rule"):
            self.assertIn(name, owner)
        rules = installer.deny_rules()
        for name in owner:
            self.assertIn(f"Bash(*.codex/orchestration/cli.py {name})", rules)
            self.assertIn(f"Bash(*.codex/orchestration/cli.py {name} *)", rules)
        for name in primary:
            self.assertFalse(any(rule.startswith(f"Bash(*.codex/orchestration/cli.py {name}")
                                 and rule[len(f"Bash(*.codex/orchestration/cli.py {name}"):][:1] in (")", " ")
                                 for rule in rules), name)
        for path in ("/.codex/**", "/.agents/**", "/.claude/settings*.json", "/.git/**",
                     "~/.local/state/codex-agents/**"):
            self.assertIn(f"Edit({path})", rules)
        self.assertIn("Bash(*.local/state/codex-agents*)", rules)
        self.assertIn("Bash(*attest.py*--replace-owner-key*)", rules)
        self.assertIn("learning-replace-owner-key", owner)
        self.assertNotIn("learning-replace-owner-key", primary)

    def test_the_ownership_record_follows_the_runtimes_owner_state_folder(self) -> None:
        # The owner tools never name the learning state's folder themselves.
        for script in ("attest.py", "install.py"):
            self.assertNotIn("Application Support", (installer.ROOT / "scripts" / script).read_text(encoding="utf-8"))
        self.assertEqual(installer.attest.default_state_root(), installer.attest.host_paths.owner_state_root())
        # Where the runtime says the owner's state is now (the old macOS folder until the
        # collector step moves it), the record goes; the new folder is never created beside it.
        old = self.base / "home" / "old-state" / "codex-agents"
        old.mkdir(parents=True, mode=0o700)
        new = Path(os.environ["XDG_STATE_HOME"]) / "codex-agents"
        with mock.patch.object(installer.attest.host_paths, "owner_state_root", lambda: old):
            self.assertEqual(installer.attest.default_state_root(), old)
            self.assertTrue(self.install(apply=True)["ok"])
            name = installer.OwnerState.record_name(self.target)
            record = json.loads((old / "installer" / name).read_text())
        self.assertEqual(record["deny"], installer.deny_rules())
        self.assertFalse(new.exists())

    def test_unmergeable_settings_refuse_before_any_write(self) -> None:
        settings = self.target / ".claude" / "settings.json"
        settings.parent.mkdir()
        for content in ("{not json", "[]", '{"permissions": []}', '{"permissions": {"deny": "x"}}'):
            with self.subTest(content=content):
                settings.write_text(content, encoding="utf-8")
                git(self.target, "add", ".")
                git(self.target, "commit", "-qm", "settings", check=False)
                before = inventory(self.target)
                summary = self.install(apply=True)
                self.assertIn("error", summary["claude_settings"])
                self.assert_refused_before_any_write(summary, before)


class CodexRuleRemovalTests(unittest.TestCase):
    """Uninstall takes out the Codex commands rule with this repository's own remove-codex-rule."""

    def setUp(self) -> None:
        outside = outside_temporary_folders()
        if outside is None:
            self.skipTest("no folder outside the temporary roots is available")
        self.base, _ = installed_base(self, "installed-packages-removal", self.build_installed,
                                      prefix="agent-orch-test-", directory=outside)
        self.target = self.base / "target"
        self.ran: list[list[str]] = []
        real_run = subprocess.run

        def spy(command, *args, **kwargs):
            self.ran.append([str(part) for part in command])
            return real_run(command, *args, **kwargs)

        patcher = mock.patch.object(installer.subprocess, "run", spy)
        patcher.start()
        self.addCleanup(patcher.stop)

    def build_installed(self, base: Path) -> None:
        target, codex_options = make_target(base)
        installed = installer.operate("install", target, apply=True, codex_options=codex_options)
        self.assertTrue(installed["ok"], installed)
        git(target, "add", "-A")
        git(target, "commit", "-qm", "install packages")

    def owner_runs(self) -> list[list[str]]:
        return [command for command in self.ran if command[6:7] == [str(installer.attest.clone_cli())]]

    @__import__('test_framework').requirements('S13H-2', why_not_scenario='Bootstrap isolation contract, including historical and negative argv controls.')
    def test_remove_runs_this_checkouts_remove_codex_rule_first(self) -> None:
        rules = self.base / "home" / ".codex" / "rules"
        rules.mkdir(parents=True, mode=0o700)
        digest = hashlib.sha256(str(self.target.resolve()).encode()).hexdigest()[:12]
        rule = rules / f"agent-orchestration-{digest}.rules"
        rule.write_text("# a rule for this project\n")
        rule.chmod(0o600)
        preview = installer.operate("remove", self.target)
        self.assertEqual(preview["codex_rule"], {"action": installer.RULE_COMMAND})
        self.assertTrue(rule.exists())  # a preview never runs it
        self.assertEqual(self.owner_runs(), [])
        removed = installer.operate("remove", self.target, apply=True)
        self.assertTrue(removed["ok"], removed)
        self.assertEqual(removed["codex_rule"]["removed"], [str(rule)])
        self.assertFalse(rule.exists())
        runs = self.owner_runs()
        self.assertEqual([command[7:] for command in runs],
                         [[installer.RULE_COMMAND, "--project-root", str(self.target.absolute())]])
        self.assertEqual(runs[0][1:6], ["-I", "-B", "-S", "-X", "pycache_prefix=/dev/null"])
        self.assertFalse((self.target / installer.CODEX_MANIFEST).exists())
        project_cli = str(self.target / ".codex" / "orchestration" / "cli.py")
        self.assertFalse(any(project_cli in command for command in self.ran))

    def test_a_failed_rule_removal_changes_nothing_else(self) -> None:
        before = inventory(self.target)
        with mock.patch.object(installer, "_owner_cli", return_value={"ready": False}):
            removed = installer.operate("remove", self.target, apply=True)
        self.assertFalse(removed["ok"])
        self.assertIn("error", removed["codex_rule"])
        self.assertEqual(inventory(self.target), before)

    def test_an_older_or_modified_install_is_still_removed_without_running_its_code(self) -> None:
        manifest = self.target / installer.CODEX_MANIFEST
        data = json.loads(manifest.read_text())
        data["version"] = "0.0.1"
        manifest.write_text(json.dumps(data, indent=2, sort_keys=True) + "\n")
        git(self.target, "commit", "-qam", "an older install")
        removed = installer.operate("remove", self.target, apply=True)
        self.assertTrue(removed["ok"], removed)
        project_cli = str(self.target / ".codex" / "orchestration" / "cli.py")
        self.assertFalse(any(project_cli in command for command in self.ran))
        self.assertEqual(len(self.owner_runs()), 1)

    def test_owner_commands_that_need_the_install_refuse_a_modified_one(self) -> None:
        cli = self.target / ".codex" / "orchestration" / "cli.py"
        cli.write_text(cli.read_text() + "\n# changed\n")
        with self.assertRaisesRegex(installer.InstallRefused, "not an exact copy"):
            installer._owner_cli(self.target, ["host-command", "--project-root", str(self.target)])
        self.assertEqual(self.owner_runs(), [])


def interpreter_trusted() -> bool:
    """Whether the Codex rule may name this Python (CI toolcaches can be world-writable)."""

    completed = subprocess.run(
        [sys.executable, "-I", "-B", "-S", "-c",
         "import sys; sys.path.insert(0, sys.argv[1]);"
         "from codex_agents.host_commands import interpreter_path; interpreter_path()",
         str(installer.ORCHESTRATION)],
        capture_output=True, stdin=subprocess.DEVNULL, check=False,
    )
    return completed.returncode == 0


if __name__ == "__main__":
    unittest.main()
