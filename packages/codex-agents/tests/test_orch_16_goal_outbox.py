"""Goal loop GL-20 (ledger outbox cap), moved verbatim from tests/test_orch_16_goal.py (decision 683: the module ran past its
scenario budget in two full runs; no test or assertion changed). See that module's docstring for the GL contract.
"""
import json

from tests.goal_support import GoalBase, step
from test_framework import requirements


class GL20Outbox(GoalBase):
    @requirements('GL-20', why_not_scenario='Fake clock, launcher, routing and records isolate deterministic goal policy.')
    def test_GL20_a_ledger_refusal_goes_to_the_outbox_and_drains_later(self):
        """GL-20 Ledger copy without a schema change. Test: ... a ledger refusal goes to the outbox and drains later (the
        ledger record types are tested in cocolo-goal test_goal_ledger.py)."""
        self.prepare_goal()
        self.new_goal(step("S", {"text": "t", "kind": "check", "command": "c"}))
        self.ledger.accept = False
        self.engine.record_evidence("C-1", "test_green", "abc")
        self.queue("S-1", "code")
        self.engine.iterate()                                            # work continues during the outage
        outbox = self.root / "ledger-outbox.jsonl"
        self.assertTrue(outbox.exists() and outbox.read_text().strip())
        self.assertEqual([], self.ledger.records)
        self.ledger.accept = True
        self.engine.iterate()
        self.assertIn("goal_evidence", self.ledger.types())
        self.assertEqual("", outbox.read_text().strip())

    @requirements('GL-20', why_not_scenario='Fake clock, launcher, routing and records isolate deterministic goal policy.')
    def test_GL20_the_outbox_is_capped_at_500_oldest_summarised(self):
        """GL-20 / design section 6: the outbox is capped at 500 rows, the oldest summarised."""
        self.prepare_goal()
        self.ledger.accept = False
        for g in range(38):                       # decision 589: 38 goals x 40 steps, each DONE, through public paths only
            self.new_goal(*[step("S%d" % i, {"text": "t", "kind": "record"}) for i in range(1, 41)])
            for i in range(1, 41):
                self.store.set_step_state("S-%d" % i, "RUNNING")
                self.engine.record_evidence("C-%d" % i, "merge", "r%d-%d" % (g, i))
            self.engine.iterate()
            self.store.finish("done")
        rows = [json.loads(row) for row in (self.root / "ledger-outbox.jsonl").read_text().splitlines()]
        self.assertLessEqual(len(rows), 500)
        self.assertTrue(any(r.get("summary") for r in rows))
