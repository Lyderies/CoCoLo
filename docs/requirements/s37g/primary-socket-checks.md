# Primary checks requiring a socket-enabled workspace

No socket tests are claimed green by this build. The acceptance transport substitutes only native enrollment/exchange; it executes the real host authorizer, service, sealed owner, lineage checks and transactions. Hint-reader tests use real private files with synthetic endpoint stat observations. The baseline driver rejects socket creation/bind/connect in its process.

The backup/upgrade audit missed an indirect dependency in `tests.learning_cli_support`: two selected modules start native services. The restricted run failed seven checks across three workers:

- `codex:tests.test_learning_cli_keys_upgrade`: 5 failures (11 tests, 13.246 s), including collector restart/health during registration.
- `codex:tests.test_learning_migration`: 2 failures (17 tests in two workers, 22.933 s), including first service start and the project learning cycle after migration.

These are **unresolved service-dependent failures**, not asserted product regressions or asserted baseline failures. They were not rerun or altered to accommodate the restricted environment. The full failure tails are in `green-records.txt`; the filename identifies the intended verification run and does not mean that entire run passed. Primary must rerun both modules with native service/socket support and investigate any remaining failure.

The primary's directly relevant transport/vocabulary/backup checks are:

```
codex:tests.test_service_host
codex:tests.test_lifecycle_cli_runtime
codex:tests.test_history_api
codex:tests.test_account_api
codex:tests.test_reply_shape_live
codex:tests.test_b4t_record_after_handover
codex:tests.test_learning_store
codex:tests.test_learning_engine
codex:tests.test_learning_cli_keys_upgrade
codex:tests.test_learning_migration
codex:tests.test_project_service_startup
codex:tests.test_cli_open_client_runtime
codex:tests.test_dispatch_client_runtime
codex:tests.test_cli_billing_runtime
codex:tests.test_cli_observation_runtime
codex:tests.test_cli_status_client_boundary
codex:tests.test_account_original_open
```

Other native B4t witnesses remain for the primary's coverage-selected/full validation: `test_b4t_native`, `test_b4t_native_kill`, `test_b4t_native_p68`, `test_b4t_native_p69`, `test_b4t_native_audit_p66`, `test_b4t_native_audit_v34`. Keep owner test budgets and short TMPDIR, set `COCOLO_SKIP_REAL_PODMAN=1`, and do not overlap full and module runs. No full run was attempted here. Live proof is owner-gated at the first install containing S37g.

The green store-level audit is listed module by module, with counts and times, in `verification.json`: B4t/B6/U1, strict lifecycle/authorization, refusal vocabulary, reply fields, service protocol/control operations, portable images/transfer, streamed backup families, old layouts, upgrade fences/migrations, record contexts, schema preservation, service ownership/import audit, lifetime caps and root metadata generation. No stored schema or reason-code enum changed.
