"""Learning CLI tests, part records l3 (D1761 fix round 1: the installed L3/L4 command scenario of test_learning_cli_records, split by stage into four tests so each fits the scenario budget; every command and assertion moved verbatim)."""
from __future__ import annotations

import unittest


from tests.support import ORCHESTRATION_ROOT  # noqa: F401  (bootstraps the import path)

from codex_agents.learning_store import (
    LearningLedger,
    LearningState,
)
from tests.learning_support import (
    DIGEST_B,
    DIGEST_C,
)
from tests.learning_cli_support import LearningCliBase  # noqa: F401


class LearningCliTests(LearningCliBase):
    def test_installed_l3_l4_feedback_is_prepared_signed_and_recorded(self) -> None:
        feedback_arguments = (
            "--run-id",
            self.outcome["run_id"],
            "--label",
            "accepted",
            "--reason-code",
            "quality",
            "--observed-at-ms",
            "10",
        )
        prepared_feedback = self._run(
            "learning-record-feedback",
            *feedback_arguments,
        )
        feedback_signature = self._sign_prepared(
            prepared_feedback, "feedback-payload"
        )
        feedback = self._run(
            "learning-record-feedback",
            *feedback_arguments,
            "--signature",
            str(feedback_signature),
        )
        feedback_signature.unlink(missing_ok=True)
        self.assertEqual(self.outcome["run_id"], feedback["record"]["run_id"])

    def test_installed_l3_l4_mined_case_is_reviewed_and_frozen(self) -> None:
        mined = self._run(
            "learning-mine-case",
            "--source-outcome-id",
            self.outcome["record_id"],
            "--task",
            str(self._write("mine-task.json", self.fixture_task)),
            "--criteria-digest",
            DIGEST_B,
            "--lineage-digest",
            DIGEST_C,
        )
        reviewed = self._run(
            "learning-review-case",
            "--case-id",
            mined["record"]["record_id"],
            "--review-digest",
            DIGEST_C,
            "--similarity-group-digest",
            "d" * 64,
            "--destination",
            "promotion_holdout",
            "--freeze",
        )
        self.assertTrue(reviewed["record"]["frozen"])

        # The owner commands that ask where the project's learning lives leave the
        # shared collector running; it owns the ledger until it is stopped.
        self._stop_collector()
        ledger = LearningLedger(LearningState(self.state_root, create=False))
        try:
            with ledger.repository(self.project_id) as repository:
                self.assertEqual(1, len(repository.records("evaluation_case")))
        finally:
            ledger.close()


if __name__ == "__main__":
    unittest.main()
