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

## Round 2 (brief reviews/040-dcap1-fix-r2, before 0.8.87 installs): DCAP1-5..10
- Tests first: c4ab7bb4 (tests/test_dcap1_dispatch.py, new classes SettlementFailsClosedTests, PublicationGapTests,
  PublicationRetryTests, ClientCausePersistedTests, CauseCatalogueTests, StopCauseDeadlineTests, ResultHoldersTests,
  LateSubmissionTests, SettlementRestartTests; requirement IDs in tests/requirements/dcap1.json; catalogue regenerated
  twice byte-identical). Not run at commit time: a heavy run was on the machine (brief: no tests until the primary says).
- RED on c4ab7bb4 code (tests.test_dcap1_dispatch, 91 s): 11 failures + 1 error, every DCAP1-5..10 test (DCAP1-5
  snapshot, DCAP1-6 retired + refused-for-good publication, DCAP1-7 both, DCAP1-8 catalogue + client cause, DCAP1-9,
  DCAP1-10). Green already on the base (characterisation, as the brief asked): no release without journal proof, a
  surviving descendant, job unknown partway through publication, late submission, settlement cut + restart.
- GREEN with the code below: tests.test_dcap1_dispatch 25/25 OK (107 s).
- Regression so far (tools/run-tests.sh, one module at a time): test_lifetime_cap_guard 7 OK, test_service_ownership_audit
  34 OK, test_refusal_steps 15 OK, test_s14g_hold_queries 11 OK; after the 0.8.86 confirm review: publication_retry 9 OK
  9 s, run_driver_retries 34 OK 1 s, dispatch_client_runtime 5 OK 13 s, reply_shape_compatibility 3 OK, result_lifetime_b
  8 OK 21 s, holds_report 27 OK, health_hygiene 18 OK 5 s, host_slots 5 OK 19 s, host_slots_2 7 OK 32 s,
  s38_usage_recovery 46 OK, test_project_driver Codex-primary classes 56 OK 166 s and Claude classes 54 OK 144 s; root
  test_generate_test_metadata 8 OK, test_s1_launch_metadata 1 OK. parallel_tests --module
  codex:tests.test_dcap1_dispatch: failed_units [], metadata_errors [], requirement_failures [] (62 s).
  Not run here: the affected set (`parallel_tests.py --affected 9e3c1693`), for the primary before merge.
- New evidence (primary, 10:22, installed 0.8.85, reviews/040-a4t1-design-r2b-run-20261205-101955 in the control
  repo): a child ran about 2m45s, then dispatch_unavailable with no cause; status cleanup_confirmed, terminal_observed,
  stop_requested false; close refused history_orchestration_pending. Same signature as D1044/D1057: the job went
  `unknown` at its `running -> publishing` step after the child returned (a packet without a body, or a failed
  hand-over). On 0.8.87 with this round: a failed hand-over of a valid body is retried (DCAP1-7); a packet without a
  body is named in the reply, run status and learning-status (`detail`, e.g. worker_failed) and settled in service.
- Code (committed after the green run):
  - project_driver.py: DCAP1-5 a pool snapshot error holds the run and asks again (capped backoff), never "absent";
    DCAP1-6 settlement keys on `dispatch_cause` (set for `run_dispatch_failed` and for a publication given up at its
    deadline or refused for good, `publication_failed`; that run still fails `run_failed`, the D4 tests unchanged),
    such a run keeps answering dispatch status reads; DCAP1-8 `run.dispatch_cause` (a client's refusal cause, kept
    per attempt in `client_failure`, in the run view and in the service's last failure), a never-submitted failure
    names the earlier client cause as its detail; `dispatch_failure()` is (reason, cause, detail, ms).
  - prepared_dispatch.py: DCAP1-6 `failure()` reports a `retired` job (`dispatch_retired`); DCAP1-7 a valid result
    whose hand-over failed for a passing reason is handed over again (0.25 s doubling, max 5 s) until the run's
    hard deadline (`pending.deadline_ms`); dispatch refusals and `_HANDOVER_REFUSALS` end the job at once.
  - dispatch_api.py: DCAP1-8 `CAUSE_DETAILS` (fixed catalogue), `cause_detail` is membership only (regex removed).
  - client_runtime.py: DCAP1-8 `_report_client_cause` after any client-side refusal with a cause (not
    `dispatch_stopped`); `_run_driver` accepts the view's `client_failure`; learning-run-status adds `client_failure`;
    DCAP1-9 `_dispatch_stop_cause` passes `min(5, remaining)` into each run.describe.
  - history_service.py / history_api.py / cli.py / project_capacity_report.py: last_dispatch_failure gains `detail`
    and reason `dispatch_unavailable`; DCAP1-10 `run_slots.result_holders` {live, committed_unclosed, retiring} ->
    learning-status `project_service.result_holders`.
- Named follow-ups (not done in this unit):
  - FOLLOW-UP DCAP1-F1: run_unavailable (store writer crashed) held until the next service. A lane whose writer
    faulted fails its run `run_unavailable` and keeps every reservation; no store closure can be written without its
    writer, so only the next service's lost-run sweep settles it.
  - `worker_failed`'s deeper exception category (still not recorded; no exception text by design).
- Done elsewhere: tools/cocolo-review.sh now closes or collects after a refusal at any stage (primary, control repo).

## Split for the scenario budget (batch/0887, after the 0.8.87 affected run: test_dcap1_dispatch 110 s > 60 s)
- tests.test_dcap1_dispatch (round 1 integration + every unit class) 17 tests 29 s; tests.test_dcap1_dispatch_publication
  (PublicationGapTests, PublicationRetryTests, ClientCausePersistedTests, ResultHoldersTests) 6 tests 33 s;
  tests.test_dcap1_dispatch_recovery (LateSubmissionTests, SettlementRestartTests) 2 tests 46 s. Same tests and
  assertions (class bodies byte-identical; the new modules subclass `test_dcap1_dispatch.DcapHarness` through a module
  import, so no test runs twice). Registered (layers scenario, stages integration, timings); the 9 moved check IDs
  renamed in the catalogue (stale ones removed before regenerating, GEN-1 keeps committed checks), regenerated twice
  byte-identical; every DCAP1-1..10 still maps. root test_generate_test_metadata 8 OK, test_s1_launch_metadata 1 OK.

## Round 3, the last (branch fix/dcap1-r3 from batch/0887; review reviews/040-dcap1-review-run-20261205-134051)
- RED first (tests only, code of batch/0887): test_dcap1_dispatch 4 failures (DCAP1-12 forgotten worker, DCAP1-13
  x2, DCAP1-15 saved reply), test_dcap1_dispatch_r3 2 failures (DCAP1-11 combined fault, DCAP1-14 writer fault
  unnamed: `status_unreachable`/`transport_unavailable`). Green on the base already (coverage the review asked for):
  committed result kept when the job goes unknown partway; journal-mark cut then restart finishes once.
- Code: prepared_dispatch `_retry_handover` retries when its own pool read fails (DCAP1-11); project_driver
  settlement re-reads the dispatch job before using proof (DCAP1-13) and asks `CodexWorkerPool.holds` (new) to tell a
  forgotten worker from a read error (DCAP1-12); client_runtime names `service_writer_fault` (from the service's
  writer-fault record, O10 D13) for any refusal the service's stop explains, catalogue entry added (DCAP1-14);
  review_runner saves a refused reply's cause/detail as approved codes only (DCAP1-15). 0.8.87 runtime digest
  refreshed in place.
- DCAP1-F1 resolved as an explicit, bounded hold (DCAP1-14): the faulted service stops at once and the next
  command's service settles the run with the journal's proof; no manual restart (WriterFaultTests).
- GREEN, one module at a time: test_dcap1_dispatch 21 OK 32 s, _publication 6 OK 40 s, _recovery 2 OK 46 s, _r3 4 OK
  28 s (twice more 27 s); runtime_release 3, publication_retry 9, lifetime_cap_guard 7, review_runner 34,
  codex_worker 21, dispatch_client_runtime 5, prepared_dispatch 11, service_ownership_audit 34, project_driver
  HostRestart/StoredContextRestart/SharedPool 9 OK 40 s; root generate_test_metadata 8, s1_launch_metadata 1.
- Left as noted risks (not severity-rated by either result): `_dispatch_stopped` treats its own read failure as
  "not known" (the run waits, unreported); settlement futures and proof failures have no age cap (by design, safety);
  the late-submit race cannot interleave (driver and dispatch service share one owner thread), so it is tested in
  sequence; the surviving-descendant case uses the mocked tree state.
