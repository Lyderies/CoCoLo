"""Learning CLI tests, part records l3 b (D1761 fix round 1: stages three and four of the installed L3/L4 command scenario; commands and assertions moved verbatim)."""
from __future__ import annotations

import unittest


from tests.support import ORCHESTRATION_ROOT  # noqa: F401  (bootstraps the import path)

from codex_agents.learning_contracts import (
    candidate_base_digest,
    content_digest,
)
from codex_agents.learning_store import (
    LearningLedger,
    LearningState,
)
from codex_agents.learning_engine import generate_candidate
from tests.learning_support import (
    GRADER_CONFIG,
)
from tests.learning_cli_support import LearningCliBase  # noqa: F401


class LearningCliTests(LearningCliBase):
    def test_installed_l3_l4_analysis_and_candidate_generation(self) -> None:
        analysis = self._run(
            "learning-analyze", "--as-of-ms", "1000", "--max-age-ms", "1000"
        )
        self.assertIn("verification-learning", analysis["analysis"]["slices"])

        before = {"model": self.outcome["model"], "effort": self.outcome["effort"]}
        after = {"model": "gpt-6-sol", "effort": "high"}
        champion = {
            key: self.outcome[key]
            for key in (
                "model", "effort", "role", "topology", "max_parallel",
                "verification_required", "verifier_digest", "bounds_digest",
                "package_digest", "policy_digest", "agent_digest", "skill_digests",
                "prompt_digest", "client_digest",
            )
        }
        proposed = generate_candidate(
            digest_key=b"c" * 32,
            scope="general",
            task_slice=self.outcome["task_slice"],
            target="model_effort",
            effect="optimize",
            base_digest=candidate_base_digest(champion),
            champion_configuration=champion,
            change_manifest=[{
                "path_code": "routing.model_effort",
                "before_digest": content_digest(before),
                "after_digest": content_digest(after),
                "before_value": before,
                "after_value": after,
            }],
            evidence_digests=[content_digest(self.outcome)],
        )
        spec = {
            key: proposed[key]
            for key in (
                "scope", "task_slice", "target", "effect", "base_digest",
                "change_manifest", "champion_configuration",
            )
        }
        generated = self._run(
            "learning-generate-candidate",
            "--spec",
            str(self._write("candidate.json", spec)),
            expected=2,
        )
        self.assertEqual("input validation failed", generated["error"])

    def test_installed_l3_l4_grader_calibration_is_prepared_signed_and_recorded(self) -> None:
        labels = [{"owner": "a", "grader": "a", "swapped": "b"} for _ in range(30)]
        calibration_arguments = (
            "--labels",
            str(self._write("labels.json", labels)),
            "--configuration",
            str(self._write("grader.json", GRADER_CONFIG)),
            "--observed-at-ms",
            "100",
        )
        prepared_calibration = self._run(
            "learning-calibrate-grader",
            *calibration_arguments,
        )
        calibration_signature = self._sign_prepared(
            prepared_calibration, "calibration-payload"
        )
        calibrated = self._run(
            "learning-calibrate-grader",
            *calibration_arguments,
            "--signature",
            str(calibration_signature),
        )
        calibration_signature.unlink(missing_ok=True)
        self.assertTrue(calibrated["record"]["ready"])
        self.assertEqual(content_digest(labels), calibrated["record"]["labels_digest"])

        # The owner commands that ask where the project's learning lives leave the
        # shared collector running; it owns the ledger until it is stopped.
        self._stop_collector()
        ledger = LearningLedger(LearningState(self.state_root, create=False))
        try:
            with ledger.repository(self.project_id) as repository:
                self.assertEqual(1, len(repository.records("grader_calibration")))
        finally:
            ledger.close()


if __name__ == "__main__":
    unittest.main()
