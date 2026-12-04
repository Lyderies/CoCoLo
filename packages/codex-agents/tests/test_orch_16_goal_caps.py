"""Goal loop GL-19 (record caps), moved verbatim from tests/test_orch_16_goal.py (decision 683: the module ran past its
scenario budget in two full runs; no test or assertion changed). See that module's docstring for the GL contract.
"""

from tests.goal_support import GoalBase, step
from test_framework import requirements


class GL19Caps(GoalBase):
    __why_not_scenario__ = 'Record cap boundaries use isolated files and a fake clock.'
    @requirements('GL-19', why_not_scenario='Fake clock, launcher, routing and records isolate deterministic goal policy.')
    def test_GL19_every_file_stays_bounded_at_3x_its_cap(self):
        """GL-19 Caps and retention. Test: write 3x every cap; every file stays bounded; ended goals beyond 5 are summaries;
        the log rolls to summaries; evidence is never dropped while the goal lives."""
        self.prepare_goal()
        self.new_goal(step("S", *[{"text": "c%d" % i, "kind": "check", "command": "true"} for i in range(10)]))
        for i in range(6000):
            self.store.log("row %d" % i, step="S-1")
        files = self.store.files()
        self.assertLessEqual(files["log.jsonl"], 2000)
        self.assertTrue(any("summary" in r["text"] for r in self.store.log_rows()))   # old quarter became summary lines
        for i in range(120):
            self.engine.report_failure("class_%d" % i)
        self.assertLessEqual(len(self.data()["failures"]), 50)
        for i in range(600):
            try:
                self.store.add_evidence("C-1", "test_green", "ref%d" % i, "U-%d" % i)
            except self.goal_mod.GoalRefused as exc:
                self.assertEqual("evidence_cap", exc.code)
                break
        self.assertEqual("paused", self.data()["goal"]["state"])         # a write that cannot be made pauses with a reason
        self.assertEqual(400, len(self.data()["evidence"]))              # none dropped, none beyond the cap
        self.assertEqual([f"ref{i}" for i in range(400)], [e["ref"] for e in self.data()["evidence"]])

    @requirements('GL-19.G1')
    def test_GL19_step_check_block_and_text_caps(self):
        """GL-19: 40 steps per goal, 10 checks per step, 5 blocks per step, 300 chars of step text."""
        self.prepare_goal(engine=False)
        self.assertEqual("too_many_steps", self.refused(self.store.create, "G", [step("s%d" % i) for i in range(41)], origin="owner"))
        self.assertEqual("too_many_checks", self.refused(self.store.create, "G", [step("s", *["c%d" % i for i in range(11)])], origin="owner"))
        self.store.create("G", [step("t" * 900)], origin="owner")
        self.assertLessEqual(len(self.data()["steps"][0]["title"]), 300)
        for i in range(5):
            self.store.add_block("S-1", "owner", "Q-%d" % i)
        self.assertEqual("too_many_blocks", self.refused(self.store.add_block, "S-1", "owner", "Q-9"))

    @requirements('GL-19', why_not_scenario='Fake clock, launcher, routing and records isolate deterministic goal policy.')
    def test_GL19_finished_units_beyond_200_become_one_line_rows(self):
        """GL-19: 200 units per goal in full; past that, finished units become one-line rows (never dropped)."""
        self.prepare_goal()
        self.new_goal(step("S"))
        for i in range(260):
            self.engine.propose({"kind": "unit", "step": "S-1", "task_kind": "mechanical", "text": "u%d" % i})
            self.engine.iterate()
            for u in list(self.launcher.running()):
                self.launcher.finish(u, commit="c%d" % i, provider="codex")
        units = self.data()["units"]
        self.assertGreaterEqual(len(units), 260)
        self.assertLessEqual(len([u for u in units if "route" in u]), 200)

    @requirements('GL-19', why_not_scenario='Fake clock, launcher, routing and records isolate deterministic goal policy.')
    def test_GL19_ended_goals_beyond_5_become_summaries(self):
        """GL-19: the last 5 ended goals stay full; older ones are reduced to a one-line summary."""
        self.prepare_goal()
        for i in range(8):
            self.store.create("Goal %d" % i, [step("s")], origin="owner")
            self.store.set_step_state("S-1", "RUNNING")
            self.engine.stop("done", by="owner", next="next")
        ended = self.store.ended()
        self.assertEqual(8, len(ended))
        self.assertEqual(5, len([e for e in ended if "steps" in e]))
        self.assertEqual(3, len([e for e in ended if set(e) <= {"id", "text", "state", "summary"}]))
