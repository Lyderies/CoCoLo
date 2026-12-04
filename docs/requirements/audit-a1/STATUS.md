# Audit A1 fix unit: status

- Code-writing builder exception (audit A1 findings, AUDIT-0.4.0-since-1124.md). Worktree cocolo-audita1, branch
  fix/audit-a1, base 7ef0adf5 (installed 0.8.85). No push, install or service change; no NATIVE-LAUNCHES.md here.
- Requirements: REQUIREMENTS.md (registry source tests/requirements/audit-a1.json). Change path C (destructive
  operations): needs the security reviewer and the primary's affected run before merge.
- State: DONE, all rows green, committed.

## Red -> green

Red run (new tests only, before any product change): 11 tests, 16 failures + 1 error, every row red:
R4 preparation succeeded over user rules (content replaced); R1 decoy project got `.cocolo/staging`;
R1b substitute's `keep.txt` deleted, empty replacement rmdir'd; R3 copied wrapper reclaimed by retry and removed by
HM-2b; R2 moved folder emptied through the descriptor; R5 case/link/inner spellings (live and pending) and an
unresolvable record all removed; R6 mode changed with a spent budget (0o500 and 0o300 -> 0o700); M3 no refusal.
Green: all of them pass after the fix.

## Verification (tools/run-tests.sh, one run at a time)

| Suite | Modules | Tests | Result | Seconds |
|---|---|---:|---|---:|
| codex | test_workspace, test_health_workspaces, test_patch_out (baseline, before change) | 138 | OK | 17.0 |
| codex | test_workspace, test_health_workspaces, test_patch_out | 149 | OK | 17.8 |
| codex | test_health_workspaces, test_lifetime_cap_guard, test_test_receipt, test_hg_cleanup, test_codex_preparation, test_health_monitor, test_health_hygiene, test_review_binding, test_container_recovery | 287 | OK (4 skipped, pre-existing) | 54.9 |
| root | test_generate_test_metadata | 8 | OK | 8.0 |

Catalogue generated twice, byte-identical (sha256 b4fb73dc6a9838e0bcd0ea11dff5fb8e96bbb52c6ad2ff4405678cec2aaacff7).
ruff check . clean; git diff --check clean. Not run here: `parallel_tests.py --affected 7ef0adf5` (primary, path C).
The M3 test runs only on a case-insensitive disk (it ran here, APFS default).

## Residual

- An empty folder swapped in between the identity re-check and rmdir can still be removed (no user content).
- HM-2a `prepare-*` markers (scratch container, written by codex_preparation) keep version 1; R3 binding is for the
  project write workspaces this audit covered.
- Verifier miss (c) is an owner proposal in assertions.md.
