# S40 M6 CoCoLo standard: C1 spec + C2 schemas (status)

- Branch feat/s40-cocolo-standard, worktree cocolo-s40. Author: Claude Opus 5.5 high.
- Round 1 (458500c0): spec, four schemas, STD-1..24. Codex spec review: NOT-READY (1 HIGH, 9 MED).
- Round 2 (decision 737): every finding addressed; where each is closed: docs/standard/REVIEW-r1-RESPONSE.md.
  STD-1..STD-32 (new STD-25 usage recovery, 26 consumer inputs, 27 lifecycle, 28 status/cancel relay,
  29 recording and QA, 30 label binding, 31 capacity release, 32 money/secrets/transcripts).
  New schema `consumer-lifecycle.schema.json`; the host contract is the shipped consumer lifecycle
  local-routing uses; `project.status`/`project.cancel` are CoCoLo's own host wire.
- Product change: `contracts.validate_result` refuses non-integer usage counts (schema is right).
- Tests: packages/codex-agents/tests/test_s40_standard.py (39 tests, ~6 s). Red first round 2:
  red-r2.txt (raw file, kept privately by the owner) (14 failures, 15 errors) -> green.
- Generator: `python3 -B scripts/cocolo_standard.py --check` also reports drift (unclassified constants,
  field inventories, lifecycle commands).
- No existing assertion changed (assertions.md).
- Note: tests.test_bridge BridgeLifecycleTests.test_schema_valid_child_axes_always_leave_a_committable_result fails 2 sub-tests (usage_exhausted, 'result' != 'invalid_result') at 458500c0 too, with or without the contracts change: pre-existing, not S40.

## Round 3 (decision 739; answers reviews/040-s40/RESULT-spec-review2.md, NOT-READY)
- HIGH stored-result compatibility: new writes strict, stored reads accept a legacy fractional usage count
  (STD-33; S section 4). `contracts.validate_result(..., stored=False)` and
  `result_contracts.checked_result_body(..., stored=False)`; `stored=True` only on retained bytes.
- Every caller of validate_result / checked_result_body (grep of native-package, round 3):
  - STORED reads (now `stored=True`):
    - project_driver.py RunDriver._read_worker_result (checked_result_body)
    - project_operational_qa.py operational_qa_inputs (checked_result_body)
    - project_qa_commit.py commit_operational_qa -> learning_engine.build_operational_qa_records(stored_results=True)
    - project_history.py _admit_host_result (checked_result_body on read_result bytes, then
      learning_engine.build_host_result_records(stored_result=True) -> build_outcome(stored_result=True))
    - project_open_scope.py original_open_scope (checked_result_body)
    - codex_preparation.py _worker_input (checked_result_body)
  - NEW writes / admissions (strict default, unchanged): bridge.py _unrecordable (child result fence);
    cli.py validate-result; client_check.py client check; project_history.py publish_result and commit_result
    (the body being written); learning_store.py commit_host_result (CLI host admission, -> build_host_result_records);
    learning_store.py commit_operational_qa / prepare_verified_evaluation_outcome (caller-supplied results ->
    build_operational_qa_records / build_verified_qa_records); learning_engine.build_outcome default.
  - Not result validators: history_api._validate_result, control_api._validate_result (reply shapes).
  - Backup, restore, migration and import: no module calls validate_result or checked_result_body (grep);
    they copy result files and records byte for byte, so nothing there re-validates usage.
  - Edge noted: a prepared commit_result retried after an upgrade re-supplies its body as a write, so it is
    strict; the bridge relaunch rule ("never relaunch") makes this a crash-window case only.
- MED generator drift: scripts/cocolo_standard.py `_core_drift` runs CoreService._initialize, the schema.get
  handler and CoreService._public_event and compares their keys with initialize_result, schema_get_result
  (+ method entries) and event. STD-24 narrowed to name exactly the objects --check compares.
- LOW: SC-03, SC-09, SC-14 labelled partial analogues in CONFORMANCE-PLAN.md (what each omits).
- Tests: StoredLegacyUsageTests (6) + 2 Round2DriftTests; red evidence red-r3.txt (raw file, kept privately by the owner).
- Response table: docs/standard/REVIEW-r2-RESPONSE.md.
- NEXT: Codex spec re-review (round 3); then C3 (Codex) from docs/standard/CONFORMANCE-PLAN.md under L20.1.
- Round 3 module runs (seconds): test_s40_standard 12, test_contracts 3, test_result_diagnostics 0,
  test_project_operational_qa 12, test_project_qa_commit 22, test_project_qa_check_receipts 14,
  test_codex_preparation 8, test_codex_verifier_preparation 2, test_account_original_open 21,
  test_project_open_scope 10, test_project_worker_result 8, test_project_host_result 14, test_project_results 1,
  test_learning_engine 4, test_learning_store 20, test_codex_worker 9, test_dispatch_delivery_cli 1,
  test_review_verdict_required 0, test_b4t_takeover_store 10, test_deadlines_retention 9, test_publication_replay 1,
  test_retirement_sweep 3, test_result_leases 2, test_result_read_api 2, test_reply_shape_compatibility 0,
  test_review_binding 1, test_account_terminal_delivery 9, test_b2_service_outcome_paths 5, test_run_provenance 9,
  test_rsd_runtime_close 2, test_s15_owner_caps 14, test_s39b_project_lifecycle 11, test_rsf_s6_classify 6: all OK.
- Pre-existing, not S40: tests.test_b2_service_outcome AuthorityTests.test_operation_set_unchanged fails at
  bdfd09c4 too (history.learning_evaluation / history.learning_routing not in its op-set pin); untouched here.
- test_project_driver alone, last: 316 s, OK.

## Raw evidence removed (decision 1017)

22 raw evidence file(s) were kept in this folder (2026-11-29 to 2026-12-04): c3-GREEN.log, c3-RED.log, c3-detail-RED.log, c3-e2e-RED.log, c3-family-RED.log, c3-faults.log, c3-l20.log, c3-late-RED.log, c3-r1-GREEN.log, c3-r1-RED.log, c3-r1-lenient-baseline-RED.log, c3-r1-matrix-1.log, c3-r1-matrix-2.log, c3-r1-suite.log, c3-r1-wire-equivalence.log, c3-r2-matrix.log, c3-recording-GREEN.log, c3-seeded-stop_flag.log, c3-suite.log, red-r2.txt, red-r3.txt, red.txt. They held raw test output (red and green runs), timings and affected-test selections for this unit; the results they showed are stated in this unit's other documents. The raw logs are kept privately by the owner and are no longer in the public repository.
