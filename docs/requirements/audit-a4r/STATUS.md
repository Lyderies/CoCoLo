# Audit A4-R: status

Builder: code-writing exception (NATIVE-LAUNCHES.md). Worktree ~/Code/temp/cocolo-a4r, branch fix/audit-a4-runner,
base bab8d074. Requirements: REQUIREMENTS.md here (A4R-1..A4R-9). Assertion changes: assertions.md.

## State
- Code and tests written for A4R-1..A4R-9 (tests/test_audit_a4r_runner.py; E1 and git-race tests strengthened in place).
- Red on the base code (product files stashed), codex:tests.test_audit_a4r_runner, 38 tests, 60.3 s: 43 failures +
  9 errors (subtests counted), every A4R requirement failing. After fixing one fixture error (the real provider registry
  is a frozen dataclass, so the test swaps in a mock registry), CloseBeforeReplace re-ran red on the base: 6 failures
  (a replacement session started while cleanup was unconfirmed, or the launch record closed first) + 1 error (no
  `_unretired`). E1 and the git-race test are test-only fixes and pass on the base too (they now prove what they claim).

## Resume here
1. Red: stash the product files (codex_agents/runner*.py, adapters/*runner*.py, adapters/runner_usage.py,
   child_launch.py) and run `tools/run-tests.sh ~/Code/temp/cocolo-a4r fix/audit-a4-runner codex tests.test_audit_a4r_runner`.
2. Green: the same module, then tests.test_s32_runner tests.test_s32_round2 tests.test_s32_round3 tests.test_s32_round4
   tests.test_s32_runner_records tests.test_s32_runner_usage tests.test_s32_runner_lifetime tests.test_s32_runner_git
   tests.test_s1_child_launch tests.test_s36e_goal_runner tests.test_orch_16_goal tests.test_ch_touched_files.
