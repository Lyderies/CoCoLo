# H-N09 status (builder b-n09, branch fix/111-n09, base af4adf031)

State: built and unit-green; containers stay off; ACTIVATION_BLOCKERS unchanged; version unchanged (0.8.110).

## What existed before (inspected first)

- `container_runtime.inspect_machine` already reads the guest's `/proc/mounts` inside CoCoLo's machine (bound
  `podman machine ssh`), and `machine_refusal` refuses any share but exactly the root by podman's virtiofs tag,
  any nested mount and any second share or alias of it; `machine_workspace_root` refuses home/above and roots
  outside the base. Effective container mounts are read back against the spec (`_check_and_open`).
- `runner_store` (U6c) has a plan-only share/mount layout (`build_plan`, `validate_effective`, VM branch refusing
  pending an adapter) and the store/sibling identity scans; `login_store.workspace_plan` refuses workspace/state
  overlap. Not changed here.
- Missing: any check that the shared root keeps out of the state root and the host's private scratch; egress
  records under the state root (container_launch.py:324, run_network.py:435/682) with the policy lock inside the
  proxy-mounted folder; no runner-write mount plan object; host_scratch_base started a getconf child per call.

## Built (requirement -> test, red -> green)

- GL-CON-10 / GL-STORE-1(a) egress: `egress_paths`, `networks_for_runtime`, `RunNetworks.authority_dir`,
  `network_policy` -> SharedRootLayoutTests.test_production_egress_records_are_outside_the_state_root (red on the
  assertion "egress records must not be under the state root"), test_machine_egress_records_live_in_the_one_shared_root,
  test_egress_records_inside_state_or_private_scratch_are_refused.
- GL-CON-1 / GL-CON-10 / GL-STORE-1(b,c) guest adapter: `guest_layout_refusal`, `protected_roots`,
  `overlaps_protected`, wired into `ContainerRuntime._machine_refusal` (every create on a machine) and
  `health_vm.VmCheck._check` -> test_vm_guest_adapter_refuses_extra_aliased_and_protected_shares,
  test_guest_adapter_refuses_incomplete_or_unreadable_guest_inspection,
  test_production_machine_check_and_health_check_use_the_guest_adapter,
  test_engine_mount_table_refuses_extra_aliased_writable_and_unreadable_mounts (`engine_mount_refusal`, `share_layout`).
- GL-LAUNCH-1 runner-write plan: `RunnerWriteMountPlan`, `runner_write_mount_plan`, `validate_runner_write_plan`,
  called in `ContainerLauncher.start` for the runner-write profile only ->
  test_runner_write_mount_plan_differs_from_read_only_only_in_workspace_mode,
  test_runner_write_plan_refuses_store_state_scratch_sibling_or_ancestor,
  test_golive_profiles.RunnerWriteMountPlanTests.test_every_write_launch_validates_the_separate_runner_write_mount_plan_first.
- host_paths.host_scratch_base reads DARWIN_USER_CACHE_DIR by confstr (no child; getconf fallback).

All in tests/test_golive_mounts.py (SharedRootLayoutTests) and tests/test_golive_profiles.py; no new module or ID.

## Open (primary)

- Re-pin: tests/golive_spawn_inventory.json (separate pin commit on this branch, drop it if lanes serialize
  pins) and the runtime digest: tree digest 29db2b40aad30908502249ad6805bf0cff0c2a546e0ccc84840b342d8de2469f
  differs from runtime-releases.json 0.8.110 (installed), so test_runtime_release needs the primary's version
  bump; not refreshed in place.
- Fixture edits in test_s26_container_dispatch.py (assertions.md) need the primary's/owner's read.
- Live probes vm-shares, state-scratch-store-reads-refused, runner-records-unreachable on Mac and Linux
  (LAYOUT.md). Owner decision on the layout and creating the `cocolo` machine (LAYOUT.md).
- runner_store U6c plan still places `egress_records` as the private state folder (now only the authority/lock)
  and its VM `validate_effective` still refuses; wiring it to `guest_layout_refusal` is the integration owner's.

## Outgoing hand-offs

- H-N09-1: docs/requirements/n09/LAYOUT.md "Live probes" 1-3 -> U21 GL-LIVE-1 (live, both platforms).
- H-N09-2: runner_store.validate_effective VM branch -> integration owner (H-U21C-2 lane), unit + review.
- H-N09-3: version bump for the new runtime digest -> primary batch, unit (test_runtime_release).
