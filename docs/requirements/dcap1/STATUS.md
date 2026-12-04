# D-CAP-1: status

Builder: code-writing exception. Worktree ~/Code/temp/cocolo-dcap1, branch fix/dcap1-dispatch, base batch/0887 9e3c1693.
Requirements: REQUIREMENTS.md; analysis: ANALYSIS.md; assertion changes: assertions.md.

## State
- 1. ANALYSIS.md and REQUIREMENTS.md written (3e02408f).
- 2. Tests first: packages/codex-agents/tests/test_dcap1_dispatch.py (registered: test-layers scenario, test-stages
  integration, test-timings, tests/requirements/dcap1.json, catalogue regenerated twice byte-identical).
  RED on the base (3e02408f code): 6 tests, 5 failures + 1 error, 70 s. The injected fault (the child's result
  preparation raising) reproduces tonight's reply exactly: `dispatch_unavailable`, no cause. A probe of the same
  sequence without the cause checks (not committed) showed the base state of D1052: account slots 2, results in flight
  2, close refused history_orchestration_pending, third review refused result_capacity_busy.
- 3. Code (this commit), all under packages/codex-agents/native-package/.codex/orchestration/:
  - dispatch_api.py: DISPATCH_CAUSES, `cause_detail` (fixed identifiers only), DispatchError(cause, detail); every
    `dispatch_unavailable` raise site of DispatchClient names its cause.
  - prepared_dispatch.py: a job that goes `unknown` keeps `cause` (the worker's error code, else the step's code, else
    dispatch_step_failed); `failure()`, `submitted()` for the driver.
  - project_driver.py: `ready` run whose job ended (or never submitted within PREPARE_WAIT_SECONDS) fails
    `run_dispatch_failed` (new REASON_CODE, also a client START_REASON) with its cause in the view's message; status reads
    of its job keep answering (`unknown`), submits never; `_settle_dispatch_failed` settles it in this service with the
    lost-run steps (`_settle_entry`: journal process proof, account settle_lost_run, store closure), retried with
    backoff (max 10 s), never without proof; `dispatch_failure()` for status.
  - client_runtime.py: causes for service/prepare/submit/status/interrupt; after `dispatch_stopped` the driver is asked
    (run.describe, <= 5 s) for the job's cause; learning-run-status adds `run_failure`.
  - cli.py: dispatch reply adds cause/detail (`unclassified` if none); learning-review reply adds them; learning-status
    `project_service.last_dispatch_failure` + one summary sentence.
  - review_runner.py: ReviewError carries the refused step's cause/detail (fixed identifiers only).
  - history_service.py / history_api.py / service_host.py: capacity report `run_slots.last_dispatch_failure`.
  - The dispatch reply waits (at most 30 s; 5 s if the driver names no cause) until the driver says the run is settled
    (view message suffix "; its reservations are released"), so the caller's close-after-refusal succeeds at once.
- GREEN: tests.test_dcap1_dispatch 8/8 (28 s, three runs in a row 8/8), incl. two review-runner unit tests.
  parallel_tests --module codex:tests.test_dcap1_dispatch: failed_units [], metadata_errors [], requirement_failures
  [], DCAP1-1..4 demonstrated. Catalogue regenerated twice byte-identical. ruff clean.
- Regression (named modules, tools/run-tests.sh, one group at a time): 154 tests OK 86 s (dispatch_wait,
  prepared_dispatch, dispatch_client_runtime, dispatch_delivery_cli, refusal_steps, reply_shape_compatibility,
  review_runner, review_runner_provenance, service_protocol, cli_status_client_boundary, trial_run_driver_bugs,
  crashed_driver_unit); 234 tests OK 80 s (s37h2_pool_busy, run_driver_retries, codex_worker, learning_contracts,
  result_diagnostics, s40_standard, project_start_more, history_service_upgrade, open_request_lifetime,
  health_resources); 113 tests OK 131 s (host_slots, host_slots_2, cli_open_client_runtime, publication_retry,
  publication_replay_driver, s38_usage_recovery, health_resources_open, account_original_open).
  303 tests OK 136 s (b2_service_outcome, b2_service_outcome_hosts, lost_run_settlement a/b/c, crashed_settlement,
  crashed_settlement_socket, s26_container_dispatch, s33c_core_reads, health_hygiene, holds_report,
  account_settlement_driver, audit_a4d_driver, s35_health_spiral, b7b_recovery).
- tests.test_project_driver in two class chunks (whole module, the brief's 5-min cap): Codex-primary classes 56 OK
  162 s; Claude classes 54 OK 140 s.
- root: test_e2e_recovery, test_e2e_run_control, test_s53g_enforce, test_generate_test_metadata 123 tests 12 s with
  3 subtest failures in test_s53g_enforce FailClosedTests (signal deadline timing under load, module unrelated to this
  unit: no dispatch code); test_s53g_enforce alone twice: 40 OK, 40 OK.
- Not run here: the whole affected set (`parallel_tests.py --affected 9e3c1693`): for the primary before merge.

## Open points for the primary / owner
- DCAP1-3 for TODAY's stuck runs: the two runs held by the live 0.8.85 service can only be settled by code running in
  that service, so D1052 (restart) or the 0.8.87 install is still needed once. From 0.8.87 on, such a run is settled
  by its own service within seconds of its dispatch ending (with the journal's process proof).
- The exact exception inside the child path of tonight's runs is unknown (nothing recorded it). The next one will be
  named in the reply (`cause: dispatch_stopped`, `detail: worker_failed|worker_input_invalid|...`), in run status and
  learning-status; `codex_worker._execute` still keeps no deeper reason (by design: no exception text).
- tools/cocolo-review.sh's close-after-refusal now succeeds right after a `dispatch_stopped` refusal (the reply waits
  for the settlement, at most 30 s).
- Follow-up (primary, done): history_orchestration_pending's next step now says the same service settles the run once
  its launch journal proves no child is left, so retry the close shortly; an older service's run waits for its next
  start. It does not say "restart": the existing L8.3 assertion (test_refusal_steps) forbids that word, and H1b-2
  caps the step at 240 characters; both unchanged. Test first: PendingCloseStepTests red (48ddcff7) -> green.
  Runs: test_refusal_steps + test_dcap1_dispatch + test_trial_run_driver_bugs + test_reply_shape_compatibility 47 OK
  86 s; root test_e2e_recovery 39 OK. test_s37_r8b_close_after_update errored twice (R8b_10, ledger writer lock) only
  when run in one process with other modules; alone 111 OK three times, with and without this change.
- Affected-run follow-up (primary, 2026-12-05): (1) test_service_ownership_audit: the real runtime passed the audit's
  MAX_AST_NODES (1,001,529 > 1,000,000) so the full report was audit_source_limit; the ceiling is doubled to 2,000,000
  in scripts/audit_service_ownership.py (as MAX_MODULES/MAX_CALLS were; test unchanged). (2) test_lifetime_cap_guard:
  `client_runtime.py::_dispatch_stop_cause` and `project_driver.py::_dispatch_stopped` are time bounds (30 s/5 s wait;
  PREPARE_WAIT_SECONDS since ready): listed in tests/lifetime_caps.json as kind `time` with past-the-limit tests
  (TimeLimitTests in test_dcap1_dispatch, fake clocks at limit-epsilon and at the limit). Guard unchanged.
  S15-O0C-GUARD (the guard's requirement) clears with (2). Runs: ownership_audit + lifetime_cap_guard + dcap1_dispatch
  52 OK 34 s; root test_generate_test_metadata + test_s1_launch_metadata 9 OK; parallel_tests --module on the three:
  failed_units [], metadata_errors [], requirement_failures [], S15-O0C-GUARD demonstrated; catalogue twice identical.
