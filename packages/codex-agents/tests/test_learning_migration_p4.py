"""One project's learning history moves from the legacy ledger to its project store (D1761 round 1: split by test, part 4 (first start); tests moved verbatim)."""
from __future__ import annotations

import time
import unittest

from tests import learning_cli_support as cli_fixture

from codex_agents.learning_store import LearningLedger, LearningState



def now_ms():
    return time.time_ns() // 1_000_000


class MigrationCliTests(unittest.TestCase):
    """The owner's command against a disposable state root, as a separate process."""


    def test_first_start_of_the_project_service_moves_the_history_by_itself(self):
        pending = self._run("learning-migrate-project", "--status")
        self.assertEqual("pending", pending["state"])
        # No earlier version's run holds a slot here, so nothing holds the move back.
        self.assertEqual({"holding": 0, "finished_by_ms": None}, pending["earlier_version_runs"])
        opened = self._run("learning-open-orchestration")
        self.assertRegex(opened["orchestration_handle"], "^orc_[0-9a-f]{48}$")
        status = self._run("learning-status")
        self.assertEqual("complete", status["learning_migration"])
        self.assertEqual({"holding": 0, "finished_by_ms": None}, status["earlier_version_runs"])
        # Its service is running and the history is in its store: the owner's cycle reads it there.
        self.assertTrue(self._run("learning-run-cycle")["ready"])
        ledger_records = self._stopped_ledger_count("records")
        moved = self._run("learning-migrate-project")
        self.assertEqual(("complete", True), (moved["state"], moved["ledger_retired"]))
        self.assertGreater(moved["imported_records"], 0)
        self.assertLessEqual(moved["imported_records"], ledger_records)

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
