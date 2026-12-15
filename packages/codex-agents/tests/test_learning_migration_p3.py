"""One project's learning history moves from the legacy ledger to its project store (D1761 round 1: split by test, part 3 (command); tests moved verbatim)."""
from __future__ import annotations

import time
import unittest

from tests import learning_cli_support as cli_fixture

from codex_agents.learning_store import LearningLedger, LearningState
from codex_agents.project_service import history_directory
from codex_agents.project_history import ProjectHistory



def now_ms():
    return time.time_ns() // 1_000_000


class MigrationCliTests(unittest.TestCase):
    """The owner's command against a disposable state root, as a separate process."""

    def test_command_moves_reports_refuses_and_rolls_back(self):
        self.assertEqual("pending", self._run("learning-migrate-project", "--status")["state"])
        # The project's own service holds its store: nothing is changed.
        directory = history_directory(LearningState(self.state_root, create=False), self.project_id)
        directory.parent.mkdir(mode=0o700, exist_ok=True)
        directory.mkdir(mode=0o700, exist_ok=True)
        held = ProjectHistory(directory, self.project_id)
        try:
            refused = self._run("learning-migrate-project", expected=2)
        finally:
            held.close()
        self.assertEqual("migration_project_service_running", refused["reason_code"])
        self.assertIn("nothing was changed", refused["error"])
        self.assertEqual("pending", self._run("learning-migrate-project", "--status")["state"])
        moved = self._run("learning-migrate-project")
        self.assertEqual(("complete", True, self.project_id), (
            moved["state"], moved["ledger_retired"], moved["project_id"]))
        self.assertGreater(moved["imported_records"], 0)
        self.assertEqual(moved, self._run("learning-migrate-project"))
        self.assertEqual("complete", self._run("learning-migrate-project", "--status")["state"])
        # Straight back: nothing was learned on the project store yet.
        rolled = self._run("learning-migrate-project", "--rollback")
        self.assertEqual(("rolled_back", False), (rolled["state"], rolled["ledger_retired"]))
        ledger_cycle = self._run("learning-run-cycle")
        self.assertTrue(ledger_cycle["ready"])
        self.assertEqual("complete", self._run("learning-migrate-project")["state"])
        # The owner's cycle now runs on the project's own service, over the imported
        # history; the command stops that idle service itself when it has to.
        store_cycle = self._run("learning-run-cycle")
        self.assertTrue(store_cycle["ready"])
        self.assertEqual(0, store_cycle["expired_records"])
        # (The fixture's outcomes carry a 1970 timestamp, long past retention.)
        self.assertEqual(set(ledger_cycle["analysis"]), set(store_cycle["analysis"]))
        refused = self._run("learning-mine-case", "--source-outcome-id", "x", "--task", "missing.json",
                            "--criteria-digest", "a" * 64, "--lineage-digest", "b" * 64, expected=2)
        self.assertFalse(refused["ready"])
        self.assertEqual("complete", self._run("learning-migrate-project")["state"])


    def _stopped_ledger_count(self, table):
        self._stop_collector()
        ledger = LearningLedger(LearningState(self.state_root, create=False))
        try:
            return ledger._connection.execute(
                "SELECT COUNT(*) FROM " + table + " WHERE project_id=?", (self.project_id,)).fetchone()[0]
        finally:
            ledger.close()


for _name in dir(cli_fixture.LearningCliBase):
    if not _name.startswith("test") and not _name.startswith("__") and _name not in {"run", "id"} and (
            _name in {"setUp", "tearDown"} or _name.startswith("_")) and _name in vars(cli_fixture.LearningCliBase):
        setattr(MigrationCliTests, _name, vars(cli_fixture.LearningCliBase)[_name])







if __name__ == "__main__":
    unittest.main()
