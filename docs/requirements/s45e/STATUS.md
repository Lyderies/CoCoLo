# S45e product step 1: status

- S45E-LINK-1: BUILT. Red first (missing source and missing ledger link; then a missing `unit` key for compaction).
  Green on the named goal modules (161 tests). Red and green logs stay in the control project packet
  reviews/040-s45e-goal-links, never on this branch.
- S45E-LINK-2: PLANNED, built with S36h's live wiring. No production launcher returns outcome_record_id yet.
- Review: a CoCoLo code_review after the reset, then the next package.

Review round 1 (2026-12-12): both checks not-ready on test proof, no code defect found. Corrections (assertions.md):
fallback tests now fail without the change; the ledger test uses the production copy path; "out_1\n" case; a findings-review
guard. Red on the base code (worktree check/s45e-red-r1 at 2555b3d08 with the new tests): all five S45E-LINK-1 tests fail
(2 failures, 10 subtest/test errors); the new guard passes there by design. Green on the branch: 6 tests OK.
Readers of an evidence row's `source` (whole orchestration package searched): only orch_goal._copy_evidence (ledger copy)
and the compaction protected set (orch_goal.py:436). _cross_review (orch_goal_engine.py:105-112) reads check, kind, commit,
provider and verdict; _review_fix (:780-792) links by evidence id and fix_unit; _gates and the check rerun (:826-870) read
kind, verdict, check and id; the GOAL markdown renderer does not print source. None depends on source being a unit id.
Known limit (recorded for the independent decision, not changed): the outcome id is checked for shape only (LEDGER_ID, equal
to learning_contracts.ID_PATTERN). It comes from the launcher's host-side result (CoCoLo's own reply), not child text; the
copy is a trust 'untrusted' goal_evidence record and derived_from links on it change no verdict, QA or eligibility. Proving
that the id is this run's outcome is a 0.5.0 lineage-integrity candidate. Compaction: on the base the test fails earlier
(no `unit` key), so the protected-set change is proven together with the new key, not alone.

Independent decision (control reviews/040-s45e-decision-run-20261212-021854): Codex ACCEPT; Claude ready-with-corrections,
no production defect. Points: (MEDIUM, evidence) a green package run containing d20d18b6a: the 2026-12-12 package run on
c6bd4cb73 (851 units, 0 failed; control reviews/040-s46r-r2/HEAVY-affected-p0890-r1.txt) already contains it, and the final
affected run on the exact squashed publish candidate is recorded in docs/requirements/p0890/STATUS.md. (c) the compaction
test does pass outcome_record_id="out_review_1" (so source is the outcome and only the new `unit` key protects the unit).
(a) origin: no live launcher returns the id yet (S36h, S45E-LINK-2 checks it there). (b) _kept_learning_sql keeps linked
cases and candidates for the learning cycle; a goal_evidence link affects only which records are kept, not any verdict or
QA. ACCEPTED for package 0.8.90.
