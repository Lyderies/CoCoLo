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
