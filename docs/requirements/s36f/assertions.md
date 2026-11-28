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
- `GL20Outbox.test_GL20_a_ledger_refusal_goes_to_the_outbox_and_drains_later` records evidence, queues a unit and runs ONE
  iteration, then expects the outbox non-empty. S36d ran `_done` before `_launch`, so the step was still TODO and could
  not be DONE in that iteration. `iterate` now runs `_done` after `_launch` (a step launched in an iteration may be
  proven DONE in it). No assertion edited; every S36d, GL and core test still passes.
