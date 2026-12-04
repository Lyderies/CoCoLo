# Fix round 1 named modules and results

All runs used Python 3.14.7 from `~/Code/temp/cocolo-tfvenv`, `-B`, `COCOLO_SKIP_REAL_PODMAN=1`, and named modules only. Socket selections used short TMPDIR `/tmp/s39a-fix1`; no full suite. Times sum unittest worker seconds for fragmented modules.

53 distinct named modules ran; 40 passed. Every final runner selection reports `metadata_errors: []` and no budget failures. New regressions: 7/7 PASS in 2.719 s (`fix-round1-new-tests-green.txt`).

| Module | Seconds | Result |
|---|---:|---|
| `test_generate_test_metadata` | 7.445 | PASS |
| `tests.test_account_observation_backup` | 0.544 | PASS |
| `tests.test_account_store_recovery` | 3.715 | PASS |
| `tests.test_b2_service_outcome` | 20.672 | Expected owner op-set pin ONLY (54/55 pass) |
| `tests.test_backup_installed_project` | 0.644 | PASS |
| `tests.test_backup_reply_private` | 5.574 | PASS |
| `tests.test_cli_ledger_boundary` | 0.079 | PASS |
| `tests.test_evaluation` | 0.016 | PASS |
| `tests.test_history_api` | 1.567 | Primary native rerun: sandbox socket/process/operational-check boundary |
| `tests.test_history_service_upgrade` | 0.587 | PASS |
| `tests.test_large_project_backups` | 27.409 | PASS |
| `tests.test_learning_chunk_membership` | 0.263 | PASS |
| `tests.test_learning_chunk_upgrade` | 0.132 | PASS |
| `tests.test_learning_cli` | 17.948 | Primary native rerun: sandbox socket/process/operational-check boundary |
| `tests.test_learning_cli_keys_upgrade` | 15.221 | Primary native rerun: sandbox socket/process/operational-check boundary |
| `tests.test_learning_cli_records` | 23.658 | Primary native rerun: sandbox socket/process/operational-check boundary |
| `tests.test_learning_contracts` | 0.006 | PASS |
| `tests.test_learning_cycle_core` | 4.568 | PASS |
| `tests.test_learning_engine` | 2.673 | Primary native rerun: sandbox socket/process/operational-check boundary |
| `tests.test_learning_migration` | 26.027 | Primary native rerun: sandbox socket/process/operational-check boundary |
| `tests.test_learning_outcome_pages` | 0.222 | PASS |
| `tests.test_learning_qa_upgrade` | 0.094 | PASS |
| `tests.test_learning_retention` | 1.167 | PASS |
| `tests.test_learning_source_image` | 4.299 | PASS |
| `tests.test_learning_source_image_legacy` | 3.221 | PASS |
| `tests.test_learning_source_transfer` | 6.248 | PASS |
| `tests.test_learning_store` | 19.238 | Primary native rerun: sandbox socket/process/operational-check boundary |
| `tests.test_legacy_capacity_upgrade` | 2.179 | PASS |
| `tests.test_lifetime_cap_guard` | 0.962 | PASS |
| `tests.test_owner_backup_streamed` | 26.728 | PASS |
| `tests.test_owner_backup_streamed_b` | 24.023 | PASS |
| `tests.test_project_history` | 1.569 | PASS |
| `tests.test_project_holds_schema` | 1.594 | PASS |
| `tests.test_project_host_result` | 23.056 | Primary native rerun: sandbox socket/process/operational-check boundary |
| `tests.test_project_learning_corpus` | 0.946 | PASS |
| `tests.test_project_learning_identity` | 1.805 | PASS |
| `tests.test_project_learning_live` | 0.577 | PASS |
| `tests.test_project_learning_qa` | 0.909 | PASS |
| `tests.test_project_qa_commit` | 33.351 | Primary native rerun: sandbox socket/process/operational-check boundary |
| `tests.test_project_results` | 2.611 | PASS |
| `tests.test_project_worker_result` | 12.304 | PASS |
| `tests.test_refusal_steps` | 0.511 | PASS |
| `tests.test_reply_shape_compatibility` | 0.004 | PASS |
| `tests.test_rsa_step3` | 3.334 | PASS |
| `tests.test_rsf_s2_regressions` | 1.219 | PASS |
| `tests.test_rsf_s3_resumable` | 4.746 | PASS |
| `tests.test_rsf_s6_classify` | 7.690 | PASS |
| `tests.test_rsf_s7_account` | 0.753 | PASS |
| `tests.test_run_holds` | 41.983 | PASS |
| `tests.test_run_retention` | 3.870 | PASS |
| `tests.test_s14b_upgrade_indexes` | 13.308 | Primary native rerun: sandbox socket/process/operational-check boundary |
| `tests.test_s39a_project_evaluation` | 5.400 | Expected owner unchecked-QA fixture ONLY (22/23 pass; all 7 new pass) |
| `tests.test_service_host` | 4.476 | Primary native rerun: sandbox socket/process/operational-check boundary |

The migration/backup/restore selection explicitly included `test_learning_migration`, `test_history_service_upgrade`, `test_learning_source_image`, `test_learning_source_image_legacy`, `test_learning_source_transfer`, `test_learning_chunk_upgrade`, `test_learning_qa_upgrade`, `test_learning_cli_keys_upgrade`, `test_backup_installed_project`, `test_backup_reply_private`, `test_account_observation_backup`, `test_large_project_backups`, `test_owner_backup_streamed`, `test_owner_backup_streamed_b`, and `test_learning_store`; the table also includes record-copy, recovery, schema-upgrade and contract modules discovered by the broader grep.

Runner wall times: core-final 7.6 s, backup-migration 24.9 s, record-copy-contracts 23.2 s, affected 24.3 s, final-regressions 21.4 s, metadata-final 7.2 s.

Full final failure traces are durable in `fix-round1-failures/`; `fix-round1-verification.json` includes every nonpassing test. `record-copy-contracts` records the red malformed-JSON index regression, which is green in `final-regressions`. No full/native run is in flight.

The primary must apply the owner-approved edits in `assertions.md`, then run `native-rerun.sh` natively. It retains the previous complete socket/process list, adds B2 and all migration/backup/restore/indexed-record modules, and keeps live reply production separate. It stops on the expected owner-pin/fixture failures until those edits are applied.
