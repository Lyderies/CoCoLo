# Audit A4-D fixes: status

Branch fix/audit-a4-driver (worktree cocolo-a4d), base bab8d074. No push, no install, no version bump; the runtime
digest is NOT refreshed here (the batch does it). Runs via tools/run-tests.sh only.

## Red (base code, product files unchanged) - commit c07d3ac5
codex:tests.test_audit_a4d_driver: 13 tests, 12 red (6 failures + 6 errors), 0.03 s. The one green is the positive
control (a cleaned preparation authorises its resend). Every requirement A4D-1..A4D-4 has a red test:
A4D-1 x5 (no completeness/pending; older intent + AccountError gives True), A4D-2 x3 (resend submitted on unknown
cleanup; no stored gate after restart), A4D-3 (usage_cancel answered as the recorded hint), A4D-4 x3 (OSError escapes
step(); record written in verify).

## Green A4D-1..A4D-4 (code committed after these runs)
- codex: test_audit_a4d_driver (13/13), test_e2a_wake_wire, test_s38_usage_recovery, test_review_runner,
  test_review_runner_provenance, test_launch_journal: 182 tests OK, 37.0 s.
- codex: test_crashed_driver_unit, test_container_stop, test_container_recovery, test_account_settlement_driver,
  test_b7b_recovery, test_lost_run_settlement, test_container_launch_journal, test_publication_replay_driver,
  test_publication_replay_proofs, test_project_service_startup, test_memory_holds_crash, test_memory_holds_lane,
  test_s13d_regressions, test_batch2_b4s_integration: 229 tests OK (11 skipped), 154.5 s.
- One fixture change (test_e2a_wake_wire E2a-8), no assertion changed: assertions.md item 1.

## A4D-5 (tests in test_project_driver.py): written, running next
D1 crash window restored, l6_2_a specific refusal + committed control, HostRedactionBindingTests (real host),
codex_primary_only removed (25 Claude-primary variants back).
