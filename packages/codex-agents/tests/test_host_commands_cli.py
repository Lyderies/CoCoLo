"""The host-command CLI tests (HostCommandCliTests).

Part of the 0.8.75 split of test_host_commands.py by test (decision 490; decisions 423/439 precedent). Shared helpers stay in test_host_commands.py; this module runs only the tests defined here.
"""
from __future__ import annotations

# ruff: noqa: I001 -- tests.support bootstraps the native package import path.

import contextlib
import io
import json
import os
import runpy
import shlex
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from tests.support import BUNDLE_ROOT, TEMP_ROOT

import cli
from codex_agents import host_commands
from codex_agents.host_commands import (
    BINDING_RELATIVE,
    CLI_RELATIVE,
    PRIMARY_HOST_COMMANDS,
    PYTHON_FLAGS,
    render_rule,
    rule_path,
    shell_command,
    write_rule,
)
from codex_agents import session_guard
from tests.test_session_guard import THREAD, SessionFiles

from tests.test_host_commands import (
    BASE_PYTHON,
    NEEDS_TRUSTED_PYTHON,
    expected_copy,
    install_package,
    non_temporary_directory,
    without_codex_home,
)


@NEEDS_TRUSTED_PYTHON
class HostCommandCliTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory(dir=TEMP_ROOT)
        self.addCleanup(self.temporary.cleanup)
        self.base = Path(self.temporary.name)
        outside = non_temporary_directory(self)
        self.project = install_package(outside / "project")
        # The copy may not sit in a temporary directory either.
        # The copy may not sit in a temporary directory either.
        self.home = outside / "home"
        self.home.mkdir()
        self.codex_home = self.home / ".codex"
        self.environ = {"HOME": str(self.home)}
        # Setup commands run in this process, where the account database can be
        # pointed at this test's home; the copy runs as its own process.
        account = mock.patch.object(host_commands, "account_home", lambda: self.home)
        account.start()
        self.addCleanup(account.stop)

    def run_cli(
        self, *arguments: str, expected: int = 0, cli_path: Path | None = None,
        own_project: bool = True, env: dict | None = None,
    ) -> dict:
        project = ["--project-root", str(self.project)] if own_project else []
        environment = {
            **without_codex_home(os.environ), **self.environ, **(env or {}),
            "XDG_STATE_HOME": str(self.home / ".local" / "state"),
        }
        if cli_path is None:
            stdout = io.StringIO()
            with mock.patch.object(sys, "argv", ["cli.py", *arguments, *project]), \
                    mock.patch.dict(os.environ, environment, clear=True), \
                    contextlib.redirect_stdout(stdout):
                code = cli.main()
            self.assertEqual(expected, code, stdout.getvalue())
            return json.loads(stdout.getvalue())
        completed = subprocess.run(
            [sys.executable, *PYTHON_FLAGS, str(cli_path), *arguments, *project],
            capture_output=True, text=True, check=False, stdin=subprocess.DEVNULL,
            env=environment,
        )
        self.assertEqual(expected, completed.returncode, completed.stderr or completed.stdout)
        return json.loads(completed.stdout)

    @__import__('test_framework').requirements('S13H-2', why_not_scenario='Bootstrap isolation contract, including historical and negative argv controls.')
    def test_host_command_reports_the_prefix_and_rule_without_writing(self) -> None:
        report = self.run_cli("host-command", expected=1)
        copy = expected_copy(self.codex_home, self.project)
        self.assertEqual(
            {"ready": False, "argv_prefix": [BASE_PYTHON, *PYTHON_FLAGS, str(copy / CLI_RELATIVE)],
             # Nothing to run yet: without the rule it would stay sandboxed.
             "command_prefix": None, "next_command": None,
             "codex_rule": "missing",
             "rule_file": str(rule_path(self.project, self.environ)),
             "runtime_copy": str(copy),
             # These tests' CODEX_THREAD_ID is no Codex session ID, so the guard says so.
             "session_guard": "CODEX_THREAD_ID is not a Codex session ID"},
            report,
        )
        self.assertFalse(self.codex_home.exists())

    def test_install_then_host_command_reports_installed(self) -> None:
        printed = self.run_cli("install-codex-rule", "--print")
        self.assertFalse(self.codex_home.exists())
        self.assertEqual(render_rule(self.project, environ=self.environ), printed["rule_text"])
        written = self.run_cli("install-codex-rule")
        self.assertEqual(
            ("created", "created", printed["runtime_copy"]),
            (written["codex_rule"], written["runtime_copy_status"], written["runtime_copy"]),
        )
        self.assertEqual(printed["rule_text"], Path(printed["rule_file"]).read_text())
        self.assertEqual("unchanged", self.run_cli("install-codex-rule")["codex_rule"])
        report = self.run_cli("host-command")
        self.assertEqual(("installed", True), (report["codex_rule"], report["ready"]))
        self.assertEqual(str(Path(written["runtime_copy"]) / CLI_RELATIVE), report["argv_prefix"][-1])
        # The text the primary runs is the same words, also from a link to the project.
        self.assertEqual(shell_command(report["argv_prefix"]), report["command_prefix"])
        link = self.base / "project-link"
        link.symlink_to(self.project)
        for root in (self.project, link):
            with self.subTest(root=root):
                report = self.run_cli("host-command", "--project-root", str(root), own_project=False)
                self.assertEqual(
                    [*report["argv_prefix"], "learning-status", "--project-root",
                     str(self.project.resolve())],
                    shlex.split(report["next_command"]),
                )
        # The binding records the installing clone (this source tree's repository).
        binding = json.loads((Path(written["runtime_copy"]) / BINDING_RELATIVE).read_text())
        self.assertEqual(str(Path(os.path.realpath(BUNDLE_ROOT)).parents[2]), binding["clone_root"])

    def run_copy(self, copy_cli: Path, *arguments: str, expected: int = 0,
                 workspace: Path | None = None) -> dict:
        """Run the copy's own cli.py in this process, as the rule would, for a session
        recorded (synthetically) under this test's account home."""

        SessionFiles(self.home).write(workspace or self.project)
        (self.base / "tmp").mkdir(exist_ok=True)
        environment = {
            **without_codex_home(os.environ), **self.environ, "CODEX_THREAD_ID": THREAD,
            "TMPDIR": str(self.base / "tmp"),
            "XDG_STATE_HOME": str(self.home / ".local" / "state"),
        }
        stdout = io.StringIO()
        saved_path = list(sys.path)
        with mock.patch.object(sys, "argv", [str(copy_cli), *arguments]), \
                mock.patch.dict(os.environ, environment, clear=True), \
                mock.patch.object(session_guard, "account_home", lambda: self.home), \
                mock.patch.object(session_guard, "SLASH_TMP", str(self.base / "tmp")), \
                contextlib.redirect_stdout(stdout):
            try:
                runpy.run_path(str(copy_cli), run_name="__main__")
                code = 0
            except SystemExit as exit_:
                code = exit_.code
            finally:
                sys.path[:] = saved_path
        self.assertEqual(expected, code, stdout.getvalue())
        return json.loads(stdout.getvalue())

    def test_the_copy_serves_only_its_project_and_only_while_it_matches(self) -> None:
        copy = Path(self.run_cli("install-codex-rule")["runtime_copy"])
        copy_cli = copy / CLI_RELATIVE
        # Every allowlisted command parses under the exact prefix.
        for command in PRIMARY_HOST_COMMANDS:
            with self.subTest(command=command):
                completed = subprocess.run(
                    [BASE_PYTHON, *PYTHON_FLAGS, str(copy_cli), command, "--help"],
                    capture_output=True, text=True, stdin=subprocess.DEVNULL, check=False,
                )
                self.assertEqual(0, completed.returncode, completed.stderr)
        # The own-root invariant uses the bound project, not the copy's location.
        report = self.run_copy(copy_cli, "validate", "--root", str(self.project), expected=1)
        self.assertIn("package_ready", report)
        other = self.base / "other"
        other.mkdir()
        refused = self.run_copy(
            copy_cli, "learning-status", "--project-root", str(other), expected=2
        )
        self.assertTrue(refused["error"].startswith("--project-root is refused"), refused)
        refused = self.run_copy(copy_cli, "validate", "--root", str(copy), expected=2)
        self.assertTrue(refused["error"].startswith("--root is refused"), refused)
        # A session that can write the home folder is refused before anything runs.
        refused = self.run_copy(
            copy_cli, "validate", "--root", str(self.project), expected=2, workspace=self.home
        )
        self.assertIn("can write to your home folder", refused["error"])
        # `dispatch` is guarded the same way: a session that can write the bridge's
        # scratch container (its control files and exports) is refused first.
        cache = self.base / "cache"
        cache.mkdir()
        with mock.patch.object(session_guard, "host_scratch_base", lambda: str(cache)):
            refused = self.run_copy(
                copy_cli, "dispatch", "--project-root", str(self.project),
                "--assignment", "a.json", "--task", "t.json", "--parent-grant", "g.json",
                "--route", "r.json", "--run-handle", "h", expected=2, workspace=cache,
            )
        self.assertIn("orchestrator's private working folder", refused["error"])
        self.assertFalse((cache / "codex-agents-scratch").exists())
        # So is a command that did not come from a Codex session at all.
        completed = subprocess.run(
            [BASE_PYTHON, *PYTHON_FLAGS, str(copy_cli), "validate", "--root", str(self.project)],
            capture_output=True, text=True, stdin=subprocess.DEVNULL, check=False,
            env={key: value for key, value in os.environ.items() if key != "CODEX_THREAD_ID"},
        )
        self.assertEqual(2, completed.returncode, completed.stdout)
        self.assertIn("CODEX_THREAD_ID is not set", json.loads(completed.stdout)["error"])
        # Owner and setup commands never run from the copy.
        for command in ("host-command", "install-codex-rule", "learning-register"):
            refused = self.run_cli(command, cli_path=copy_cli, expected=2)
            self.assertEqual(
                "a protected runtime copy runs only the primary-host commands", refused["error"]
            )
        # A change to the project's installed runtime stops the copy.
        policy = self.project / ".codex" / "orchestration" / "config" / "routing-policy.json"
        original = policy.read_bytes()
        policy.write_bytes(original + b"\n")
        refused = self.run_copy(copy_cli, "validate", "--root", str(self.project), expected=2)
        self.assertIn("differs from its protected copy", refused["error"])
        self.assertEqual("stale", self.run_cli("host-command", expected=1)["codex_rule"])
        policy.write_bytes(original)
        self.assertEqual("installed", self.run_cli("host-command")["codex_rule"])
        self.assertEqual([], list(copy.rglob("__pycache__")))

    def test_a_differing_rule_needs_replace(self) -> None:
        write_rule(self.project, self.environ, "/opt/other/bin/python3")
        self.assertEqual("stale", self.run_cli("host-command", expected=1)["codex_rule"])
        refused = self.run_cli("install-codex-rule", expected=1)
        self.assertEqual(("differs", False), (refused["codex_rule"], refused["ready"]))
        self.assertEqual(
            "replaced", self.run_cli("install-codex-rule", "--replace")["codex_rule"]
        )
        self.assertEqual("installed", self.run_cli("host-command")["codex_rule"])

    def test_remove_codex_rule_reports_what_it_removed(self) -> None:
        installed = self.run_cli("install-codex-rule")
        removed = self.run_cli("remove-codex-rule")
        self.assertEqual(
            {"ready": True,
             "removed": [installed["rule_file"], str(Path(installed["runtime_copy"]).parent)]},
            removed,
        )
        self.assertEqual({"ready": True, "removed": []}, self.run_cli("remove-codex-rule"))
        self.assertEqual("missing", self.run_cli("host-command", expected=1)["codex_rule"])
        # A project in a temporary folder never gets a rule, but removal still answers.
        temporary_project = self.base / "temporary-project"
        temporary_project.mkdir()
        self.assertEqual(
            {"ready": True, "removed": []},
            self.run_cli(
                "remove-codex-rule", "--project-root", str(temporary_project),
                own_project=False,
            ),
        )

    def test_a_module_planted_in_the_copy_never_imports(self) -> None:
        copy = Path(self.run_cli("install-codex-rule")["runtime_copy"])
        marker = self.base / "planted-ran"
        planted = copy / ".codex" / "orchestration" / "socket.py"
        planted.write_text(f"open({str(marker)!r}, 'w').close()\n")
        refused = self.run_cli(
            "validate", "--root", str(self.project), cli_path=copy / CLI_RELATIVE,
            expected=2, own_project=False,
        )
        self.assertIn("holds files it should not", refused["error"])
        self.assertFalse(marker.exists())
        self.assertEqual("stale", self.run_cli("host-command", expected=1)["codex_rule"])

    def test_host_command_reports_whether_the_session_passes_the_guard(self) -> None:
        self.run_cli("install-codex-rule")
        sessions = SessionFiles(self.home)
        (self.base / "tmp").mkdir()
        env = {"CODEX_THREAD_ID": THREAD, "TMPDIR": str(self.base / "tmp")}
        with mock.patch.object(session_guard, "account_home", lambda: self.home), \
                mock.patch.object(session_guard, "SLASH_TMP", str(self.base / "tmp")):
            sessions.write(self.project)
            self.assertEqual("ok", self.run_cli("host-command", env=env)["session_guard"])
            sessions.write(self.home)
            report = self.run_cli("host-command", env=env)
            self.assertIn("can write to your home folder", report["session_guard"])
            # The clone recorded at install is protected too.
            sessions.write(Path(os.path.realpath(BUNDLE_ROOT)).parents[2])
            report = self.run_cli("host-command", env=env)
            self.assertIn("orchestrator's setup folder", report["session_guard"])

    def test_host_command_reports_an_overridden_home(self) -> None:
        other = self.base / "other-home"
        other.mkdir()
        report = self.run_cli(
            "host-command", expected=1, env={"HOME": os.path.realpath(other)}
        )
        self.assertEqual("unsupported", report["codex_rule"])
        self.assertIn("not this account's home folder", report["reason"])

    def test_host_command_reports_an_unsupported_codex_home(self) -> None:
        elsewhere = self.base / "codex-config"
        report = self.run_cli(
            "host-command", expected=1, env={"CODEX_HOME": str(elsewhere)}
        )
        self.assertEqual(("unsupported", False, None), (
            report["codex_rule"], report["ready"], report["argv_prefix"]
        ))
        self.assertEqual((None, None), (report["command_prefix"], report["next_command"]))
        self.assertIn("only in ~/.codex", report["reason"])
        refused = self.run_cli(
            "install-codex-rule", expected=2, env={"CODEX_HOME": str(elsewhere)}
        )
        self.assertIn("only in ~/.codex", refused["error"])
        self.assertFalse(elsewhere.exists())
        elsewhere.mkdir(mode=0o700)
        self.codex_home.symlink_to(elsewhere)
        report = self.run_cli("host-command", expected=1)
        self.assertEqual("unsupported", report["codex_rule"])
        self.assertIn("symbolic link", report["reason"])

    def test_refusals_are_fixed_messages_without_paths(self) -> None:
        self.codex_home.mkdir()
        (self.codex_home / "rules").symlink_to(self.base)
        report = self.run_cli("install-codex-rule", expected=2)
        self.assertEqual(
            {"ready": False, "error": "Codex rules directory is a symlink"}, report
        )
        (self.project / ".codex" / "orchestration" / "install-manifest.json").unlink()
        report = self.run_cli("install-codex-rule", expected=2)
        self.assertEqual(
            {"ready": False,
             "error": "the project has no install manifest; install the package first"},
            report,
        )

    @__import__('test_framework').requirements('S13H-S9i', 'S13H-S9e', why_not_scenario='Real protected copy whose cache a failed proof removed; its CLI runs in-process as the rule runs it.')
    def test_a_copy_whose_cache_a_failed_proof_removed_still_serves_from_source(self) -> None:
        import bytecode_runtime
        copy = Path(self.run_cli("install-codex-rule")["runtime_copy"])
        runtime = copy / ".codex" / "orchestration"
        self.assertTrue(bytecode_runtime.folder(runtime).is_dir())
        # Setup recorded the project as unproven, then its proof failed and removed the copy's cache
        # (install.py verify_bytecode -> bytecode_runtime.remove on the copy).
        bytecode_runtime.mark_unproven(self.project, self.home)
        bytecode_runtime.remove(runtime)
        report = self.run_copy(copy / CLI_RELATIVE, "validate", "--root", str(self.project), expected=1)
        self.assertIn("package_ready", report)
        self.assertNotIn("differs from its protected copy", report.get("error", ""))
        self.assertIsNone(host_commands.runtime_copy_problem(copy, self.project.resolve()))
        self.assertFalse(os.path.lexists(runtime / bytecode_runtime.FOLDER), "serving never builds a cache")
        # The copy's own loader finds no cache: it runs from source and imports its CLI.
        program = ("import importlib.util, pathlib, sys\n"
                   "root=pathlib.Path(sys.argv[1])\n"
                   "spec=importlib.util.spec_from_file_location('bc', root / 'bytecode_runtime.py')\n"
                   "bc=importlib.util.module_from_spec(spec); spec.loader.exec_module(bc)\n"
                   "reason=bc.activate(root)\n"
                   "assert reason and 'ignored' in reason, reason\n"
                   "sys.path.append(str(root)); import cli\n")
        done = subprocess.run([BASE_PYTHON, *PYTHON_FLAGS, "-c", program, str(runtime)],
                              capture_output=True, text=True, timeout=60, stdin=subprocess.DEVNULL)
        self.assertEqual(0, done.returncode, done.stderr)
        self.assertEqual([], list(copy.rglob("__pycache__")))

    @__import__('test_framework').requirements('S13H-S9j', why_not_scenario='Real protected copy; the compile requests of one protected command are counted in-process.')
    def test_a_protected_command_verifies_the_copy_without_compiling(self) -> None:
        import bytecode_runtime
        copy = Path(self.run_cli("install-codex-rule")["runtime_copy"])
        requests = []
        real = bytecode_runtime._compiled_bytes

        def counted(filename, data):
            requests.append(str(filename))
            return real(filename, data)
        with mock.patch.object(bytecode_runtime, "_compiled_bytes", counted):
            report = self.run_copy(copy / CLI_RELATIVE, "validate", "--root", str(self.project), expected=1)
        self.assertIn("package_ready", report)
        self.assertEqual([], requests[:5], f"{len(requests)} fresh compilations during one protected command")
        # The gate still verifies: a changed persisted pyc refuses the command.
        victim = next(bytecode_runtime.folder(copy / ".codex" / "orchestration").glob("*.pyc"))
        victim.chmod(0o600)
        victim.write_bytes(b"PLANTED")
        victim.chmod(0o400)
        refused = self.run_copy(copy / CLI_RELATIVE, "validate", "--root", str(self.project), expected=2)
        self.assertIn("differs from its protected copy", refused["error"])


if __name__ == "__main__":
    unittest.main()
