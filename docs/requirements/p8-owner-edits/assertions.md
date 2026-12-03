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
