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

## Fix round 1 (branch fix/a4r-r1, worktree ~/Code/temp/cocolo-a4rr1, base batch/0887 6a7918d2)
Findings: reviews/040-a4r-review-run-20261205-092045 result.json + vresult.json. New tests: FixRound1 in
tests/test_audit_a4r_runner.py (12 tests; all red on the base for the reason named, then green).
- HIGH retire_prefix (A4R-6): `runner_intake.retire_prefix(dfd, name, offset, expect)` works only through the .orch
  descriptor compact_inbox opens from the project (O_NOFOLLOW walk); source O_NOFOLLOW, temp O_EXCL|O_NOFOLLOW, rename
  and cleanup by name in that fd, identity checked on the opened source (no path.stat re-resolution); the folder flock is
  taken on the same fd. CommandLedger takes `anchor` (the runner passes the project): the stream is opened through an
  anchored folder fd. Tests: inbox_compaction_never_writes_through_a_swapped_state_folder (swap injected right after the
  source opens), ..._refuses_a_linked_state_folder, the_command_stream_is_never_read_through_a_linked_records_folder.
- MED publish_reports: `locked(core.dir, project)`, preliminary check removed. Test: report_publishing_never_locks_...
- MED (verifier) dir_fd fail-open: a directory not under its given anchor raises UnsafeRecord. Test:
  an_anchored_write_outside_its_anchor_is_refused (atomic_write, append_bytes, open_lock, remove).
- MED (verifier) hand-off pruning: Records uses `runner_records.unlink_names` (one anchored fd); the runner's
  handoff-*.md pruning lists and unlinks through one anchored fd (`_prune_handoff_files`, refused -> logged) and
  do_handoff creates handoffs/ via dir_fd. Tests: handoff_pruning_never_unlinks_through_a_swapped_folder,
  handoff_file_pruning_never_unlinks_through_a_linked_folder.
- MED A4R-4 Codex feed: ProcGroup.feed(text, timeout, cancel, on_error) records `feed_error` and calls on_error before
  closing stdin; CodexTransport passes cancel=self.stopping and ends the turn's group on failure; _read_turn treats a
  feed failure as not finished -> `_eof` -> runner retires through A4R-3. Test: a_codex_feed_that_fails_ends_the_session
  (real FAKE_NOREAD child, deadline and STOP subtests).
- MED A4R-3: `_retire_session` confirms only `close(...) is True`. Test: an_unknown_close_answer_is_not_confirmed_cleanup.
- MED A4R-8: when a result is consumed, the next queued turn's mark advances to the current text. Test:
  a_queued_turn_is_never_answered_with_the_previous_turns_text.
- LOW fixed: `bool(is_error)` (a_truthy_is_error_is_a_failed_result); U+2028/U+2029/U+0085 escaped in the quoted
  hand-off block (quoted_handoff_escapes_unicode_line_breaks); E2 block_reason assertion; A4R-9 traceability.
- Runs (tools/run-tests.sh): test_audit_a4r_runner 52 OK (18.5 s); 22 runner modules 458 tests (56 s), one fail =
  test_s32_round2 lock-call pin (mapped, assertions.md item 3), then 22 OK; test_codex_gate_transport +
  test_s1_launch_inventory OK; test_runtime_release fails only on the runtime digest (not refreshed, by rule).
  scripts/test-requirements.json regenerated twice, byte-identical.

### Follow-ups (LOW, not fixed in round 1)
- log_event raises UnsafeRecord inside the A4R-3 retirement path (fails closed; changing it changes the existing
  SafeWrites assertion that it raises): catch and alert through display.
- cmd_say: state_dir.mkdir and core_api._records_lock(state_dir) resolve .orch by path before the anchored append
  (owner CLI path).
- Reads still resolve their folder by path (state.json, records JSON, decisions/proposals): anchor read_bounded too.
- Event queue bounded by count only (EVENTS_MAX x LINE_MAX); state.json 64 MiB to json.loads.
- Test strength: early-EOF test gives the old child 1 s grace and patches begin_session; no_replacement test patches
  ProcGroup.empty; E1 test clears ledger.pending by hand.
- The installed-helper children_check under -I -B -S has no integration test (orch_proc.run mocked).
