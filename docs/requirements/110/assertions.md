# Group 110 fix round 2 (D1686): existing assertion changes, all owner-approved

Each row: file, old -> new, reason. The owner approved exactly these in D1686.

1. packages/codex-agents/tests, nine update tests. Reason: 0.8.101 (434330e8f) deliberately defers the collector start from
   `UpdateTakeover.run()` to `installed()`.
   - test_b4t_native: `test_B4t_A1_idle_predecessor_updates_without_process_proof`, `test_B4t_A1_idle_predecessor_with_native_identity_updates_without_a_signal`,
     `test_same_user_impostor_with_expected_arguments_is_the_only_signal_target` (via run_stub), and
     `test_same_user_impostor_with_unchanged_entry_hash_and_held_lock_refuses_adoption` (via run_stub, resumed attempt):
     `assertEqual('account_done', run_owner_takeover(...)['phase'])` -> `assertEqual('authorized', ...)` followed by the installer's
     `installed` step (`run_installed_takeover`, new helper in tests/support.py, reads a fresh plan as the CLI does) which must reach 'installed'.
     The resumed attempt of the held-lock test now builds its operations from a fresh `read_plan` intent as the CLI does (the stale
     first-attempt intent raised takeover_unfinished against the journal the first attempt left).
   - test_b4t_native_kill `test_same_user_impostor_ignoring_TERM_is_KILLed_after_bound` (runs test_b4t_native.run_stub): same change as above.
   - test_b4t_native_p68 `test_B4t_0869_idle_real_P68_service_from_its_launch_copy_is_stopped_by_its_stop_op`: 'account_done' -> 'authorized', then installed.
   - test_s37g_native_close_after_update `test_R8b_8a_...`: 'account_done' -> 'authorized', then `install_update` (installed step) before `finish_update`.
   - test_upd0888_handover_stop UPD_0888_14: `'account_done'` -> `'authorized'`; `calls == ['adopt_ledger','authorize','start_collector']` ->
     `['adopt_ledger','authorize']` (start_collector runs inside the later `installed()`, whose existing `calls[3:] == ['finish']` still holds).
     UPD_0888_16: `(0, True, 'account_done')` -> `(0, True, 'authorized')`; the health check moved after the `installed` action.
   - Fixture only, no assertion: these harnesses start the collector with the test-home launcher and install no protected runtime copy,
     so the 0.8.102 writer proof (`verify_collector` / `verify_account_writer`) is replaced by a no-op in the installed step
     (support.run_installed_takeover, UPD_0888_14 operations, UPD_0888_16 patch of collector_runtime.verify_account_writer).
2. tests/test_login_start.py test_E1_10: `["--state-root", str(state)] == started[0][-2:]` ->
   `["--state-root", str(state), "--startup-lock-fd"] == started[0][-4:-1]` and `started[0][-1].isdigit()` (0.8.102 tail).
3. packages/codex-agents/tests/s15-cap-shape-updates.json: `attestation_capture.py::sweep` `new` (checks 2, old ends text) -> current shape
   (checks 3, ends text with the D1657 round 2 supersession deferral sentence); added `update_takeover.py::installed`
   (old = c29c2473 shape: checks 1, "Phase ordering only..."; new = current: checks 0, "From authorized, account readiness must precede account_done...").
4. packages/claude-agents/tests/test_previous_release_catalogue.py `test_the_shipped_catalogue_is_accepted` and
   `test_cl1_a_catalogue_up_to_2_mib_is_accepted`: `assertEqual(53, ...)` -> `assertEqual(54, ...)` (0.8.107 record added).

## Product changes (test first)
- S12T-STARTUP-1 amended (tests/requirements/s12t.json): `collector_startup` removes a leftover endpoint only when it is a Unix socket
  with no listener (connect refused), under the startup and writer locks with the writer free. Regular file, symlink, live socket stay refused.
  New tests in test_collector_startup_guard (dead socket removed, live socket refused and kept, regular file refused and kept); the existing
  `test_a_present_endpoint_is_refused` is unchanged. Red: the dead-socket test errored on the old guard.
- Failed-update rollback (test_e2e_dupd1_upgrade_journey_rollback, unchanged, red before: 271 differing files then PublicationUnconfirmed):
  (a) scripts/install.py rollback saves folder modes and recreates a removed folder with its saved mode (a private 0700 bytecode folder came
  back 0755, so setup's exit proof removed all installed bytecode); (b) new native op `discard-candidate-bytecode` (packages/codex-agents/scripts/install.py),
  run by setup after a failed install on an existing install, removes the release's prepared candidate bytecode the restored manifest does not bind;
  (c) setup_wizard/handover.py accepts a published hand-over whose project candidate was discarded (protected copy and records present) and prepares it again.

## Fixture refresh (not an assertion change; for the primary to read)
- packages/codex-agents/tests/golive_spawn_inventory.json: seven `module_ast_sha256` values refreshed (cli.py twice, collector_runtime.py,
  core_api.py, git_admission.py, runner_store.py; the fix/110-s and fix/110-m changes had left it stale, so
  test_golive_git_inventory failed on the merged branch). Only hashes changed: no spawn call site was added, removed or altered.

## Fixture narrowings (not assertion edits; added after the D1688 review found them undisclosed)
Each narrows what a passing test proves; none removes an assertion. Listed so the owner has seen them.
5. packages/codex-agents/tests/test_upd0888_handover_stop.py `test_UPD_0888_14_...`: `self.operations.read_preflight` is replaced by a read of the
   journal the hand-over left (`TakeoverJournal(...).read()`). Reason (the test's own comment): installed()/complete() must read the journal the hand-over left, while the
   real planning read returns the earlier stub's intent.
   Narrowing: the planning/intent consistency read is not exercised by this test (the planning pass is exercised by `read_plan` in
   `handover_journal`, and in the real command by UPD_0888_16).
6. packages/codex-agents/tests/helper_pins.py `prepare()`: the requested runtime digest is replaced by the real current digest
   (`digest = _REAL_RUNTIME_DIGEST`). Reason: a test playing an earlier version swaps the recorded digest, and the only protected copy that
   exists is this package's own. Narrowing: such a test cannot show that a copy is prepared under the swapped digest.
7. packages/codex-agents/tests/test_s18_security_corrections.py `FollowUpTests.test_codex_layers_rechecked_immediately_before_spawn_with_one_snapshot`:
   `codex_agents.child_launch.check_codex_personal_instructions` is mocked to return None. Reason (S47E): that check needs a real Codex home and
   the test's subject is the layer recheck. Narrowing: this test does not cover the personal-instructions check (covered by its own S47E tests).
8. The four writer-proof substitutions (tests/support.py `run_installed_takeover`, UPD_0888_14, UPD_0888_16, tests/test_install_journal.py) stand in
   for the protected-copy writer proof, which these harnesses cannot install. D1688 correction: each is now a mock and the test asserts the proof step
   is reached (installed() calls it twice from `authorized`: after the start and as the retry-safe recheck; once from `account_done`).
   The real proof (pass and refusal) is exercised by tests/test_b4t_takeover_owner.py
   `test_live_writer_must_answer_for_this_build_and_account_before_advancement` and
   tests/test_collector_first_response.py `test_protected_launch_survives_interrupted_acknowledgement_without_replacement`.

## D1688 corrections (this branch, fix/110-ac): additions only, no assertion changed or removed
- UPD_0888_14 now also asserts the full ordered call list `[adopt_ledger, authorize, start_collector]` after installed() and
  `[adopt_ledger, authorize, start_collector, finish]` after complete() (the existing `calls[3:] == ['finish']` is kept).
- test_golive_imports `test_whole_history_refuses_over_bound_and_recovers` (existing, unchanged) was RED on the batch head
  (`_scan_max_id` no longer refused); it passes again with the carry cap.

## D1692 primary-decided (tests new in unit 110, never accepted or merged; no owner approval needed; no assertion changed)
Every dead-socket test in test_collector_startup_guard(_socket) was written in unit 110 (2148857b1, d02ca4eff). Fixture lines, each `LearningLedger(self.state).close()` as the first line of the test
(creates the writer lock file a crashed collector leaves behind), old -> new:
9. (D1689) test_a_leftover_socket_with_no_listener_is_removed_and_startup_proceeds: no fixture -> `LearningLedger(self.state).close()` before the dead socket is made. Reason: the dead-socket cleanup now refuses when collector.lock is absent
   (S12T-STARTUP-1, the writer lock cannot be held); a real crashed collector leaves that file behind. Assertions unchanged.
10. (D1689) test_a_socket_replaced_between_inspection_and_removal_is_refused_and_left: none -> fixture line.
11. (D1689) test_a_connect_timeout_or_other_error_is_refused_and_the_socket_kept: none -> fixture line.
12. (D1692) test_a_socket_with_a_live_listener_is_refused_and_kept: none -> fixture line (it passed through the absent-lock refusal and did not certify the live-listener probe).
13. (D1692) test_a_symlink_to_a_dead_socket_is_refused_and_left_in_place: none -> fixture line (same reason; certifies the symlink refusal).
14. (D1692) test_a_symlink_to_a_live_socket_is_refused_and_left_in_place: none -> fixture line (same reason).
(test_the_writer_lock_is_held_while_the_dead_socket_is_removed has had its fixture line since d02ca4eff.) Red/green proof of 12-14 is in STATUS-ac.md.

## D1690 moves (layer guard; corrected by D1692)
The unit/component layer guard (scripts/test_worker.py `Guard`; applied by tools/heavy-run.sh full shards, not by tools/run-tests.sh) refuses a process or a socket.
14 existing tests were relocated (6 scope/mount/reply + 8 collector) with decorators and bodies as they stood; one more collector test is NEW (D1689). Each new class
subclasses the original (fixtures inherited) and masks every other inherited test. New modules are scenario/integration in scripts/test-layers.json, test-stages.json, test-timings.json.
Requirement links come from the unchanged decorators; stale old ids were removed from scripts/test-requirements.json (the generator keeps committed checks).
- Counts: 6 scope/mount/reply tests and 5 collector tests were byte-identical at the move (the 5 are the live-listener, two symlink, writer-appears and lock-held tests); 3 collector tests already had the lock fixture line from unit 110; the 3 symlink/live-listener tests gain it in D1692.
- test_golive_scope.BillingScopeTests.test_g2_release_never_reads_unknown_custody_as_absence -> test_golive_scope_process.BillingScopeProcessTests.(same name)
- test_golive_mounts.MountPlanTests.test_project_inside_home_with_real_socket_plans -> test_golive_mounts_socket.MountPlanSocketTests.(same name)
- test_reply_shape_lanes.ReplayBoundaryTests.{test_timeout_and_coordinator_exit_reap_owned_children_and_grandchildren, test_nonzero_crash_truncation_and_oversized_output_fail_closed,
  test_one_real_module_discovers_and_completes_all_ordered_cases, test_real_frame_is_separate_from_real_owner_responses} -> test_reply_shape_lanes_process.ReplayBoundaryProcessTests.(same names)
  (the brief named only the first; the other three also start processes and fail the same guard)
- test_collector_startup_guard.CollectorStartupGuardTests -> test_collector_startup_guard_socket.CollectorStartupGuardSocketTests, same names:
  - lock fixture line already from unit 110 (D1689): test_a_connect_timeout_or_other_error_is_refused_and_the_socket_kept, test_a_socket_replaced_between_inspection_and_removal_is_refused_and_left,
    test_a_leftover_socket_with_no_listener_is_removed_and_startup_proceeds (item 9 in "D1692 primary-decided")
  - byte-identical at the move, fixture added by D1692: test_a_socket_with_a_live_listener_is_refused_and_kept, test_a_symlink_to_a_dead_socket_is_refused_and_left_in_place, test_a_symlink_to_a_live_socket_is_refused_and_left_in_place
  - byte-identical, unchanged: test_a_writer_that_appears_after_the_probe_is_refused_busy_and_the_socket_kept, test_the_writer_lock_is_held_while_the_dead_socket_is_removed (its own fixture line comes from d02ca4eff)
  - NEW from D1689 (not an existing test): test_a_dead_socket_is_kept_and_refused_when_there_is_no_writer_lock_file_to_hold

Helper digest (not an assertion change): installed_helpers.HELPER_DIGESTS['cli.py'] b95843c2... -> e4316f0c... (cli.py changed in 110-S 1359c6a30); b95843c2... appended to HELPER_DIGEST_HISTORY
(precedent 133fd56e4); 0.8.108 runtime digest e076da6a... -> 437855d9... (never installed, in-place as d02ca4eff/c449fc26c).
