# S13h assertion audit

Authority: S13H-1..4, owner decision 414. The complete flag construction/use/pin grep is in [flag-inventory.txt](flag-inventory.txt). No VERSION or release digest catalogue changes.

## Changed executable assertions

- `test_host_commands.ProtectedCopyTests.test_the_copy_is_private_complete_and_bound`: old exact file set = source + install manifest + binding; new exact set additionally contains the manifest-listed install-local compiled artifacts (S13H-1). The source set stays exact; new assertions bind the artifact manifest and require every shipped Python source. Old every copy file mode 0600 -> source/bindings still 0600, bytecode artifacts exactly 0400 (S13H-1). Directory 0700 assertion stays exact.
- `test_owner_backup_streamed`: old child argv prefix `PY -I -B -S SCRIPT --stream-child` -> `PY -I -B -S -X pycache_prefix=/dev/null SCRIPT --stream-child`; same command and isolation, additionally blocks ordinary pre-verification cache reads (S13H-2).
- `test_project_host_start_cost`: old S13E-2 sole-runtime-input interpretation -> S13E-2 ordinary-cache negative controls plus S13H-2/S13H-3 bootstrap safety; the flag tuple, executable positive controls, no-canary and no-cache-growth assertions are unchanged.
- New installer fixture initially supplied an empty shipped map; now it lists the sample source, so the test requires compilation of a file actually shipped (S13H-1). No production assertion was loosened.

## Literal isolation pins (unchanged values, new requirement)

For every flag pin below: old `-I -B -S -X pycache_prefix=/dev/null` meant source was the sole runtime input; new identical bootstrap pin prevents pre-verification cache reads/writes, followed by the checked in-memory loader (S13H-2). The literal value is retained, not relaxed. Source-only owner/setup tools, historical release fixtures, negative rule-match examples and test-only launch helpers retain isolation. `-B` in grep output also includes grep options, unrelated test-worker launches and historical fixtures; these are not product interpreter flag assertions.

- `tests/test_attest.py` lines 1516, 2118: unchanged bootstrap pin, old/new meaning above (S13H-2).
- `tests/test_install.py` lines 368, 937: unchanged bootstrap pin, old/new meaning above (S13H-2).
- `tests/test_measure_test_behaviour.py` lines 30: unchanged bootstrap pin, old/new meaning above (S13H-2).
- `tests/test_setup_sh.py` lines 1098: unchanged bootstrap pin, old/new meaning above (S13H-2).
- `tests/test_setup_wizard_git.py` lines 171: unchanged bootstrap pin, old/new meaning above (S13H-2).
- `tests/test_setup_wizard_source.py` lines 321, 335, 336, 337, 338, 341: unchanged bootstrap pin, old/new meaning above (S13H-2).
- `tests/test_test_framework_affected.py` lines 190: unchanged bootstrap pin, old/new meaning above (S13H-2).
- `packages/codex-agents/tests/test_b4t_native_p68.py` lines 107: unchanged bootstrap pin, old/new meaning above (S13H-2).
- `packages/codex-agents/tests/test_hook_config.py` lines 38, 47: unchanged bootstrap pin, old/new meaning above (S13H-2).
- `packages/codex-agents/tests/test_host_commands.py` lines 245, 246, 249, 253, 259, 270, 287, 951, 1196: unchanged bootstrap pin, old/new meaning above (S13H-2).
- `packages/codex-agents/tests/test_host_paths.py` lines 272, 296, 326, 327: unchanged bootstrap pin, old/new meaning above (S13H-2).
- `packages/codex-agents/tests/test_owner_backup_streamed.py` lines 119: unchanged bootstrap pin, old/new meaning above (S13H-2).
- `packages/codex-agents/tests/test_project_host_start_cost.py` lines 34: unchanged bootstrap pin, old/new meaning above (S13H-2).
- `packages/codex-agents/tests/test_project_start.py` lines 507: unchanged bootstrap pin, old/new meaning above (S13H-2).
- `packages/codex-agents/tests/test_verified_bytecode.py` lines 196: unchanged bootstrap pin, old/new meaning above (S13H-2).
- `packages/codex-agents/tests/test_watchdog_lifetime.py` lines 105: unchanged bootstrap pin, old/new meaning above (S13H-2).

Each applicable literal pin is now explicitly tagged S13H-2 in its test decorator; inherited setup checks are also registered. Existing IDs and rationale are retained. Non-product worker `-B` checks are excluded. The shared `assert_python_isolated` setup helper retains its exact assertion; its calling tests carry S13H-2. No flag assertion was relaxed.

The final bootstrap location checker is independent of runtime policy. A new executable project-policy canary failed red before this correction and passed green afterward; existing flag assertions remain exact. No original assertion changed for this correction.

## Round 2 — S13H-U1..U6 (2026-11-27)

- `test_verified_bytecode.test_installer_binds_bytecode_manifest`, artifact mutation tests, and executable planted-cache controls: old artifact path `.cocolo-bytecode/<file>` → `.cocolo-bytecode/<own runtime digest>/<file>` (U1/U4). The exact hashes, complete inventory, modes, source fallback, executable canaries and no-write assertions remain. Parent-directory mode and uninstall assertions still cover the entire `.cocolo-bytecode` tree.
- `test_verified_bytecode.test_product_install_verify_update_and_uninstall_cache`: old update silently rebuilt a tampered published folder → update must refuse plainly and preserve the tampered bytes; explicit cache removal then permits a new build at the same digest (U1/U2). The successful verification, deterministic manifest binding and uninstall assertions remain.
- `test_host_commands.ProtectedCopyTests.test_the_copy_is_private_complete_and_bound`: old exact compiled file set under `.cocolo-bytecode/` → same manifest-enumerated exact set under `.cocolo-bytecode/<copy digest>/` (U1/U4). The exact source set, binding, permissions, inventory and manifest hash assertions remain.
- `test_installer.WriteReportTests.test_a_real_failure_partway_reports_the_writes_made_before_it`: old fifth write fault meant four source files and only four reported writes → fault remains on the fifth source write, after the complete verified folder is published; the exact report must contain that folder’s complete persisted files plus exactly four source writes (U2). Every reported digest is still compared to disk; no partial cache is accepted. Separate U2 tests inject failure during compilation and persisted-folder verification and require unchanged prior files and no temporary output.
- New lifetime tests distinguish a service-lifetime scope from the older startup-only `pin_runtime_copy` scope. No existing bootstrap flag, socket, sandbox, refusal, store-byte-equality, stop-proof or timing assertion was relaxed.
- `test_host_commands.ProtectedCopyTests.test_status_is_stale_unless_rule_copy_and_project_all_match`: old parent inventory exactly `[current digest]` → exactly `[current digest, .pins]`, with `.pins` containing exactly the current digest’s `.lifetime` marker (U3). Empty stray directories still must be removed. This records the durable pin protocol, rather than hiding it from the inventory assertion.

## Round 3 — S13H-S1..S5

- Protected copy exact inventory: source-digest cache path → source-digest/interpreter-key cache path, still exactly every manifest-enumerated file, no extras (S4). `.pins` exact inventory additionally requires the external source/artifact install record (S1); file/dir mode assertions remain exact.
- Restored “the copy's name is the digest of every file it runs” in S13H form: exact source/compiler digest AND byte-for-byte fresh compilation of every runtime/stdlib pyc, plus an independently located trusted source/artifact install record (S1). This strengthens the round-1 source-only assertion gap.
- `test_versions_are_immutable_and_verify_selects_installed_source`: source digest equals `new.name` → equals `new.parent.name`, AND interpreter key equals `new.name` (S4). Immutable old bytes, version exclusion and complete deletion assertions remain.
- New upgrade fixture mocks both interpreter identity and its magic together to model a real changed interpreter; production magic/source/hash assertions are unchanged.
- The launch delegation assertion retains `check_bytecode=False`: it now means no fresh compile on start; external binding, every bytecode digest and exact inventory are always checked (S1/S5).

- Updater stop-proof witness: `old.name` → `old.parent.name`, retaining proof of the entire source version's deletion (all interpreter folders). Newer-version refusal canary remains a sibling source version; the audit now checks both the source-digest component and the interpreter-key component, rather than only the former source component (S4).
- The new interpreter-change fixture runs setup again when switching back, to rebind the standalone install manifest; immutable original bytes and successful fresh verification remain required. No existing assertion is weakened.

- The unchanged installer exact write-report and directory-identity assertions exposed the nested-folder journal key collision; code now preserves the interpreter key while re-keying journal entries. No expectation changed.
- LOW-4 extends to Git selection and session parsing with TMPDIR absent. Their new negative probe witnesses fail against the old gettempdir calls; no prior Git/session isolation assertion changes.

## Round 4 — S13H-S6..S8

Every pre-existing method in both changed test modules is AST-identical to round 3; no assertion, fixture or bootstrap flag pin was changed. Four methods are additions: collector launch authority (including the four-record rewrite, historical records, fresh-compile-free launch and refused poisoned re-recording), constant project-scoped metadata work with unrelated corrupt records, explicit-project clone pin lookup, and rejection of protected-container lookalikes. `round-4-evidence.json` records red and green outcomes and the blocked native checks.

## Decision 427 — active-child takeover test redesign (test-only)

No existing assertion changed or removed in `test_bytecode_takeover_native`. Added: in the active-child case the archived service is replaced, after setup, by one started exactly as the installer starts it (`World.real_service`: real trusted interpreter, `-I -B -S -X pycache_prefix=/dev/null`, the installed launch copy's `project_host.py`, `--state-root`, `--project-root`; no `boot.py`). The test asserts its argument line has the isolation flags and no `boot.py`, that it serves, and that it is the only service before the update. The old service is then stopped by the update (proof passes), and the existing assertions (old folder kept until the service is gone, ended as `run_lost`, folder removed, no changed source) judge it. Harness: `scripts/e2e_support.py` `World.real_service` + an interposer (account database answers with the World's home, machine `claude`/`codex` hidden from `access`), applied by environment to that one process, as the stand-in did. No product check changed. Unrelated lint: unused `os` import removed from `test_bytecode_update.py`.

## Round 6 (S13H-S9 MED-1, LOW-1, LOW-2)
- tests/test_verified_bytecode.py `_process` helper (added in cc4fea8b, used by the two S13H-S9 run-folder tests): old -> a fresh module only; new -> also sets `_scratch_base` to the test's parent folder and `_location_problem` to None. Reason: LOW-1 requires the run folder to lie inside attest.scratch_base(); the tests keep every assertion unchanged.
- No other assertion changed or removed. New: test_body_only_plant_in_run_folder_is_caught_by_the_final_fresh_pass, test_run_folder_symlink_swap_or_outside_private_base_is_refused, test_run_folder_key_binds_the_interpreter_identity, test_setup_final_proof_fails_on_a_body_only_plant_and_removes_the_unproven_folder.

## Round 7 (S13H-S9a..S9d: MED-1 every exit, LOW-1 residual, LOW-3, LOW-4, LOW-5)
- packages/codex-agents/tests/test_verified_bytecode.py `_process` helper: old -> fresh module, `_scratch_base` = test parent folder, `_location_problem` None; new -> also `_run_layout = lambda parts: True`. Reason: S13H-S9d requires the exact `agent-orchestration-owner/setup-<12 hex>/compiled` layout, and the older S13H-S9 tests use their own folder names; every assertion is unchanged.
- test_setup_final_proof_fails_on_a_body_only_plant_and_removes_the_unproven_folder: one more mock in its `with` (`_run_layout` -> True, same reason); no assertion changed.
- Behaviour change, no test assertion involved: `install.py verify-bytecode` on a project with no install manifest no longer raises "the install manifest is missing"; it still proves the release folder and any protected copy (S13H-S9a). No existing test pinned the old refusal (grep).
- The wizard's clean-finish proof (round 6, no test) now runs whenever a project is recorded, not only with install_applied.
- No other assertion changed or removed. New: test_final_proof_fails_closed_on_an_unexpected_error, test_final_proof_still_proves_the_release_folder_when_nothing_was_installed, test_scratch_base_executes_attest_only_from_the_clone_layout, test_run_folder_must_have_exactly_the_setup_layout (all in test_verified_bytecode); new module tests/test_setup_bytecode_exit_proof.py (10 tests: clean finish, skip-install + Quit, Ctrl-C, back to the main menu then Quit, failed update step, failed install after prepare-bytecode, passed proof keeps the status, no persisting command -> no proof, record set/never reset, proof that cannot run).

## Round 8 (S13H-S9e..S9h: MED-2 on-disk record, LOW-A, LOW-B, LOW-C; LOW-5 text)
- packages/codex-agents/tests/test_setup_bytecode_exit_proof.py `Screen.run_cmd` (the stand-in terminal): old -> no `timeout` keyword; new -> accepts `timeout=None`, appends it to `self.timeouts`, and notes in `self.records_seen` whether `self.record` exists when each command starts. Reason: S13H-S9h passes the proof's time limit to the terminal; the stand-in must accept it. No assertion changed.
- Same module, `WizardExitProofTests.setUp`: new -> patches the clone bytecode_runtime's `record_home` and `_account_home` (only when the module has them) to a temporary account home, so the wizard's S13H-S9e records never touch the real ~/.codex. The 10 round-7 tests pass with this setUp both on c627a424 and on the new code; no assertion changed.
- tests/wizard_direct_driver.py `_DirectTerminal.run_cmd`: old -> no `timeout` keyword; new -> accepts `timeout=None` (ignored: launches are emulated). Reason: without it every direct-driver run's exit proof raised TypeError ("could not be checked"); no assertion changed.
- Behaviour changes with no test assertion involved: `install.py verify-bytecode` now (S13H-S9f) reports a manifest that cannot load or a target that cannot be opened as "the bytecode check failed (...)" after removing what it could not prove (before: the raw "invalid install manifest" / "target is not a stable directory" with nothing removed), and with no manifest an existing installed bytecode folder is removed and the proof fails. `learning-status` gained the `bytecode` field (null unless the record exists). Every command the wizard starts now begins with SIGINT/SIGTERM/SIGHUP at their default action (they were inherited, SIG_IGN only during the proof and cleanup). Grep: no test pinned any of these.
- No other assertion changed or removed. New: test_verified_bytecode test_unproven_record_makes_a_protected_copy_and_the_clone_run_from_source, test_unproven_record_is_private_atomic_and_needs_the_account_home, test_status_names_the_fix_while_the_record_exists (S9e), test_final_proof_fails_closed_when_the_target_or_manifest_cannot_be_loaded, test_final_proof_removes_an_installed_folder_no_manifest_binds (S9f); test_setup_bytecode_exit_proof test_the_record_is_on_disk_before_the_first_persisting_command_starts, test_the_record_is_removed_only_by_a_passed_proof, test_a_record_left_by_an_earlier_run_is_proven_first (S9e), test_a_second_signal_before_the_exit_proof_cannot_skip_it (S9g), test_the_proof_has_a_time_limit_and_a_timeout_fails_closed, ProofProcessTests.test_a_command_is_stopped_at_its_time_limit, ProofProcessTests.test_a_command_never_inherits_ignored_signals (S9h).

## 0.8.75 S13h regression fixes (full-run triage, reviews/040-full0875/TRIAGE.md)
- No existing assertion changed or removed. New tests: test_run_network ProxyContainerTests.test_the_proxy_program_runs_exactly_as_the_container_launch_line_runs_it (CN-2); test_health_ledger_fix JsonLoaderDeepNestingTests.test_release_preparation_treats_a_deeply_nested_install_manifest_as_unreadable and test_runtime_copy_check_reports_a_deeply_nested_copy_manifest_as_a_plain_problem (S9-HM4-4); test_verified_bytecode test_git_pin_follows_a_tmpdir_change_without_a_tmp_probe (S13H-S5, S13d-2).
- Moved verbatim, no assertion touched (decision 423/439 precedent): test_billing_gate -> + test_billing_gate_named (BR16..BR19 named cases, ServiceMatrix, BR21, BR22; 191 tests = 107 + 84, 24 skips = 12 + 12); test_project_start -> + test_project_start_backoff / _drain / _stranded (38 tests = 15 + 6 + 8 + 9). Requirement links 3227 -> 3231 (the 4 new links above; none lost after normalising module names). Stale moved check names (30) were removed from scripts/test-requirements.json before regenerating (GEN-1 keeps committed checks).
- Registry: scripts/test-budget-debt-0850.json retired `codex:tests.test_billing_gate` (78.58) and `codex:tests.test_project_start` (183.4): every part is now held to the 60 s scenario budget (no ceiling raised). New modules registered in test-layers (scenario), test-stages (integration), test-timings (per-test keys renamed to their new module).

- TESTSPEED round 2 (decision 490): no assertion changed, added or removed; test methods moved verbatim between modules (see STATUS.md).

## 0.8.75 merge-review fixes (decision 494)
- No existing assertion changed or removed. New tests: test_host_commands_cli test_a_copy_whose_cache_a_failed_proof_removed_still_serves_from_source (S13H-S9i), test_a_protected_command_verifies_the_copy_without_compiling (S13H-S9j); test_setup_bytecode_exit_proof test_update_rebuilds_a_copy_cache_a_failed_proof_removed_and_the_next_proof_clears_the_record (S13H-S9i); test_b4t_takeover_owner SetupRerunCommandTests test_SUW_3a_* (3 sites), test_SUW_3b_cli_replies_for_a_project_carry_the_quoted_project, test_SUW_3c_the_status_bytecode_line_quotes_the_project.
- Behaviour change with no assertion involved: a protected copy with no `.cocolo-bytecode` folder at all now passes `runtime_copy_problem` and `launch_target_problem` (before: "bytecode verification failed: ... No such file"); grep found no test pinning the old refusal. CLI JSON replies for a command with `--project-root` now carry the quoted project path after every bare `./setup.sh --update` (tests asserting `assertIn('./setup.sh --update', ...)` still hold; exact-equality tests of these texts are on service replies, not CLI output).
