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
