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
