# Audit A2 fixes: status

Builder: code-writing builder exception (logged in the control project's NATIVE-LAUNCHES.md). Worktree
~/Code/temp/cocolo-audita2, branch fix/audit-a2, base 7ef0adf5 (installed 0.8.85). Not pushed, not installed.

## Done (red -> green, tests/test_audit_a2.py, 21 tests)
- A2-P1: project_start.py records pid + kernel birth (process_tree.process_record) with the claim
  (learning_store project_starts.child_birth, additive ALTER, idempotent, no schema version change); `_stop_child` /
  `_proven` re-read the ledger claim and the kernel record before every signal; SIGTERM, then SIGKILL after
  STOP_GRACE_SECONDS with a fresh proof; reused pid -> never signalled; unprovable -> left alone, `child_unverified`.
  Exact-column checks (project_backup.py, learning_source_image.py, scripts/backup_installed_project.py) accept the
  pre-column shape via LEGACY_LOCAL_TABLE_COLUMNS (installed ledgers are backed up before they are opened).
- A2-I1: core_api wire decoder uses parse_constant=_no_constant; `_params_tree` bounds every method's parameters;
  CHANGE_FIELDS refuses unknown fields on state-changing methods before confirm/intent/effect (context.push excepted,
  proposal in assertions.md).
- A2-A2: `_redacted` (SECRET_VALUE) on units.activity text/name and messages.list text.
- A2-P2: recovery_line shlex-quotes the root.
- A2-P3: host_commands fixed path-free reasons (runtime_copy_problem, runtime copy directory, bytecode launch record).
- A2-A1: not changed (owner's boundary); docs/security-model.md note added.

## Not in this unit (verifier "missed" items, for the primary/owner)
COCOLO_TOKEN env fallback scope (core_api resolve_token); user-wide Codex prefix rule for host commands.
_watch_foreign still judges a kept probation by group liveness (no signal is sent there).

## Tests run (natively via tools/run-tests.sh, all green)
- codex tests.test_audit_a2: 21 tests, ~2 s (red first: 27 failures/errors across P1, I1, A2, P2, P3).
- codex core API: test_core_api_* (11 modules) 322 tests 106 s; test_orch_16_goal, test_s15_contract_caps,
  test_s32_round2/3/4, test_s33c_core_reads, test_s33h_settings, test_s36d_goal_engine, test_s40_standard,
  test_s32_runner_socket 208 tests 20 s; root test_e2e_core_api, test_engine_session, test_session_core,
  test_entrypoint_inventory 69 tests 36 s.
- codex project start: test_project_start*, test_recovery_line (10 modules) 48 tests 181 s.
- codex ledger/backup/host commands: test_owner_backup_streamed(_b), test_account_observation_schema,
  test_b4t_takeover_owner, test_learning_source_image, test_host_commands(_cli), test_e2a_launch_record,
  test_verified_bytecode, test_setup_bytecode_exit_proof, test_health_ledger_fix, test_ledger_owner_wiring 334 tests 180 s.
- audits: codex test_s14g_hold_queries, test_lifetime_cap_guard (new site core_api.py::_params_tree registered in
  tests/lifetime_caps.json); root test_test_framework, test_generate_test_metadata. parallel_tests --module
  codex:tests.test_audit_a2: metadata_errors []. Catalogue regenerated twice, byte-identical. ruff clean.
- Not run: --affected (primary, before merge); path C needs the security review.
