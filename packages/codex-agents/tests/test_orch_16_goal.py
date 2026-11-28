"""Goal loop (CoCoLo 0.4.0 goal loop part G0). GL-1..27 of DESIGN-0.4.0-goal-loop.md section 7, runner side. Written FIRST:
every test is red until G1 (records), G2 (engine) and G3 (runner integration) are built. The GL id is in each test name
and the docstring quotes the requirement. Contract and fakes: tests/goal_support.py. GL-2, 7, 15-19, 26 and 27 also have
core API tests (cocolo-tm0 test_core_api_goal.py), GL-20 ledger tests (cocolo-goal test_goal_ledger.py) and GL-25 terminal
tests (cocolo-terminal-proto goal_test.go); the owner decision of 2026-11-21 (an owner request starts a goal at once)
is applied to GL-2.

S36a pending: per-method expectedFailure markers; GL ownership is registered in
tests/requirements/s36a.json. GL coverage links stay unproved until the owner removes
the marker/registry row and adds normal requirements metadata (TF-5).
"""
import json
import os
from pathlib import Path
from unittest import mock

from tests.goal_support import GoalBase, FakeLauncher, FakeSession, step
from tests.goal_runner_support import Env, base_policy
from tests import goal_core_contract as core_contract
from codex_agents.runner_core_records import CoreRecords
from test_framework import requirements

DAY = 86400
FIX = Path(__file__).resolve().parent / "fixtures"


class GL1GoalRecords(GoalBase):
    __why_not_scenario__ = 'Atomic record faults need no engine or session.'
    @requirements('GL-1')
    def test_GL1_one_active_goal_and_agents_cannot_create(self):
        """GL-1 Goal records. One active goal; (owner decision 2026-11-21) only the owner's request creates a goal."""
        self.prepare_goal(engine=False)
        g = self.new_goal()
        self.assertEqual("running", g["state"])
        self.assertEqual("goal_active", self.refused(self.store.create, "Another", [step("x")], origin="owner"))
        self.assertEqual("agent_cannot_create", self.refused(self.store.create, "Sneaky", [step("x")], origin="agent"))

    @requirements('GL-1')
    def test_GL1_kill_between_writes_reload_equals_a_complete_write(self):
        """GL-1: atomic writes; restart reads the same state. Test: kill between writes at each point; reload equals the
        last complete write."""
        self.prepare_goal(engine=False)
        def ops(store):
            yield store.create("Ship", [step("A"), step("B")], ask_list=["install"], origin="owner")
            yield store.set_step_state("S-1", "RUNNING")
            yield store.add_evidence("C-1", "test_green", "abc1234", "U-1")
            yield store.log("hello")
        snaps = []
        probe = self.goal_mod.GoalStore(self.tmp / "probe", self.clock)
        replaces = 0
        real = os.replace

        def counting(a, b):
            nonlocal replaces
            replaces += 1
            return real(a, b)
        with mock.patch("os.replace", counting):
            snaps.append(probe.load())
            for _ in ops(probe):
                snaps.append(probe.load())
        self.assertGreater(replaces, 3)
        for n in range(1, replaces + 1):
            root = self.tmp / ("kill%d" % n)
            count = [0]

            def dying(a, b, n=n):
                count[0] += 1
                if count[0] == n:
                    raise OSError("killed at write %d" % n)
                return real(a, b)
            store = self.goal_mod.GoalStore(root, self.clock)
            done = 0
            with mock.patch("os.replace", dying):
                try:
                    for _ in ops(store):
                        done += 1
                except OSError:
                    pass
            reloaded = self.goal_mod.GoalStore(root, self.clock).load()
            self.assertIn(reloaded, [snaps[done], snaps[min(done + 1, len(snaps) - 1)]], "kill at write %d" % n)


class GL2OwnerApproval(GoalBase):
    @requirements('GL-2', why_not_scenario='Fake clock, launcher, routing and records isolate deterministic goal policy.')
    def test_GL2_a_draft_runs_nothing_until_approved(self):
        """GL-2 Owner approval: a goal and its checks run only after approval, owner + confirm (core). Nothing runs before
        approval: a draft starts no unit and sends the session nothing; approve starts the loop."""
        self.prepare_goal()
        g = self.store.create("Ship", [step("One")], ask_list=self.ask_list, origin="owner", draft=True)
        self.assertEqual("draft", g["state"])
        self.engine.propose({"kind": "unit", "step": "S-1", "task_kind": "code", "text": "x"})
        self.engine.iterate()
        self.assertEqual([], self.launcher.launches)
        self.assertEqual([], self.session.messages)
        self.store.approve(g["id"], by="owner")
        self.queue("S-1", "code")
        self.assertEqual(1, len(self.engine.iterate()["launched"]))

    @requirements('GL-2', why_not_scenario='Fake clock, launcher, routing and records isolate deterministic goal policy.')
    def test_GL2_an_owner_request_starts_a_goal_at_once(self):
        """GL-2 (owner decision 2026-11-21): the owner's request creates the goal, its steps and checks, and starts at once,
        with no extra confirm; an agent or script cannot create one."""
        self.prepare_goal()
        g = self.new_goal()
        self.assertEqual("running", g["state"])
        self.queue("S-1", "code")
        self.assertEqual(["S-1"], self.engine.iterate()["picked"])


class GL3PickOrder(GoalBase):
    CASES = [
        ("first not done", ["DONE", "TODO", "TODO"], None, "S-2"),
        ("blocked is skipped", ["BLOCKED", "TODO", "TODO"], None, "S-2"),
        ("running counts as pickable", ["DONE", "RUNNING", "TODO"], None, "S-2"),
        ("recurring first", ["TODO", "TODO", "TODO"], "S-3", "S-3"),
    ]

    @requirements('GL-3', why_not_scenario='Fake clock, launcher, routing and records isolate deterministic goal policy.')
    def test_GL3_pick_order_table(self):
        """GL-3 Pick order. The first step not DONE and not BLOCKED; recurring steps first. Test: table-driven step sets."""
        for name, states, recurring, want in self.CASES:
            with self.subTest(name):
                self.setUp()
                self.prepare_goal()
                steps = [step("S%d" % i, recurring=(recurring == "S-%d" % i)) for i in (1, 2, 3)]
                self.new_goal(*steps)
                for i, s in enumerate(states, 1):
                    if s == "BLOCKED":
                        self.store.add_block("S-%d" % i, "owner", "Q-%d" % i)
                    elif s != "TODO":
                        if s == "DONE":
                            for cid in self.data()["steps"][i - 1]["checks"]:
                                self.store.add_evidence(cid, "test_green", "fixture")
                        self.store.set_step_state("S-%d" % i, s)
                self.queue(want, "code")
                self.assertEqual(want, self.engine.iterate()["picked"][0])


class GL4BlocksWithoutLLM(GoalBase):
    @requirements('GL-4', why_not_scenario='Fake clock, launcher, routing and records isolate deterministic goal policy.')
    def test_GL4_cleared_blocks_return_next_iteration_with_no_session_message(self):
        """GL-4 Blocks re-checked every iteration without an LLM turn. Test: answer Q-n, mark S-n DONE, pass an external
        check; each step returns to its place next iteration; the fake session receives no message for it."""
        self.prepare_goal()
        self.new_goal(step("Owner wait"), step("Depends"), step("External"), step("Base"))
        self.store.add_block("S-1", "owner", "Q-1")
        self.store.add_block("S-2", "step", "S-4")
        self.store.add_block("S-3", "external", "gh-ci")
        self.checker.results["gh-ci"] = False
        for s in ("S-1", "S-2", "S-3"):
            self.queue(s, "mechanical")
        self.engine.iterate()
        self.assertEqual(["BLOCKED"] * 3, [self.step_state(s) for s in ("S-1", "S-2", "S-3")])
        self.store.answer("Q-1", "yes", by="owner")
        for cid in self.data()["steps"][3]["checks"]:
            self.store.add_evidence(cid, "test_green", "fixture")
        self.store.set_step_state("S-4", "DONE")
        self.checker.results["gh-ci"] = True
        self.session.messages.clear()
        self.engine.iterate()
        self.assertNotIn("BLOCKED", [self.step_state(s) for s in ("S-1", "S-2", "S-3")])
        self.assertEqual([], self.session.messages)
        self.assertGreaterEqual(len([r for r in self.store.log_rows() if "unblocked" in r["text"]]), 3)

    @requirements('GL-4', why_not_scenario='Fake clock, launcher, routing and records isolate deterministic goal policy.')
    def test_GL4_an_external_block_check_is_bounded_to_60_seconds(self):
        """GL-4 / design step 2: an external check that clears a block runs at most 60 s."""
        self.prepare_goal()
        self.new_goal(step("External"))
        self.store.add_block("S-1", "external", "gh-ci")
        self.engine.iterate()
        self.assertEqual([("gh-ci", 60)], self.checker.calls[:1])


class GL5AskOnce(GoalBase):
    @requirements('GL-5', why_not_scenario='Fake clock, launcher, routing and records isolate deterministic goal policy.')
    def test_GL5_off_list_kind_and_repeat_are_refused_and_the_next_step_is_picked(self):
        """GL-5 Ask once, listed kinds only. Test: a question kind off the ask-list is refused; a repeated ask is refused;
        the step goes BLOCKED (owner) and the next step is picked in the same iteration."""
        self.prepare_goal()
        self.new_goal(step("Needs install"), step("Other work"))
        self.queue("S-2", "code")
        self.assertEqual("not_on_ask_list", self.refused(self.engine.ask, "taste", "Blue or green?", "S-1"))
        qid = self.engine.ask("install", "Install 0.8.41 now?", "S-1", options=["Yes", "Later"], why="live check needs it")
        self.assertEqual("already_asked", self.refused(self.engine.ask, "install", "Install 0.8.41 now?", "S-1"))
        self.assertEqual("BLOCKED", self.step_state("S-1"))
        res = self.engine.iterate()
        self.assertEqual(["S-2"], res["picked"])
        self.assertEqual(1, len(res["launched"]))
        q = next(q for q in self.data()["questions"] if q["id"] == qid)
        self.assertEqual({"why": "live check needs it", "options": ["Yes", "Later"]}, {k: q[k] for k in ("why", "options")})

    @requirements('GL-5', why_not_scenario='Fake clock, launcher, routing and records isolate deterministic goal policy.')
    def test_GL5_at_most_ten_open_questions(self):
        """GL-5 / caps: 10 owner questions open at once; the 11th is refused, not dropped."""
        self.prepare_goal()
        self.new_goal(*[step("S%d" % i) for i in range(1, 13)])
        for i in range(1, 11):
            self.engine.ask("design_choice", "Question %d?" % i, "S-%d" % i)
        self.assertEqual("too_many_open_questions", self.refused(self.engine.ask, "design_choice", "Question 11?", "S-11"))


class GL6Recurring(GoalBase):
    def prepare_goal(self):
        super().prepare_goal()
        self.new_goal(step("Work"), step("More work"))

    @requirements('GL-6.G2', why_not_scenario='Fake clock, launcher, routing and records isolate deterministic goal policy.')
    def test_GL6_second_occurrence_in_14_days_inserts_step_0_and_holds_others(self):
        """GL-6 Recurring insertion. Second occurrence of a failure class in 14 days inserts step 0 and holds new launches
        from other steps until its analysis unit has started. Test: two failures with the same code; a third class once only."""
        self.prepare_goal()
        self.queue("S-1", "code", n=2)
        self.engine.report_failure("probe_unavailable", step="S-1")
        self.engine.report_failure("other_class", step="S-1")        # a different class, once only
        self.clock.advance(3 * DAY)
        self.engine.report_failure("probe_unavailable", step="S-1")
        self.launcher.refuse_next("capacity")                          # the analysis unit cannot start yet
        self.engine.iterate()
        steps = self.data()["steps"]
        self.assertEqual("RECURRING probe_unavailable", steps[0]["title"].split(":")[0].strip())
        self.assertTrue(steps[0]["recurring"])
        self.assertEqual(1, len([s for s in steps if s["recurring"]]))   # other_class made none
        self.assertIn("goal.recurring", [e["kind"] for e in self.events])
        self.assertEqual([], self.launcher.launched_ids())              # others held: analysis not started
        self.engine.iterate()                                           # now the analysis unit starts
        first = self.launcher.launches[-1]
        self.assertEqual("recurring_bug", self.unit(first["unit"])["task_kind"])
        self.assertEqual("opus", first["route"]["model"])
        self.assertEqual("recurring", first["route"]["reason"])

    @requirements('GL-6.G2', why_not_scenario='Fake clock, launcher, routing and records isolate deterministic goal policy.')
    def test_GL6_outside_14_days_or_with_a_recurring_step_open_inserts_nothing(self):
        """GL-6: two occurrences more than 14 days apart insert nothing; a third while the recurring step is open inserts no
        second step; running work from other steps continues."""
        self.prepare_goal()
        self.engine.report_failure("slow", step="S-1")
        self.clock.advance(15 * DAY)
        self.engine.report_failure("slow", step="S-1")
        self.engine.iterate()
        self.assertEqual(0, len([s for s in self.data()["steps"] if s["recurring"]]))
        self.engine.report_failure("slow", step="S-1")
        self.engine.iterate()
        self.engine.report_failure("slow", step="S-1")
        self.engine.iterate()
        self.assertEqual(1, len([s for s in self.data()["steps"] if s["recurring"]]))


class GL7Ceiling(GoalBase):
    @requirements('GL-7', why_not_scenario='Fake clock, launcher, routing and records isolate deterministic goal policy.')
    def test_GL7_nine_runnable_units_six_start_then_one_more(self):
        """GL-7 Ceiling 6. Never more than 6 CoCoLo children plus native agents. Test: 9 runnable units; 6 start; one
        finishes; one more starts; a ceiling over 6 in `goal.update` is refused."""
        self.prepare_goal()
        self.new_goal(step("Big"))
        ids = self.queue("S-1", "code", n=9)
        self.engine.iterate()
        self.assertEqual(6, len(self.launcher.running()))
        self.launcher.finish(ids[0], commit="c1")
        self.engine.iterate()
        self.assertEqual(6, len(self.launcher.running()))
        self.assertEqual(7, len(self.launcher.launched_ids()))
        self.assertEqual("ceiling_over_6", self.refused(self.store.update, {"ceiling": 7}))

    @requirements('GL-7', why_not_scenario='Fake clock, launcher, routing and records isolate deterministic goal policy.')
    def test_GL7_native_agents_count_against_the_ceiling(self):
        """GL-7: CoCoLo children plus native agents seen in the session never exceed 6."""
        self.prepare_goal()
        self.new_goal(step("Big"))
        self.launcher.native_extra = 2
        self.queue("S-1", "code", n=9)
        self.engine.iterate()
        self.assertEqual(4, len(self.launcher.running()))


class GL8Routing(GoalBase):
    @requirements('GL-8', why_not_scenario='Fake clock, launcher, routing and records isolate deterministic goal policy.')
    def test_GL8_routes_come_from_the_table_and_follow_a_profile_change(self):
        """GL-8 Routing only from setup. Every unit's route comes from routing.json by task kind; a proposed model is
        refused. Test: change the profile; new units follow it; running units keep theirs."""
        self.prepare_goal()
        self.new_goal(step("S"))
        first = self.queue("S-1", "code")[0]
        self.engine.iterate()
        self.assertEqual(("codex", "gpt-6.1-sol", "medium"), tuple(self.unit(first)["route"][k] for k in ("provider", "model", "effort")))
        self.routing.set_profile("economy")
        second = self.queue("S-1", "code")[0]
        self.engine.iterate()
        self.assertEqual("gpt-6-luna", self.unit(second)["route"]["model"])
        self.assertEqual("gpt-6.1-sol", self.unit(first)["route"]["model"])   # running units keep theirs

    @requirements('GL-8', why_not_scenario='Fake clock, launcher, routing and records isolate deterministic goal policy.')
    def test_GL8_a_proposed_model_or_unknown_task_kind_is_refused(self):
        """GL-8: a unit proposal that names a model, or a task kind the table lacks, is refused with a plain reason."""
        self.prepare_goal()
        self.new_goal(step("S"))
        out = self.engine.propose({"kind": "unit", "step": "S-1", "task_kind": "code", "text": "x", "model": "opus"})
        self.assertEqual(("refused", "model_named"), (out["state"], out["reason"]))
        out = self.engine.propose({"kind": "unit", "step": "S-1", "task_kind": "wizardry", "text": "x"})
        self.assertEqual(("refused", "unknown_task_kind"), (out["state"], out["reason"]))


class GL9Reserve(GoalBase):
    @requirements('GL-9', why_not_scenario='Fake clock, launcher, routing and records isolate deterministic goal policy.')
    def test_GL9_windows_at_79_80_and_95(self):
        """GL-9 80% reserve. Test: fake windows at 79/80/95%; at 80% the fallback is used; all at 80% -> wait + one alert;
        the orchestrator still gets turns."""
        self.prepare_goal()
        self.new_goal(step("S"))
        u = self.queue("S-1", "code")
        self.windows.set("codex", 79)
        self.engine.iterate()
        self.assertEqual("codex", self.unit(u[0])["route"]["provider"])
        self.windows.set("codex", 80)
        u += self.queue("S-1", "code")
        self.engine.iterate()
        self.assertEqual(("claude", "sonnet", "high"), tuple(self.unit(u[1])["route"][k] for k in ("provider", "model", "effort")))
        self.launcher.finish(u[1], commit="fallback-finished", provider="claude")
        self.windows.set("codex", 95)
        u += self.queue("S-1", "code")
        self.engine.iterate()
        self.assertEqual("claude", self.unit(u[2])["route"]["provider"])
        self.assertEqual("codex", self.unit(u[0])["route"]["provider"])  # first running unit keeps its route

    @requirements('GL-9', why_not_scenario='Fake clock, launcher, routing and records isolate deterministic goal policy.')
    def test_GL9_all_providers_at_80_children_wait_one_alert_orchestrator_still_gets_turns(self):
        """GL-9: all providers at 80%: children wait and the owner is told once; the orchestrator keeps its last 20%."""
        self.prepare_goal()
        self.new_goal(step("S"))
        self.queue("S-1", "code", n=2)
        self.windows.set("codex", 80)
        self.windows.set("claude", 85)
        self.engine.iterate()
        self.engine.iterate()
        self.assertEqual([], self.launcher.launched_ids())
        self.assertEqual(1, len(self.alerts))
        self.launcher.finish("U-0", ok=True)    # a result to judge still reaches the session
        self.session.messages.clear()
        self.engine.record_evidence("C-1", "test_green", "abc")
        self.assertTrue(self.engine.iterate()["messaged"] or self.session.messages)

    @requirements('GL-9', why_not_scenario='Fake clock, launcher, routing and records isolate deterministic goal policy.')
    def test_GL9_orchestrator_uses_the_fallback_when_its_own_provider_passes_95(self):
        """GL-9 (design section 6): when the orchestrator's own provider passes 95% the next hand-off uses the routing row's
        fallback for the orchestrator."""
        self.prepare_goal()
        self.windows.set("claude", 96)
        self.assertEqual("codex", self.engine.orchestrator_route()["provider"])

    @requirements('GL-9', why_not_scenario='Fake clock, launcher, routing and records isolate deterministic goal policy.')
    def test_GL9_an_unreadable_window_allows_at_most_two_children_on_that_provider(self):
        """GL-9 (owner decision 4): an unreadable usage window fails closed: at most 2 children on that provider."""
        self.prepare_goal()
        self.new_goal(step("S"))
        self.windows.set("codex", None)
        self.queue("S-1", "code", n=4)
        self.engine.iterate()
        on_codex = [row for row in self.launcher.launches if row["ok"] and row["route"]["provider"] == "codex"]
        self.assertLessEqual(len(on_codex), 2)


class GL10CrossReview(GoalBase):
    def prepare_goal(self):
        super().prepare_goal()
        self.new_goal(step("S"))

    @requirements('GL-10', why_not_scenario='Fake clock, launcher, routing and records isolate deterministic goal policy.')
    def test_GL10_merge_needs_a_review_of_that_commit_by_another_provider(self):
        """GL-10 Review by another provider before merge. Test: a merge unit without a review of the exact commit by a
        different provider is refused; a review by the same provider does not count; findings create a fix unit."""
        self.prepare_goal()
        merge = {"kind": "unit", "step": "S-1", "task_kind": "mechanical", "text": "merge", "merge": True, "commit": "abc1234"}
        self.assertEqual(("refused", "no_cross_review"), tuple(self.engine.propose(merge)[k] for k in ("state", "reason")))
        self.engine.record_evidence("C-1", "review", "r1", provider="codex", commit="abc1234", verdict="ready", source="U-9")
        build = self.queue("S-1", "code")[0]
        self.engine.iterate()
        self.launcher.finish(build, commit="abc1234", provider="codex")
        self.engine.iterate()
        # the build was authored by codex: its review must be routed to claude, and codex's own review does not count
        review = next(u for u in self.data()["units"] if u["task_kind"] == "review")
        self.assertEqual("claude", self.unit(review["id"])["route"]["provider"])
        self.assertEqual("refused", self.engine.propose(merge)["state"])

    @requirements('GL-10', why_not_scenario='Fake clock, launcher, routing and records isolate deterministic goal policy.')
    def test_GL10_a_review_by_the_other_provider_of_that_exact_commit_allows_the_merge(self):
        """GL-10: a review by another provider of the exact commit allows the merge; a review of an older commit does not;
        review findings create a fix unit (tests first)."""
        self.prepare_goal()
        build = self.queue("S-1", "code")[0]
        self.engine.iterate()
        self.launcher.finish(build, commit="c2", provider="codex")
        self.engine.iterate()
        self.engine.record_evidence("C-1", "review", "r2", provider="claude", commit="c1", verdict="ready", source="U-5")
        merge = {"kind": "unit", "step": "S-1", "task_kind": "mechanical", "text": "merge", "merge": True, "commit": "c2"}
        self.assertEqual("refused", self.engine.propose(merge)["state"])           # review was of an older commit
        self.engine.record_evidence("C-1", "review", "r3", provider="claude", commit="c2", verdict="findings", source="U-6")
        self.engine.iterate()
        self.assertIn("fix", [u["task_kind"] for u in self.data()["units"]])      # findings -> a fix unit
        self.engine.record_evidence("C-1", "review", "r4", provider="claude", commit="c2", verdict="ready", source="U-7")
        self.assertEqual("applied", self.engine.propose(merge)["state"])


class GL11EvidenceOnlyDone(GoalBase):
    @requirements('GL-11', why_not_scenario='Fake clock, launcher, routing and records isolate deterministic goal policy.')
    def test_GL11_no_evidence_never_done_and_a_failing_rerun_keeps_running(self):
        """GL-11 Evidence-only DONE. Test: a step with one check lacking evidence never shows DONE; a "check" kind is
        re-run by the runner and a failing re-run keeps it RUNNING; DONE writes a ledger `goal_evidence` record."""
        self.prepare_goal()
        self.new_goal(step("S", {"text": "tests pass", "kind": "check", "command": "pytest-x"}))
        self.queue("S-1", "code")
        self.engine.iterate()
        self.assertNotEqual("DONE", self.step_state("S-1"))
        self.engine.record_evidence("C-1", "test_green", "abc1234", source="U-1")
        self.checker.results["pytest-x"] = False
        self.engine.iterate()
        self.assertEqual("RUNNING", self.step_state("S-1"))
        self.assertNotIn("goal_evidence", self.ledger.types())
        self.checker.results["pytest-x"] = True
        self.engine.record_evidence("C-1", "test_green", "fixed-check", source="U-1")
        self.engine.iterate()
        self.assertEqual("DONE", self.step_state("S-1"))
        self.assertIn("goal_evidence", self.ledger.types())
        self.assertIn(("pytest-x", 300), self.checker.calls)          # re-run bounded to 5 minutes

    @requirements('GL-11', why_not_scenario='Fake clock, launcher, routing and records isolate deterministic goal policy.')
    def test_GL11_a_done_step_always_has_evidence_for_every_check(self):
        """GL-11: DONE is derived: every check of a DONE step has evidence of its kind; marking DONE by hand is refused."""
        self.prepare_goal()
        self.new_goal(step("S", "a", "b"))
        self.engine.record_evidence("C-1", "test_green", "abc")
        self.assertEqual("no_evidence", self.refused(self.store.set_step_state, "S-1", "DONE"))


class GL12Serial(GoalBase):
    @requirements('GL-12', why_not_scenario='Fake clock, launcher, routing and records isolate deterministic goal policy.')
    def test_GL12_opens_are_serialised_in_order(self):
        """GL-12 Serial rules. One CoCoLo open at a time, one Claude child per account, no heavy test while a review runs.
        Test: concurrent launch requests are serialised in order."""
        self.prepare_goal()
        self.launcher.auto_open = False
        self.new_goal(step("S"))
        ids = self.queue("S-1", "code", n=3)
        self.engine.iterate()
        self.assertEqual(1, len(self.launcher.opening()))
        self.engine.iterate()
        self.assertEqual(1, len(self.launcher.launched_ids()))         # the second open waits for the first
        self.launcher.opened(ids[0])
        self.engine.iterate()
        self.launcher.opened(ids[1])
        self.engine.iterate()
        self.assertEqual(ids[:3], self.launcher.launched_ids())
        self.assertEqual(1, self.launcher.max_opening)

    @requirements('GL-12', why_not_scenario='Fake clock, launcher, routing and records isolate deterministic goal policy.')
    def test_GL12_one_claude_child_per_account(self):
        """GL-12: at most one Claude child at a time."""
        self.prepare_goal()
        self.new_goal(step("S"))
        self.queue("S-1", "research", n=3)
        self.engine.iterate()
        self.assertEqual(1, len([row for row in self.launcher.launches if row["ok"] and row["route"]["provider"] == "claude"]))

    @requirements('GL-12', why_not_scenario='Fake clock, launcher, routing and records isolate deterministic goal policy.')
    def test_GL12_no_heavy_check_runs_while_a_review_is_running(self):
        """GL-12: a re-run of a check command is deferred while a review child runs."""
        self.prepare_goal()
        self.new_goal(step("S", {"text": "t", "kind": "check", "command": "heavy"}))
        self.checker.review_running = lambda: any(self.unit(u)["task_kind"] == "review" for u in self.launcher.running())
        review = self.queue("S-1", "review")[0]
        self.engine.iterate()
        self.engine.record_evidence("C-1", "test_green", "abc")
        self.engine.iterate()
        self.assertEqual([], self.checker.ran_while_review)
        self.launcher.finish(review, verdict="ready", commit="abc", provider="claude")
        self.engine.iterate()
        self.assertIn(("heavy", 300), self.checker.calls)


class GL13Handoff(Env):
    """Runner-level (fake Claude agent from fake_agent.py): hand-off at iteration boundaries."""

    def prepare_goal(self):
        import importlib
        try:
            self.gm = importlib.import_module("codex_agents.orch_goal")
            self.em = importlib.import_module("codex_agents.orch_goal_engine")
        except ImportError as exc:
            self.fail("missing behaviour (goal loop G1/G2 not built): %s" % exc)
        from tests.goal_support import FakeClock, FakeWindows, FakeRouting, FakeChecker, FakeLedger
        self.launcher, self.sess = FakeLauncher(), FakeSession()
        self.store = self.gm.GoalStore(self.tmp / "goal", FakeClock())
        self.store.create("Ship", [step("One")], ask_list=["install"], origin="owner")
        self.engine = self.em.GoalEngine(self.store, clock=FakeClock(), routing=FakeRouting(), windows=FakeWindows(),
                                         launcher=self.launcher, session=self.sess, checker=FakeChecker(), ledger=FakeLedger())

    def start(self, base):
        from codex_agents import runner as orch_runner
        self.fake(base=base, grow=0, handoff="good")
        self.shown = []
        cap = type("Cap", (), {"write": lambda _s, t: self.shown.append(t) or len(t), "flush": lambda _s: None})()
        r = orch_runner.Runner(self.proj, base_policy(soft_tokens=200_000, hard_tokens=250_000), out=cap)
        self.addCleanup(r.shutdown)
        r.attach_goal(self.engine)   # an attached engine marks the end of each iteration as a phase boundary (runner.phase_done)
        t, res = self.run_bg(r)
        self.assertTrue(self.wait_for(lambda: self.starts()))
        return r, t

    def requests(self):
        return sum("ORCH-HANDOFF-REQUEST" in u for u in self.users())

    def new_session_users(self):
        """The messages the fake logged after its second start (the new session's), in order."""
        events = self.fake_log()
        starts = [i for i, event in enumerate(events) if event.get('start')]
        return [] if len(starts) < 2 else [event['user'] for event in events[starts[1]:] if 'user' in event]

    @requirements('GL-13', why_not_scenario='The packaged runner runs against the existing S32 fake agent; nothing starts a provider, network or container.')
    def test_GL13_at_205k_the_hand_off_waits_for_the_iteration_end(self):
        """GL-13 Hand-off at iteration boundaries. Test: fake context at 205k hands off at the next iteration end; 255k at
        the next safe point; the next session resumes with the goal digest; CoCoLo children keep running; the owner sees
        one plain line and no question."""
        self.prepare_goal()
        child = self.queue_child()
        r, t = self.start(205_000)
        self.assertTrue(self.wait_for(lambda: self.users()))
        self.assertEqual(0, self.requests())                     # mid-iteration: no hand-off yet
        self.engine.iterate()                                    # the iteration ends: a phase boundary
        self.assertTrue(self.wait_for(lambda: len(self.starts()) == 2))
        self.assertEqual(1, self.requests())
        # The runner thread prints the hand-off line after the new session started, and the fake logs the new
        # session's first message after its start: wait for both to happen (under load they came after the start).
        line = "Fresh orchestrator session, context was 205k; nothing lost"
        self.assertTrue(self.wait_for(lambda: self.new_session_users() and line in "".join(self.shown)))
        first_of_new = self.new_session_users()[0]
        self.assertIn("G-1", first_of_new)                        # the resume message carries the goal digest
        self.assertIn("One", first_of_new)
        self.assertEqual([child], self.launcher.running())        # CoCoLo children keep running
        self.assertIn(line, "".join(self.shown))
        self.assertEqual([], r.records.state()["questions"])      # the owner is asked nothing
        r.request_stop()
        t.join(20)

    @requirements('GL-13', why_not_scenario='The packaged runner runs against the existing S32 fake agent; nothing starts a provider, network or container.')
    def test_GL13_at_255k_the_hand_off_happens_at_the_next_safe_point(self):
        """GL-13: at 255k the hand-off no longer waits for the iteration end; it happens at the next safe point."""
        self.prepare_goal()
        r, t = self.start(255_000)
        self.assertTrue(self.wait_for(lambda: len(self.starts()) == 2, timeout=30))
        self.assertEqual(1, self.requests())
        r.request_stop()
        t.join(20)

    def queue_child(self):
        out = self.engine.propose({"kind": "unit", "step": "S-1", "task_kind": "code", "text": "x"})
        self.engine.iterate()
        return out["id"]


class GL14NoIdleTurns(GoalBase):
    @requirements('GL-14', why_not_scenario='Fake clock, launcher, routing and records isolate deterministic goal policy.')
    def test_GL14_two_hours_of_nothing_sends_the_session_no_message(self):
        """GL-14 Event-driven, no idle turns. Test: 2 hours of fake time with nothing changing sends the session no message."""
        self.prepare_goal()
        self.new_goal(step("S"))
        self.queue("S-1", "code")
        self.engine.iterate()
        self.session.messages.clear()
        for _ in range(120):
            self.clock.advance(60)
            self.engine.tick()
        self.assertEqual([], self.session.messages)
        self.assertEqual(1, len(self.launcher.launches))
        self.launcher.finish(self.launcher.launched_ids()[0], commit="c1", provider="codex")   # an event does wake it
        self.engine.iterate("unit_finished")
        self.assertEqual(1, len(self.session.messages))


class GL17Proposals(GoalBase):
    @requirements('GL-17', why_not_scenario='Fake clock, launcher, routing and records isolate deterministic goal policy.')
    def test_GL17_unit_proposals_apply_goal_changes_become_questions(self):
        """GL-17 Proposals. Test: unit proposals inside an approved step apply; step/check/goal changes become an owner
        question; ten refused proposals pause the goal."""
        self.prepare_goal()
        self.new_goal(step("S"))
        self.assertEqual("applied", self.engine.propose({"kind": "unit", "step": "S-1", "task_kind": "code", "text": "x"})["state"])
        for kind, body in (("check", {"step": "S-1", "text": "new check"}), ("step", {"title": "Extra step"})):
            out = self.engine.propose({"kind": kind, **body})
            self.assertEqual("owner_question", out["state"], kind)
        self.assertEqual(2, len(self.data()["questions"]))
        self.assertEqual(1, len(self.data()["steps"]))                   # nothing changed without the owner

    @requirements('GL-17', why_not_scenario='Fake clock, launcher, routing and records isolate deterministic goal policy.')
    def test_GL17_ten_refused_proposals_pause_the_goal_and_alert(self):
        """GL-17 / design section 6: ten refused proposals in one session alert and pause the goal."""
        self.prepare_goal()
        self.new_goal(step("S"))
        for i in range(10):
            self.assertEqual("refused", self.engine.propose({"kind": "unit", "step": "S-1", "task_kind": "nope", "text": "x"})["state"])
        self.assertEqual("paused", self.data()["goal"]["state"])
        self.assertEqual(1, len(self.alerts))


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


class GL21StaleCollector(GoalBase):
    @requirements('GL-21', why_not_scenario='Fake clock, launcher, routing and records isolate deterministic goal policy.')
    def test_GL21_an_older_collector_blocks_live_checks_and_asks_once(self):
        """GL-21 Stale collector. Test: a fake collector digest older than the merged one blocks live checks, asks the
        install question once, and clears after the digest matches."""
        self.prepare_goal()
        self.new_goal(step("Live", {"text": "probe works live", "kind": "live", "command": "live-probe"}), step("Other"))
        self.queue("S-1", "code")
        self.queue("S-2", "code")
        self.collector.running_digest, self.collector.merged_digest = "d-old", "d-new"
        self.engine.iterate()
        self.engine.iterate()
        self.assertEqual("BLOCKED", self.step_state("S-1"))
        self.assertNotIn("live-probe", [c for c, _ in self.checker.calls])
        installs = [q for q in self.data()["questions"] if q["kind"] == "install"]
        self.assertEqual(1, len(installs))                               # asked once, not per iteration
        self.assertTrue(any("collector runs older code" in a for a in self.alerts + [json.dumps(e) for e in self.events]))
        self.assertIn("S-2", self.engine.iterate()["picked"])           # other work goes on
        self.collector.running_digest = "d-new"
        self.engine.iterate()
        self.assertNotEqual("BLOCKED", self.step_state("S-1"))


class GL22Refusals(GoalBase):
    @requirements('GL-6', 'GL-22', why_not_scenario='Fake clock, launcher, routing and records isolate deterministic goal policy.')
    def test_GL22_a_coded_refusal_retries_three_times_then_is_a_failure_class(self):
        """GL-22 Refusals. Test: a coded refusal waits and retries 3 times; a repeat triggers GL-6; a refusal without a code
        becomes `silent_refusal`."""
        self.prepare_goal()
        self.new_goal(step("S"))
        u = self.queue("S-1", "code")[0]
        self.launcher.refuse_next("billing_probe_unavailable", times=10)
        self.engine.iterate()
        self.engine.iterate()                                            # no retry before the backoff has passed
        self.assertEqual(1, len(self.launcher.launches))
        for _ in range(5):
            self.clock.advance(3600)
            self.engine.iterate()
        self.assertEqual(3, len(self.launcher.launches))                # max 3, then it stops trying
        self.assertEqual("billing_probe_unavailable", self.unit(u)["failure_class"])
        self.assertEqual(3, self.data()["failures"]["billing_probe_unavailable"]["count"])   # each refusal is counted

    @requirements('GL-6.G2', 'GL-22.G2', why_not_scenario='Fake clock, launcher, routing and records isolate deterministic goal policy.')
    def test_GL22_a_repeated_code_inserts_a_recurring_step(self):
        """GL-22: the code is a failure class, so a repeat triggers the recurring rule (GL-6)."""
        self.prepare_goal()
        self.new_goal(step("S"))
        for code in ("capacity", "capacity"):
            self.engine.report_failure(code, step="S-1")
        self.engine.iterate()
        self.assertTrue(self.data()["steps"][0]["recurring"])

    @requirements('GL-22', why_not_scenario='Fake clock, launcher, routing and records isolate deterministic goal policy.')
    def test_GL22_a_refusal_without_a_code_is_silent_refusal(self):
        """GL-22: a refusal with no reason code is itself the class `silent_refusal`."""
        self.prepare_goal()
        self.new_goal(step("S"))
        u = self.queue("S-1", "code")[0]
        self.launcher.refuse_next(None)
        self.engine.iterate()
        self.assertEqual("silent_refusal", self.unit(u)["failure_class"])


class GL23CrashRecovery(GoalBase):
    @requirements('GL-23', why_not_scenario='Fake clock, launcher, routing and records isolate deterministic goal policy.')
    def test_GL23_a_crash_mid_launch_reattaches_and_never_double_starts(self):
        """GL-23 Crash recovery. Test: kill the runner mid-iteration and mid-launch; restart reattaches live children,
        re-queues a lost native unit once, and never double-starts a unit."""
        self.prepare_goal()
        self.new_goal(step("S"))
        u = self.queue("S-1", "code")[0]
        self.launcher.crash_next = True
        with self.assertRaises(FakeLauncher.SimulatedCrash):
            self.engine.iterate()
        revived = self.make_engine(store=self.goal_mod.GoalStore(self.root, self.clock))     # a restart: new objects, same files
        revived.iterate()
        self.assertEqual([u], self.launcher.launched_ids())              # started exactly once
        self.assertEqual("running", self.unit(u)["state"])

    @requirements('GL-23', why_not_scenario='Fake clock, launcher, routing and records isolate deterministic goal policy.')
    def test_GL23_a_lost_native_unit_is_requeued_once_then_unit_lost(self):
        """GL-23: a native agent that died with its session becomes `lost` and is re-queued once; a second loss is the
        failure class `unit_lost` (recurring)."""
        self.prepare_goal()
        self.new_goal(step("S"))
        u = self.queue("S-1", "mechanical", native=True)[0]
        self.engine.iterate()
        self.launcher.session_died()
        self.engine.iterate()
        self.assertEqual(2, len([row for row in self.launcher.launches if row["unit"] == u or row["unit"].startswith(u)]))
        self.launcher.session_died()
        self.engine.iterate()
        self.assertIn("unit_lost", self.data()["failures"])
        self.assertEqual(2, len([row for row in self.launcher.launches if row["unit"] == u or row["unit"].startswith(u)]))


class GL24Peers(GoalBase):
    def run_scenario(self, adapter):
        self.setUp()
        self.prepare_goal()
        self.session.adapter = adapter
        self.new_goal(step("One"), step("Two"))
        self.queue("S-1", "code", n=2) + self.queue("S-2", "research")
        self.engine.iterate()
        for u in self.launcher.running():
            self.launcher.finish(u, commit="c-" + u, provider="codex")
        self.engine.iterate()
        data = self.data()
        for key in ("units", "evidence", "steps"):
            for row in data[key]:
                row.pop("session", None)
        return data

    @requirements('GL-24', why_not_scenario='Fake clock, launcher, routing and records isolate deterministic goal policy.')
    def test_GL24_the_claude_and_codex_adapters_give_the_same_records(self):
        """GL-24 Peers. Test: the same goal runs with the orchestrator on the Claude adapter and on the Codex adapter and
        gives the same step and unit records (fake sessions)."""
        self.prepare_goal()
        a = self.run_scenario("claude")
        b = self.run_scenario("codex")
        self.assertEqual(a["steps"], b["steps"])
        self.assertEqual(a["units"], b["units"])
        self.assertTrue(a["units"])


class GL26ImportExport(GoalBase):
    @requirements('GL-26', why_not_scenario='Fake clock, launcher, routing and records isolate deterministic goal policy.')
    def test_GL26_loop_file_imports_into_a_draft_goal_with_17_steps(self):
        """GL-26 Import and export. Test: LOOP-0.4.0-run.md imports into a draft goal with 17 steps and their statuses."""
        self.prepare_goal()
        gid = self.engine.import_markdown((FIX / "LOOP-0.4.0-run.md").read_text())
        data = self.data()
        self.assertEqual(("draft", gid), (data["goal"]["state"], data["goal"]["id"]))
        steps = data["steps"]
        self.assertEqual(17, len(steps))
        self.assertEqual(["RUNNING", "DONE"], [steps[0]["state"], steps[1]["state"]])
        self.assertEqual("BLOCKED", steps[6]["state"])
        self.assertEqual(["BLOCKED", "BLOCKED"], [steps[10]["state"], steps[15]["state"]])
        self.assertTrue(all(s["checks"] for s in steps))                 # each step's "done when" became a check

    @requirements('GL-26', why_not_scenario='Fake clock, launcher, routing and records isolate deterministic goal policy.')
    def test_GL26_the_readable_export_is_regenerated_and_never_read_back(self):
        """GL-26: GOAL-<id>.md regenerates from records and is never read back as the source."""
        self.prepare_goal()
        self.new_goal(step("One"), step("Two"))
        self.engine.export()
        md = self.root.parent / "GOAL-G-1.md"
        self.assertIn("One", md.read_text())
        before = self.data()
        md.write_text("tampered\n")
        self.engine.iterate()
        self.engine.export()
        self.assertIn("One", md.read_text())
        self.assertNotIn("tampered", md.read_text())
        self.assertEqual(before["steps"], self.data()["steps"])


class GL27PauseStop(GoalBase):
    @requirements('GL-27', why_not_scenario='Fake clock, launcher, routing and records isolate deterministic goal policy.')
    def test_GL27_pause_starts_nothing_and_keeps_the_session_quiet_running_units_finish(self):
        """GL-27 Pause and stop. Test: pause starts nothing new and keeps the session quiet; running units finish and are
        recorded; stop writes a stop record (code, plain reason, who, when, next)."""
        self.prepare_goal()
        self.new_goal(step("S"))
        ids = self.queue("S-1", "code", n=2)
        self.engine.iterate()
        self.queue("S-1", "code", n=2)
        self.engine.pause()
        self.session.messages.clear()
        self.engine.iterate()
        self.assertEqual(2, len(self.launcher.launched_ids()))           # nothing new started
        self.assertEqual([], self.session.messages)                      # held quiet
        self.launcher.finish(ids[0], commit="c1", provider="codex")
        self.engine.iterate()
        self.assertEqual("done", self.unit(ids[0])["state"])              # recorded while paused
        self.assertEqual(2, len(self.launcher.launched_ids()))
        self.engine.resume()
        self.engine.iterate()
        self.assertGreater(len(self.launcher.launched_ids()), 2)

    @requirements('GL-27', why_not_scenario='Fake clock, launcher, routing and records isolate deterministic goal policy.')
    def test_GL27_stop_writes_a_stop_record_and_lets_running_units_finish(self):
        """GL-27: stop (owner only) ends the goal after running units finish; a stop record says why and what next."""
        self.prepare_goal()
        self.new_goal(step("S"))
        u = self.queue("S-1", "code")[0]
        self.engine.iterate()
        core = CoreRecords(self.tmp / "records", self.clock)
        engine = self.make_engine(core=core)
        engine.stop("owner ended the loop", by="owner", next="restart with a new goal")
        self.assertEqual([u], self.launcher.running())                    # not cancelled
        rows = core_contract.read_jsonl(self.tmp / "records" / "history.jsonl")
        self.assertEqual(1, len(rows))
        core_contract.check(self, "stop", rows[0])
        self.assertEqual(("goal_stopped", "owner ended the loop", "owner", "restart with a new goal"),
                         (rows[0]["code"], rows[0]["reason"], rows[0]["by"], rows[0]["next"]))
        self.launcher.finish(u, commit="c1", provider="codex")
        engine.iterate()
        self.assertEqual("done", self.unit(u)["state"])                   # still recorded
        self.assertEqual("stopped", self.data()["goal"]["state"])
