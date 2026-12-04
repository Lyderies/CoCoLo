# Audit A4-R: status

Builder: code-writing exception (NATIVE-LAUNCHES.md). Worktree ~/Code/temp/cocolo-a4r, branch fix/audit-a4-runner,
base bab8d074. Requirements: REQUIREMENTS.md here (A4R-1..A4R-9). Assertion changes: assertions.md.

## State
- Done: A4R-1..A4R-9 green (tests/test_audit_a4r_runner.py; E1 and git-race tests strengthened in place). Not merged,
  not installed, no push. Affected run (`parallel_tests.py --affected bab8d074`) and the security review: primary.
- Red on the base code (product files stashed), codex:tests.test_audit_a4r_runner, 38 tests, 60.3 s: 43 failures +
  9 errors (subtests counted), every A4R requirement failing. After fixing one fixture error (the real provider registry
  is a frozen dataclass, so the test swaps in a mock registry), CloseBeforeReplace re-ran red on the base: 6 failures
  (a replacement session started while cleanup was unconfirmed, or the launch record closed first) + 1 error (no
  `_unretired`). E1 and the git-race test are test-only fixes and pass on the base too (they now prove what they claim).

## Green (product changes in place), all via tools/run-tests.sh
- codex:tests.test_audit_a4r_runner: 38 tests OK, 12.1 s (two fixture-only fixes after the first green try: a mock
  adapter needed metered/is_alive values for the fixture's shutdown, and the hard-linked events.jsonl is removed after
  its refusal is asserted so the runner can log the later refusals).
- 21 named modules together (S32 runner/round2-4/records/usage/lifetime/git, s1_child_launch, s36e goal runner,
  orch_16_goal, ch_touched_files, audit_a3_records, s35_health_spiral, s36b x2, s36d, core_api_goal, s33g check
  client, s33h settings): 468 tests, 65.0 s, one failure: test_s1_child_launch.test_package_launch_inventory, which
  fails identically on the base bab8d074 (enforce_guard.py sink/builder from S53g are not in the inventory fixture);
  this unit adds no sink or builder (inventory diff checked).
- codex:tests.test_s32_runner_socket 1 OK (1.7 s); root:test_generate_test_metadata 8 OK (7.8 s).
- ruff check . clean. scripts/test-requirements.json regenerated twice, byte-identical
  (sha256 9e111583e0f02cfa94b1e1a4d2c42b922f39137cbb75f4ece2fad5718d908efa).
- parallel_tests --module (this unit's modules): metadata_errors lists only pre-existing S53g rows
  (root:test_s53g_enforce, codex:tests.test_s53g_health_enforce: why_not_scenario / stage-layer), none from this unit.

## Design notes for review
- A4R-1: one allowlist (runner_transport.CHILD_ENV_COMMON + CHILD_ENV_PROVIDER); test-only FAKE_* seam via the
  `cocolo_test_seams` marker module (tests/support.py), FAKE_ the only prefix it can add.
- A4R-2: children_check is limited to `{runtime}/cli.py learning-update-check --project-root {project}
  [--state-root {state_root}]`; its JSON becomes "none open" / "open children may be running" / "unknown (...)".
- A4R-3: Runner._retire_session (only place a launch record closes after a close) and _replacement_allowed (at the
  top of begin_session; bounded by cleanup_replace_wait_s, default 60 s, then stop `cleanup_failed`).
- A4R-4: ProcGroup.write(text, timeout, cancel): non-blocking + poll, deadline stdin_write_timeout_s (default 10 s),
  cancelled when the gate says "stopping"; a Claude write failure makes poll() report `_eof` next.
- A4R-5: runner_records.open_regular / read_bounded / read_tail; _Lines LINE_MAX 8 MiB; EVENTS_MAX 4096;
  Codex TEXTS_MAX 1 MiB per turn; ROLLOUT_READ_MAX 4 MiB per read; state.json 64 MiB, records JSON 4 MiB.
- A4R-6: runner_records.dir_fd/open_append/open_lock/remove/secure_dir and anchored atomic_write; the Runner anchors
  every write at the project. Without an anchor atomic_write keeps its old path-based form (orch_goal tests patch
  os.replace with two arguments).
- A4R-7: `daily_cap` in Runner._gate; Claude no longer writes queued work on a result; Codex counts unpolled results
  and pump/send hold queued turns until the runner has taken the result.
- A4R-8: _Turn marks (text serial, text object) at dispatch; provider results answer only with newer text and never
  when failed; direct _answer_turn() calls keep their old behaviour (existing tests drive them).
- E2: Runner._handoff_capped checked before a committed pending hand-off finishes and launches.
- Runtime files changed: the runtime digest was NOT refreshed (the batch does it); test_runtime_release will report it.

## Rerun (exact)
tools/run-tests.sh ~/Code/temp/cocolo-a4r fix/audit-a4-runner codex tests.test_audit_a4r_runner tests.test_s32_runner
tests.test_s32_round2 tests.test_s32_round3 tests.test_s32_round4 tests.test_s32_runner_records tests.test_s32_runner_usage
tests.test_s32_runner_lifetime tests.test_s32_runner_git tests.test_s1_child_launch tests.test_s36e_goal_runner
tests.test_orch_16_goal tests.test_ch_touched_files tests.test_audit_a3_records tests.test_s35_health_spiral
tests.test_s36b_goal_records tests.test_s36b_goal_log_bounds tests.test_s36d_goal_engine tests.test_core_api_goal
tests.test_s33g_check_client tests.test_s33h_settings
