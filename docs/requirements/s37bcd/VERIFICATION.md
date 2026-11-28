# Vocabulary and primary verification

All runs used the named Python and COCOLO_SKIP_REAL_PODMAN=1. No full-suite run, provider service, real Podman or network access was requested.
The CLI-only route_stale code never enters account/history/dispatch wire reason sets or stored claim receipts. Existing validated vocabularies remain intact.

41 distinct named modules completed green (720 tests; 204.623 summed module seconds, counting each successful module once).
Timing/run details, failures and interruption are recorded in verification.json. Green record-copy modules were in a run whose global metadata had two newly added checks awaiting regeneration; final registration is independently green with metadata_errors: [].

| Module | Verification |
|---|---|
| `codex:tests.test_account_api` | PRIMARY: socket/native/integration dependency; not completed here |
| `codex:tests.test_account_billing_jobs` | PRIMARY: socket/native/integration dependency; not completed here |
| `codex:tests.test_account_claim_jobs` | PRIMARY: socket/native/integration dependency; not completed here |
| `codex:tests.test_account_host` | PRIMARY: socket/native/integration dependency; not completed here |
| `codex:tests.test_account_lane_restart` | PRIMARY: socket/native/integration dependency; not completed here |
| `codex:tests.test_account_observation_failure` | PASS: 12 tests, 4.871 s |
| `codex:tests.test_account_observation_jobs` | PRIMARY: socket/native/integration dependency; not completed here |
| `codex:tests.test_account_settlement_wire` | PASS: 6 tests, 0.613 s |
| `codex:tests.test_admission_inputs` | PASS: 26 tests, 2.493 s |
| `codex:tests.test_b2_service_outcome` | PRIMARY: socket/native/integration dependency; not completed here |
| `codex:tests.test_b2_service_outcome_hosts` | PASS: 20 tests, 10.598 s |
| `codex:tests.test_b2_service_outcome_paths` | PRIMARY: socket/native/integration dependency; not completed here |
| `codex:tests.test_b2_service_outcome_round2` | PASS: 45 tests, 33.433 s |
| `codex:tests.test_b4t_takeover_owner` | PASS: 66 tests, 2.700 s |
| `codex:tests.test_b7b_recovery` | PASS: 13 tests, 0.733 s |
| `codex:tests.test_batch2_b4s_integration` | PASS: 4 tests, 0.578 s |
| `codex:tests.test_billing_probe_api` | PASS: 9 tests, 0.232 s |
| `codex:tests.test_billing_probe_worker` | PRIMARY: attempted, failures=11, 12.433 s |
| `codex:tests.test_bridge` | PRIMARY: socket/native/integration dependency; not completed here |
| `codex:tests.test_capacity_status_api` | PRIMARY: socket/native/integration dependency; not completed here |
| `codex:tests.test_cli_observation_runtime` | PRIMARY: socket/native/integration dependency; not completed here |
| `codex:tests.test_codex_worker` | PRIMARY: attempted, failures=10, errors=1, 10.390 s |
| `codex:tests.test_container_stop` | PRIMARY: socket/native/integration dependency; not completed here |
| `codex:tests.test_contracts` | PASS: 51 tests, 3.482 s |
| `codex:tests.test_crashed_account` | PASS: 5 tests, 3.626 s |
| `codex:tests.test_diagnostic_delivery` | PRIMARY: attempted, errors=1, 1.004 s |
| `codex:tests.test_dispatch_delivery_cli` | PASS: 5 tests, 0.528 s |
| `codex:tests.test_e1a_evidence` | PRIMARY: socket/native/integration dependency; not completed here |
| `codex:tests.test_e2a_wake_wire` | PRIMARY: socket/native/integration dependency; not completed here |
| `codex:tests.test_health_contention` | PRIMARY: socket/native/integration dependency; not completed here |
| `codex:tests.test_health_resources` | PASS: 25 tests, 0.675 s |
| `codex:tests.test_history_api` | PRIMARY: socket/native/integration dependency; not completed here |
| `codex:tests.test_history_service_upgrade` | PRIMARY: socket/native/integration dependency; not completed here |
| `codex:tests.test_holds_report` | PASS: 27 tests, 1.255 s |
| `codex:tests.test_learning_cli_host` | PRIMARY: socket/native/integration dependency; not completed here |
| `codex:tests.test_learning_cli_records` | PRIMARY: socket/native/integration dependency; not completed here |
| `codex:tests.test_learning_contracts` | PASS: 18 tests, 0.178 s |
| `codex:tests.test_learning_engine` | PRIMARY: socket/native/integration dependency; not completed here |
| `codex:tests.test_learning_migration` | PRIMARY: attempted, failures=1, 5.811 s |
| `codex:tests.test_learning_store` | PRIMARY: socket/native/integration dependency; not completed here |
| `codex:tests.test_ledger_busy_answers` | PRIMARY: socket/native/integration dependency; not completed here |
| `codex:tests.test_ledger_lock_limits` | PRIMARY: socket/native/integration dependency; not completed here |
| `codex:tests.test_ledger_owner_wiring` | PRIMARY: socket/native/integration dependency; not completed here |
| `codex:tests.test_memory_holds` | PASS: 23 tests, 1.047 s |
| `codex:tests.test_open_request_lifetime` | PRIMARY: socket/native/integration dependency; not completed here |
| `codex:tests.test_open_withdrawal` | PRIMARY: socket/native/integration dependency; not completed here |
| `codex:tests.test_prepared_dispatch` | PASS: 11 tests, 2.372 s |
| `codex:tests.test_project_orchestration` | PRIMARY: socket/native/integration dependency; not completed here |
| `codex:tests.test_project_request_queue` | PRIMARY: socket/native/integration dependency; not completed here |
| `codex:tests.test_project_service` | PRIMARY: socket/native/integration dependency; not completed here |
| `codex:tests.test_project_start_more` | PRIMARY: socket/native/integration dependency; not completed here |
| `codex:tests.test_rate_limit_contracts` | PASS: 7 tests, 0.162 s |
| `codex:tests.test_refusal_steps` | PASS: 14 tests, 0.577 s |
| `codex:tests.test_reply_shape_compatibility` | PASS: 3 tests, 0.167 s |
| `codex:tests.test_reply_shape_live` | PRIMARY: socket/native/integration dependency; not completed here |
| `codex:tests.test_result_diagnostics` | PASS: 30 tests, 0.523 s |
| `codex:tests.test_route_exhausted_open` | PRIMARY: socket/native/integration dependency; not completed here |
| `codex:tests.test_route_live_root` | PRIMARY: socket/native/integration dependency; not completed here |
| `codex:tests.test_rsf_s1_ingress` | PASS: 11 tests, 1.072 s |
| `codex:tests.test_rsf_s1_ingress_socket` | PRIMARY: socket/native/integration dependency; not completed here |
| `codex:tests.test_rsf_s4_slots` | PRIMARY: socket/native/integration dependency; not completed here |
| `codex:tests.test_rsf_s6_classify` | PASS: 11 tests, 7.015 s |
| `codex:tests.test_run_retention_integration` | PRIMARY: socket/native/integration dependency; not completed here |
| `codex:tests.test_s15_owner_caps` | PRIMARY: socket/native/integration dependency; not completed here |
| `codex:tests.test_s37bcd` | PASS: 12 tests, 3.218 s |
| `codex:tests.test_s7_owner_load` | PRIMARY: socket/native/integration dependency; not completed here |
| `codex:tests.test_service_protocol` | PASS: 12 tests, 0.110 s |
| `codex:tests.test_signature_inputs` | PRIMARY: attempted, failures=2, 35.920 s |
| `codex:tests.test_signature_job_intake` | PASS: 19 tests, 1.997 s |
| `codex:tests.test_trial_run_driver_bugs` | PRIMARY: socket/native/integration dependency; not completed here |
| `codex:tests.test_upgrade_handover` | PRIMARY: socket/native/integration dependency; not completed here |
| `codex:tests.test_usage_recheck` | PASS: 17 tests, 1.511 s |

## Primary commands

Use a short temporary directory and the same Python outside this socket sandbox. The complete named-module remainder is primary-modules.txt (including socket modules and native-process checks).
```sh
mkdir -p /tmp/s37bcd-primary
COCOLO_SKIP_REAL_PODMAN=1 TMPDIR=/tmp/s37bcd-primary ~/Code/temp/cocolo-tfvenv/bin/python -B scripts/parallel_tests.py --module codex:tests.test_upgrade_handover --module codex:tests.test_learning_migration --module codex:tests.test_reply_shape_live --jobs 1
```

Do not combine the entire remainder into one >5-minute builder run. The primary also runs the normal affected/full-suite and platform gates per plan.

Socket modules include upgrade_handover, learning_migration, learning_store, reply_shape_live, account_api, account_host, history_api, project_service, history_service_upgrade, e2a_wake_wire, rsf_s1_ingress_socket and service/driver integration modules in the remainder list.

Native limitations: codex_worker reports process_tracking_unavailable; billing_probe_worker restriction/cleanup checks fail; signature_inputs has only two deferred-worker timeout/drain failures after the stable rerun (44 tests; the two failures are the deferred-worker test and its teardown). diagnostic_delivery cannot obtain result_validation_reason_code from its worker report. These require primary reruns; no assertion was relaxed and no baseline pass is claimed.
The expanded native claim-job batch was interrupted at 212.508 s, with no completed worker result. The runner finally block reaped its owned worker groups. No test pass is left running.
An earlier supplemental run read CLI source while it was being edited and had invalid integrity fixtures. The stable admission_inputs rerun passes (26 tests); the stable signature_inputs rerun has no integrity errors.
MigrationCliTests failures are recorded exactly in failures/core-*.txt; socket-dependent orchestration access must be rechecked by the primary.
