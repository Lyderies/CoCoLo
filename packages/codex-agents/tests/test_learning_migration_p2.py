"""One project's learning history moves from the legacy ledger to its project store (D1761 round 1: split by test, part 2; tests moved verbatim)."""
from __future__ import annotations

import sqlite3
import time
import unittest
from pathlib import Path

from tests.learning_support import verification_outcome

from codex_agents import learning_source_image as image
from codex_agents import learning_store
from codex_agents.history_contracts import HistoryError
from codex_agents.project_history import ProjectHistory



def now_ms():
    return time.time_ns() // 1_000_000




class EmptyRetirementTests(unittest.TestCase):
    """A project with nothing to copy is retired by the running collector, but not from under a legacy run."""

    def setUp(self):
        from tests import test_learning_store as store_fixture

        self.fixture = store_fixture.LearningStoreTests()
        self.fixture.setUp()
        self.addCleanup(self.fixture.tearDown)
        self.ledger, self.project = self.fixture.ledger, self.fixture.project_a_id

    def test_a_run_an_earlier_version_opened_keeps_the_ledger_until_it_settles(self):
        self.fixture._admit(self.project)
        self.assertFalse(self.ledger.has_learning_history(self.project))
        orchestration, opened = self.fixture._pending_upgrade_run()
        # Its outcome would still be recorded in the ledger.
        self.assertFalse(self.ledger.mark_learning_moved_if_empty(self.project))
        self.assertFalse(self.ledger.learning_moved(self.project))
        self.ledger.set_orchestration_paused(
            self.project, orchestration_handle=orchestration["orchestration_handle"], paused=True)
        self.ledger.classify_host_run_abandoned(
            self.project, run_handle=opened["run_handle"], reason="recovery_unavailable")
        self.assertTrue(self.ledger.mark_learning_moved_if_empty(self.project))
        self.assertTrue(self.ledger.mark_learning_moved_if_empty(self.project))  # Already moved.
        self.assertFalse(self.ledger.learning_activation_pending(self.project))
        # Another project is untouched, and one with history is never retired this way.
        other = self.fixture.project_b_id
        self.assertFalse(self.ledger.learning_moved(other))
        self.fixture._admit_outcome(other, verification_outcome("has-history"), now_ms=now_ms())
        self.assertFalse(self.ledger.mark_learning_moved_if_empty(other))


class ActivationSchemaTests(unittest.TestCase):
    def test_schema15_store_gains_the_cutover_table_only_by_explicit_upgrade(self):
        from contextlib import closing
        import tempfile

        from codex_agents import project_history as history
        from tests.support import TEMP_ROOT

        temporary = tempfile.TemporaryDirectory(dir=TEMP_ROOT)
        self.addCleanup(temporary.cleanup)
        directory = Path(temporary.name) / "old15"
        directory.mkdir(mode=0o700)
        database = directory / "history.sqlite3"
        project = "prj_" + "a" * 32
        with closing(sqlite3.connect(database)) as connection, connection:
            connection.executescript(history._SCHEMA_V15)
            connection.execute("INSERT INTO history_identity VALUES(?,7,3)", (project,))
            connection.execute(f"PRAGMA application_id={history._APPLICATION_ID}")
            connection.execute("PRAGMA user_version=15")
        database.chmod(0o600)
        with self.assertRaisesRegex(HistoryError, "^history_incompatible$"):
            ProjectHistory(directory, project)
        store = ProjectHistory(directory, project, allow_schema_upgrade=True)
        try:
            self.assertEqual(23, store._connection.execute("PRAGMA user_version").fetchone()[0])  # B4t additive local authority
            self.assertEqual([], store._connection.execute("SELECT * FROM project_learning_activation").fetchall())
            self.assertEqual((7, 3), tuple(store._connection.execute(
                "SELECT next_source_sequence,next_delivery_sequence FROM history_identity").fetchone()))
        finally:
            store.close()
        ProjectHistory(directory, project).close()


class DrainedRuleTests(unittest.TestCase):
    def setUp(self):
        self.connection = sqlite3.connect(":memory:")
        self.addCleanup(self.connection.close)
        self.connection.executescript(
            "CREATE TABLE host_run_bindings(project_id,handle_digest,binding_state,abandoned_reason,client_version,expires_at_ms);"
            "CREATE TABLE active_run_capacity(project_id,handle_digest,deadline_at_ms,released_at_ms,"
            "clock_reference_ns,execution_deadline_ns,kind,claimed_at_ms);")
        self.now = 10 * learning_store.CRASHED_CLAIM_GRACE_MS
        self.monotonic = self.now * 1_000_000  # Both clocks at the same instant, for simplicity.

    def claim(self, name, *, deadline, released=None, binding="pending", monotonic_deadline="same", reason=None):
        self.connection.execute("INSERT INTO host_run_bindings VALUES('p',?,?,?,'bridge-v1',?)", (name, binding, reason, 2**62))
        if monotonic_deadline == "same":
            monotonic_deadline = None if deadline is None else deadline * 1_000_000
        self.connection.execute("INSERT INTO active_run_capacity VALUES('p',?,?,?,?,?,'claimed',?)", (
            name, deadline, released, None if monotonic_deadline is None else 1, monotonic_deadline, self.now))

    def drained(self):
        image._drained(self.connection, self.now, self.monotonic)

    def test_settled_and_long_crashed_runs_do_not_block(self):
        self.drained()
        self.claim("done", deadline=self.now, released=self.now, binding="terminal")
        self.claim("driven-by-the-project-service", deadline=self.now, released=self.now)
        self.claim("crashed", deadline=self.now - learning_store.CRASHED_CLAIM_GRACE_MS - 1)
        # Settled by a later service of its project on kernel evidence that nothing of it runs.
        self.claim("lost", deadline=self.now + 1, binding="abandoned", reason="service_lost")
        self.drained()

    def test_a_run_abandoned_for_another_reason_still_blocks_while_it_may_run(self):
        self.claim("classified", deadline=self.now + 1, binding="abandoned", reason="host_confirmed_gone")
        with self.assertRaisesRegex(HistoryError, "history_unavailable"):
            self.drained()

    def test_running_recent_and_unaccounted_runs_block(self):
        long_ago = self.now - learning_store.CRASHED_CLAIM_GRACE_MS - 1
        for name, arguments in (("running", {"deadline": self.now + 1}),
                                ("recent", {"deadline": self.now - 1}),
                                ("open-ended", {"deadline": None}),
                                # Past on the wall clock only: it may have been set forward.
                                ("wall-clock-only", {"deadline": long_ago, "monotonic_deadline": self.monotonic}),
                                ("no-monotonic-deadline", {"deadline": long_ago, "monotonic_deadline": None})):
            with self.subTest(name=name):
                self.connection.execute("DELETE FROM host_run_bindings")
                self.connection.execute("DELETE FROM active_run_capacity")
                self.claim(name, **arguments)
                with self.assertRaisesRegex(HistoryError, "history_unavailable"):
                    self.drained()
        self.connection.execute("DELETE FROM active_run_capacity")
        with self.assertRaisesRegex(HistoryError, "history_unavailable"):
            self.drained()  # A pending binding with no claim at all.

if __name__ == "__main__":
    unittest.main()
