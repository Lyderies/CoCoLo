# 108 assertions (none removed)

Added: test_d1673_the_attach_child_runs_with_the_runners_podman_environment (test_s26_container_dispatch).
Changed (version bump only, same pattern as 0.8.107; old -> new):
- test_runtime_release, test_s47d_claude, test_upd0888_older_install_bytecode: version '0.8.107' -> '0.8.108'; releases tail list gains '0.8.108' ([-15:] -> [-16:]);
  new assertions pin releases['0.8.107'] = 9d92bce0... and differs from the current digest; s47d: current digest equals releases['0.8.108'] (was '0.8.107').
- test_b4t_takeover_store floor '0.8.107' -> '0.8.108'; test_b4t_native_p69 floor/docstring text '0.8.107' -> '0.8.108'.
- golive_spawn_inventory.json: module_ast_sha256 of the three changed modules (and the one entry reorder of learning_engine's _verify_payload key).

R2 (D1673, primary): test_container_stop.WatchdogTests.test_the_launcher_gives_the_watchdog_the_container_and_podman_environment.
The assertions are unchanged (`HOME == '/var/empty/cocolo-home'`, `XDG_RUNTIME_DIR == '/run/user/501'`). The runner is now built
inside that patched environment, and `watchdog_config` is called under a different one ('/var/empty/changed-later', '/run/user/999').
None removed.

R3 (D1674): fixture change only, assertions unchanged. test_container_recovery.EARLIER_SERVICE (child script intent: minimal lease and
`storage_evidence=b"{}"` -> `real_probe.readable_intent(launcher)`); RealRecoveryTests.test_real_an_intent_with_no_container_is_settled
(`write_intent(...)` -> `real_probe.readable_intent(...)`); test_health_containers.RealPodmanTests.test_real_an_orphan_cocolo_test_container_is_stopped_and_removed_and_a_live_one_is_kept
(live intent `write_intent(launcher)` -> `real_probe.readable_intent(launcher)`). Unchanged: every assertion. None removed.

R4 (D1677): fixture changes only, assertions unchanged. test_container_stop.RealContainerStopTests.setUp (adds `pin_helpers(self)`);
test_container_stop.WATCHED_SERVICE and test_container_launch_journal.DEADLINE_SERVICE child scripts (add `pin_helpers` after the
real_probe import); test_health_containers.RealPodmanTests.test_real_an_orphan_... (live intent gains `self.journal.admitted(...)`).
Every assertion unchanged. None removed. New (non-real): RealRunProtectedCopyPinTests (2 tests), RealOrphanFixtureAdmissionTests (1 test).

D1680 (fix round 1): fixture change only. test_s26_container_dispatch.DispatchTests.test_d1673_the_attach_child_runs_with_the_runners_podman_environment:
the runner-construction patch now also removes CONTAINER_SSHKEY from the ambient environment (`os.environ.pop`); every assertion unchanged. None removed.
New (non-real): test_d1680_the_watchdog_config_environment_is_the_runners_snapshot_and_a_copy, test_d1680_an_injected_runner_leaves_the_attach_environment_unchanged,
test_d1680_the_podman_names_never_overlap_the_names_the_child_launch_strips.
R3 (D1680 F4) covers `test_container_recovery.RealFixtureCustodyTests` (2 tests, registered in test_container_recovery's load_tests list) as well as the three fixtures above.
