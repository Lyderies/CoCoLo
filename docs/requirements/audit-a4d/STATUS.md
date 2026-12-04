# Audit A4-D fixes: status

Branch fix/audit-a4-driver (worktree cocolo-a4d), base bab8d074. No push, no install, no version bump; the runtime
digest is NOT refreshed here (the batch does it). Runs via tools/run-tests.sh only.

## Red (base code, product files unchanged)
codex:tests.test_audit_a4d_driver: 13 tests, 12 red (6 failures + 6 errors), 0.03 s. The one green is the positive
control (a cleaned preparation authorises its resend). Every requirement A4D-1..A4D-4 has a red test:
A4D-1 x5 (no completeness/pending; older intent + AccountError gives True), A4D-2 x3 (resend submitted on unknown
cleanup; no stored gate after restart), A4D-3 (usage_cancel answered as the recorded hint), A4D-4 x3 (OSError escapes
step(); record written in verify).

## Next
- Code for A4D-1..A4D-4, then A4D-5 test restorations in tests/test_project_driver.py.
