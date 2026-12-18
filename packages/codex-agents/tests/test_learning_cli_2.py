"""Learning CLI tests, part 2 (split of test_learning_cli by test for the CI budget, decisions 423/490/528 precedent; tests moved verbatim)."""
from __future__ import annotations

import json
import subprocess
import sys
import unittest
from pathlib import Path

from tests.support import ORCHESTRATION_ROOT

from codex_agents.learning_store import (
    LearningLedger,
    LearningState,
    authorized_collector_runtime,
)
from tests.learning_cli_support import LearningCliBase  # noqa: F401


class LearningCliTests(LearningCliBase):
    def test_only_learning_register_creates_missing_runtime_authorization(self) -> None:
        state = LearningState(self.state_root, create=False)
        ledger = LearningLedger(state)
        try:
            orchestration = ledger.open_orchestration(
                self.project_id,
                client_version="codex-host-v1",
                now_ms=2,
            )
        finally:
            ledger.close()
        self.state_root.joinpath("collector-authorization.json").unlink()
        missing = self._run("learning-status", expected=1)
        self.assertFalse(missing["ready"])
        self.assertFalse(missing["active"])
        registered = self._run("learning-register")
        self.assertTrue(registered["ready"])
        self.assertEqual(
            registered["collector_runtime_version"],
            authorized_collector_runtime(
                LearningState(self.state_root, create=False)
            )["runtime_version"],
        )
        status = self._run("learning-status")
        # s2fix round 2 (L14.1): the orchestrations are the project service's; with none running the count is
        # unknown, never this ledger's older table (assertions.md).
        managed = status["ingestion"]["managed_lifecycle"]
        self.assertEqual((None, None, None), tuple(managed["orchestrations_" + name]
                                                   for name in ("active", "paused", "closed")))
        self.assertIn("service", managed["orchestrations_unknown_reason"])
        self.assertEqual("active", orchestration["status"])

    def test_status_reports_unregistered_project_without_identifiers(self) -> None:
        unregistered = Path(self.temporary.name) / "unregistered"
        unregistered.mkdir()
        completed = subprocess.run(
            [
                sys.executable,
                str(ORCHESTRATION_ROOT / "cli.py"),
                "learning-status",
                "--state-root", str(self.state_root),
                "--project-root", str(unregistered),
            ],
            text=True,
            capture_output=True,
            check=False,
        )
        self.assertEqual(1, completed.returncode, completed.stderr)
        report = json.loads(completed.stdout)
        self.assertEqual(
            "unregistered", report["ingestion"]["registered_project_state"]
        )
        self.assertEqual("inactive", report["ingestion"]["ingestion_state"])
        encoded = json.dumps(report["ingestion"])
        self.assertNotIn(str(unregistered), encoded)
        self.assertNotIn("project_id", encoded)

    def test_concurrent_direct_commands_serialize_and_leave_collector_active(self) -> None:
        try:
            self.assertTrue(self._run("learning-status")["active"])
            command = [
                sys.executable,
                str(ORCHESTRATION_ROOT / "cli.py"),
                "learning-analyze",
                "--state-root",
                str(self.state_root),
                "--project-root",
                str(self.project),
                "--as-of-ms",
                "1000",
                "--max-age-ms",
                "1000",
            ]
            processes = [
                subprocess.Popen(command, text=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
                for _ in range(2)
            ]
            completed = []
            try:
                # 60 s: two concurrent CLI starts on a loaded CI runner exceeded the old 10 s (CI run 7, R7-1).
                completed = [process.communicate(timeout=60) for process in processes]
            except subprocess.TimeoutExpired:
                for process in processes:
                    process.kill()
                details = [process.communicate()[1] for process in processes]
                self.fail(f"learning-analyze did not finish within 60 s; stderr: {details!r}")
            for process, (stdout, stderr) in zip(processes, completed, strict=True):
                self.assertEqual(0, process.returncode, stderr or stdout)
            self.assertTrue(self._run("learning-status")["active"])
        finally:
            self._stop_collector()



if __name__ == "__main__":
    unittest.main()
