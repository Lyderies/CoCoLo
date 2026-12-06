# UNFREEZE: existing assertions changed or removed

Round 1 (78fcdc74): none; new tests only (packages/codex-agents/tests/test_unfreeze_restart.py,
test_unfreeze_refusals.py).

Round 2 (primary decisions UNF-1b and UNF-2b):
- test_unfreeze_refusals `test_UNF_4_a_command_from_an_agent_host_class_is_refused` (round 1: a Codex or Claude
  primary session, a bare CLAUDECODE, a child marker, or --host-client codex-host-v1 -> refused `owner_host_required`)
  -> replaced by `test_UNF_1b_a_primary_session_may_restart_the_service` (Codex, Claude, Codex with its explicit
  --host-client, owner terminal -> stopped), `test_UNF_1b_a_review_child_is_refused_with_each_child_marker` (child
  session marker, run custody marker, alone or with a primary's markers or --host-client -> `restart_child_refused`)
  and `test_UNF_1b_an_unknown_or_mismatched_host_class_is_refused` (bare CLAUDECODE, both hosts, a --host-client
  that disagrees, a --host-client with no host -> `host_client_unknown`). Reason: the primary decided that the
  primary host class may run the command (owner 1065); every child case stays refused, now with its own code.
- test_unfreeze_refusals `test_UNF_5_refusals_are_recorded...`: its first refusal `owner_host_required` (Codex
  primary) -> `restart_child_refused` (child marker): the primary is no longer refused; the recorded-refusal
  assertions are unchanged.
- codex:tests.test_b2_service_outcome `OPERATIONS` (the frozen history op set) gains `service.stop_for_restart`
  (a new op, UNF-2b; nothing removed). The pin itself (`test_operation_set_unchanged`) is unchanged.

Known existing failure caused by this unit (not edited): `codex:tests.test_runtime_release`
`test_current_runtime_is_recorded_for_the_current_version` pins the 0.8.87 runtime digest. This unit adds a runtime
file and changes runtime files, so the digest changes. 0.8.87 is installed, so its digest is NOT refreshed in place,
and UNF-6 forbids a version bump here: the primary sets the version (and its runtime-releases.json digest) at merge.
- codex:tests.test_reply_shape_live `DRIVERS['outcomes/lanes']` gains the driver module `test_unfreeze_restart`
  (the real producer of `service.stop_for_restart`'s reply), so the live reply-shape proof covers the new op;
  nothing removed.
- scripts/cocolo_standard.py `CONSUMER_NOT_IN_01` gains `learning-restart-service` (a recovery command, not a
  consumer-lifecycle step), with its row in docs/standard/COCOLO-STANDARD-0.1.md and the regenerated
  consumer-lifecycle schema (`cocolo_standard.py --write`: one added name); the drift checks are unchanged.

Fix round 1 (FIX-R1.md; nothing weakened; every change below is listed old -> new):
- test_unfreeze_refusals `test_UNF_2b_a_claim_racing_the_decision_waits_for_it_and_is_then_refused` (old: a journal
  write racing the decision WAITS while the decision reads the entries under the writer lock, is then refused, and
  the gate closes) -> replaced by `test_UNF_2c_a_claim_racing_the_decision_is_never_blocked_by_its_reads_and_keeps_
  the_gate_open` (new: the write is not blocked, it is written, the decision sees it under the lock and refuses, the
  gate stays open and a later intent is written). Reason: FIX-R1 L-M (the review's finding is exactly the I/O under
  the writer lock the old test pinned). The invariant is kept: nothing slips past a closed gate (no closure after a
  write the decision did not read). Its catalogue line under UNF-2b was removed by hand (GEN-1 keeps committed checks).
- test_unfreeze_restart `UnfreezeHarness.owner()` default environment: old no host markers (the owner's terminal,
  accepted without proof) -> new a Codex primary's marker (`CODEX_THREAD_ID`), exactly `env` when given. Reason:
  FIX-R1 M3 (an unmarked environment is the owner's only when the existing owner-terminal check says so; a test
  process has no terminal). Every test's expected outcome is unchanged.
- test_unfreeze_refusals `test_UNF_1b_a_primary_session_may_restart_the_service`: the 'owner terminal' subtest now
  runs with `core_api._owner_terminal` answering True (the others False); its expectation (stopped) is unchanged.
  The same environment without a terminal is refused by the new `test_UNF_1c_a_child_launched_without_any_marker_
  is_refused` (real subprocess, and in process).
- test_unfreeze_refusals `RefusalHarness.assert_unchanged`: ADDED the launch-gate-open check (a claim intent is
  written and removed) to every refusal; nothing removed.
- test_unfreeze_refusals `test_UNF_4_a_stop_that_does_not_complete_is_reported_and_nothing_else_changes`: setup
  adds the service's commit window patch (`launch_journal.RESTART_COMMIT_SECONDS` 0.3 s, beside the command's wait of
  1 s it already patched, which must outlast it); ADDED requirement UNF-4b and the assertions that the gate is open
  (assert_unchanged) and that running the command again stops the service; the old assertions are unchanged.
- test_unfreeze_refusals `test_UNF_4_a_live_child_is_refused_and_keeps_running`: its setup moved verbatim into the
  harness helper `live_child()` (shared with the new direct-op test); assertions unchanged.
- test_unfreeze_restart `test_UNF_3_...`: ADDED `reason_code == 'result_capacity_busy'` for the refused dispatch
  (FIX-R1 M4); nothing removed.
- service_restart.REASONS texts: `service_stop_incomplete`, `proof_changed` and `host_client_unknown` reworded to
  say what is now true (the existing 'did not stop' and 'try again' message assertions still hold);
  refusal_steps EXACT `service_stop_incomplete` reworded; new codes `container_unproven`, `service_stop_unanswered`,
  `restart_check_failed` with their own steps (RefusalWordsTests covers each).

Fix round 2 (FIX-R2.md; nothing weakened; every change below is listed old -> new):
- test_unfreeze_refusals `test_UNF_1c_a_child_learns_nothing_of_the_records_and_cannot_push_uses_out`: old: after 12
  child refusals the use list holds exactly ONE `restart_child_refused` (round 1 kept the latest host-class refusal
  among the uses) -> new: the use list holds NONE, and learning-status `refused_callers` is 12. Reason: FIX-R2 P3
  (refused callers counted apart from the uses). Its other assertions (the genuine `process_check_failed` use is
  kept) are unchanged; the new boundary test at ten genuine uses is test_unfreeze_trust UNF-5c.
- test_unfreeze_refusals `RefusalHarness.stop_directly` (the direct-op helper, not an assertion): its payload gains
  `decide_by_ms` (now + 15 s), which the op now requires (FIX-R2 P2); the test's expectation ({'stopping': False}
  with a live child) is unchanged.
- test_unfreeze_restart `MARKERS` (the harness's cleared markers): ADDED `COCOLO_RUN_TAG` (FIX-R2 P4); nothing removed.
- test_unfreeze_refusals `test_UNF_5_refusals_are_recorded_and_shown_in_learning_status`: unchanged; `uses` stays 2
  because learning-status `uses` counts the genuine uses plus the refused callers.
- service_restart.REASONS `service_stop_unanswered` reworded (says the service never acts after the command's
  deadline); its existing 'did not answer' assertion still holds. New code `owner_state_unavailable` with its own
  refusal_steps EXACT step (RefusalWordsTests covers it).
- history op `service.stop_for_restart` request payload: {proof_digest} -> {proof_digest, decide_by_ms}; its reply
  shape (reply_shapes.py {'stopping'}) and the op-set pin are unchanged.
- Seven new FIX-R2 integration tests were written in test_unfreeze_refusals and moved, unchanged, to the new module
  test_unfreeze_trust (budget: refusals measured 65 s with them); their old catalogue names were removed by hand.
