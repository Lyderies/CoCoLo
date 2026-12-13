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
