# S36f assertion changes

Authority: PLAN-0.4.0-v2.md S36f "Inherited (decision 589)". One existing test changes, only its fixture.

## GL20Outbox.test_GL20_the_outbox_is_capped_at_500_oldest_summarised

`packages/codex-agents/tests/test_orch_16_goal.py`.

- Old fixture: 1500 calls of `engine.record_evidence("C-1", "test_green", ...)` on one check. The goal's evidence cap
  (400) refused at call 401 (`GoalRefused('evidence_cap')`), so the test never reached outbox capacity.
- New fixture (public paths only; the internal outbox list is never written): with `ledger.accept = False`, 38 goals,
  each of 40 steps with one `record`-kind check; per goal each step is set RUNNING (`store.set_step_state`) and given
  evidence (`engine.record_evidence("C-i", "merge", ...)`); one `engine.iterate()` marks all 40 DONE; `store.finish("done")`
  ends the goal so the next can start. That queues about 1,500 ledger rows (40 evidence copies and 1 goal record per
  goal) through the real DONE and finish paths, ~11 s.
- Both assertions are unchanged: `assertLessEqual(len(rows), 500)` and `assertTrue(any(r.get("summary") for r in rows))`.
  The old fixture's `-> test_green` evidence kind became `merge` because the check kind is `record`.

## Markers and registry (not assertion changes)

- Removed `@unittest.expectedFailure` and the `tests/requirements/s36a.json` pending rows of the nine S36f tests (six in
  `test_goal_ledger.py`, two in `GL20Outbox`, one `GL21StaleCollector`). Each now carries `@requirements('GL-20')` or
  `@requirements('GL-21')`; no GL-20 or GL-21 part remains pending, so the whole IDs are used.
- Four remaining pending rows (GL22 x2, GL23 x2) had their pinned `failure_site` line numbers moved (726->730, 752->756,
  768->772, 781->785) because added decorator lines shifted them. Messages and assertion fingerprints are unchanged.
- `test_goal_ledger.py` module docstring: the pending paragraph now says the tests are green.

## Engine behaviour that existing tests now pin (for the primary)

- `GL21StaleCollector` line 707 asserts `"S-2" in engine.iterate()["picked"]` on a third iteration in which S-2's only
  unit is already running and nothing is launched. S36d's `picked` listed only steps that got a launch, so that assertion
  could not pass. Not edited. `picked` now also names the first step that is neither DONE nor BLOCKED (recurring first)
  when nothing launched, which is the design's GL-3 pick order ("a running step counts as pickable"). Assertions that
  read `picked` (GL2, GL3, GL5) are unchanged and green.
- S36d's DONE-time outbox row (`{record_type, goal_id, step_id, record_id}`, not a valid ledger record) is replaced by
  valid `goal_evidence` copies of the step's proving evidence, queued in the same commit as DONE (not at evidence time:
  `GL11EvidenceOnlyDone` asserts no `goal_evidence` reaches the ledger while a re-run fails). `test_done_outbox_survives_*`
  and the other S36D-MED3 tests keep every assertion and pass.
- ROUND 1 ONLY, UNDONE IN ROUND 2: round 1 ran `_done` after `_launch` so that
  `GL20Outbox.test_GL20_a_ledger_refusal_goes_to_the_outbox_and_drains_later` could pass. The review (HIGH) rejected it;
  round 2 restores the design order gates -> done -> launch (S36F-ORDER). That GL20 test now passes unchanged another
  faithful way: decision 601's running milestone (queued at the owner's create) is the row the outage keeps in the
  first iteration; the second iteration delivers it and the evidence copy of the step launched in the first.

# Round 2 (review reviews/040-s36f-build/RESULT-codex-review.md; decision 601)

## Existing assertions changed

1. `tests/test_s36d_goal_engine.py` `RoundTwo.test_outbox_past_500_summarises_then_drains_without_evidence_growth`
   line 467 -- **decision 601** (the one change the brief names):
   old `self.assertEqual(1500, sum(r.get('count', 1) for r in outbox))`
   new `self.assertEqual(1501, sum(r.get('count', 1) for r in outbox))`. The owner's `create` now queues the goal's running
   milestone before the test seeds its 1500 rows, so the outbox stands for 1501 rows. Every other assertion of the test
   is unchanged (500 rows, first is a summary, no evidence growth, 500 delivered, empty after).

## NOT changed: three more S36d assertions that decision 601 breaks (primary decision needed)

Decision 601 named only line 467, so these are left as they were and FAIL on this commit. Each pins that the fake
ledger received ONLY the evidence copy; with the running milestone the owner's `create` queues (GL-2: an owner-created
goal is approved at once; design section 2: ledger record `goal` on approve and end), the ledger also receives the goal
record, first. Proposed (old -> new), same reason, decision 601:

- `test_s36d_goal_engine.py:410` `RoundTwo.test_done_outbox_survives_outage_refusal_and_postcommit_crash` (3 subtests):
  `self.assertEqual(['goal_evidence'], self.ledger.types())` -> `self.assertEqual(['goal', 'goal_evidence'], self.ledger.types())`
- same test, line 413: `self.assertEqual(1, len(self.ledger.records))` -> `self.assertEqual(2, len(self.ledger.records))`
  (still "each delivered once": the extra iteration delivers nothing again)
- `test_s36d_goal_engine.py:453` `RoundTwo.test_pending_outbox_survives_backup_restore_upgrade`:
  `self.assertEqual(['goal_evidence'], self.ledger.types())` -> `self.assertEqual(['goal', 'goal_evidence'], self.ledger.types())`

No faithful alternative keeps them: any running milestone written for an owner-created goal reaches the same fake
ledger before the evidence copy. Not writing it reopens the MED and also makes GL20's first test unpassable under the
restored design order without changing its assertions.

## Round-1 S36f tests (this branch, never accepted): fixture-only changes

`tests/test_s36f_goal_ledger.py` (round-1 classes):
- `RunnerRowsReachTheLedger.test_every_queued_row_is_a_valid_record_and_lands_with_links`: one extra `engine.iterate()`
  before the `["DONE", "DONE"]` assertion. With the design order S-1 (owner block answered, unit queued) is unblocked and
  launched in the first iteration and proven DONE in the second; round 1's reorder had done both in one. Assertions
  unchanged.
- `RunnerRowsReachTheLedger.test_a_rejected_row_is_dropped_and_the_rows_behind_it_still_drain`: `self.queue("S-1", "code")`
  -> `self.store.set_step_state("S-1", "RUNNING")` (the step must be RUNNING for the done check; same reason). Assertions
  unchanged.

G0 tests (`test_goal_ledger.py`, `test_orch_16_goal.py`): nothing changed. The `trust` label is optional in the
validators (only value "untrusted"; the collector's ingestion adds it), so G0's closed record shapes and the
round-1 literal records still validate unchanged.
