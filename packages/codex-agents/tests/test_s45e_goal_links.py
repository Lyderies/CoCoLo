"""S45E-LINK-1 (RT-16; decision 1359): goal review evidence names the CoCoLo outcome of the review as its source.

The goal loop's ledger copy (S36f) links each goal_evidence record to the record named as its source (S36F-LINEAGE).
A review unit's evidence used to name the goal unit id, which is never a ledger record. When the launcher's result
carries the review run's outcome_record_id, that id is the source, and the real ledger links the outcome to the evidence.
"""
import unittest

from tests.goal_support import step
from tests.test_s36f_goal_ledger import LedgerBase
from test_framework import requirements


class ReviewEvidenceSourceTests(LedgerBase):
    def finish_review(self, verdict="ready", **extra):
        self.prepare_goal()
        self.new_goal(step("S"))
        review = self.queue("S-1", "review")[0]
        self.engine.iterate()
        self.launcher.finish(review, verdict=verdict, commit="abc1234", provider="codex", **extra)
        self.engine.iterate()
        rows = [row for row in self.data()["evidence"] if row["kind"] == "review"]
        self.assertEqual(1, len(rows), rows)
        return review, rows[0]

    @requirements("S45E-LINK-1", why_not_scenario="Fake clock and launcher isolate the goal engine.")
    def test_a_review_result_with_its_outcome_record_names_it_as_the_evidence_source(self):
        _, row = self.finish_review(outcome_record_id="out_review_1")
        self.assertEqual("out_review_1", row["source"])

    @requirements("S45E-LINK-1", why_not_scenario="Fake clock and launcher isolate the goal engine.")
    def test_without_an_outcome_record_the_source_stays_the_unit(self):
        review, row = self.finish_review()
        self.assertEqual(review, row["source"])
        self.assertEqual(review, row["unit"])  # review round 1: fails without the change (no `unit` key)

    @requirements("S45E-LINK-1", why_not_scenario="Fake clock and launcher isolate the goal engine.")
    def test_an_outcome_record_that_is_not_a_ledger_identifier_is_not_used(self):
        for bad in ("has spaces", "", "-leading", "x" * 161, "out_1\n", 7, None, ["out_1"]):
            with self.subTest(bad=bad):
                self.setUp()
                review, row = self.finish_review(outcome_record_id=bad)
                self.assertEqual(review, row["source"])
                self.assertEqual(review, row["unit"])  # review round 1: fails without the change

    @requirements("S45E-LINK-1", why_not_scenario="Fake clock and launcher isolate the goal engine.")
    def test_the_review_evidence_names_its_unit_and_keeps_it_through_compaction(self):
        # Before S45e the review unit was protected from compaction as its evidence's source; with the outcome as
        # source, the evidence row names the unit itself and compaction still keeps it.
        review, row = self.finish_review(outcome_record_id="out_review_1")
        self.assertEqual(review, row["unit"])
        with self.store.transaction() as data:
            data["units"] = [*data["units"], *({"id": "U-x%d" % i, "state": "done", "step": "S-1", "text": "work",
                                                "summary": True} for i in range(6000))]
            for unit in data["units"]:
                if unit.get("id") == review:
                    unit["summary"] = True
        kept = [u for u in self.store.load()["units"] if u.get("id") == review]
        self.assertEqual(1, len(kept))

    @requirements("S45E-LINK-1", why_not_scenario="Fake runner; the ledger is real.")
    def test_the_real_ledger_links_the_review_outcome_to_the_goal_evidence_copy(self):
        # The copy is the runner's own shape (test_s36f_goal_ledger.evidence_row) with this review's source.
        from tests.learning_support import event_record
        _, row = self.finish_review(outcome_record_id="evt_review_outcome")
        # Review round 1: the copy comes from the runner's production copy path (_copy_evidence, which the engine calls
        # at the step's milestone), applied to the stored evidence row, not a hand-built row.
        with self.store.transaction() as data:
            self.store._copy_evidence(data, next(e for e in data["evidence"] if e["id"] == row["id"]))
        copies = [r for r in self.outbox() if r["record_type"] == "goal_evidence" and r["evidence_kind"] == "review"]
        self.assertEqual(1, len(copies), copies)
        copy = copies[0]
        self.assertEqual("evt_review_outcome", copy["source_record_id"])
        self.assertEqual("stored", self.real.ingest_goal_record(self.pid, copy, now_ms=2000)["state"])
        self.real.append(self.pid, event_record("evt_review_outcome"), producer="host", now_ms=3000)
        links = self.rows("SELECT from_record_id,to_record_id,relation FROM record_links WHERE project_id=? "
                          "AND relation='derived_from'", self.pid)
        self.assertIn(("evt_review_outcome", copy["record_id"], "derived_from"), links)

    @requirements("S45E-LINK-1", why_not_scenario="Fake clock and launcher isolate the goal engine.")
    def test_a_findings_review_with_its_outcome_record_still_gets_its_fix_unit(self):
        # Review round 1, readers: the review-fix path links fixes by evidence id, never by source. Guard (passes on
        # the base too): with the outcome as source, a findings review still queues exactly one fix linked to it.
        _, row = self.finish_review(verdict="findings", outcome_record_id="out_review_1")
        self.engine.iterate()
        data = self.data()
        fixes = [u for u in data["units"] if u.get("fixes_evidence") == row["id"]]
        self.assertEqual(1, len(fixes), data["units"])
        evidence = next(e for e in data["evidence"] if e["id"] == row["id"])
        self.assertEqual(fixes[0]["id"], evidence.get("fix_unit"))


if __name__ == "__main__":
    unittest.main()
