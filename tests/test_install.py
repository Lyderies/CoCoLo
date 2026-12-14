from __future__ import annotations

import atexit
import contextlib
import hashlib
import io
import importlib.util
import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

@contextlib.contextmanager
def own_owner_state():
    """D1712: loading the installer loads the runtime's spawn guard, which judges every process this module starts by
    the owner state folder. Build a private one in a temporary HOME for the duration (never the account's, and no
    function of the product is replaced)."""

    with tempfile.TemporaryDirectory() as directory:
        home = Path(os.path.realpath(directory)) / "home"
        state = home / ".local" / "state"
        home.mkdir(mode=0o700)
        for folder in (home / ".local", state, state / "codex-agents"):
            folder.mkdir(mode=0o700)
        environment = {key: value for key, value in os.environ.items() if key not in ("CODEX_HOME", "XDG_STATE_HOME")}
        with mock.patch.dict(os.environ, {**environment, "HOME": str(home), "XDG_STATE_HOME": str(state)}, clear=True):
            yield home


_SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "install.py"
_SPEC = importlib.util.spec_from_file_location("umbrella_install", _SCRIPT)
installer = importlib.util.module_from_spec(_SPEC)
sys.modules[_SPEC.name] = installer
with own_owner_state():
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


with own_owner_state():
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


def isolate_initialized_home(test: unittest.TestCase, home: Path) -> None:
    """An initialized installation fixture, distinct from missing-state tests."""

    isolate_home(test, home)
    # Isolation must precede preparation: never initialize the account's state.
    assert_state_inside(test, home)
    installer._prepare_owner_state()


_SNAPSHOTS: dict[object, tuple[Path, Path, object]] = {}


def installed_base(test: unittest.TestCase, key: object, build, *, prefix: str = "tmp",
                   directory: Path | None = None, initialized: bool = False) -> tuple[Path, object]:
    """A test's base folder with its home isolated, holding what `build(base)` made: built once per
    process for `key`, then restored by copying a snapshot of it to the same path for every later test.

    An install of both packages costs about 2 s of process starts; the tests that begin from one used to
    repeat it in every setUp. The snapshot keeps every file's mode and time, and the folder keeps its path
    (the install records paths), so a test sees what a fresh build gives. `build` returns whatever the
    test also needs (the installer's options); it is returned again for every test. The folder is removed
    when the test ends, as before. `initialized` opts into real private state preparation
    before `build` can run Git; other callers retain their missing-state setup."""
    directory = directory or Path(os.path.realpath(tempfile.gettempdir()))
    snapshot_key = (key, initialized)
    isolate = isolate_initialized_home if initialized else isolate_home
    entry = _SNAPSHOTS.get(snapshot_key)
    if entry is None:
        base = Path(tempfile.mkdtemp(prefix=prefix, dir=directory))
        test.addCleanup(shutil.rmtree, base, ignore_errors=True)
        isolate(test, base / "home")
        built = build(base)
        snapshot = base.with_name(base.name + ".snapshot")
        shutil.copytree(base, snapshot, symlinks=True)
        atexit.register(shutil.rmtree, snapshot, True)
        _SNAPSHOTS[snapshot_key] = (base, snapshot, built)
        return base, built
    base, snapshot, built = entry
    shutil.rmtree(base, ignore_errors=True)
    shutil.copytree(snapshot, base, symlinks=True)
    test.addCleanup(shutil.rmtree, base, ignore_errors=True)
    isolate(test, base / "home")
    return base, built
class UmbrellaInstallTestsBase(unittest.TestCase):
    def setUp(self) -> None:
        self.base = Path(tempfile.mkdtemp(dir=os.path.realpath(tempfile.gettempdir())))
        self.addCleanup(shutil.rmtree, self.base, ignore_errors=True)
        # The owner-selection case requires the default state to remain absent.
        # Only its Git fixture uses an initialized home; its assertions and mock
        # still run against a separate, uninitialized home.
        owner_selection = (self._testMethodName ==
                           "test_the_ownership_record_follows_the_runtimes_owner_state_folder")
        home = self.base / ("fixture-home" if owner_selection else "home")
        isolate_initialized_home(self, home)
        self.target, self.codex_options = make_target(self.base)
        if owner_selection:
            isolate_home(self, self.base / "home")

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
            # Direct installation cannot approve a move. The settings operation
            # still delegates record placement to the runtime-selected folder.
            with mock.patch.object(installer, "check_target", side_effect=AssertionError("reached Git")):
                with self.assertRaisesRegex(installer.InstallRefused, "guided setup"):
                    self.install(apply=True)
            self.assertFalse((old / "installer").exists())
            installer.apply_settings(self.target, installer.plan_settings(self.target, "install"))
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
        self.enterContext(own_owner_state())  # D1712: the spawning process judges its own children by its own state
        outside = outside_temporary_folders()
        if outside is None:
            self.skipTest("no folder outside the temporary roots is available")
        self.base, _ = installed_base(self, "installed-packages-removal", self.build_installed,
                                      prefix="agent-orch-test-", directory=outside, initialized=True)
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


class OwnerStateCreationTests(unittest.TestCase):
    """Exercise the real owner directory code without a Git project or child process."""

    def setUp(self) -> None:
        self.base = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.home = self.base / "home"
        isolate_home(self, self.home)
        self.state = self.home / ".local" / "state" / "codex-agents"
        self.chain = (self.home / ".local", self.home / ".local" / "state",
                      self.state, self.state / "installer")
        # Keep the real resolver and its refusals; only reject an escaped result before
        # OwnerState can use it. A future resolver change must not reach account state.
        resolve = installer.attest.default_state_root

        def fixture_state_root() -> Path:
            selected = resolve()
            self.fixture_path(selected)
            return selected

        self.enterContext(mock.patch.object(installer.attest, "default_state_root",
                                           side_effect=fixture_state_root))
        self.enterContext(mock.patch.object(subprocess, "Popen",
                                           side_effect=AssertionError("OwnerState must not spawn")))
        self.assertEqual(Path(os.environ["HOME"]), self.home)
        self.assertEqual(Path(os.environ["XDG_STATE_HOME"]), self.chain[1])
        self.assertEqual(installer.attest.default_state_root(), self.state)
        self.assertEqual(list(self.home.iterdir()), [])

    def fixture_path(self, path: Path) -> None:
        if not path.is_absolute() or not path.is_relative_to(self.base):
            self.fail("path is outside the isolated fixture")
        if not Path(os.path.realpath(path)).is_relative_to(self.base):
            self.fail("resolved path is outside the isolated fixture")

    def open_owner(self, *, create: bool):
        owner = installer.OwnerState(create=create)
        self.addCleanup(owner.close)
        return owner

    def snapshot(self) -> dict:
        """Retain empty directories, links, identities, permissions and exact bytes."""
        result = {}

        def visit(path: Path) -> None:
            self.fixture_path(path)
            info = path.lstat()
            if stat.S_ISLNK(info.st_mode):
                content = os.readlink(path)
            elif stat.S_ISDIR(info.st_mode):
                content = None
            else:
                self.assertTrue(stat.S_ISREG(info.st_mode), path)
                content = path.read_bytes()
            result[str(path.relative_to(self.base))] = (
                info.st_mode, info.st_uid, info.st_gid, info.st_dev, info.st_ino,
                info.st_mtime_ns, info.st_ctime_ns, content,
            )
            if stat.S_ISDIR(info.st_mode):
                for child in path.iterdir():
                    visit(child)

        visit(self.base)
        return result

    def prepare_chain(self, count: int) -> None:
        for path in self.chain[:count]:
            self.fixture_path(path)
            path.mkdir(mode=0o700)

    def assert_private_chain(self) -> None:
        for path in self.chain:
            info = path.lstat()
            self.assertTrue(stat.S_ISDIR(info.st_mode), path)
            self.assertEqual(stat.S_IMODE(info.st_mode), 0o700, path)
            self.assertEqual(info.st_uid, os.geteuid(), path)

    def test_missing_chain_create_false_writes_nothing(self) -> None:
        before = self.snapshot()
        owner = self.open_owner(create=False)
        self.assertIsNone(owner.fd)
        self.assertIsNone(owner.read("missing.json"))
        self.assertEqual(self.snapshot(), before)
        self.assertFalse(os.path.lexists(self.chain[0]))

    def test_missing_installer_create_false_writes_nothing(self) -> None:
        self.prepare_chain(3)
        before = self.snapshot()
        owner = self.open_owner(create=False)
        self.assertIsNone(owner.fd)
        self.assertIsNone(owner.read("missing.json"))
        self.assertEqual(self.snapshot(), before)
        self.assertFalse(os.path.lexists(self.chain[3]))

    def test_create_true_makes_every_missing_directory_private_under_022(self) -> None:
        previous = os.umask(0o022)
        try:
            owner = self.open_owner(create=True)
            self.assertIsNotNone(owner.fd)
            self.assert_private_chain()
            self.assertEqual(list(self.chain[3].iterdir()), [])
        finally:
            os.umask(previous)

    def test_existing_safe_parent_keeps_mode_owner_and_identity(self) -> None:
        self.prepare_chain(1)
        parent = self.chain[0]
        parent.chmod(0o755)
        before = parent.lstat()
        previous = os.umask(0o022)
        try:
            owner = self.open_owner(create=True)
            self.assertIsNotNone(owner.fd)
            for path in self.chain[1:]:
                info = path.lstat()
                self.assertTrue(stat.S_ISDIR(info.st_mode), path)
                self.assertEqual(stat.S_IMODE(info.st_mode), 0o700, path)
                self.assertEqual(info.st_uid, os.geteuid(), path)
        finally:
            os.umask(previous)
        after = parent.lstat()
        self.assertEqual((after.st_mode, after.st_uid, after.st_gid, after.st_dev, after.st_ino),
                         (before.st_mode, before.st_uid, before.st_gid, before.st_dev, before.st_ino))

    def test_existing_state_and_record_are_unchanged_by_open_and_read(self) -> None:
        self.prepare_chain(4)
        record = self.chain[3] / "retained.json"
        record.write_bytes(b'{"retained":true}\n')
        record.chmod(0o600)
        before = self.snapshot()
        for create in (False, True):
            with self.subTest(create=create):
                owner = self.open_owner(create=create)
                self.assertIsNotNone(owner.fd)
                self.assertEqual(owner.read(record.name), b'{"retained":true}\n')
                self.assertIsNone(owner.read("missing.json"))
                self.assertEqual(self.snapshot(), before)

    def assert_refused_unchanged(self) -> None:
        before = self.snapshot()
        for create in (False, True):
            with self.subTest(create=create):
                with self.assertRaises(installer.InstallRefused):
                    self.open_owner(create=create)
                self.assertEqual(self.snapshot(), before)

    def test_invalid_xdg_refuses_without_mutation(self) -> None:
        # Invalid locations remain inside the fixture, even if validation regresses.
        for xdg in (self.home, self.home / "public" / "state", self.base / ".other" / "state"):
            with self.subTest(xdg=xdg):
                self.fixture_path(xdg)
                with mock.patch.dict(os.environ, {"XDG_STATE_HOME": str(xdg)}):
                    self.assert_refused_unchanged()

    def test_symlinked_parent_refuses_without_mutation(self) -> None:
        destination = self.home / ".real-local"
        destination.mkdir(mode=0o700)
        (destination / "retained.bin").write_bytes(b"retained\x00\n")
        self.chain[0].symlink_to(destination, target_is_directory=True)
        self.assert_refused_unchanged()

    def test_symlinked_installer_refuses_without_mutation(self) -> None:
        self.prepare_chain(3)
        destination = self.home / ".retained"
        destination.mkdir(mode=0o700)
        (destination / "retained.bin").write_bytes(b"retained\x00\n")
        self.chain[3].symlink_to(destination, target_is_directory=True)
        self.assert_refused_unchanged()

    @unittest.skipUnless(sys.platform == "darwin", "legacy owner root is macOS-only")
    def test_legacy_only_path_is_preserved_without_default_creation(self) -> None:
        legacy = self.home / "Library" / "Application Support" / "codex-agents"
        self.fixture_path(legacy)
        legacy.mkdir(parents=True, mode=0o700)
        retained = legacy / "retained.bin"
        retained.write_bytes(b"legacy contents\x00\n")
        self.assertEqual(installer.attest.default_state_root(), legacy)
        before = self.snapshot()
        preview = self.open_owner(create=False)
        self.assertIsNone(preview.fd)
        self.assertEqual(self.snapshot(), before)
        owner = self.open_owner(create=True)
        self.assertIsNotNone(owner.fd)
        opened = os.fstat(owner.fd)
        folder = (legacy / "installer").lstat()
        self.assertEqual((opened.st_dev, opened.st_ino), (folder.st_dev, folder.st_ino))
        self.assertEqual(stat.S_IMODE(folder.st_mode), 0o700)
        self.assertEqual(folder.st_uid, os.geteuid())
        self.assertEqual(retained.read_bytes(), b"legacy contents\x00\n")
        self.assertFalse(os.path.lexists(self.chain[0]))
        after = self.snapshot()
        # Adding the installer child changes only the legacy parent's timestamps.
        key = str(legacy.relative_to(self.base))
        self.assertEqual(after[key][:5], before[key][:5])
        for name, entry in before.items():
            if name != key:
                self.assertEqual(after[name], entry, name)
        self.assertEqual(set(after) - set(before), {str((legacy / "installer").relative_to(self.base))})


def assert_history_file_plan(case: unittest.TestCase, completed: subprocess.CompletedProcess) -> None:
    case.assertEqual(completed.returncode, 0)
    report = json.loads(completed.stdout)
    case.assertIsInstance(report, dict)
    case.assertEqual(report.get("operation"), "install")
    case.assertIs(report.get("ok"), True)
    case.assertIs(report.get("applied"), False)
    case.assertNotIn("refused", report)
    for name in ("codex", "claude", "claude_settings", "enforcement"):
        part = report.get(name)
        case.assertIsInstance(part, dict)
        case.assertTrue(part)
        case.assertNotIn("error", part)
        if name in ("codex", "claude"):
            case.assertEqual(part.get("exit_code"), 0)
    case.assertTrue(report["codex"]["files"])
    case.assertIs(report["codex"]["apply"], False)
    case.assertTrue(report["claude"]["changed_paths"])


@unittest.skipIf(HOOK_PYTHON is None, "no Python here may be named in the learning hooks")
class FreshHomeInstallerTests(unittest.TestCase):
    """Exercise the real entry point without the in-process owner-state fixture."""

    def setUp(self) -> None:
        self.enterContext(own_owner_state())  # D1712: the spawning process judges its own children by its own state
        self.base = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.home = self.base / "B"
        self.home.mkdir(mode=0o700)
        self.state = self.home / ".local" / "state" / "codex-agents"
        self.witness = self.state.with_name(".codex-agents-git-admission-history")
        self.target = self.base / "target"
        # Do not inherit CODEX_HOME, provider/session markers, or account configuration.
        self.environment = {
            "PATH": os.defpath,
            "HOME": str(self.home),
            "XDG_STATE_HOME": str(self.home / ".local" / "state"),
            "TMPDIR": str(self.base),
            **{key: GIT_ENV[key] for key in (
                "GIT_CONFIG_NOSYSTEM", "GIT_CONFIG_GLOBAL", "GIT_AUTHOR_NAME", "GIT_AUTHOR_EMAIL",
                "GIT_COMMITTER_NAME", "GIT_COMMITTER_EMAIL", "GIT_CONFIG_COUNT",
                "GIT_CONFIG_KEY_0", "GIT_CONFIG_VALUE_0", "GIT_CONFIG_KEY_1", "GIT_CONFIG_VALUE_1",
            )},
        }
        # Earlier tests can leave the permanent native-spawn audit hook installed.
        # Fixture Git runs in a fresh interpreter; no hook is removed or patched.
        prepared = self.run_fixture("print(json.dumps(make_target(base)[1]))")
        self.codex_options = json.loads(prepared.stdout)
        self.assertEqual(list(self.home.iterdir()), [])

    def run_fixture(self, code: str) -> subprocess.CompletedProcess:
        bootstrap = (
            "import json, sys\n"
            "from pathlib import Path\n"
            "sys.path.insert(0, sys.argv[1])\n"
            "sys.path.insert(1, str(Path(sys.argv[1]).parent / 'scripts'))\n"
            "from test_install import git, installer, make_target\n"
            "base = Path(sys.argv[2])\n"
            "target = base / 'target'\n"
        )
        completed = subprocess.run(
            [HOOK_PYTHON, "-I", "-B", "-S", "-X", "pycache_prefix=/dev/null", "-c",
             bootstrap + code, str(Path(__file__).resolve().parent), str(self.base)],
            cwd=self.base, env=self.environment, stdin=subprocess.DEVNULL,
            capture_output=True, text=True, timeout=120, check=False,
        )
        self.assertEqual(completed.returncode, 0, (completed.stdout, completed.stderr))
        return completed

    def run_install(self, *, apply: bool = False) -> tuple[subprocess.CompletedProcess, dict]:
        command = [HOOK_PYTHON, "-I", "-B", "-S", "-X", "pycache_prefix=/dev/null",
                   str(_SCRIPT), "install", "--target", str(self.target), *self.codex_options]
        if apply:
            command.append("--apply")
        completed = subprocess.run(command, cwd=self.base, env=self.environment,
                                   stdin=subprocess.DEVNULL, capture_output=True, text=True,
                                   timeout=120, check=False)
        self.assertTrue(completed.stdout.strip(), completed.stderr)
        return completed, json.loads(completed.stdout)

    def assert_ok(self, completed: subprocess.CompletedProcess, report: dict) -> None:
        self.assertEqual(completed.returncode, 0, (report, completed.stderr))
        self.assertIs(report.get("ok"), True, report)

    def assert_no_launch_history(self) -> None:
        for path in (self.state / "runner-sessions", self.state / "git-admissions.json", self.witness):
            self.assertFalse(os.path.lexists(path), path)

    @__import__('test_framework').requirements('L11.2', why_not_scenario='Independent writers contend on a real project directory.')
    def test_busy_project_refuses_every_installer_before_writing(self):
        import fcntl
        self.prepare_private_state()
        before = self.tree_snapshot(self.target)
        lock = os.open(self.target, os.O_RDONLY | os.O_DIRECTORY)
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            self.assert_ok(*self.run_install())
            for script, options in ((installer.CODEX_INSTALLER, self.codex_options),
                                    (installer.CLAUDE_INSTALLER, []), (_SCRIPT, self.codex_options)):
                with self.subTest(script=script.name, package=script.parents[1].name):
                    result = subprocess.run(
                        [HOOK_PYTHON, "-I", "-B", "-S", "-X", "pycache_prefix=/dev/null", str(script),
                         "install", "--apply", "--target", str(self.target), *options],
                        cwd=self.base, env=self.environment, stdin=subprocess.DEVNULL,
                        capture_output=True, text=True, timeout=60)
                    self.assertEqual(2, result.returncode, result.stderr)
                    message = json.loads(result.stdout)
                    self.assertRegex(message.get("refused") or message.get("error", ""), "in progress|installation_busy")
                    self.assertEqual(before, self.tree_snapshot(self.target))
        finally:
            os.close(lock)
        self.assert_ok(*self.run_install(apply=True))

    @__import__('test_framework').requirements('L11.2', why_not_scenario='Check descriptor identity and contention independently.')
    def test_child_rechecks_the_inherited_project_and_lock(self):
        import fcntl
        self.prepare_private_state()
        before = self.tree_snapshot(self.target)
        held = os.open(self.target, os.O_DIRECTORY | os.O_RDONLY)
        try:
            fcntl.flock(held, fcntl.LOCK_EX | fcntl.LOCK_NB)
            for project in (self.base, self.target):
                # Neither another folder nor a fresh open of the locked folder
                # can substitute for the caller's open file description.
                other = os.open(project, os.O_DIRECTORY | os.O_RDONLY)
                try:
                    for script, options in ((installer.CODEX_INSTALLER, self.codex_options),
                                            (installer.CLAUDE_INSTALLER, [])):
                        with self.subTest(package=script.parents[1].name, same=project == self.target):
                            result = subprocess.run(
                                [HOOK_PYTHON, "-I", "-B", "-S", "-X", "pycache_prefix=/dev/null", str(script),
                                 "install", "--apply", "--target", str(self.target), *options,
                                 "--project-lock-fd", str(other)],
                                pass_fds=(other,), cwd=self.base, env=self.environment, stdin=subprocess.DEVNULL,
                                capture_output=True, text=True, timeout=60)
                            self.assertEqual(2, result.returncode, result.stderr)
                            report = json.loads(result.stdout)
                            self.assertEqual([], report["writes"])
                            self.assertEqual([], report["folders_created"])
                            pattern = ("in progress|installation_busy" if project == self.target
                                       else "another project|invalid_root")
                            self.assertRegex(report["error"], pattern)
                            self.assertEqual(before, self.tree_snapshot(self.target))
                finally:
                    os.close(other)
        finally:
            os.close(held)

    @__import__('test_framework').requirements('L11.2', why_not_scenario='A real writer outlives its parent across an exec boundary.')
    def test_package_child_retains_exclusion_after_parent_exit(self):
        import fcntl
        import time
        # Pause the actual second package just inside its interpreter. Leave
        # descriptor inheritance entirely to the production subprocess call.
        pause = """
import pathlib, runpy, sys, time
base = pathlib.Path.cwd()
(base / 'ready').touch()
deadline = time.monotonic() + 30
while not (base / 'continue').exists():
    if time.monotonic() > deadline:
        sys.exit(71)
    time.sleep(.02)
sys.argv.pop(0)
try:
    runpy.run_path(sys.argv[0], run_name='__main__')
except SystemExit as exc:
    (base / 'result').write_text(str(exc.code))
    raise
"""
        parent = """
import os, subprocess, time
run = subprocess.run
def start(command, **opts):
    path = str(installer.CLAUDE_INSTALLER)
    if path not in command or '--apply' not in command:
        return run(command, **opts)
    at = command.index(path)
    opts.pop('capture_output')
    with (base / 'child.log').open('w') as log:
        process = subprocess.Popen([*command[:at], '-c', pause, *command[at:]], stdout=log, stderr=log, **opts)
        until = time.monotonic() + 15
        while not (base / 'ready').exists():
            if process.poll() is not None or time.monotonic() > until:
                raise RuntimeError((base / 'child.log').read_text()[-500:])
            time.sleep(.02)
        os._exit(0)
subprocess.run = start
raise SystemExit(installer.main(['install', '--target', str(target), '--apply', *options]) or 72)
"""
        probe = os.open(self.target, os.O_DIRECTORY | os.O_RDONLY)
        try:
            try:
                self.run_fixture(f"options = {self.codex_options!r}\npause = {pause!r}\n" + parent)
                self.assertTrue((self.target / installer.CODEX_MANIFEST).is_file())
                self.assertFalse((self.target / installer.CLAUDE_MANIFEST).exists())
                with self.assertRaises(BlockingIOError):
                    fcntl.flock(probe, fcntl.LOCK_EX | fcntl.LOCK_NB)
                result, report = self.run_install(apply=True)
                self.assertEqual(2, result.returncode)
                self.assertIn("in progress", report["refused"])
            finally:
                os.close(probe)
                (self.base / "continue").touch()
                deadline = time.monotonic() + 20
                while (self.base / "ready").exists() and not (self.base / "result").exists():
                    if time.monotonic() >= deadline:
                        self.fail((self.base / "child.log").read_text()[-500:])
                    time.sleep(.02)
            self.assertEqual("0", (self.base / "result").read_text())
            self.assertTrue((self.target / installer.CLAUDE_MANIFEST).is_file())
        finally:
            # Check final release even if the parent did not get to run cleanup.
            probe = os.open(self.target, os.O_DIRECTORY | os.O_RDONLY)
            try:
                until = time.monotonic() + 5
                while True:
                    try:
                        fcntl.flock(probe, fcntl.LOCK_EX | fcntl.LOCK_NB)
                        break
                    except BlockingIOError:
                        if time.monotonic() > until:
                            raise
                        time.sleep(.02)
            finally:
                os.close(probe)

    def prepare_private_state(self, *, create_root: bool = True) -> None:
        # Negative cases only: make each component explicitly private, without owner tools.
        paths = [self.home / ".local", self.home / ".local" / "state"]
        if create_root:
            paths.append(self.state)
        for path in paths:
            path.mkdir(mode=0o700)

    def tree_snapshot(self, root: Path) -> dict:
        """Include empty folders, symlinks, metadata and bytes, without following links."""
        result = {}

        def visit(path: Path) -> None:
            info = path.lstat()
            content = (os.readlink(path) if path.is_symlink() else
                       None if path.is_dir() else path.read_bytes())
            result[str(path.relative_to(root))] = (info.st_mode, info.st_uid, info.st_gid,
                                                  info.st_dev, info.st_ino, content)
            if path.is_dir() and not path.is_symlink():
                for child in path.iterdir():
                    visit(child)

        visit(root)
        return result

    def assert_refused_unchanged(self, *, apply: bool) -> None:
        home_before = self.tree_snapshot(self.home)
        target_before = self.tree_snapshot(self.target)
        completed, report = self.run_install(apply=apply)
        self.assertEqual(completed.returncode, 2, (report, completed.stderr))
        self.assertFalse(report.get("ok", False), report)
        self.assertEqual(self.tree_snapshot(self.home), home_before)
        self.assertEqual(self.tree_snapshot(self.target), target_before)

    def test_R1_apply_bootstraps_missing_chain_owner_only(self) -> None:
        completed, report = self.run_install(apply=True)
        self.assert_ok(completed, report)
        for path in (self.home / ".local", self.home / ".local" / "state", self.state):
            info = path.lstat()
            self.assertTrue(path.is_dir() and not path.is_symlink(), path)
            self.assertEqual(info.st_mode & 0o777, 0o700, path)
            self.assertEqual(info.st_uid, os.geteuid(), path)
        record = self.state / "installer" / installer.OwnerState.record_name(self.target)
        self.assertTrue(record.is_file(), record)
        self.assert_no_launch_history()

    def test_R2_preview_missing_chain_is_read_only(self) -> None:
        before = inventory(self.target)
        complete = self.tree_snapshot(self.base)
        completed, report = self.run_install()
        self.assertEqual(2, completed.returncode, report)
        self.assertEqual({"operation", "refused"}, set(report))
        self.assertIn("Run ./setup.sh first", report["refused"])
        self.assertIn("preview", report["refused"])
        self.assertEqual(complete, self.tree_snapshot(self.base))
        self.assertFalse(os.path.lexists(self.home / ".local"))
        self.assertEqual(inventory(self.target), before)
        self.assert_no_launch_history()

    def test_R3_repeated_apply_keeps_state_directory_modes_and_inodes(self) -> None:
        self.assert_ok(*self.run_install(apply=True))
        # Match the existing adoption fixture: repeat against committed managed files.
        self.run_fixture("git(target, 'add', '.')\ngit(target, 'commit', '-qm', 'install packages')")
        paths = (self.home / ".local", self.home / ".local" / "state", self.state,
                 self.state / "installer")
        before = {path: (path.lstat().st_mode, path.lstat().st_ino) for path in paths}
        target_before = inventory(self.target)
        self.assert_ok(*self.run_install(apply=True))
        self.assertEqual({path: (path.lstat().st_mode, path.lstat().st_ino) for path in paths}, before)
        self.assertEqual(inventory(self.target), target_before)
        self.assert_no_launch_history()

    def test_R4_public_state_root_refuses_without_changes(self) -> None:
        self.prepare_private_state()
        self.state.chmod(0o755)
        for apply in (False, True):
            with self.subTest(apply=apply):
                self.assert_refused_unchanged(apply=apply)

    def test_R4_symlinked_local_refuses_without_changes(self) -> None:
        destination = self.home / ".real-local"
        destination.mkdir(mode=0o700)
        (self.home / ".local").symlink_to(destination, target_is_directory=True)
        for apply in (False, True):
            with self.subTest(apply=apply):
                self.assert_refused_unchanged(apply=apply)

    def test_R5_existing_runner_record_refuses_and_is_preserved(self) -> None:
        self.prepare_private_state()
        sessions = self.state / "runner-sessions"
        sessions.mkdir(mode=0o700)
        record = sessions / "retained.json"
        record.write_bytes(b'{"project":"fixture","session":"retained"}\n')
        record.chmod(0o600)
        for apply in (False, True):
            with self.subTest(apply=apply):
                self.assert_refused_unchanged(apply=apply)

    def prepare_corrupt_history(self) -> None:
        self.prepare_private_state()
        self.witness.mkdir(mode=0o700)
        for folder in (self.state, self.witness):
            path = folder / "git-admissions.json"
            path.write_bytes(b'{broken history\n' if folder == self.state else
                             b'{"version":1,"workspaces":{}}\n')
            path.chmod(0o600)

    def test_R6_corrupt_history_preserves_primary_and_witness(self) -> None:
        self.prepare_corrupt_history()
        self.assert_refused_unchanged(apply=True)

    def test_R6_corrupt_history_preview_preserves_primary_and_witness(self) -> None:
        self.prepare_corrupt_history()
        before = [self.tree_snapshot(root) for root in (self.home, self.target)]
        try:
            completed, _ = self.run_install(apply=False)
            assert_history_file_plan(self, completed)
        finally:
            for root, snapshot in zip((self.home, self.target), before):
                with self.subTest(tree=root.name):
                    self.assertTrue(self.tree_snapshot(root) == snapshot)

    def prepare_witness_without_state(self, *, corrupt: bool = False) -> None:
        self.prepare_private_state(create_root=False)
        self.witness.mkdir(mode=0o700)
        path = self.witness / "git-admissions.json"
        path.write_bytes(b'{broken witness\n' if corrupt else b'{"version":1,"workspaces":{}}\n')
        path.chmod(0o600)
        self.assertFalse(os.path.lexists(self.state))

    def test_R6_witness_without_primary_is_preserved(self) -> None:
        self.prepare_witness_without_state()
        self.assert_refused_unchanged(apply=True)
        self.assertFalse(os.path.lexists(self.state))

    def test_R6_witness_without_primary_preview_is_preserved(self) -> None:
        self.prepare_witness_without_state()
        self.assert_refused_unchanged(apply=False)
        self.assertFalse(os.path.lexists(self.state))

    def test_R6_corrupt_witness_without_state_is_preserved(self) -> None:
        self.prepare_witness_without_state(corrupt=True)
        self.assert_refused_unchanged(apply=True)
        self.assertFalse(os.path.lexists(self.state))

    def test_R6_corrupt_witness_without_state_preview_is_preserved(self) -> None:
        self.prepare_witness_without_state(corrupt=True)
        self.assert_refused_unchanged(apply=False)
        self.assertFalse(os.path.lexists(self.state))

    @unittest.skipUnless(sys.platform == "darwin", "legacy owner root is macOS-only")
    def test_R7_legacy_only_selection_never_creates_default_root(self) -> None:
        legacy = self.home / "Library" / "Application Support" / "codex-agents"
        legacy.mkdir(parents=True, mode=0o700)
        unrelated = legacy / "unrelated"
        unrelated.mkdir(mode=0o700)
        (unrelated / "retained.bin").write_bytes(b"legacy contents\x00\n")
        retained = self.tree_snapshot(unrelated)
        # Keep XDG isolated, and prove the runtime really selects legacy over it.
        selected = self.run_fixture(
            "print(json.dumps([str(installer.attest.host_paths.default_state_root()),\n"
            "                  str(installer.attest.host_paths.owner_state_root())]))"
        )
        self.assertEqual(json.loads(selected.stdout), [str(self.state), str(legacy)])
        record = legacy / "installer" / installer.OwnerState.record_name(self.target)
        for apply in (False, True):
            with self.subTest(apply=apply):
                complete = self.tree_snapshot(self.base)
                completed, report = self.run_install(apply=apply)
                self.assertEqual(2, completed.returncode, report)
                self.assertEqual({"operation", "refused"}, set(report))
                self.assertIn("guided setup", report["refused"])
                self.assertIn("./setup.sh", report["refused"])
                self.assertIn("approve", report["refused"])
                self.assertEqual(complete, self.tree_snapshot(self.base))
                self.assertFalse(os.path.lexists(self.home / ".local"))
                self.assertTrue(legacy.is_dir())
                self.assertEqual(self.tree_snapshot(unrelated), retained)
                self.assertFalse(os.path.lexists(record))


@unittest.skipIf(HOOK_PYTHON is None, "no Python here may be named in the learning hooks")
class ReadOnlyPreviewTests(unittest.TestCase):
    """Check complete trees independently of results, including paired history cases."""

    def setUp(self) -> None:
        self.enterContext(own_owner_state())  # D1712: the spawning process judges its own children by its own state
        self.base = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.home = self.base / "B"
        self.home.mkdir(mode=0o700)
        self.target = self.base / "target"
        self.state = self.home / ".local" / "state" / "codex-agents"
        self.witness = self.state.with_name(".codex-agents-git-admission-history")
        # Match the fresh-home fixture's explicit child environment, without
        # inheriting provider/session markers, CODEX_HOME or account config.
        self.environment = {
            "PATH": os.defpath, "HOME": str(self.home),
            "XDG_STATE_HOME": str(self.home / ".local" / "state"),
            "TMPDIR": str(self.base),
            **{key: GIT_ENV[key] for key in (
                "GIT_CONFIG_NOSYSTEM", "GIT_CONFIG_GLOBAL", "GIT_AUTHOR_NAME", "GIT_AUTHOR_EMAIL",
                "GIT_COMMITTER_NAME", "GIT_COMMITTER_EMAIL", "GIT_CONFIG_COUNT",
                "GIT_CONFIG_KEY_0", "GIT_CONFIG_VALUE_0", "GIT_CONFIG_KEY_1", "GIT_CONFIG_VALUE_1",
            )},
        }
        # A fresh interpreter avoids hooks retained by another test, without
        # removing or patching any hook. Git only prepares this disposable repo.
        prepared = self.child([
            "-c", "import json, sys\nfrom pathlib import Path\n"
            "sys.path.insert(0, sys.argv[1])\n"
            "sys.path.insert(1, str(Path(sys.argv[1]).parent / 'scripts'))\n"
            "from test_install import make_target\n"
            "print(json.dumps(make_target(Path(sys.argv[2]))[1]))\n",
            str(Path(__file__).resolve().parent), str(self.base),
        ])
        self.assertEqual(prepared.returncode, 0, self.diagnostic(prepared))
        try:
            self.codex_options = json.loads(prepared.stdout)
        except ValueError:
            self.fail("fixture did not return structured options")
        self.assertTrue(not list(self.home.iterdir()), "fixture preparation changed the home")
        retained = self.home / ".unrelated"
        retained.mkdir(mode=0o700)
        (retained / "empty").mkdir(mode=0o700)
        (retained / "retained.bin").write_bytes(b"unrelated home bytes\x00\n")
        (retained / "link").symlink_to("retained.bin")

    def fixture_path(self, path: Path) -> None:
        self.assertTrue(path.is_absolute() and path.is_relative_to(self.base),
                        "path escaped disposable fixture")
        self.assertTrue(Path(os.path.realpath(path)).is_relative_to(self.base),
                        "resolved path escaped disposable fixture")

    def child(self, arguments: list[str]) -> subprocess.CompletedProcess:
        self.fixture_path(self.home)
        self.fixture_path(self.target)
        self.assertTrue(self.environment["HOME"] == str(self.home), "child HOME is not isolated")
        self.fixture_path(Path(self.environment["XDG_STATE_HOME"]))
        try:
            return subprocess.run(
                [HOOK_PYTHON, "-I", "-B", "-S", "-X", "pycache_prefix=/dev/null", *arguments],
                cwd=self.base, env=self.environment, stdin=subprocess.DEVNULL,
                capture_output=True, text=True, timeout=120, check=False,
            )
        except subprocess.TimeoutExpired:
            self.fail("isolated child timed out (output withheld)")
        except OSError:
            self.fail("isolated child could not start (details withheld)")

    @staticmethod
    def diagnostic(completed: subprocess.CompletedProcess) -> str:
        """Allowlist observations, never echo paths, reports, stderr or history."""
        try:
            report = json.loads(completed.stdout)
        except ValueError:
            report = None
        structured = isinstance(report, dict)
        errors = []

        def collect(value) -> None:
            if isinstance(value, dict):
                for key, item in value.items():
                    if key in {"error", "errors", "refused", "reason_code"}:
                        errors.append(json.dumps(item))
                    elif isinstance(item, (dict, list)):
                        collect(item)
            elif isinstance(value, list):
                for item in value:
                    collect(item)

        collect(report)
        evidence = "\n".join([*errors, completed.stderr])
        categories = [message for message in (
            "git admission state is corrupt",
            "git admission authority is missing or unsafe",
            "git admission authority is unresolved or unsafe",
            "git admission state is not owner-private",
            "git admission history is missing or rolled back",
            "the learning state is missing but its Git admission history survives",
            "both legacy and default learning state folders exist",
            "XDG_STATE_HOME must be inside a hidden folder",
            "target is not a usable Git working tree",
            "NativeLaunchRefused", "ValueError", "AttestError", "HostPathError",
        ) if message in evidence]
        if evidence and not categories:
            categories.append("unclassified error (text withheld)")
        return json.dumps({
            "status": completed.returncode, "structured": structured,
            "ok": report.get("ok") if structured and type(report.get("ok")) is bool else None,
            "applied": (report.get("applied") if structured
                        and type(report.get("applied")) is bool else None),
            "categories": categories,
        }, sort_keys=True)

    def snapshot(self, root: Path) -> dict:
        """All entries including .git; omit atime, which reads may update."""
        result = {}

        def visit(path: Path) -> None:
            self.fixture_path(path)
            try:
                info = path.lstat()
                if stat.S_ISLNK(info.st_mode):
                    content = os.readlink(path)
                elif stat.S_ISDIR(info.st_mode):
                    content = None
                else:
                    self.assertTrue(stat.S_ISREG(info.st_mode), "unexpected fixture entry type")
                    content = path.read_bytes()
            except OSError:
                self.fail("fixture snapshot could not read an entry (details withheld)")
            result[path.relative_to(root).as_posix()] = (
                info.st_mode, info.st_uid, info.st_gid, info.st_dev, info.st_ino,
                info.st_nlink, info.st_size, info.st_mtime_ns, info.st_ctime_ns, content,
            )
            if stat.S_ISDIR(info.st_mode):
                for entry in path.iterdir():
                    visit(entry)

        visit(root)
        return result

    def unchanged_child(self, arguments: list[str]) -> subprocess.CompletedProcess:
        before = {"home": self.snapshot(self.home), "project": self.snapshot(self.target)}
        try:
            completed = self.child(arguments)
        finally:
            # Separate subtests ensure a change in one tree does not hide the other.
            for name, root in (("home", self.home), ("project", self.target)):
                with self.subTest(preservation=name):
                    self.assertTrue(self.snapshot(root) == before[name],
                                    name + " changed (tree contents withheld)")
        print("ReadOnlyPreviewTests " + self._testMethodName + ": " + self.diagnostic(completed))
        return completed

    def install_arguments(self, *, apply: bool = False) -> list[str]:
        return [str(_SCRIPT), "install", "--target", str(self.target), *self.codex_options,
                *(["--apply"] if apply else [])]

    def prepare_history(self, *, corrupt_witness: bool) -> tuple[bytes, bytes]:
        for path in (self.home / ".local", self.state.parent, self.state, self.witness):
            self.fixture_path(path)
            path.mkdir(mode=0o700)
        valid = b'{"version":1,"workspaces":{}}\n'
        primary_bytes = valid if corrupt_witness else b'{broken primary\n'
        witness_bytes = b'{broken witness\n' if corrupt_witness else valid
        for root, content in ((self.state, primary_bytes), (self.witness, witness_bytes)):
            path = root / "git-admissions.json"
            path.write_bytes(content)
            path.chmod(0o600)
        return primary_bytes, witness_bytes

    def assert_history_bytes(self, expected: tuple[bytes, bytes]) -> None:
        for label, root, content in (("primary", self.state, expected[0]),
                                     ("witness", self.witness, expected[1])):
            with self.subTest(history=label):
                try:
                    actual = (root / "git-admissions.json").read_bytes()
                except OSError:
                    self.fail(label + " history could not be read (details withheld)")
                self.assertTrue(actual == content,
                                label + " bytes changed (contents withheld)")

    def assert_apply_refused(self, completed: subprocess.CompletedProcess) -> None:
        # This exact outcome requirement is independent of preservation above.
        diagnostic = self.diagnostic(completed)
        self.assertEqual(completed.returncode, 2, diagnostic)
        try:
            report = json.loads(completed.stdout)
        except ValueError:
            self.fail("apply refusal was not JSON: " + diagnostic)
        self.assertTrue(isinstance(report, dict), diagnostic)
        self.assertIsInstance(report.get("refused"), str, diagnostic)
        self.assertTrue(report["refused"].strip(), diagnostic)
        for key in ("ok", "applied"):
            self.assertIs(report.get(key, False), False, diagnostic)

    def check_paired_history(self, expected: tuple[bytes, bytes], *, apply: bool) -> None:
        try:
            completed = self.unchanged_child(self.install_arguments(apply=apply))
            if apply:
                self.assert_apply_refused(completed)
            else:
                assert_history_file_plan(self, completed)
        finally:
            self.assert_history_bytes(expected)

    def test_missing_root_preview_preserves_complete_home_and_project(self) -> None:
        self.assertFalse(os.path.lexists(self.home / ".local"))
        self.unchanged_child(self.install_arguments())
        self.assertFalse(os.path.lexists(self.home / ".local"))

    def test_corrupt_primary_preview_preserves_complete_trees_and_bytes(self) -> None:
        expected = self.prepare_history(corrupt_witness=False)
        self.check_paired_history(expected, apply=False)

    def test_corrupt_witness_preview_preserves_valid_primary_and_complete_trees(self) -> None:
        expected = self.prepare_history(corrupt_witness=True)
        self.check_paired_history(expected, apply=False)

    def test_corrupt_primary_apply_refuses_and_preserves_both_histories(self) -> None:
        expected = self.prepare_history(corrupt_witness=False)
        self.check_paired_history(expected, apply=True)

    def test_corrupt_witness_apply_refuses_and_preserves_valid_primary(self) -> None:
        expected = self.prepare_history(corrupt_witness=True)
        self.check_paired_history(expected, apply=True)

    def prepare_legacy(self) -> Path:
        legacy = self.home / "Library" / "Application Support" / "codex-agents"
        self.fixture_path(legacy)
        legacy.mkdir(parents=True, mode=0o700)
        (legacy / "retained.bin").write_bytes(b"legacy contents\x00\n")
        return legacy

    @unittest.skipUnless(sys.platform == "darwin", "legacy owner root is macOS-only")
    def test_legacy_only_preview_preserves_complete_home_and_project(self) -> None:
        self.prepare_legacy()
        self.unchanged_child(self.install_arguments())
        self.assertFalse(os.path.lexists(self.home / ".local"))

    @unittest.skipUnless(sys.platform == "darwin", "legacy owner root is macOS-only")
    def test_competing_roots_preview_preserves_complete_home_and_project(self) -> None:
        self.prepare_legacy()
        for path in (self.home / ".local", self.state.parent, self.state):
            path.mkdir(mode=0o700)
        (self.state / "retained.bin").write_bytes(b"default contents\x00\n")
        self.unchanged_child(self.install_arguments())

    @unittest.skipUnless(sys.platform == "darwin", "legacy owner root is macOS-only")
    def test_production_owner_lookup_cli_selects_legacy_without_installing(self) -> None:
        legacy = self.prepare_legacy()
        (legacy / "installer").mkdir(mode=0o700)
        # Production's non-installing owner command, in its own interpreter.
        # No mocked resolver, learning ledger, signer, service or client.
        completed = self.unchanged_child([
            "-c", "import sys\nsys.path.insert(0, sys.argv[1])\n"
            "import attest\nraise SystemExit(attest.owner_tool(['projects-file']))\n",
            str(_SCRIPT.parent),
        ])
        self.assertEqual(completed.returncode, 0, self.diagnostic(completed))
        self.assertTrue(completed.stdout.strip() == str(legacy / "installer" / "setup-projects"),
                        "production owner lookup did not select legacy (output withheld)")
        self.assertFalse(os.path.lexists(self.home / ".local"))

    def test_invalid_xdg_returns_redacted_structured_error_before_git(self) -> None:
        # A guarded Git operation on this target cannot succeed: it is not a repo.
        # Do not use relative/unset XDG, which could select the account's real home.
        self.target = self.base / "non-repository"
        self.target.mkdir(mode=0o700)
        (self.target / "retained.bin").write_bytes(b"not a repository\n")
        self.assertFalse(os.path.lexists(self.target / ".git"))
        self.environment["XDG_STATE_HOME"] = str(self.home / "public" / "state")
        completed = self.unchanged_child(self.install_arguments())
        diagnostic = self.diagnostic(completed)
        self.assertEqual(completed.returncode, 2, diagnostic)
        try:
            report = json.loads(completed.stdout)
        except ValueError:
            self.fail("invalid XDG did not return JSON: " + diagnostic)
        self.assertTrue(isinstance(report, dict), diagnostic)
        self.assertTrue(report.get("ok") is False, diagnostic)
        self.assertTrue(report.get("applied") is False, diagnostic)
        settings = report.get("claude_settings")
        self.assertTrue(isinstance(settings, dict), diagnostic)
        error = settings.get("error")
        self.assertTrue(error == installer.attest.host_paths.XDG_STATE_REFUSED, diagnostic)
        self.assertTrue(str(self.base) not in error, diagnostic)
        self.assertTrue(str(self.home) not in error, diagnostic)
        self.assertTrue(completed.stderr == "", diagnostic)
        self.assertFalse(os.path.lexists(self.home / ".local"))


@unittest.skipUnless(sys.platform == "darwin", "legacy owner root is macOS-only")
@unittest.skipIf(HOOK_PYTHON is None, "no Python here may be named in the learning hooks")
class LegacyOwnershipComponentTests(unittest.TestCase):
    """Real settings-step evidence, independent of full installer CLI outcomes."""

    # Reuse only fixture/inspection helpers, without inheriting the preview tests.
    setUp = ReadOnlyPreviewTests.setUp
    fixture_path = ReadOnlyPreviewTests.fixture_path
    child = ReadOnlyPreviewTests.child
    diagnostic = staticmethod(ReadOnlyPreviewTests.diagnostic)
    snapshot = ReadOnlyPreviewTests.snapshot
    prepare_legacy = ReadOnlyPreviewTests.prepare_legacy

    def test_settings_step_records_exact_rules_under_real_legacy_selection(self) -> None:
        legacy = self.prepare_legacy()
        record = legacy / "installer" / installer.OwnerState.record_name(self.target)
        settings = self.target / installer.CLAUDE_SETTINGS
        for path in (legacy, record, settings, self.state, self.witness):
            self.fixture_path(path)
        self.assertFalse(os.path.lexists(self.home / ".local"))
        self.assertFalse(os.path.lexists(legacy / "installer"))
        self.assertFalse(os.path.lexists(self.target / ".claude"))
        expected_rules = installer.deny_rules()
        self.assertTrue(expected_rules, "expected production deny rules must not be empty")
        before = self.snapshot(self.base)
        try:
            completed = self.child([
                "-c", "import json, os, sys\nfrom pathlib import Path\n"
                "sys.path.insert(0, sys.argv[1])\nimport install as installer\n"
                "target, home = (Path(value) for value in sys.argv[2:4])\n"
                "legacy = home / 'Library' / 'Application Support' / 'codex-agents'\n"
                "default = home / '.local' / 'state' / 'codex-agents'\n"
                # Check real production selection before allowing the write.
                "if (Path(os.environ['HOME']) != home\n"
                "        or installer.attest.host_paths.default_state_root() != default\n"
                "        or installer.attest.host_paths.legacy_state_root() != legacy\n"
                "        or installer.attest.host_paths.owner_state_root() != legacy\n"
                "        or installer.attest.default_state_root() != legacy\n"
                "        or os.path.lexists(home / '.local')):\n"
                "    raise SystemExit('isolated legacy selection failed')\n"
                # The production settings_step expression, without operate/CLI,
                # owner preparation, registration, admission fixtures or mocks.
                "installer.apply_settings(target, installer.plan_settings(target, 'install'))\n"
                "print(json.dumps({'legacy_selected': installer.attest.default_state_root() == legacy}))\n",
                str(_SCRIPT.parent), str(self.target), str(self.home),
            ])
        finally:
            after = self.snapshot(self.base)
            # Only these four entries may be added anywhere in the fixture,
            # including HOME, the whole project/.git, inputs and TMPDIR.
            additions = {str(path.relative_to(self.base)) for path in (
                legacy / "installer", record, self.target / ".claude", settings,
            )}
            self.assertTrue(set(after) - set(before) == additions,
                            "unexpected fixture additions (paths withheld)")
            self.assertTrue(set(before) <= set(after), "fixture entries were removed (paths withheld)")
            parents = {str(path.relative_to(self.base)) for path in (legacy, self.target)}
            for name, entry in before.items():
                if name in parents:
                    # A new child directory changes its parent's size, times
                    # and link count; identity, permissions and owner must stay.
                    self.assertTrue(after[name][:5] == entry[:5] and after[name][9:] == entry[9:],
                                    "parent identity or permissions changed (path withheld)")
                    self.assertEqual(after[name][5], entry[5] + 1,
                                     "unexpected parent directory link count")
                else:
                    self.assertTrue(after[name] == entry,
                                    "unrelated fixture entry changed (path withheld)")
        diagnostic = self.diagnostic(completed)
        self.assertEqual(completed.returncode, 0, diagnostic)
        self.assertTrue(completed.stderr == "", diagnostic)
        self.assertTrue(completed.stdout.strip() == '{"legacy_selected": true}', diagnostic)
        self.assertTrue(json.loads(settings.read_bytes()) == {"permissions": {"deny": expected_rules}},
                        "settings differ from the exact production deny rules (contents withheld)")
        self.assertTrue(json.loads(record.read_bytes()) == {
            "format": 1, "project": str(self.target), "created_settings_file": True,
            "created_permissions": True, "created_deny": True, "deny": expected_rules,
        }, "legacy ownership record differs from the exact expected record (contents withheld)")
        for path, directory, mode in ((legacy / "installer", True, 0o700),
                                      (record, False, 0o600), (settings, False, 0o644)):
            info = path.lstat()
            self.assertTrue(stat.S_ISDIR(info.st_mode) if directory
                            else stat.S_ISREG(info.st_mode), "unexpected ownership entry type")
            self.assertEqual(stat.S_IMODE(info.st_mode), mode)
            self.assertEqual(info.st_uid, os.geteuid())
        # Explicit absence checks complement the exhaustive fixture comparison:
        # neither learning root gets history/registration or migration outputs.
        self.assertFalse(os.path.lexists(self.home / ".local"))
        self.assertFalse(os.path.lexists(self.witness))
        self.assertFalse(os.path.lexists(self.target / installer.LEGACY_RECORD))
        for root in (legacy, self.state):
            for name in ("runner-sessions", "git-admissions.json", "learning.sqlite3",
                         "installer/setup-projects"):
                self.assertFalse(os.path.lexists(root / name), "unexpected learning or registration entry")
        self.assertFalse(os.path.lexists(legacy.with_name(".codex-agents-git-admission-history")))
        self.assertFalse(os.path.lexists(self.target / installer.CODEX_MANIFEST))
        self.assertFalse(os.path.lexists(self.target / installer.CLAUDE_MANIFEST))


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
