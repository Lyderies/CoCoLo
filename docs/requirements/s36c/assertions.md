## Round 3 — no existing assertions changed

All 34 original goal tests have identical assertion ASTs to head 56055490; see R3-assertion-verification.txt. No existing assertion was edited or removed. The retention test fixture now advances its fake clock 61 seconds before each 100-proposal batch and its final proposal, allowing it to continue testing terminal retirement past 400 accepted rows while the separate rate-window test pins burst refusal. No scope/matrix assertions changed in this round.

# Assertions

## Round 2 — CHANGED assertions, decision 568

Decision 568 authorizes the earlier proposal as the decided design; no further
owner decision is needed. Exact existing assertion edits in
`tests.test_core_api_round4.CoverageRound4`:

- `test_the_handler_table_equals_the_declared_methods` (old line 694):
  `self.assertEqual(EXPECTED_SCOPES["owner"], declared)` →
  `self.assertEqual(set().union(*EXPECTED_SCOPES.values()), declared)`.
  The separate `self.assertEqual(declared, set(self.service._handlers))` is kept
  exactly. The method universe spans all scopes because `goal.propose` is only
  allowed to orchestrator, including refusal to owner.
- `test_every_method_against_every_scope`:
  `self.assertEqual(EXPECTED_SCOPES["owner"], set(self.CALLS))` →
  `self.assertEqual(set().union(*EXPECTED_SCOPES.values()), set(self.CALLS))`.
  Its exhaustive fixture must cover the same universe, including propose.

`EXPECTED_SCOPES` and `CALLS` expand by the 13 goal methods: five reads in every
scope; pause/resume in confirm and owner; create/import/approve/update/stop in
owner; propose only in orchestrator. Authority: DESIGN-0.4.0-goal-loop.md lines
114–126, 218–224 (GL-15..18), and the owner create exception at line 281.
Create records a command without an extra confirm; the other goal controls
require confirmation. Valid independent goal records and parameters seed the
matrix. New goal effect checks count matching command rows (excluding confirm
and audit rows) or proposal-file growth. Allowed goal writes must record their
effect, confirmed writes must first leave command effects unchanged, and refused
writes must return `forbidden` and leave effects unchanged. Existing non-goal
matrix checks retain their behavior. No other existing assertion changed.

Before edits, the schema/handler test failed on all 13 missing goal methods;
the old matrix passed because it omitted them (`R2-red.txt`: 2 tests, 0.031s).
After edits, 42 round4 tests passed in 2.541s, including all 48 methods × 5 scopes
(`R2-green.txt`). `R2-core-inprocess.py` follows S32 R3's fixture-only adapter
and blocks all socket audit events. Six socket-specific cases are explicitly
deferred; this does not claim socket coverage. No runtime implementation changed.

## Original G0 assertions

All 26 graduated G0 methods retain their original assertion counts and AST
fingerprints from 168a7934; see assertion-verification.txt. No G0 assertion was
changed, removed, or questioned. The original socket-suite proposal is now
implemented above under decision 568.

## P6 integration — decision 577

No assertion calls changed. In the new S36c archive/ID test, old -> new fixture/expectation: hand-seeded goal bytes -> runner-canonical bytes produced by `orch_goal.GoalStore(...).upgrade()` before the byte snapshot. Exact byte equality for every restored record and proposal ID non-reuse remain unchanged. The runner is the canonical writer; see ../p6-goal-int.md for all requirement tag migrations and validation.
