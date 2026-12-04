"""OwnRootTests part a: the allowlisted prefix, the own project and default state, the source-tree CLI options.

Part of the 0.8.75 split of test_host_commands.py by test (decision 490; decisions 423/439 precedent). Shared helpers stay in test_host_commands.py; this module runs only the tests defined here.
"""
from __future__ import annotations

# ruff: noqa: I001 -- tests.support bootstraps the native package import path.

import subprocess
import sys
import unittest

from tests.support import ORCHESTRATION_ROOT

from codex_agents.host_commands import (
    PRIMARY_HOST_COMMANDS,
    PYTHON_FLAGS,
    interpreter_path,
)
from codex_agents.learning_store import (
    LearningLedger,
    LearningState,
    authorize_collector_runtime,
)
from codex_agents.learning_adapters import load_client_capabilities

from tests.test_host_commands import (
    BASE_PYTHON,
    NEEDS_TRUSTED_PYTHON,
    OwnRootTestsBase,
)


class OwnRootTests(OwnRootTestsBase):

    def test_own_project_and_default_state_still_work(self) -> None:
        state = LearningState(self.default_state)
        authorize_collector_runtime(state, ORCHESTRATION_ROOT / "cli.py")
        ledger = LearningLedger(
            state,
            client_capabilities=load_client_capabilities(
                ORCHESTRATION_ROOT / "config" / "learning-clients.json"
            ),
        )
        project_id = ledger.register_project(self.project, now_ms=1)
        ledger.close()
        requests = self.start_orchestration_fixture(state, project_id)
        handles = []
        link = self.base / "link"
        link.symlink_to(self.project)
        for arguments, cwd in (
            (("--project-root", str(self.project)), None),
            (("--project-root", str(link), "--state-root", str(self.default_state)), None),
            (("--project-root", "."), self.project),
        ):
            with self.subTest(arguments=arguments):
                code, report = self.run_cli("learning-open-orchestration", *arguments, cwd=cwd)
                self.assertEqual(0, code, report)
                self.assertTrue(report["ready"])
                handles.append(report['orchestration_handle'])
        self.assertEqual(3, len(set(handles)))
        self.assertEqual(['orchestration.open'] * 3, [request['operation'] for request in requests])
        for arguments in ((), ("--root", str(self.project))):
            code, report = self.run_cli("validate", *arguments)
            self.assertIn("package_ready", report)
        # host-command is not pinned (it needs no state), and reads only.
        code, report = self.run_cli("host-command", "--project-root", str(self.project))
        # This project is in the system temp directory, so it never gets a rule.
        self.assertIn("temporary directory", report["error"])

    @NEEDS_TRUSTED_PYTHON
    def test_every_allowlisted_command_runs_under_the_exact_prefix(self) -> None:
        # The project is in the system temp directory, which a rule refuses, so the
        # prefix is assembled here exactly as argv_prefix would.
        prefix = [interpreter_path(), *PYTHON_FLAGS, str(self.cli)]
        self.assertEqual(BASE_PYTHON, prefix[0])
        for command in PRIMARY_HOST_COMMANDS:
            with self.subTest(command=command):
                completed = subprocess.run(
                    [*prefix, command, "--help"], capture_output=True, text=True,
                    env=self.env, stdin=subprocess.DEVNULL, check=False,
                )
                self.assertEqual(0, completed.returncode, completed.stderr)
        state = LearningState(self.default_state)
        authorize_collector_runtime(state, ORCHESTRATION_ROOT / "cli.py")
        ledger = LearningLedger(
            state,
            client_capabilities=load_client_capabilities(
                ORCHESTRATION_ROOT / "config" / "learning-clients.json"
            ),
        )
        ledger.register_project(self.project, now_ms=1)
        ledger.close()
        for arguments in (
            ("learning-open-orchestration", "--project-root", str(self.project)),
            ("validate",),
            ("inventory",),
        ):
            completed = subprocess.run(
                [*prefix, *arguments], capture_output=True, text=True, env=self.env,
                stdin=subprocess.DEVNULL, check=False,
            )
            self.assertIn('"ready"', completed.stdout, completed.stderr)
        self.assertEqual([], list(self.project.rglob("__pycache__")))

    def test_source_tree_cli_keeps_its_options(self) -> None:
        completed = subprocess.run(
            [sys.executable, str(ORCHESTRATION_ROOT / "cli.py"), "learning-status",
             "--state-root", str(self.other_state), "--project-root", str(self.project)],
            capture_output=True, text=True, check=False, stdin=subprocess.DEVNULL,
            env=self.env,
        )
        self.assertNotIn("is refused", completed.stdout)


if __name__ == "__main__":
    unittest.main()
