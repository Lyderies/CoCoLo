# A2/A3 follow-ups: status

Worktree ~/Code/temp/cocolo-a23f, branch fix/a2a3-followups, base afc8c409. No push, install or version bump.
Runtime digest not refreshed (codex:tests.test_runtime_release is expected to fail for any product change until the
batch bumps the version).

## Red -> green (codex:tests.test_a2a3_followups)
Red on the base code: 13 tests, 12 failing (26 failures + 9 errors across subtests); the 13th
(test_older_rows_and_bounded_truncation_still_read) is an upgrade/truncation guard that passes on base by design.
Green: 13/13 in 1.5 s. parallel_tests --module codex:tests.test_a2a3_followups: metadata_errors [].
Catalogue regenerated twice, byte-identical (sha256 6a5c58c2...58a9; additions only).

## Affected modules run (named, via tools/run-tests.sh)
- Group 1 (child_launch / cli): test_s1_child_launch, test_s1_launch_inventory, test_codex_gate_transport,
  test_app_server, test_s33g_check_client, test_s17c_installed_catalogue, test_s53g_health_enforce,
  test_s15_contract_caps, test_s18_security_corrections, test_session_guard, test_a2a3_followups: 185 tests OK, 9 s
  (after fixture change C1, see assertions.md).
- Group 2 (spiral / receipts / service): test_s35_health_spiral, test_s35_spiral_git, test_audit_a3_records,
  test_s34_priority_drift, test_review_runner, test_review_runner_provenance, test_test_receipt, test_review_binding,
  test_launch_receipts_layout, test_b2_service_outcome_paths: 270 tests OK, 27 s. ruff check .: clean.
- Then stopped: the primary asked for no test runs during the 0.8.86 full run.
- After these runs the fixture home path in test_a2a3_followups.py was renamed to /fixture-home (a home-shaped path; the
  identifier scan flags the former); a pure constant rename, not rerun yet: rerun codex:tests.test_a2a3_followups.

## Not run here (primary, after the 0.8.86 full run)
- Slow modules: test_bridge (~370 s), test_project_driver (~660 s), test_providers, test_billing_probe_worker,
  test_host_commands, test_host_commands_cli, test_host_commands_cli_2, test_b2_service_outcome,
  test_b2_service_outcome_hosts, test_b2_service_outcome_round2, test_project_qa_check_receipts,
  test_account_billing_*, test_account_lane_restart, test_s15_failure_matrix, test_s15_owner_caps.
- Audit modules: codex:tests.test_s14g_hold_queries, codex:tests.test_lifetime_cap_guard, root:test_test_framework,
  root:test_s33d_terminal_release, root:test_generate_test_metadata.
- `parallel_tests.py --affected afc8c409`.

## Residuals for the primary
- R1 (A3X3-1): runner.py:2131 (`record project`) should pass `now_ms=int(time.time() * 1000)` to
  spiral_records.write_project. runner.py belongs to A4-R/A4-T, so it is not touched here; until then the consumption
  check (usage_state) and the replacement rule (note_usage) keep a future snapshot from freezing later readings.
- R2: A4-R (fix/audit-a4-runner) also edits child_launch.py; expect a small merge conflict near the restricted-path
  environment handling. Keep both: A4-R's runner allowlist and this unit's marker/app-server check.
- R3 (A2M2-1): the marker covers Codex children only (the user-wide rule is Codex's). The runner path is the primary
  and is not marked.

# Fix round r1 (review 040-batch0887-part-a-run-20261205-135602, worker + verifier; the verifier followed)
Branch fix/a3x3-r1 from batch/0887 6c06d1a0; tests first in ea80368a (10 subtests red on the base).
- A3X3-1 clock (R1 above, DONE): runner.py `record project` passes `now_ms=int(time.time() * 1000)`; the write_project
  docstring no longer claims more than that (verifier :338). Test at the real entry: test_a2a3_followups
  `test_the_runner_record_command_refuses_a_future_snapshot_by_the_real_clock` (with and without --state-root): red
  (future snapshot taken) -> green. write_project is the only product writer (`git grep "write_project("`).
- A3X3-1 stop rule: usage_state checks a future-dated entry before the reset, so it is `stop` at the stop percentage
  and otherwise `unknown` whatever its reset (at or before now included). Test
  `test_a_future_stop_entry_stops_even_when_its_reset_has_passed`: red (unknown) -> green; a current entry past its
  reset is still unknown.
- A2M2-1 (verifier MED, observation label): child_launch builds only `codex app-server --listen stdio://`
  (`OBSERVATION_ARGS`) on the observation path; an exec child or any other app-server argv is refused there, so the
  label never buys an unmarked, unrestricted Codex child. The listener's turns stay closed by the read-only session's
  method allow-list (adapters/app_server.py, APP_SERVER_METHODS). Test
  `test_the_observation_path_builds_only_the_fixed_read_only_listener`: red (accepted) -> green.
  Residual: a Claude launch labelled `observation` is not restricted by child_launch (no product caller; the S-1
  credential sweep builds one, so refusing it would change an existing test); Claude account observation uses fixed
  diagnostic commands.
- COCOLO_CHILD_SESSION marker: unchanged (CONFIRMED by both reviews).
- Not changed (LOW per the verifier): account-home check is text-only (symlink / case spelling), strict launch-row
  parsing of legacy rows, the S26 fixture workspace_base.
- No existing assertion changed or removed (assertions.md).
- Module runs (parallel_tests.py --module, one at a time, COCOLO_SKIP_REAL_PODMAN=1, rc 0, metadata_errors []):
  test_a2a3_followups 18 s, test_audit_a3_records 20, test_s32_runner_records 15, test_lifetime_cap_guard 15,
  test_runtime_release 14, root:test_generate_test_metadata 21, root:test_s1_launch_metadata 28, test_s1_child_launch
  13, test_s35_health_spiral 16 (both call the changed code). 0.8.87 digest refreshed in place. ruff clean.

# Part B fix (review 040-batch0887-part-b-run-20261205-140158, worker not-ready + verifier ready-with-corrections)
- Race (05-seams-r3.diff:393-397, both reviews): `ReceiptStore.move_kept_aside` no longer checks then renames; it
  hard-links each file under its own name (`os.link`, never replaces a name, even one created during the move), syncs
  the destination folder, then unlinks the store's name; the store folder is synced at the end. A name the destination
  has stays in the store and is named in the output (the A3X4-2 requirement and the existing
  `test_an_owner_chosen_folder_is_used_and_nothing_there_is_overwritten` pin "stays in the store", so a clash is NOT
  moved under a next free name: that would change an existing assertion). Test
  `test_a_file_created_in_the_destination_during_the_move_is_never_overwritten` (the clash injected at os.link and
  os.rename): red on f5ff657a (the owner's file overwritten) -> green.
- EXDEV (verifier): a destination on another disk refuses in one plain line ("choose a folder on the same disk with
  --to") before anything moves. Test `test_a_destination_on_another_disk_stops_plainly_and_moves_nothing`: red (raw
  errno) -> green.
- Not code (evidence items, verifier): A11 runner_lifetime registry count, the real 0.8.86 -> 0.8.87 upgrade witness,
  the --affected and full runs: for the primary.
- No existing assertion changed (assertions.md).
