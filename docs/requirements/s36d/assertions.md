# S36d accepted test corrections

2026-11-29: ACCEPTED decision 581. The four corrections below are applied
exactly as accepted. All other existing assertions are preserved. Marker removal
and GL requirement tags follow graduation; the inherited symlink fixture correction
is also required by the brief (decision 576).

Authority line numbers below refer to
`~/Code/temp/orchestrator-child-liveness/DESIGN-0.4.0-goal-loop.md` as read on
2026-11-29.

## 1. GL-9 reserve assertions require changing routes of running units

`packages/codex-agents/tests/test_orch_16_goal.py`,
`GL9Reserve.test_GL9_windows_at_79_80_and_95`, lines 303–315:

- Old: queue three code units before the first iteration at 79%; after later
  iterations at 80% and 95%, assert that the second and third original units
  have Claude fallback routes (lines 312 and 315).
- New (ACCEPTED decision 581): queue a new unit immediately before each window scenario; inspect
  that new unit's route. Finish the previous Claude fallback unit before the
  95% scenario so one Claude child per account remains true. Keep the expected
  route values unchanged and assert that the first running unit keeps its
  original route.
- Reason: design lines 90–95 require filling available slots and applying the
  reserve at launch; GL-7 lines 202–203 demonstrate filling six available slots.
  All three original units can start at 79% with the fixture's synchronous
  successful opens. GL-8 lines 204–205 explicitly require running units to keep
  their routes. GL-12's Claude serial rule is also explicit at line 94.

## 2. GL-3 fixture marks DONE without evidence

`GL3PickOrder.test_GL3_pick_order_table`, lines 128–134:

- Old: `store.set_step_state(step_id, 'DONE')` without any evidence for the
  first and third table cases; expect the pick assertion at line 134 to run.
- New (ACCEPTED decision 581): add valid evidence for each check of the fixture's DONE steps before
  setting their state. Preserve the table and pick assertion exactly.
- Reason: GL-11 lines 210–211 and iteration lines 88–89 require evidence of each
  check's kind before DONE. The existing S36b records API correctly refuses
  this fixture with `GoalRefused('no_evidence')`; the engine does not run before
  this refusal. Direct reproduction: [fixture-red.json](fixture-red.json).

## 3. GL-4 fixture marks its dependency DONE without evidence

`GL4BlocksWithoutLLM.test_GL4_cleared_blocks_return_next_iteration_with_no_session_message`,
line 153:

- Old: `store.set_step_state('S-4', 'DONE')` without evidence for S-4's check;
  expect the subsequent unblock assertions at lines 157–159 to run.
- New (ACCEPTED decision 581): add valid evidence for S-4's check before setting DONE. Preserve all
  unblock, message and log assertions exactly.
- Reason: the same GL-11 design lines 88–89 and 210–211. Direct reproduction
  returns `no_evidence` in [fixture-red.json](fixture-red.json).

## 4. Root metadata regression assumes S36d never finishes

`tests/test_generate_test_metadata.py`,
`GeneratorTests.test_record_proofs_do_not_pass_requirements_with_pending_engine_tests`,
lines 39–43:

- Old: unconditionally assert a pending test exists for each of GL-19 and GL-26
  and that the whole ID has no checks.
- New (ACCEPTED decision 581): when an ID has pending tests, assert its whole-ID checks are empty;
  when none remain, assert the whole ID has checks. Retain the assertion that
  its G1 part has checks.
- Reason: every remaining pending row for both IDs belongs to S36d (three GL-19,
  two GL-26). Removing those rows as required by this brief necessarily makes
  the old `assertTrue(any(...))` false. GL-19 and GL-26 are accepted requirements
  at design lines 224–225 and 238–239; the whole-ID graduation rule is in
  `docs/requirements/p6-goal-int.md`, “whole IDs are used only after all parts
  graduate” (also the s36a registry convention). This is a metadata lifecycle
  conflict, not an engine behavior to emulate.

## Inherited symlink fixture (decision 576)

Old -> new: `link = self.root / 'link.md'` ->
`link = self.root.resolve() / 'link.md'`. This makes the symlink itself the
refused component on macOS rather than its /var ancestor; assertions unchanged.

## Final applied old -> new (ACCEPTED decision 581)

1. GL-9: `u = queue(..., n=3)` before 79 -> one queued unit at 79,
   append one at 80, finish `u[1]` before appending one at 95. All three original
   expected route assertions remain byte-for-byte unchanged; add
   `assertEqual('codex', unit(u[0])['route']['provider'])` after the 95 case.
2. GL-3: evidence-free DONE -> for each fixture DONE step, call
   `store.add_evidence(cid, 'test_green', 'fixture')` for its checks first.
   Every existing table value and assertion is unchanged.
3. GL-4: evidence-free S-4 DONE -> seed each S-4 check using the same valid
   evidence before DONE. Every existing assertion is unchanged.
4. Root metadata: unconditional pending assertion plus empty whole-ID checks ->
   pending present: empty checks; pending absent: nonempty checks. The G1
   nonempty-check assertion remains unchanged.

Graduation only removes expectedFailure decorators/pending rows and adds GL
metadata. It changes no assertion. 33 markers graduate (29 S36d plus four
already-green downstream tests); remaining G3/G5 raw-red reasons advance from
missing import to exact observed behavior failures, independently guarded by the
original assertion fingerprints. `graduated.json` lists each test.

## Round 2 LOW4 — primary decision pending; not applied

`GL20Outbox.test_GL20_the_outbox_is_capped_at_500_oldest_summarised`,
`packages/codex-agents/tests/test_orch_16_goal.py:679–688`:

- Old fixture: submit 1500 `test_green` evidence rows to one check with
  `engine.record_evidence(...)`. At submission 401, the accepted evidence cap
  refuses with `GoalRefused('evidence_cap')`; this never exercises outbox capacity.
- Proposed fixture: queue 1500 ledger delivery records through the shared
  GoalStore transaction's `ledger-outbox` list while the ledger refuses, then
  iterate. Keep both existing assertions exactly: `assertLessEqual(len(rows),
  500)` and `assertTrue(any(r.get("summary") for r in rows))`. Use stable unique
  record IDs and valid G5 envelopes when S36f supplies them. No evidence-cap
  override and no assertion change.
- Authority: design line 171 explicitly specifies `goal/ledger-outbox.jsonl`,
  “cap 500, oldest summarised”; line 56 separately caps evidence at 400.
- Status: **DECISION PENDING**. Original fixture, assertions, expectedFailure
  marker and pending registry row remain unchanged. The registry/audit now labels
  this as a known wrong-reason fixture, rather than outbox-cap proof.
  A separate S36D-MED3 probe tests 1500 outbox records directly; it does not
  graduate or replace the original GL-20 test.

Round 2 changes no existing assertion. New assertions live only in new test
methods. Pending observation locations are pinned; the refusal/drain test still
fails at its original assertion line 671, now with `'' is not true` instead of
`False is not true` because the journal publishes the empty outbox file. This
is an observation update, not an assertion edit or graduation. All 18 original
pending assertion fingerprints remain unchanged.

## Round 2 MED2 — new evidence fixture, assertions unchanged

`GL11EvidenceOnlyDone.test_GL11_no_evidence_never_done_and_a_failing_rerun_keeps_running`:
old fixture -> new fixture: after setting `checker.results["pytest-x"] = True`,
add `engine.record_evidence("C-1", "test_green", "fixed-check", source="U-1")`
before the next iteration. All six assertions are unchanged. The round-2 user
requirement explicitly requires rerunning only on new evidence; design lines
88–89 say “re-run once”. Merely flipping the fake command result cannot trigger
another runner check. The first complete run demonstrated the old fixture's
conflict (expected DONE, remained RUNNING); `round2-validation.log` retains that
red. LOW4 remains untouched and pending.
