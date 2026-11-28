S37-R5a implemented and committed (c6e5a791); fix round 2 (native regressions) below. Worktree: cocolo-s37e, feat/s37e-qa-reasons, base 9451a734 (0.8.77). Authority: PLAN-0.4.0.md R5, PLAN-0.4.0-v2.md S37e, reviews/040-s37a/INVENTORY.md section 4. No VERSION/release digest changes, worktree .git writes, provider CLI, network or real podman.

New operational QA schema_version=2 stores sorted, unique `not_accepted_reasons` from an additive 17-name vocabulary: four incomplete conditions on each side, each side's host status, five disagreement conditions, deterministic/security checks. The assessment predicates and review exceptions are unchanged. Neither private result text nor criterion text enters the reasons. A golden vocabulary test prevents code removal. New writes/validation are strict. Explicit legacy readers accept only the exact schema-1 shape, preserve bytes/digests/seals and never reread retired private bodies; old rejected reports say reasons were not stored. No SQL layout/version change is needed.

Owner reports render only fixed plain sentences. The real status/close client now reads that report after success; a failed advisory read preserves a committed close. Existing history.commit_qa reply fields remain frozen (RS-B-B4m-2); full QA details carry the stored reason field. Existing successful legacy report shape is preserved.

Red -> green evidence:
- tests.test_review_qa.OperationalQAReasonTests: first run failed on absent not_accepted_reasons (5 tests, 0.014 s; malformed initial criteria fixture was corrected to a valid failed result so assessment is reached). Final module: 22 tests / 0.3 s, green, metadata_errors=[]. Covers both sides, all disagreement conditions, expected review exceptions, success, unknown/private names in a rejected record, duplicate/missing/inconsistent fields, strict default and explicit legacy validation, vocabulary pin.
- tests.test_project_qa_commit.ProjectQACommitTests.test_S37_R5a_status_and_close_client_show_plain_qa_reason: red KeyError('qa') / 0.851 s -> green. Actual lifecycle owner, QA store and report behind in-process transport, including close replay when the advisory report is unavailable.
- Final focused run: 115 tests / 52.781 s, green: test_review_qa; non-socket classes in test_project_operational_qa and test_project_qa_commit; test_project_orchestration.ProjectOrchestrationTests; test_large_project_backups.LargeProjectBackupTests and BackupPlanTests.
- Additional stored-byte/backup/migration/report checks: 10 tests / 1.430 s, green (nine named LearningStoreTests backup/schema/report methods plus BackupLimitWhileWritingTests.test_the_limit_stops_a_write_before_the_file_is_complete).
- Automatic operational QA builders and the real legacy operational QA integration: 4 tests / 1.015 s, green (includes the new status/close client test).

Record/vocabulary module scan (named modules only, COCOLO_SKIP_REAL_PODMAN=1, PY=~/Code/temp/cocolo-tfvenv/bin/python -B):
- test_project_learning_qa (including new mixed schema-1/schema-2 staging/reopen proof), test_project_learning_corpus, test_project_learning_live, test_learning_source_image, test_learning_source_image_legacy, test_learning_source_transfer, test_account_observation_backup, test_backup_installed_project, test_learning_qa_upgrade, test_refusal_steps, test_holds_report, test_cli_reports, test_project_qa_check_receipts all passed in the 204-test / 29.1 s scan. That scan also found two service-dependent test_learning_migration CLI failures and two frozen-reply test failures; the reply shape was restored and all three compatibility tests passed subsequently. No migration assertions changed. Exact unresolved CLI failures: MigrationCliTests.test_command_moves_reports_refuses_and_rolls_back (project learning has moved to its project store) and test_first_start_of_the_project_service_moves_the_history_by_itself (orchestration_client_unavailable). Native rerun required; these are not counted green.
- test_owner_backup_streamed, test_owner_backup_streamed_b, test_backup_reply_private: 51 tests / 25.3 s, green, metadata_errors=[]. Actual isolated Python backup/restore children ran; no provider or socket work.
- test_learning_analysis and test_learning_cycle_core: passed, including fresh-import/no-I/O guards; grouped run was 98 tests / 15.3 s, initially failing the old S15 fixture's strict validator invocation. After explicit legacy opt-in, test_s15_owner_caps, test_review_qa, test_reply_shape_compatibility and test_project_host_start_cost all passed: 84 tests / 15.0 s. This preflight saw three newly bound checks before catalogue regeneration; subsequent final preflight is clean.
- test_history_service_upgrade, test_learning_chunk_upgrade, test_project_history: 70 tests / 1.3 s, green, metadata_errors=[].

Registration: added tests/requirements/s37e.json and generated scripts/test-requirements.json twice, cmp byte-identical after all requirement bindings. No new/renamed test module; existing layer/stage/timing registrations retained. Final parallel_tests.py --module codex:tests.test_review_qa --module codex:tests.test_reply_shape_compatibility: 25 tests / 0.5 s, metadata_errors=[], failed_units=[]. A further final review_qa run after strengthening unknown-name rejection: 22 tests / 0.3 s, metadata_errors=[]. ruff check . and git diff --check pass. See assertions.md: no original assertions changed; the S15 schema-1 byte-cap call explicitly opts into legacy reading.

Full socket/process modules for the primary to rerun natively (codex:tests. prefix for every name; these are not claimed as full sandbox passes):
- test_project_operational_qa (ProjectQASocketTests omitted), test_project_qa_commit (ProjectQASocketCommitTests omitted).
- test_learning_migration (two CLI failures above), test_learning_store (only named backup/QA/report/schema checks ran), test_learning_engine (only named operational QA builder checks ran).
- test_lifecycle_cli_runtime, test_learning_cli_host, test_learning_cli_keys_upgrade, test_reply_shape_live, test_service_host, test_project_service_startup, test_project_driver.
- test_b2_service_outcome, test_b2_service_outcome_round2, test_project_host_open, test_project_execution_grant, test_result_leases, test_result_lifetime_b, test_history_api.
- test_large_project_backups (only the git-process test BackupLimitWhileWritingTests.test_an_upgrade_that_stops_part_way_leaves_no_backups_behind remains).
Primary should also run the changed/record modules listed above natively before review (builder rule decision 649). Use repeated --module codex:tests.<name> arguments and COCOLO_SKIP_REAL_PODMAN=1; no --affected or full suite in this builder worktree. No test process remains intentionally running at handoff; final checks recorded below.

Final handoff checks: all launched test runs are finished; ruff check . and git diff --check pass. Requirements catalogue cmp remains byte-identical to the second final generation. Implementation ready for the primary native gate; the two migration CLI failures above remain unresolved here.

## Fix round 2 (native regressions found by the primary on c6e5a791)
Reproduced natively first (test_project_driver + test_project_qa_commit, 31 units / 192.9 s, 3 failed):
1. test_project_driver Host(Claude)VerificationTests.test_owner_learning_commands_work_on_a_project_whose_learning_lives_in_its_own_store:
   the orchestration report's `qa` block always carried new `not_accepted_reasons: {}` and `lines: []`. Fix
   (project_orchestration_report.py): both fields are added only when at least one pair was not accepted; any report without
   one keeps its earlier qa shape byte for byte. client_runtime._orchestration_qa likewise adds `qa` to status/close replies
   only when the report has not-accepted reasons, so status/close replies without one keep their earlier shape.
2. test_project_qa_commit ProjectQASocketCommitTests.test_actual_separate_writer_and_sqlite_free_client_commit_and_read_qa:
   not production code. The separate fixture-writer child imports tests.test_project_qa_commit with only the package folder on
   its path; S37e added a top-level `from test_framework import requirements` there (test_framework lives in scripts/). Fix:
   the module puts <repo>/scripts on sys.path before that import (same pattern as test_b7b_budgets). No production module
   imports test_framework (grep of native-package is empty).
No existing assertion changed. After the fix the two modules: 31 units / 187.9 s, failed_units=[], metadata_errors=[].
Catalogue regenerated twice: byte-identical and identical to the committed scripts/test-requirements.json. ruff check . and git diff --check pass.
Full native rerun after the fix (--jobs 3, COCOLO_SKIP_REAL_PODMAN=1, TMPDIR=/private/tmp/s37er2): every socket/process module
listed above except test_reply_shape_live, all record/vocabulary modules listed above, and root:test_generate_test_metadata:
79 units, 1051 tests (codex 1047, root 4), failed_units=[], metadata_errors=[], requirement_failures=[], 263.7 s elapsed
(788.7 job-seconds). This includes test_learning_migration, whose two CLI failures in the sandbox pass natively.
No test process left running at hand-off.
