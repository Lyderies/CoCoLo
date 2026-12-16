# H-N09 status (builder b-n09, branch fix/111-n09, base af4adf031)

State: fix round 2 of 2 built and unit-green (confirm review reviews/040-n09-confirm-run-20261217-001721, findings
B1-B5; round 1 review reviews/040-n09-review-run-20261216-234950, A1-A5); containers stay off; ACTIVATION_BLOCKERS
unchanged; version unchanged (0.8.110).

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

## Fix round 1 (review A1-A5; requirement -> test, red -> green)

Paths are under packages/codex-agents/native-package/.codex/orchestration/codex_agents/.

- A1 effective mounts on every launch. Existing read-back found and kept: `_start_checks` compares the mounts AFTER
  start (container_runtime.py:2431). New: `_launch_reviewed` (container_runtime.py:2135) reads the created
  container's Mounts back BEFORE start (`_effective_mount_refusal`, :2366) against the exact plan
  (`_planned_mounts`, :2340, now shared by both checks), the protected folders plus the layout's egress and
  login-staging roles (`_child_mount_guard`, :2350) and the root-or-above rule (`_is_or_above`, :1699); refused
  containers are removed and `start` is never sent. `engine_mount_refusal` (:1632) refuses an empty table and
  any bind outside the exact `intended` launch (or, without it, outside the run's own workspace and one bridge
  input leaf); `validate_runner_write_plan` passes the plan rows as `intended` (container_launch.py:169).
  Tests: EffectiveMountReadbackTests.test_effective_mounts_are_read_back_against_the_exact_plan_before_start,
  test_a_planned_workspace_reaching_the_layout_roles_or_private_scratch_is_refused_before_start,
  test_the_machine_layout_names_the_shared_root_roles; SharedRootLayoutTests.
  test_engine_mount_table_refuses_empty_and_extra_otherwise_permitted_binds (all red first: no read-back between
  create and start, launches with egress/login-staging/scratch workspaces started, empty table accepted).
- A2 records. See "Records RunNetworks writes" below. `networks_for_runtime` refuses an existing authority,
  `egress` or records folder that is a link, not this user's or not 0700 (`_require_private_folder`,
  container_launch.py:432). Tests: test_run_networks_keep_every_authority_record_out_of_the_proxy_records_folder,
  test_unsafe_existing_egress_records_folders_are_refused (red first: unsafe folders accepted).
- A3 fail closed. `protected_roots` raises when the scratch base is unknown (container_runtime.py:1594); the
  guest adapter, HM-5, the launch read-back, the write plan and `egress_paths` then refuse.
  Test: test_unknown_private_scratch_fails_closed (red first: "ValueError not raised").
- A4 tests. Identity branch isolated by blinding only the canonical path (`_canonical` patched):
  test_identity_alias_is_refused_when_canonical_paths_differ; networked runner-write:
  RunnerWriteMountPlanTests.test_a_networked_write_launch_validates_the_plan_before_its_network_or_container.
  Each new test was shown failing against a temporary break, then reverted: each identity branch removed; the proxy
  record moved into the records folder; the policy lock moved back to the records folder; write-plan validation
  skipped; the one-run rule, the empty-table refusal and the `intended` comparison each removed; the layout roles
  dropped from the guard; the pre-start read-back removed; the private-folder check removed.
- A5 docs: LAYOUT.md "Proposed versus enforced", "Linux", "Login staging", "Secrets outside the CoCoLo state".

## Fix round 2 (confirm review B1-B5; requirement -> test, red -> green)

Paths are under packages/codex-agents/native-package/.codex/orchestration/codex_agents/. Tests in
packages/codex-agents/tests/.

- B1 every caller of `container_runtime.protected_roots` (grep `protected_roots(`; `enforce_guard._Analysis.protected_roots`
  is an unrelated method of the same name) turns the unknown-scratch ValueError into a plain refusal or report:
  | Caller | Result when the scratch is unknown | Test |
  | --- | --- | --- |
  | container_runtime `ContainerRuntime._machine_refusal` (every launch on a machine) | `guest_mounts_incomplete` refusal | test_golive_mounts ProtectedRootsCallerTests.test_every_protected_roots_caller_refuses_plainly_when_the_private_scratch_is_unknown |
  | health_vm `VmCheck._check` (HM-5) | reported `vm_unreadable` finding, never a pass | same test |
  | container_runtime `_child_mount_guard` via `_effective_mount_refusal` (every launch) | `start_check_failed`, never started, removed | EffectiveMountReadbackTests.test_a_planned_workspace_reaching_the_layout_roles_or_private_scratch_is_refused_before_start; test_golive_profiles ProtectedRootsLauncherTests.test_every_launcher_caller_refuses_plainly_when_the_private_scratch_is_unknown |
  | container_launch `validate_runner_write_plan` -> `ContainerLauncher.start` | plain ValueError -> `invalid_spec` "runner-write mount plan" refusal | both tests above |
  | container_launch `egress_paths` / `networks_for_runtime` -> `ContainerLauncher.start` (networked) | NEW: `invalid_spec` "run network could not be prepared", no network or container (red: ValueError escaped `start`) | ProtectedRootsLauncherTests |
  | same -> `ContainerLauncher._release_network` | None (existing `except Exception`) | ProtectedRootsLauncherTests |
  | same -> health_containers `ContainerCheck._network_maintenance` (HM-1) | NEW: one reported `container_check_failed` finding for that project, other projects still checked (red: ValueError lost the whole sweep) | ProtectedRootsCallerTests |
  Red: the two NEW rows (ValueError raised); the health_vm row by a temporary break (`return []` on the unknown scratch).
- B2 launch-path pin: test_golive_mounts LaunchPathReadbackPinTests.test_every_production_podman_create_or_start_is_a_reviewed_and_read_back_launch
  (AST walk of container_runtime, container_launch, run_network, runner_store): the only `create`/`start`/`run` argv
  literals are `ContainerRuntime.create_arguments` and `_launch_reviewed` (child), `RunNetworks._proxy_arguments` and
  `_ensure_proxy_reviewed` (egress proxy, its own hardened read-back with `before_start=True` before start), and the
  unused U6c `planned_create_arguments` (no production caller); every non-literal podman call is pinned; only `launch`
  calls `_launch_reviewed`, only `_launch_reviewed` calls `create_arguments` and `_effective_mount_refusal`, in the
  order create -> read-back (refusal returns) -> start. Red: a planted `_podman(["start", ...])` in container_launch.
  Stop failure after a refused read-back: EffectiveMountReadbackTests.test_a_refusal_after_create_whose_removal_fails_is_never_started_and_says_so.
  What the code does: never starts; returns the failed StopResult as the refusal's cleanup (the launcher then keeps
  custody, `may_exist`); the message no longer claims "removed" (red: it said "refused and removed").
- B3 EffectiveMountReadbackTests.test_a_runner_write_launch_whose_effective_mounts_differ_from_its_plan_is_refused_before_start
  (workspace_writable=True; workspace read-only, extra, second writable, replaced, marker writable). Red by a temporary
  break (read-back skipped for writable launches).
- B4 `_effective_mount_refusal` passes `share_layout(root)` on a machine (layout None off a Mac):
  EffectiveMountReadbackTests.test_on_a_machine_every_planned_source_must_lie_inside_a_child_role_of_the_shared_root
  (red: a workspace in the shared root outside workspaces/, and one outside the root, both started) and
  test_off_a_machine_no_layout_is_required_and_the_protected_roots_still_refuse.
- B5 exact red/green commands (from the repo root; each run well under a minute):
  `COCOLO_SKIP_REAL_PODMAN=1 <control>/tools/run-tests.sh ~/Code/temp/q16 fix/111-n09 codex tests.test_golive_mounts.EffectiveMountReadbackTests tests.test_golive_mounts.LaunchPathReadbackPinTests tests.test_golive_mounts.ProtectedRootsCallerTests`
  and `... codex tests.test_golive_profiles.ProtectedRootsLauncherTests`. Green affected run (371 tests, 23 s):
  codex tests.test_golive_mounts tests.test_golive_profiles tests.test_health_containers tests.test_health_vm
  tests.test_container_runtime tests.test_container_runtime_2 tests.test_container_runtime_3
  tests.test_s26_container_dispatch tests.test_golive_git_inventory tests.test_lifetime_cap_guard
  tests.test_golive_activation tests.test_golive_transport tests.test_review_verdict_required
  tests.test_container_launch_journal; root test_generate_test_metadata tests.test_s1_launch_metadata (9, 17 s);
  parallel_tests --module for both touched modules: metadata_errors []. Catalogue regenerated twice, byte-identical.
- Pins: tests/golive_spawn_inventory.json module hashes for container_launch, container_runtime, health_containers
  (separate commit; no spawn site changed). H-N09-4/5 stay disclosed hand-offs (below).

## Records RunNetworks writes (A2, run_network.py read in full)

- `<state>/egress-proxies/<proxy>.json` the proxy ownership record (`proxy_record` :460, `_write_record` :590,
  read `_read_record` :570, removed `_discard_record` :615), its `.lock` (`_proxy_lock` :465-472) and `.alert`
  owner alert (`_replacement_alert` :493-507): all in the owner-only state root, never mounted.
- `<state>/container-profiles/start-*/seccomp.json` private seccomp copy (`cr.private_seccomp`, used at :776).
- The allowlist policy: never on the host; sent by `podman exec ... --set-policy` into the proxy's own `/tmp`
  tmpfs (`POLICY_PATH` /tmp/cocolo-egress/policy.json, :454 and :886).
- Read only: the launch journal `<state>/projects/<id>/launches` (`_require_idle_upgrade` :538-546).
- `records_dir`: RunNetworks itself writes nothing there; it is the proxy's only mount, `--volume=<records>:/records:rw`
  (:443), read back exactly (:690) and only read by the host (`records` :1070). The proxy writes `egress.log` there.
- `<state>/projects/<id>/egress/policy.lock`: the network policy lock (`container_launch.network_policy`, authority
  folder). No certificate or CA material is written by RunNetworks (none in run_network.py; login_proxy.py is
  H-U21C-2's and not touched).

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

- H-N09-4 (fix round 1, from container_runtime.py:2350 `_child_mount_guard`): the bridge prepares run workspaces in
  its private scratch container (`bridge.private_workspace`, codex_preparation.py:286), which every container launch
  now refuses as a child mount. Before activation, contained-run workspaces must be prepared in the shared root's
  `workspaces/` (Mac) / the workspace base (Linux). Receiver: the integration owner (H-U21C-2 lane), unit + native
  production-caller test; primary to confirm.
- H-N09-5: a shared root inside the owner's home next to `~/.ssh` or provider config is accepted (only the home itself
  and above are refused); a named home-secrets exclusion is not built. Receiver: primary/owner decision (LAYOUT.md).

- H-N09-1: docs/requirements/n09/LAYOUT.md "Live probes" 1-3 -> U21 GL-LIVE-1 (live, both platforms).
- H-N09-2: runner_store.validate_effective VM branch -> integration owner (H-U21C-2 lane), unit + review.
- H-N09-3: version bump for the new runtime digest -> primary batch, unit (test_runtime_release).
