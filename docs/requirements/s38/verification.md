# S38 verification and red → green evidence

Final named runner: **18 tests passed**, unittest body **0.103 s**, worker **0.511 s**, `metadata_errors: []`. The registered native module's metadata was also validated by inventory; it was not executed. Exact measured summary and every new test outcome are in verification.json.

Requirement → red → green (all names below are in `tests.test_s38_usage_recovery`):

| Requirement | Tests / evidence | Observed red | Green |
| --- | --- | --- | --- |
| S38-1 | UsageRecoveryTests.test_refused_waits_shows_reset_and_resends_only_after_it; UsageQueueTests.test_host_sweep_resumes_due_requests_once_and_cancellation_stops_waiting; UsageProductBoundaryTests.test_wait_register_describe_cancel_and_foreign_caller | Missing controller/sweep; request handler returned refused | Passed |
| S38-2 | UsageRecoveryTests.test_mid_run_discards_partial_and_resends_fresh_once_after_cleanup; UsageProductBoundaryTests.test_usage_terminal_fences_and_discards_even_a_partial_result; CutoffQueueTests; AdapterUsageCutoffTests | Missing controller/hook/adapter; terminal was failed | Passed |
| S38-3 | UsageRecoveryTests.test_two_resets_give_up_with_plain_line; test_round_trip_preserves_reset_budget_and_original_task; UsagePersistenceTests | Missing controller/journal | Passed |
| S38-4 | UsageRecoveryTests.test_only_owner_or_cocolo_resumes_and_owner_can_cancel; UsageAuthorityTests; CancelBeforeLaunchTests; UsageReplyShapeTests; ServiceResendEnrollmentTests | Missing controller; child cutoff accepted; cancelled prepare still proceeded; malformed replies accepted; dispatch lacked enrolled owner; a known before-launch usage refusal escaped instead of rerouting | Passed |
| S38-5 | RecoveryRoutingTests (both tests); ServiceResendEnrollmentTests | Missing resend/reset API; dispatch lacked enrolled owner; a known before-launch usage refusal escaped instead of rerouting | Passed |

Vocabulary / compatibility modules: all **38** completed Codex modules are enumerated in passed-modules.txt. They cover contracts, learning contracts, refusal steps, reply-shape compatibility, admission vectors, result diagnostics, supervision, routing risk/judgment/exhaustion, usage recheck, account schema upgrades, chunk/QA upgrades, cleanup, release ack, operation codecs and the import-I/O guard. No validated code was removed. The broad audit's remaining native/process and record compatibility modules are exhaustively listed in NATIVE-RERUNS.md and primary-modules.txt; root install/upgrade modules are in primary-root-modules.txt.

Measured named batches (not a full run; durations include repeated checks only where new code or a failure justified them):

- 119 tests / 4.227 s: contracts, refusal steps, reply compatibility, admission metadata, provider adapters and then-current S38 tests; passed.
- 291 tests / 65.929 s: learning contracts, retries, supervision, rate-limit contracts, then-current S38 tests, account open/cleanup schemas, merge contracts, admission/signature inputs and cleanup contracts; only `signature_inputs` failed (deferred claim and worker drain timeouts); 2 existing skips.
- 279 tests / 1.557 s: the remaining vocabulary unit modules; review_runner_provenance failed on its default symlinked temp path; the other modules passed. The entire failing module was then rerun with the real short TMPDIR and passed.
- 123 tests / 7.546 s: review provenance, then-current S38 tests, usage recheck, routing risk/judgment/exhaustion, account open/cleanup schemas; passed.
- 144 tests / 1.279 s: S38, refusal steps, health ledger (including import without I/O), result diagnostics, reply compatibility, retries, learning contracts; passed, 2 existing skips.
- 96 tests / 0.193 s after the final service-enrollment fix: S38, refusal steps, result diagnostics, retries, reply compatibility; passed, 2 existing skips.
- Final named runner / 0.511 worker s: all 18 S38 tests; passed, no metadata errors.
- Root `tests.test_generate_test_metadata`: 4 tests / 6.173 s; passed.
- Requirements registry generated twice from final tests and compared byte-for-byte: identical. Root `ruff check .`: passed.

Two harmless command errors were corrected before counting evidence: an accidental unittest discovery request named a nonexistent directory and ran no tests; a named batch included nonexistent `tests.test_result_contracts` (the actual module is result diagnostics). Neither is claimed as requirement evidence. The first metadata proof identified missing rationale on the new native test class; it was supplied and the final proof is clean.

The worker timeout is not claimed fixed or attributed conclusively to the sandbox. Decision 649 requires the primary's native rerun before review. No test/full run is left in flight. Changes remain uncommitted; VERSION and release digest are unchanged.
