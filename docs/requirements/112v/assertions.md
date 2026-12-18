# 112v assertion changes

- D1849 (STD-24, L20.1, S40-LEAK-1) moves `Round2DriftTests.test_a_mutated_copy_leaves_no_live_spawn_guard_behind` → `Round2DriftLeakTests.test_a_mutated_copy_leaves_no_live_spawn_guard_behind` in `tests.test_s40_standard`. The conformance adapter now loads seven tests instead of eight. The leak test retains its requirement tag and all assertions.

- `test_golive_transport` (GL-U15-B2, D1849) — the pinned pre-U10 registry required `egress_proxy.py::write` → the approved U21c2 rename to `egress_proxy.py::_append` restores the historical key only for hashing. The original `0ea85c8f…` hash requires byte-identical entry bodies. The new regression test changes the body under the renamed key and verifies rejection.

- `test_health_holds.HoldsTests.test_unrelated_lifetime_caps_bytes_are_preserved` (S8-HM3-5, D1849) pins the `c29c2473` entry at `egress_proxy.py::write` → requires that key to be absent and pins the same entry at `egress_proxy.py::_append`. The relocation fixture records the U21c2 rename accepted in D1858.

## Cross-unit launch tests (D1849)

- `test_golive_profiles` (GL-LAUNCH-1, GL-CON-1, GL-CON-10, GL-STORE-1) changes `test_every_launcher_caller_refuses_plainly_when_the_private_scratch_is_unknown` from `assertIsNone(launcher._release_network(...))` → `assertIs(False, launcher._release_network(...))`. Under the U21c2 contract accepted in D1858, unknown private scratch causes a `False` refusal and leaves runtime and login custody available for retry.
- F1 (GL-CON-1, GL-STORE-1, H-U21C-2) — `test_golive_mounts` pinned `[('container_runtime.py', 'ContainerRuntime.launch')]` → `[('container_launch.py', 'TrustedContainerRuntime._launch_reviewed'), ('container_runtime.py', 'ContainerRuntime.launch')]`. The launch override prepares the private seccomp profile and delegates to the base implementation, which creates the container, checks effective mounts and then starts it. The next caller pin also failed after this correction. For `_effective_mount_refusal`, `[('container_runtime.py', 'ContainerRuntime._launch_reviewed')]` → `[('container_launch.py', 'TrustedContainerRuntime._effective_mount_refusal'), ('container_runtime.py', 'ContainerRuntime._launch_reviewed')]`. The read-back override calls the base check first, preserves any refusal and binds the inspected workload peer only after the check passes. The new AST assertion requires both overrides to call their respective `super()` methods. The existing Podman call-site and read-back order assertions still apply.
- F2 and F3 (N094-1, N094-4, G5) — the shared `ContainedCase` fake-engine launcher inherited `sys.platform` → it supplies `platform='linux'` explicitly. This covers both `IdentityBindingTests` and `TrustedLaunchTests`, including the forked preparation test. Scratch diagnostics traced the masked `ExecutionCustodyError`, direct launch refusal and child exit status 256 to the mount guard refusing a Darwin runtime without a configured machine. The fixture uses a fake Linux engine and supplies no machine. Its behavior assertions are unchanged.

## Version bump 0.8.111 → 0.8.112 (D1771)

- `test_runtime_release` pins the current version from `0.8.111` → `0.8.112` and expands the release list from `[-19:]` ending in `0.8.111` → `[-20:]` ending in `0.8.112`.
- `test_s47d_claude` pins the current version and the release entry matching `COLLECTOR_RUNTIME_DIGEST` from `0.8.111` → `0.8.112`. The release list expands from `[-19:]` ending in `0.8.111` → `[-20:]` ending in `0.8.112`.
- `test_upd0888_older_install_bytecode` pins the current version from `0.8.111` → `0.8.112` and expands the release list from `[-19:]` ending in `0.8.111` → `[-20:]` ending in `0.8.112`.
- All three runtime release tests additionally pin the historical `0.8.111` digest to `ab90397956c4d8598b407f29d674e8dd8e476d980a6b22aaafb64bcb75ccd2db` and require it to differ from the current digest.
- `test_b4t_takeover_store` raises the floor from `0.8.111` → `0.8.112`.
- `test_b4t_native_p69` raises both floor assertions from `0.8.111` → `0.8.112` and updates the associated docstring, scenario explanation and comment.
- Claude `test_previous_release_catalogue` raises both expected record counts from `57` → `58`. `previous-releases.json` gains the `0.8.111` record from merge `3faad3e1` (PR #16) with the same pinned Claude bundle `eb34209d…62d3`.
- `native-package/VERSION` advances from `0.8.111` → `0.8.112`. `runtime-releases.json` gains the `0.8.112` digest computed from this tree after the other edits.

## CI test budget ceilings (D1864)

- D1786 raises `codex:tests.test_cli_open_client_runtime` from 105.6 s → 188.8 s and `codex:tests.test_project_service_startup` from 84.8 s → 122.3 s after both exceeded their Linux CI limits twice in run 49934707181.
