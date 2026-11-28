# S20 assertion changes

Only one existing assertion changed:

- `tests.test_container_runtime.LaunchIdentityTests.test_hardened_profile_arguments`: image in expected final argv `python:3.12-slim` -> `python@sha256:` followed by 64 `a` characters. Reason: the accepted fake image fixture must satisfy S20-1. The command and argv-position assertions are unchanged; no assertion is removed or weakened.

Fixture input changes (no assertion changes): fake launch configurations use the same pinned reference; fake seccomp files copy the bundled profile instead of `{}`; the missing-image case uses an absent pinned reference instead of `example.org/nosuch:1`, retaining `image_missing`, no-pull and cleanup assertions. FakePodman models tmpfs read-back from its actual create options. New tests are additive.

## Round 2 (base cde5406d)

No existing assertion was changed or removed. All new security assertions are additive.
Fixture-only migrations: fake reviewed recipe and image ENV, explicit workspace_base/state_root,
fake inspect Init/Env observations, and reviewed-but-absent digest for missing-image cases.
Existing missing-image, no-pull, mount, argv-position, cleanup and machine assertions remain intact.

Two unchanged assertions now conflict with mandated behavior; both are reported, not silently weakened:

- `tests.test_container_runtime.LaunchIdentityTests.test_hardened_profile_arguments`: expects
  `--security-opt=seccomp={self.seccomp}` (the mutable source). The engine now receives the exact
  hashed 0600 copy under a private 0700 state directory. The additive
  `SecurityTests.test_engine_consumes_exact_hashed_private_profile_copy` verifies the actual bytes,
  source/copy separation, both modes and cleanup. Existing assertion stays unchanged and fails.
- `tests.test_run_network.LaunchTests.test_commands_only_runs_keep_no_network`: rejects every argv
  containing the substring PROXY, including the required `--http-proxy=false`. The adjacent
  `--network=none` assertion remains unchanged and passes. Additive security tests check the disabling
  flag and inspect environment equality. Existing assertion stays unchanged and fails.

The primary must decide any narrow assertion exception before changing these. No exception was granted
in this round. The pre-existing round-1 assertion delta above is historical and was not changed here.

## Primary exception (decision 500, follows decided requirements 486 MED-5 and LOW hash-then-use)

- test_container_runtime LaunchIdentityTests.test_hardened_profile_arguments: OLD expected `--security-opt=seccomp={self.seccomp}`
  (the mutable source path) in the create argv. NEW: exactly one `--security-opt=seccomp=` argument and it is NOT the mutable
  source path; the bytes, modes and cleanup of the private hashed copy are proven by
  SecurityTests.test_engine_consumes_exact_hashed_private_profile_copy. Stricter (forbids the source path). Decision 501: it now
  also asserts the profile path is under `<state_root>/container-profiles/` (the test's own state root).
- test_run_network LaunchTests.test_commands_only_runs_keep_no_network: OLD rejected any argv containing "PROXY". NEW: rejects any
  argv containing "PROXY" except the exact `--http-proxy=false`, and requires that flag. Same intent (no proxy can be enabled), plus
  the disabling flag must be present.

## Round 2 neighbour fixtures

Fixture/setup only; no assertion changed or removed in these modules. The one shared helper is
`reviewed_fixture(test, root)` in `tests/test_container_launch_journal.py` (same fake reviewed recipe as `fake_launcher`:
`reviewed_recipe` patched to `output_image python@sha256:aaaa...` + `PATH` ENV; returns explicit `workspace_base`/`state_root`).

- `tests.test_container_recovery`: `RecoveryCase.setUp` uses the helper; `RecoveryCase.runtime()` passes its workspace_base/state_root.
  `NetworkLabelTests.setUp`: same helper, and its workspace is now `<root>/workspace` (was `<root>` itself, which equals workspace_base
  and is refused as "inside the configured workspace_base"). `ContainerRecoveryHoldTests.setUp`: helper (recipe patch) and the fake
  `launcher_for` runtime gets `workspace_base=self.project.parent`, `state_root=journal_state_root(journal)` (as the real `launcher_for`).
- `tests.test_hold_lifecycle`: `ContainerRunHoldTests.setUp`: same as `ContainerRecoveryHoldTests` above.
- `tests.test_container_stop`: `stop_launcher` runtime built with the helper's options (recipe patch, workspace_base/state_root).
- `tests.test_container_launch_journal`: new helper `reviewed_fixture` added (the existing `fake_launcher` is unchanged).
