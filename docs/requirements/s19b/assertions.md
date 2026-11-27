# S19b assertions changed

Three existing assertions changed, each following decided requirement S19b-3 (decision 448: "collector registers
health_vm"; STATUS.md named "test_health_containers wiring names" as the place it lands). Nothing was removed or
weakened; each list gains HM-5's check name `vm`, registered after `resources`, and its state is `ok` with the
container switch off (no podman call, no finding):

- packages/codex-agents/tests/test_health_containers.py CollectorWiringTests
  .test_HM_1_9_the_collectors_health_monitor_carries_the_containers_check_over_its_state_root:
  old `['self_check', 'containers', 'workspaces', 'resources']` -> new `[..., 'resources', 'vm']`;
  old `{'self_check': 'ok', 'containers': 'ok', 'workspaces': 'ok', 'resources': 'ok'}` -> new `{..., 'vm': 'ok'}`.
  The quiet-pass assertion (`[] == view['findings']`) is kept unchanged and now also covers `vm`.
- packages/codex-agents/tests/test_health_monitor.py SweepTests
  .test_HM_0_5_a_collector_with_only_its_own_checks_is_healthy:
  old `['self_check', 'containers', 'workspaces', 'resources']` -> new `[..., 'resources', 'vm']`; its
  `[] == view['findings']` is kept.

Behaviour kept for callers (no assertion changed): `machine_init_args` / `vm_plan` add `--update-connection=false`
before the name (S19b-5); the existing S19 tests read `--volume`, the sizes and the last item, all unchanged, and
test_setup_vm_step still pins setup's plan equal to the runtime's. `ContainerRuntime(unavailable=None)`,
`launcher_for(..., machine=None)`, `ContainerCheck(machine=)` and `ResourceCheck(vm=)` keep their earlier meaning for
the values they took before (a callable is new).

Registry change (tests/lifetime_caps.json, not an assertion): the entry `user_settings.py::load` (bytes, 4096-byte
read, test test_shared_settings_byte_cap_rejects_valid_json_one_byte_over) is renamed `user_settings.py::_read` with
the same kind, limit and test, because S19b moved the read into `_read` unchanged; three new entries are added.

## Round 2 (S19b-2c)

No assertion changed or removed. One fixture changed, following S19b-2c (a started container carries the machine it
was started on): test_container_machine_wiring LauncherTests.test_the_factory_binds_the_runtime_and_the_watchdog_to_the
_stored_machine builds its StartedContainer with `machine=runtime.machine`; its assertions (`argument['machine'] ==
'cocolo'`, no `--connection` in `global`) are unchanged. Record shape: a container launch entry may carry `machine`
(a CoCoLo machine name); entries without it (all earlier ones) read as before and keep their exact keys.

## Round 3 (S19b-2d)

No assertion or fixture changed. Test code only: TransitionTests' setUp/helpers moved into a base class
`MachineLaunchCase` (unchanged), shared with the new RecoveryIsolationTests; the fake gains a per-machine `down` set.

## Round 4 (S19b-2e)

No assertion changed. Behaviour change for callers: `container_runtime._listing` (list_runs, list_project) now refuses a listing with any row not of podman's shape, where it used to drop rows that were not objects or had no label map; every listing module (container_runtime, container_stop, health_containers, container_recovery, run_network) passed unchanged. Test code: MachineLaunchCase prepared/start take an optional bridge run id; recovery helpers moved to RecoveryCase.
