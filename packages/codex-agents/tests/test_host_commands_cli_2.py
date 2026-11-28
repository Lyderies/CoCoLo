# ruff: noqa: I001 -- tests.support bootstraps the native package import path.
"""Part 2 of the 0.8.76 split of test_host_commands_cli.py by test (decision 528; decisions 423/439/490 precedent): the one slow test (19 s alone) moved verbatim; helpers and the other tests stay in test_host_commands_cli.py."""
from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path
from unittest import mock
from codex_agents.host_commands import (
    CLI_RELATIVE,
    PRIMARY_HOST_COMMANDS,
    PYTHON_FLAGS,
)
from codex_agents import session_guard
from tests.test_host_commands import (
    BASE_PYTHON,
    NEEDS_TRUSTED_PYTHON,
)
from tests.test_host_commands_cli import HostCommandCliTests as _HomeHostCommandCliTests  # noqa: E402


@NEEDS_TRUSTED_PYTHON
class HostCommandCliTests(_HomeHostCommandCliTests):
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


for _name in dir(_HomeHostCommandCliTests):  # every other test of HostCommandCliTests runs in test_host_commands_cli
    if _name.startswith("test") and _name not in vars(HostCommandCliTests):
        setattr(HostCommandCliTests, _name, None)
del _HomeHostCommandCliTests
