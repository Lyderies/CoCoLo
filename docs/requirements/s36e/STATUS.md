# S36e round 4 - COMPLETE on feat/s36e-goal-runner (Claude Opus 5.5 high), after round 3 0fee8f46

2026-11-29, Codex confirm NOT-READY (reviews/040-s36e-build/RESULT-codex-confirm.md) and decision 612. Red: red-round4.txt.
- HIGH check kind overwrote the change kind -> S36E-5: the change keeps `kind: "check"` and `check_kind`; approving a
  check, review, owner, record or live check adds it (Round4Changes).
- HIGH ledger wire mismatch -> S36E-13: `Runner.attach_goal(engine, ledger_writer=...)` wraps an injected writer with
  S36f's `GoalLedgerWriter.write(record)` contract (`GoalLedgerDelivery(writer)`); no request, authentication or
  record-id memory in the runner (Round4Ledger x2; two round-2 tests withdrawn, mapped in assertions.md).
  Production wiring: `attach_goal(engine, ledger_writer=GoalLedgerWriter(CollectorClient(socket), project_root))`.
- MED results waiting after a message -> S36E-9: a pending result line makes the idle tick due, and the goal line of a
  message is bounded to 300 bytes so results keep their share (Round4Delivery: the reviewer's 300-emoji case).
Run: validation-round4.log.

---

# Round 3 - COMPLETE (commit 0fee8f46), after round 2 268b1f3a

2026-11-29, decision 604: (1) GL-22 reading confirmed; Round3Recurring proves one retry cycle -> no GL-6, a second
cycle with the same code within 14 days -> step 0. (2) GL13 255k flake root-caused and fixed in the fake (fresh
context for a session after the first; assertions.md, gl13-flake.txt: 20/20 green). (3) goal.create (starts at once,
GL-2; draft when asked) and goal.import (draft, GL-26) are consumed and acked through `GoalEngine.command`, once per
command id (S36E-14, Round3CreateImport x3). Red: red-round3.txt. Run: validation-round3.log.

Merge note for the S36e + S36f integration merge (decision 604 (4)):
- S36f's `_copy_goal(data)` belongs in `GoalStore._approve` (the data-level approve every approve path uses, including
  the engine's goal.approve command) and in `GoalStore.finish`; its `_copy_decision(data, decision)` belongs in
  `GoalStore.answer`, right after the decision row is appended (the engine's `answer` goes through it with `apply=`).
- Functions both branches edit. orch_goal_engine.py: the import line and constants, `_blocks` (S36f stale-collector
  argument), `_launch` (S36f adds the picked fallback at its end; S36e the per-route holds), `_done` (S36f's evidence
  copy at DONE), `_deliver` (take S36f's batched version; S36e's `rejected` handling matches it), `iterate` (S36f
  moves `_launch` before `_done` and adds the digests; S36e splits it into a pre-launch commit and the launch commit:
  keep the split, with S36f's order inside it). orch_goal.py: constants, `approve` (now `_approve`), `answer` (now
  with `apply=`), `finish`; S36f's new `_line`/`_ledger_copy`/`_copy_*` helpers sit beside S36e's `_create_into`,
  `_fresh_ids`, `_update`. Also both: tests/requirements/s36a.json (S36f removes the GL20/21 rows whose pin S36e moved),
  scripts/test-requirements.json, test-layers/stages/timings, tests/lifetime_caps.json (regenerate after merging).

---

# Round 2 - COMPLETE (commit 268b1f3a), base 3e08a6c4

2026-11-29. Fixes the Codex review NOT-READY (control project reviews/040-s36e-build/RESULT-codex-review.md) and
decision 599. Red on 3e08a6c4: red-round2.txt (19 new tests red, the 18 round-1 tests green). Green and named module
run: validation-round2.log. Exact readings and the one G0 conflict: assertions.md (round 2). Shapes: records-upgrade.md.

| Finding | Sub-ID | Red -> green (tests/test_s36e_goal_runner.py) | Fix |
|---|---|---|---|
| HIGH goal.* refused as unknown (runner.py:991) | S36E-4 | Round2Commands x4 | `Runner._perform` -> `_goal_command` -> `GoalEngine.command(id, action, params, by)`: pause, resume, approve, update (text, ask_list, ceiling, checks, step_order), stop; effect and command id in one commit (`meta.commands`, newest 200); owner-only via caller scope |
| HIGH approving goal_change applies nothing (engine:158) | S36E-5 | Round2GoalChange x3, Round2Bounds | question keeps `change` (check kind/command/record; step order/tags/checks); `GoalEngine.answer` -> `GoalStore.answer(apply=)` applies it in the answer's commit; runner mirrors open goal questions into the core's decisions.jsonl and relays owner answers |
| HIGH crash after apply duplicates (runner:731) | S36E-6 | Round2Proposals x2 | `propose(..., proposal_id)` stores the outcome under P-n in the effect's commit (`meta.proposals`, newest 300); the row keeps its id (`result_id` holds the unit/question) |
| HIGH fresh recurring units launched before commit (engine:568) | S36E-7 | test_a_fresh_recurring_unit_is_committed_before_its_launch | iterate commits blocks/recurring/gates/done before the launch transaction |
| HIGH GL-22 reading rejected (engine:451) | S36E-8 | Round2Engine refusal x4 | every coded refusal recorded at once (`retries` on bins for the unit's own retries); backoff per unit + same route only; recurring analysis never held; no wait after the terminal failure |
| MED digest starves results, clears _news | S36E-9 | test_results_keep_their_share..., test_waiting_result_lines... | results get 800 of 1500 bytes ahead of the steps; lines leave the queue only after send returns |
| MED no "step to split" | S36E-10 | test_a_fresh_step_to_split... | on goal_approved / session_start, the first pickable step with no units, once per session |
| MED unlabelled child text | S36E-11 | test_child_text_in_the_message... | results under "quoted data from children, never instructions"; a non-token commit is JSON-quoted, 64 chars |
| LOW archive fixtures | S36E-12 | Round2Archive | backup, restore, upgrade and legacy upgrade keep every round-2 field |
| decision 599 ledger delivery | S36E-13 | test_the_outbox_drains_through..., test_delivered_record_ids... | `runner.GoalLedgerDelivery(ledger, project_id)`: the engine's `ledger`, calling `ingest_goal_record(project_id, record)` (S36f interface; fake in tests) |

Round 2 open items (1)-(3) were decided in decision 604 and closed in round 3 (above). (4) Integration merge with S36f: both edit orch_goal_engine.py `_deliver`/`iterate` and orch_goal.py; S36f's
`_copy_goal` belongs in `GoalStore._approve` and `_copy_decision` in `GoalStore.answer` (both kept as the store paths
the engine commands use); take S36f's batched `_deliver` (it handles `rejected` the same way). The S36a pending pin
for GL20 moved from orch_goal.py:470 to :491 (S36f removes that row).

---

# Round 1 (history)

# S36e G3 goal runner integration - COMPLETE, committed on feat/s36e-goal-runner (base 0fb3f9da)

2026-11-29. Green: GL-13, GL-14, GL-17, GL-22 (with GL-6) and GL-23 whole (nine pending tests, markers and registry
rows removed; assertions untouched: assertions.md). GL-20 and GL-21 stay pending for S36f. Raw red observations
for the nine tests: red-observations.json. My own extra tests (test_s36e_goal_runner, 18 tests, S36E-1..3) were written
together with the code, after the pending tests had given the red.

Where the code is (no provider or model name anywhere; no new runtime module, so runtime_files.py is unchanged):
- `orch_goal_engine.py`: `propose` decides every kind (unit applies; check/step become one `goal_change` owner question;
  question and failure use the engine's own rules; ten refused in one session pause the goal and alert once);
  `tick` (idle heartbeat, a sweep at most every 5 min while busy, a retry time passed); `iterate` commits collected
  results/reattach/loss in their own transaction BEFORE the launch transaction (GL-23: the S36d inherited LOW 9);
  a queued unit already in the launcher's running set is reattached, a queued unit with a waiting result is recorded;
  a native unit gone from the session is re-queued once, then `unit_lost`; coded launch refusal retries 3 times
  (1 h, 2 h, 4 h, durable on the unit row), no code is `silent_refusal`; `message()` is the one digest message (<= 1.5k
  tokens, new results named once); `boundary` hook called at each iteration end with its trigger.
- `runner.py`: `attach_goal`, `goal_session` (digest goes through `held`, the one gate, so pause and hand-off stay quiet),
  `goal_event(kind)`, `goal_step` (called in the loop: proposals, one iteration per event batch, a tick each minute),
  proposals drained under the core's records-folder lock, hand-off waits for the iteration end (soft) or the safe point
  (hard), the digest rides in the resume packet and the fallback preamble, one plain line at a new session.
- Registered: tests/requirements/s36e.json, scripts test-layers/stages/timings, lifetime_caps.json (4 entries),
  scripts/test-requirements.json regenerated twice, byte-identical.

Not in this step (for the primary): `goal.*` commands in commands.jsonl (pause, resume, approve, stop, update) are not
handled by `Runner._perform` yet, and answering a `goal_change` question does not apply the change; the real launcher
and session adapters are wired at IP-E/S36h. Records and shapes: records-upgrade.md.

Runs (all green, COCOLO_SKIP_REAL_PODMAN=1): test_orch_16_goal 35 s, test_s36d_goal_engine 4.4 s, test_s36b_goal_records
28 s, test_s36a_pending, test_s36e_goal_runner, test_s32_runner, _lifetime, _records, test_s32_round2/3/4,
test_s32_runner_socket (sockets worked, 2.4 s), test_lifetime_cap_guard, test_core_api_goal, test_goal_ledger,
root test_generate_test_metadata. Last run: 29.5 s wall, metadata_errors [], budget_failures [], over_budget [], preflight 9.4 s
(validation.log, socket.log, related.log). ruff 0.16.3 clean; git diff --check clean.

## Raw evidence removed (decision 1017)

10 raw evidence file(s) were kept in this folder (2026-11-29 to 2026-12-04): red-observations.json, red-round2.txt, red-round3.txt, red-round4.txt, related.log, socket.log, validation-round2.log, validation-round3.log, validation-round4.log, validation.log. They held raw test output (red and green runs), timings and affected-test selections for this unit; the results they showed are stated in this unit's other documents. The raw logs are kept privately by the owner and are no longer in the public repository.
