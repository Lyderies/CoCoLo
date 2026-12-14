"""Learning CLI tests, part host 2 (D1758 split of test_learning_cli_host by test, decisions 423/490/528 precedent; tests moved verbatim)."""
from __future__ import annotations

import json
import unittest
from pathlib import Path

from tests import support  # noqa: F401 -- puts the packages on the path before codex_agents is imported
from codex_agents.learning_store import (
    LearningLedger,
    LearningState,
)
from tests.learning_cli_support import LearningCliBase  # noqa: F401


class LearningCliTests(LearningCliBase):
    def test_generate_candidate_requires_qa_and_selects_exact_paired_cohorts(self) -> None:
        spec, qa_rows = self._seed_candidate_cli_cohort()
        spec_path = self._write("paired-candidate.json", spec)

        missing_qa = self._run(
            "learning-generate-candidate",
            "--spec",
            str(spec_path),
            expected=2,
        )
        self.assertEqual(
            "candidate evidence fails a verified eligibility gate",
            missing_qa["error"],
        )

        ledger = LearningLedger(LearningState(self.state_root, create=False))
        try:
            with ledger._connection:
                ledger._connection.executemany(
                    "INSERT INTO operational_qa VALUES(?,?,?,?,?,?,?,?)",
                    qa_rows,
                )
        finally:
            ledger.close()
        generated = self._run(
            "learning-generate-candidate", "--spec", str(spec_path)
        )
        self.assertTrue(generated["ready"])
        self.assertEqual(40, len(generated["record"]["evidence_digests"]))
        self.assertEqual(
            20,
            generated["record"]["eligibility_receipt"]["independent_case_count"],
        )
        self.assertEqual(
            spec["champion_configuration"],
            generated["record"]["champion_configuration"],
        )

    def test_cli_rejections_are_bounded_and_do_not_echo_sensitive_paths(self) -> None:
        sensitive = Path(self.temporary.name) / "TOP_SECRET_customer_token"
        missing = self._run_raw(
            "learning-validate", "--record", str(sensitive), expected=2
        )
        self.assertEqual("input validation failed", missing["error"])
        self.assertNotIn("TOP_SECRET", json.dumps(missing))

        duplicate = Path(self.temporary.name) / "duplicate.json"
        duplicate.write_text('{"schema_version":1,"schema_version":1}')
        duplicate_report = self._run_raw(
            "learning-validate", "--record", str(duplicate), expected=2
        )
        self.assertEqual("input validation failed", duplicate_report["error"])

        oversized = Path(self.temporary.name) / "oversized.json"
        oversized.write_bytes(b"[" + b"0," * 40_000 + b"0]")
        oversized_report = self._run_raw(
            "learning-validate", "--record", str(oversized), expected=2
        )
        self.assertEqual("input validation failed", oversized_report["error"])

        rejected = self._write(
            "rejected-secret.json", {"TOP_SECRET_customer_token": "TOP_SECRET_value"}
        )
        rejected_report = self._run_raw(
            "learning-validate", "--record", str(rejected), expected=2
        )
        self.assertEqual("input validation failed", rejected_report["error"])
        self.assertNotIn("TOP_SECRET", json.dumps(rejected_report))


if __name__ == "__main__":
    unittest.main()
