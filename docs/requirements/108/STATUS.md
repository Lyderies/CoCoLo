# 108 attach child Podman environment (D1673), 0.8.108

Done. Requirements: REQUIREMENTS.md (ATTACH-ENV-1..3).
- Red: tests.test_s26_container_dispatch DispatchTests.test_d1673_the_attach_child_runs_with_the_runners_podman_environment
  failed first with `AttributeError: 'SubprocessPodman' object has no attribute 'client_environment'` (accessor absent; the attach env took
  Podman names from os.environ). Green after: `SubprocessPodman.client_environment()` (copy), `ContainerLauncher.client_environment(started)`,
  `ContainerLauncher.attach_environment(started, base)` (Podman names removed, snapshot added; unchanged for an injected non-subprocess
  engine), used by `owned_execution` for the attach child; `watchdog_config` now reads the same accessor (identical value).
- Version 0.8.108: VERSION, runtime-releases.json (digest 6713b5ab...fc8b1; 0.8.107 pin 9d92bce0 kept), CHANGELOG, golive_spawn_inventory.json
  (regenerated module_ast_sha256 for container_runtime/container_launch/owned_execution; format identical), catalogue regenerated (one check added, twice identical).
- Green: codex s26_container_dispatch, owned_execution*, container_launch*, container_runtime, runtime_release, golive_git_inventory,
  lifetime_cap_guard, upd0888_older_install_bytecode, s47d_claude, b4t_takeover_store, b4t_native_p69 (365 tests, 57 s); root test_generate_test_metadata; ruff clean.

## R4 (D1677) real-Podman stop/health fixtures
Built, awaiting the primary's real-Podman run of RealContainerStopTests, RealContainerLaunchTests.test_real_deadline_fires_with_the_service_killed
and health RealPodmanTests (builders do not run real Podman). Red -> green: the three R4 guard tests (see REQUIREMENTS.md R4). If a service
child still prints nothing, read its stderr: the child's `pin_helpers` is untested live.

## D1680 fix round 1 (F1-F5)
Done: three new non-real tests in test_s26_container_dispatch (F1 red with watchdog_config line reverted, then green; F2; F3 disjoint, no product change),
F4 docs, F5 fixture. Catalogue regenerated twice identical (3 checks added).
- D1703 (acceptance correction): test_ac_c now spies the real gate cli.require_authorized_collector_runtime (called once, raises CollectorAuthorizationError code runtime_authorization_missing), asserts rc 2, [None] entry, no execv, collector_startup patched at codex_agents.collector_runtime (no create=True). Test-only; runtime digest unchanged. RED with the gate stubbed (UnboundLocalError in main), GREEN real.
