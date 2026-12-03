# P8 owner-approved assertion changes (owner decision 670, 2026-12-03)

## C6: core change view off (decision 682; requirement: while the change view is off the core answers the fixed
"Changes are not available yet in this version." and never serves stored lists or diffs)
Core change: core_api.py `changes.list` -> `{"worktrees": "unknown", "reason": CHANGES_UNAVAILABLE}` always;
`changes.diff` -> (path still validated, invalid_params kept) `{"path", "diff": "unknown", "truncated": false, "reason"}` always.
Red first (b7deafd9 + core change, old tests): 5 failed (terminal x3 incl. 674 reason, round6, round5 money); green after edits.

| Test | Old | New |
|---|---|---|
| test_core_api_terminal ChangesTests.test_term2_changes_list_and_diff | stored files/commits listed; newest diff "+new" served | stored records ignored: list `unknown` + fixed reason; diff `unknown` + reason, "+new" absent |
| same file test_decision_674_a_repository_the_runner_would_not_read_shows_its_plain_reason | stored reason passed on; multi-line reason dropped | the core's fixed reason in both cases (stored reason not passed on) |
| same file test_term2_missing_is_unknown_not_found_and_big_diffs_are_cut | diff of unknown path `not_found`; 200000-byte stored diff served truncated <=65536 | any path answers `unknown`/reason (no not_found, no cut); big stored diff -> `unknown`, truncated False; invalid_params kept |
| test_core_api_round6 test_a_diff_before_the_retained_tail_is_unavailable | cut diffs record: `unavailable`; other path `not_found` | change view off: both answer `unknown` (a cut record changes nothing) |
| test_core_api_round5 test_a_diff_carries_no_money_either | stored diff served with money removed, `echo $1` kept | stored diff never served: `unknown`, no "12.50" anywhere in the answer |
| scripts/e2e_checks_core_records.py (e2e, not unittest) | diff startswith "@@ -1 +1 @@" | diff == "unknown" |
Unchanged and green: test_core_api_round4 read-surface matrix and round5 :485 read-surface (the answer still has key "diff").

## S39a/S39c operation pin (owner decision 670; requirement: the project service exposes the learning evaluation and routing reads)
test_b2_service_outcome AuthorityTests.OPERATIONS: OLD set ended `... 'history.learning_review_case', 'history.orchestration_report', ...`;
NEW adds `'history.learning_evaluation', 'history.learning_routing'` after learning_review_case (list only grows; red as B2-OUTCOME on b7deafd9).

C6 also: tests/lifetime_caps.json entry `core_api.py::changes_diff` (a 65536-byte per-call diff cut, test_term2_missing_..._cut) REMOVED:
the core no longer reads or serves any diff, so the site has no limit check (test_lifetime_cap_guard was red until removed).

## CR-1 readers (owner decision 670; proposal in docs/requirements/s47/assertions.md)
Requirement text of CR-1 (tests/requirements/s47.json) extended: the read-only readers that release nothing (machine_idle,
account_slot_health, account holds status = the account_capacity status) are bound to the boot record: a claim of an
earlier KNOWN boot is not counted as held/live by them. Code: active_run_capacity.boot_changed_sql + crashed_claim(boot=);
learning_store machine_idle/account_slot_health/account_holds_status. machine_idle keeps its conservative C1 rule (a slot claimed
in the last day always counts); the boot only ends counting past that day.
Existing assertions changed: NONE (the pinned query-plan/read-budget tests of those readers passed unchanged: 19 modules green).
New tests (red on the old readers, 3 failed -> green): test_cr1_reboot_clock test_CR_1_machine_idle_..., _account_slot_health_..., _the_account_holds_status_...
Unreadable boot (None) and unknown/absent boot keys keep the older clock inference (each test checks the None case).

## cand1 CAND1-CANCEL-1 (owner decision 670; proposal in docs/requirements/cand1/assertions.md of the cand1 worktree)
Requirement (tests/requirements/cand1.json): a cancel whose cleanup is confirmed frees its project slot at once, not after the 120 s
publication hold. Code: client_runtime.dispatch_codex_client sends the existing `run.recorded` hint after reading a `cancelled`
terminal state; project_driver acts on it only at the release step (capacity released = cleanup confirmed), which an UNCONFIRMED
cancel never reaches (S37h2 stubborn/pool tests green unchanged: decisions 714/716/718). A run with a result keeps its hold (terminal
is not 'cancelled').
Red -> green: tests/test_cand1_cancel_release.py (new; red on b7deafd9 code: "the new submission was refused for 40 s", green 11 s).
Existing assertions changed (test_project_driver.py, four variants of the cancel test: ProjectDriverTests/ClaudePrimaryDriverTests
`test_a_running_child_reports_live_status_and_stops_on_cancellation`, ClaudeChildDriverTests/ClaudePrimaryClaudeChildTests
`test_a_running_claude_child_reports_live_status_and_stops_on_cancellation`):
- OLD (after the cancelled dispatch): `learning-run-status` exits 0 with stop_requested True and stop_reason 'cancel_requested';
  repeated `learning-cancel-run` stop_reason 'cancel_requested' (Codex-child body); Claude-child body: status stop_reason 'cancel_requested'.
- NEW: the status and the repeated cancel answer the plain released reply (exit 2, ready False, error 'run control refused'), polled up to
  20 s through new helper `released_reply` because the driver retires the run on its next step.
- UNCHANGED: the repeated dispatch of the same handle starts no second child (`len(self.executions()) == 1`) and replays or is refused.
Reason: the confirmed-cancel run is retired at once, so the live view no longer exists.
Not done (finding in the proposal, still open): a cancelled run's recorded result keeps its result-space bytes, so a new run beside two
running ones can still get result_capacity_busy after the slot is freed.

C6 also: tests/s15-cap-shape-updates.json (the approved old -> new fixture read by test_health_holds
test_unrelated_lifetime_caps_bytes_are_preserved) gains `core_api.py::changes_diff`: old = its 95ebe3a5 entry (a 65536-byte per-call
diff cut), new = null (site removed: the core serves no diff while the change view is off). The test's own code is unchanged.

## result_capacity_busy wording (owner decision 670; proposal ANALYSIS-0.4.0-result-space-after-cancel.md 'Wording gap')
PROOF first that closing frees written bytes in the cancelled-run state: new test_result_lifetime
`test_RC_1_wording_proof_closing_the_orchestration_frees_a_cancelled_runs_written_result` (a real cancelled run, its cancelled report recorded
-> result `committed` (written); learning-close-orchestration -> result `expired`; green). Code reading agrees: expire_results selects a
committed row of a closed (not interrupted_unattended) orchestration (`owned` clause + _custody_ended_by_close). So the "close" wording is used.
New text (same reason code, no logic change): refusal_steps `result_capacity_busy`, cli.py dispatch error, docs/troubleshooting.md section,
CHANGELOG 0.4.0 line. New tests, red -> green: test_refusal_steps `test_RC_1_busy_step_says_running_children_reserve_room_and_closing_helps`,
test_result_lifetime `test_RC_1_busy_error_says_running_children_reserve_room_and_closing_helps`.
Existing assertions changed: NONE. The old pins still hold because the new text keeps their words: test_refusal_steps
`('result_capacity_busy', 'running')` (step contains 'running'), test_result_lifetime `assertIn('running', error)` / `assertNotIn('full', error)`.
The docs sentence "Closing orchestrations does not help here." is removed (it was untested and is now false for kept written results).

## Review round 1 fix 1 (CR-1, HIGH): a released claim keeps its boot key
_note_boot_locked no longer deletes the boot key of a claim it releases, and _release_slot_locked no longer forgets it; a key goes only when
its active_run_capacity row is gone (handle reuse still replaces it at claim). New test (red -> green):
test_CR_1_a_slot_released_for_a_boot_change_never_counts_again_in_machine_idle (release then read, then a second reconcile = restart).
No existing assertion changed.

## Review round 1 fixes 2 and 3 (S35 HIGH + MED)
health_spiral.SpiralCheck.run: a missing runner-records folder gives empty local evidence and continues; invalid local evidence keeps
`spiral_input_invalid` AND still runs the ledger check. _ledger_runs: eligibility (terminal>=2, pending=0 / stalled cutoff) applied in SQL
before LIMIT 16; stable cursors ((time, id) after) with wraparound for stalled runs and unclosed orchestrations; findings of earlier pages kept
(<=64 each) and rechecked by id each pass. New tests (red -> green): test_R2_H3_missing_or_invalid_local_records_do_not_hide_the_ledger_evidence,
test_R2_H3_more_than_one_page_of_orchestrations_and_stalled_runs_are_all_reported (17th orchestration, 20 stalled runs, a fixed one drops).
lifetime_caps.json: `health_spiral.py::read` (4 read_only checks) REPLACED by `_ledger_runs` (2), `stalled_page` (1), `unclosed_page` (1) with ends + test
(the guard's sites moved with the code). No existing test assertion changed. [CORRECTED in round 2: the kept bound is enforced at 64 per kind (16 page + 48 kept) and what exceeds it is counted and stated, never dropped silently; see below.]

## Review round 1 fix 4 (wording, MED) and 5 (records, LOW)
Fix 4: results of orchestrations closed as `interrupted_unattended` stay readable until retention and that orchestration cannot be closed again
(project_history._unattended_close; C1/C2 in test_deadlines_retention test the two cases separately, with mocked closed_for; the real mixed-state test is added in round 2).
The busy text now says "close still-open finished orchestrations ... unattended closes wait for retention" (refusal_steps.py, cli.py,
docs/troubleshooting.md). My own two new wording tests were updated to the new phrases (red first); no pre-existing assertion changed.
Fix 5: s35/assertions.md, s35/STATUS.md and s38/STATUS.md now say the changes are applied under decision 670, the old notes are marked
historical, and C4 is resolved.

## Round 2 fixes 1-3 (confirm review: 3 MED)
1+2 (S35): the monitor keeps 16 findings per check, so _ledger_runs now shows a ROTATING window of 10 details per pass plus one
`run_findings_more` finding stating the total outstanding ("N need attention in all"; counted in SQL, so exact beyond the kept bound). The kept
findings are bounded for real: 16 page + 48 kept = 64 per kind, never 80; ids beyond are not retained but are counted and reach their turn through
the wrapping cursors. Tests (red -> green): test_R2_H3_findings_beyond_the_monitors_cut_rotate_into_view_with_the_outstanding_count (20 findings, 6 passes
through the monitor's own cut), test_R2_H3_more_than_the_kept_bound_is_reported_as_a_total_and_still_rotates_into_view (96 > 80, 40 passes).
My own round-1 test test_R2_H3_more_than_one_page_... now looks over several passes instead of one (details rotate). lifetime_caps: `_ledger_runs` 3 checks,
`read` re-listed (count, ends, test). No pre-existing assertion changed.
3 (CR-1): _note_boot_locked now reads only UNRELEASED claimed rows joined to their own boot key by the key's primary-key range; released claims keep
their key for the readers, and the keys of a project are deleted with its released capacity rows (new _forget_project_capacity_locked, used by the
project deletion path; the delete trigger removes the rest in the same transaction). Tests (red -> green): test_CR_1_reconciliation_work_does_not_scale_with_released_claims
(statement count equal with 0 and 8 released claims: was 13 vs 21), test_CR_1_a_deleted_projects_boot_keys_go_with_its_capacity_rows. Release-then-read test still green.

Round 2 item 4 (real mixed-state test): NOT DELIVERED. I built it end to end (real service, real capacity pressure by a small real ResultCapacity,
real orchestration owner) and it could not be completed because the real service never ends such an orchestration unattended while it holds a
written result: B6-2 (test_B6_2_a_recorded_result_whose_reservation_is_still_held_blocks_the_unattended_close_not_the_primarys) shows the
unattended close is blocked until the result's reservation hold is released, so in the shipped flow an unattended-closed orchestration with a
live written result is reachable only through the C2 test hook (test_deadlines_retention `unattended()`), not by waiting (the service never closed it
in 60 s even with a 3 s idle time and 0.5 s back-off). The earlier claim "the mixed state is covered by C1/C2" is therefore corrected: C1 (normal
close expires) and C2 (hooked unattended close keeps to retention) are separate single-result tests with a mocked closed_for; the wording
qualification rests on them and on project_history._unattended_close, and a real two-result store test needs a two-run store fixture that does not
exist. Needs a primary decision (build that fixture, or accept C1/C2).

## Full run 1 fixes (0.8.78)
1 S14G: machine_idle's boot clause is now one literal SQL statement (`:boot IS NOT NULL AND ...`, boot passed as NULL when unreadable), so the S14G audit can extract and plan it;
the query-plan pin docs/requirements/s14g/plans.json replaces the old machine_idle entry with the new one (plan: SCAN a by primary key, run_holds and boot_key SEARCH by index/covering index). Audit not weakened.
2 test_event_retention (time bomb, TEST-DATA fix, no assertion change): the sanitized-backup expiry was `start(2026-10-01)+60 d`, now in the past, and the product checks the wall clock; it is now `now+60 d`. Every assertion
(including the fixed 2026-10-01 summary day) is unchanged. Other fixed 2026 dates in tests, NOT fixed (not failing): test_cli_billing_runtime(3), test_container_machine(1), test_gate_policy(5), test_refusal_steps(1), test_run_network(2), test_s15_session_caps(1), test_s32_runner(1), test_session_guard(4), test_verified_bytecode(1), scripts/e2e_support.py(1), tests/test_setup_wizard_steps (datetime 2026-11-19); check these for wall-clock comparisons.
3 previous-releases.json gains the 0.8.77 record (source 9451a734, bundle eb34209d... = same bundle, compiled with packaging.compile_bundle from cocolo-batch24/packages/claude-agents); packaging.py pin comment, test_previous_release_catalogue counts 37 -> 38 (two assertions; version bookkeeping).
runtime-releases 0.8.78 digest refreshed to e7d28560... (the learning_store change; 0.8.78 was never installed).

## Full run 2 fix (primary, 2026-12-03): test_s33d_terminal_release harness
- Root cause: a full run launched from a background job (`nohup ... &`) gives every child SIGINT=SIG_IGN; the plain-entry
  child then ignores the test's SIGINT and `communicate(timeout=3)` expires. Red: background launch FAILED (errors=1);
  green after. The owner's terminal never starts cocolo with SIGINT ignored.
- Change: the test's child snippet resets SIGINT to Python's default handler first. No assertion changed.
