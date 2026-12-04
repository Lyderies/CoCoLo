# Audit A3 fixes: status

Done; committed on fix/audit-a3 (no push, no install, no version bump). All runs via tools/run-tests.sh.

## Red -> green (codex:tests.test_audit_a3_records, 12 tests)
Red on the base code (product files stashed): 7 failures + 6 errors, every requirement failing:
A3-RECEIPT-PRIVACY (private marker in output_tail; no receipt_not_redacted), A3-USAGE-SEAL (no seal; runner record
unsealed), A3-LITERAL-CAP (decompressobj called for an over-cap literal), A3-REVIEW-CORRUPT (ValueError not raised x2),
A3-RECORDER-UNKNOWN ('primary (before B2)' for a missing record), A3-RECEIPT-LEFTOVERS (no bound), A3-UPGRADE.
Green: 12/12 in 1.9 s.

## Affected modules (green, unchanged assertions)
- codex: test_test_receipt, test_review_binding, test_s35_health_spiral, test_s35_spiral_git, test_b2_service_outcome,
  test_b2_service_outcome_round2, test_launch_receipts_layout, test_project_qa_check_receipts: 244 tests, 96.1 s
  (one red found and fixed in the design: the hand-off plan is not sealed, so a snapshot without the seal still sets it).
- codex: + test_b2_service_outcome_paths/_hosts, test_collector_exit, test_hook_config, test_execution_activity,
  test_project_host_open, test_project_host_result, test_review_runner, test_review_runner_provenance: 402 tests, 157.7 s.
- root: test_generate_test_metadata 8 tests, 8.1 s. parallel_tests --module: metadata_errors []. ruff: clean.
- Catalogue generated twice byte-identical: sha256 65c0795906c89e69fae83e28c5faaa01a3b74429b077494af689254a52eb7c59.

## For the primary
- codex:tests.test_runtime_release fails as expected for any product change (runtime digest a78dbfde.. -> 6046cdd6..):
  the batch bumps the version and records the digest; not refreshed in place here.
- Path C: needs the security review and the full affected run (`parallel_tests.py --affected 7ef0adf5`), not run here.
- Assertion proposal P1 (assertions.md) and the follow-up list (REQUIREMENTS.md) need decisions.
