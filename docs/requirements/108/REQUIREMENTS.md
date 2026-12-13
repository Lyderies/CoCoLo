# 108 attach child Podman environment (D1673)

- ATTACH-ENV-1: the container attach child (`podman logs --follow` / `wait`, started by `owned_execution`) runs with the
  same Podman client environment as every other podman command of its runtime (D1659): every `PODMAN_ENVIRONMENT` name is
  removed from the child's environment, then exactly the runner's snapshot (`SubprocessPodman`, captured at construction)
  is added, whatever `os.environ` holds when the child starts.
- ATTACH-ENV-2: names that are not Podman names keep the old behaviour (`without_cocolo_variables(os.environ)`; CoCoLo's
  own variables removed; `COCOLO_RUN_TAG` set to the run's tag).
- ATTACH-ENV-3: the snapshot is exposed as a copy (`SubprocessPodman.client_environment()`,
  `ContainerLauncher.client_environment(started)`); `watchdog_config` reads the same accessor.
- Evidence: reviews/040-107-remaining/diag3-lines.txt (control repo) lines ~41-50: attach `podman logs --follow` failed
  ("unable to connect to Podman socket ... no such file", exit 125) under a changed HOME while the container exited 0.

## R2 (D1673, primary): the watchdog gets the same client environment
`ContainerLauncher.watchdog_config` hands the detached watchdog the podman client's snapshot (`client_environment()`),
captured when the client was built, not the launching process's environment at launch time. Found by the real run of
0.8.108: `WatchdogTests.test_the_launcher_gives_the_watchdog_the_container_and_podman_environment` (real-podman only)
built the runner outside the patched environment. The test now builds it inside the patched environment and launches
under a different one; its HOME and XDG_RUNTIME_DIR assertions (unchanged values) prove the snapshot, not the launch environment, is used.

## R3 (D1674): real-Podman recovery and health fixtures write readable custody
The real-Podman recovery tests and the real orphan-health test write their journal intents through
`tests/real_probe.readable_intent` (sealed storage evidence, full lease binding, identity decided, as the unit fixtures'
`complete_recovery_intent` does), so they exercise recovery and the live-intent check rather than `readable_custody`'s refusal
of `storage_evidence=b"{}"`. Non-real test: `test_container_recovery.RealFixtureCustodyTests` (helper output passes `readable_custody`).
Test-only; no product change.

## R4 (D1677): real-Podman stop and health fixtures pin the protected runtime copy and admit their live intent
Found by the real run of 0.8.108. Test-only; no product change (the product refuses correctly).
- R4a: `test_container_stop.RealContainerStopTests` runs `bridge.run_child` in-process from the source tree, where
  `installed_helpers.protected_helper('codex_agents/process_tree.py')` raises "no trusted protected runtime copy", so the watchdog
  start aborted (`watchdog_unavailable`) and the run ended as `run_ended`. Its `setUp` now calls `pin_helpers(self)` (as D1651 did for
  `RealContainerLaunchTests`).
- R4b: the service child scripts (`WATCHED_SERVICE` in test_container_stop, `DEADLINE_SERVICE` in test_container_launch_journal) now call
  `pin_helpers` in the child, after `from tests import real_probe` (it captures the account's Podman environment at import, before the pin
  replaces HOME) and before the runtime is built. Cause read in code: both children import the source-tree `codex_agents` and start the
  watchdog (`bridge.run_child` / `launcher.start`) with no pin. Not run live here (no real Podman for builders).
- R4c: `test_health_containers.RealPodmanTests` live intent was written by `readable_intent` but never admitted, so `intent_verdict` graded
  it INTENT_UNCERTAIN ("its admission (deadline) is not recorded") and the check reported `live_intent_unverified` instead of leaving it
  running; the test now calls `journal.admitted(...)` as the unit fixture (line 114) does. The orphan's own path (no entry -> stop) is unchanged.
- R4d: non-real guards `test_container_stop.RealRunProtectedCopyPinTests` (R4a, R4b: setUp of both in-process real classes and both child
  scripts, with import order) and `test_health_containers.RealOrphanFixtureAdmissionTests` (R4c). Red before the fix (3 failures), green after.
