# S20 round 2 security correction handoff

Base/head `cde5406db0f07889e4022cfb8b536ecdcb8a91bf`. Changes are UNCOMMITTED as requested.
Containers stay OFF (`container_launch.SETTINGS = None`), recipe output_image stays null. No Podman,
Docker, build, pull, network, provider sign-in or owner credential read was performed this round.
All Python runs used the designated tfvenv interpreter with `-B`; module imports/discovery/workers
used `COCOLO_SKIP_REAL_PODMAN=1`. No test or generator remains in flight. `docs/requirements/s29a.md`
is untouched. No VERSION/release-digest update. Choice 6 remains OPEN; bundled seccomp is explicitly
interim behind BUNDLED_SECCOMP_PATH. The real-container skip stays opt-out, by primary decision.

## Red to green

Requirement sub-IDs were added before tests and product code. Nine new tests ran on unchanged product
head cde5406d: 9 tests / 0.020 s, 14 failures including subtests, no errors. Raw output is
`round2-red.txt`. All nine are now green; four additional checks cover proxy inspect rejection,
missing/foreign root configuration, packaged recipe equality, and custom provider/socket roots.
The custom-root extension was separately shown red before its code (same durable log).

| Finding | Sub-ID | Red -> green test suffix in tests.test_s20_security.SecurityTests |
| --- | --- | --- |
| MED-1 | S20-4a | test_allow_roots_and_real_macos_linux_secret_locations; test_custom_provider_homes_and_agent_socket_parent_are_excluded |
| MED-2 | S20-6a | test_workspace_cannot_bypass_codex_lock_with_or_without_login; test_overlap_uses_device_inode_ancestry_as_well_as_realpath |
| MED-3 | S20-1a | test_recipe_null_wrong_image_and_forged_profile_digest_refuse |
| MED-4 | S20-5b | test_proxy_shares_reviewed_builder_and_refuses_null_before_effects |
| MED-5 | S20-5a | test_effective_environment_injection_duplicates_missing_and_malformed_refuse |
| LOW-1 | S20-3a | test_effective_init_missing_false_and_malformed_refuse_before_gate |
| LOW-2 | S20-2a | test_engine_consumes_exact_hashed_private_profile_copy |
| LOW-6 | S20-4b | test_owner_home_uses_pwd_even_when_home_is_forged |

The configured workspace_base is mandatory (derived from MachineSpec when present); callers without
one fail closed. The runtime always has a state root, passed from the actual journal by launcher_for,
and validates the selected login against it even when another LoginStore supplied the login. Separate
stop/watchdog construction stays usable without a package context (pwd home lookup is stdlib-only).
Both start paths call reviewed_start_arguments; the exact bundled recipe is packaged as a runtime
integrity file and kept byte-identical to images/child/recipe.json. Its complete image ENV is a review
input; the empty map with null output approves no image. Private seccomp copies live under the state
root only until create/start checks finish. Source changes still refuse, preserving round-1 coverage.

## Verification and primary work

- Registered named run: 6 modules, 93 tests, 6.8 s execution (plus 2.401 s discovery / 9.293 s preflight),
  metadata_errors [], failed_units [], requirement_failures []. Exact command and module times are in
  `round2-verification.json`. The catalogue was generated twice byte-identically. New module is registered
  in layers, stages and timings; all new requirements are registered through tests/requirements/s20.json.
- Machine / machine_wiring / health_containers: 101 tests, 2.053 s, one real-container skip, passed.
- container_runtime: 72 tests, 10.287 s, eight real-container skips, ONE unchanged assertion failure.
- run_network fake-only classes: 26 tests, 0.048 s, ONE unchanged assertion failure. No local socket/HTTP
  test class was run. Full run_network is reserved for primary in an authorized environment.
- runtime_release: 3 tests, 0.013 s, one expected recorded-digest mismatch; exact file-set/order pass.
- Ruff check . and git diff --check pass. Existing assertion changes this round: NONE. The two remaining
  failures are mandated-behavior conflicts documented exactly in assertions.md; they require a primary
  exception to the no-existing-assertion-change instruction. Logs are durable beside this status file.

Primary must resolve the two explicit assertion conflicts, rerun container_runtime and full run_network,
and rerun socket/process-dependent neighbors deferred in round 1: container_launch_journal,
container_recovery, container_stop, hold_lifecycle, s17c_stored_records, plus root:test_test_framework_guards.
Use COCOLO_SKIP_REAL_PODMAN=1; any real container/platform acceptance requires separate owner authorization.
Run primary affected/full validation after edits stop, review recipe/profile and Choice 6, and handle release
bookkeeping. Owner-reviewed image inputs/output and full ENV, provider sign-ins, real init reaping and
native/compat seccomp behavior remain required before S26 can enable containers. LOW-4/5 CI-only provenance
follow-ups remain with primary. Historical round-1 status and its safety incident are retained below.

---

# S20 BUILD round 1 handoff

Branch `feat/s20-image-logins`, base `442c1e1d`. Changes are uncommitted as instructed. Containers remain OFF:
`container_launch.SETTINGS = None`. No VERSION bump or release digest refresh. No test run remains in flight.

## Requirement evidence

Requirements and registry precede implementation. Initial new-test red: 13 tests / 0.004 s, 12 failures and one missing
recipe error. The final expanded S20 suite has 19 tests; the safety module has two. No existing assertion was removed.

| ID | Red -> green evidence (test method suffix) |
| --- | --- |
| S20-1 | `test_unpinned_and_malformed_images_refuse_before_create`; local CI probe pinning also shown red then green |
| S20-2 | `test_profile_mismatch_and_symlink_refuse_before_create`, `test_profile_changed_after_create_never_opens_gate`, `test_recipe_floor_and_profile_digest` |
| S20-3 | `test_init_adopts_and_reaps_orphaned_grandchild` (fake parent/exit/wait model driven by actual create argv) |
| S20-4 | `test_0700_layout_and_both_adapter_login_and_launch_routes`, `test_owner_store_aliases_symlinks_and_names_refused`; both adapters also traverse the actual journal-backed fake launcher |
| S20-5 | `test_git_overrides_and_mounts_reach_no_owner_store`, `test_inherited_credential_environment_refused_and_switch_off`; proxy compatibility and default-state/case-alias regressions separately shown red then green |
| S20-6 | `test_second_writer_and_refresh_refused_across_processes_until_gone`; extra crash-marker test shown red then green; unknown cleanup retains writer custody |
| S20-7 | `test_both_tmpfs_observed_before_gate`, `test_wrong_size_type_missing_malformed_and_unreadable_refuse` |
| S20-8 | `test_recipe_floor_and_profile_digest`, `test_linux_probe_resolves_only_local_digest_without_pull` |
| S20-9 | `test_runner_preserves_skip_without_provider_environment` shown red then green |

Exact assertion delta: `LaunchIdentityTests.test_hardened_profile_arguments` expects the pinned fake image instead of its
tag, with every command/argv-position assertion retained. See `assertions.md` for old -> new and fixture migrations.
New modules and requirement IDs are registered in layers, stages, timings and the generated requirement catalogue.
`RUNTIME_FILES` includes login_store.py and child-seccomp.json; the pre-existing patch_out.py entry is sorted into place.

## Verification

- Final registered runner, 5 named modules, 80 tests / 7.1 s, `metadata_errors: []`, `failed_units: []`, no requirement or
  budget failures. Modules: codex `tests.test_s20_image`, `tests.test_s20_logins`; root `test_s20_test_safety`,
  `test_linux_limits_check`, `test_generate_test_metadata`. Per-module times: 0.5, 0.3, 0.2, 0.2, 6.0 s respectively.
  Generator checks prove twice-generated byte identity. Durable summary and exact command: `verification.json`.
- New S20 modules plus `tests.test_container_runtime`: 89 tests / 10.297 s, 8 real-container skips, passed.
- `tests.test_container_machine`, `tests.test_container_machine_wiring`, `tests.test_health_containers`: 101 tests /
  1.967 s, 1 real-container skip, passed.
- `tests.test_runtime_release`: 3 tests / 0.010 s, exactly one expected failure, current runtime != recorded release
  digest. The exact runtime file set and sorted order pass. VERSION and release digests deliberately left untouched.
- Final adapter-interface regression: `tests.test_s20_image`, `tests.test_s20_logins`,
  `tests.test_s17c_provider_adapters`, `tests.test_s17c_installed_catalogue`, `tests.test_s17c_stored_records`:
  114 tests / 11.322 s, with exactly 3 sandbox-limited stored-record installer failures (`collector did not become
  healthy`, `collector_not_started_after_registration`). The new S20, provider adapter and catalogue tests passed;
  the 3 failures are InstallerPathUpgradeTests' registration/backup cases. Assertions were not changed.
- Direct `process_tree.process_table()` returned unavailable, confirming the local-attach limitation.
- Ruff check . and git diff --check pass. No full suite was run.

Sandbox-limited neighbors: fail-fast `tests.test_container_launch_journal` ran 28 tests / 0.190 s, 3 skips, then the local
attach route returned `process_tracking_unavailable`. `tests.test_container_recovery` ran 27 / 0.651 s before its service
fixture failed `collector endpoint could not be created` (local socket endpoints unavailable). Assertions are unchanged.
An earlier combined neighbor pass was interrupted in a local process-tracking wait in `test_container_stop`; it is not
passing evidence and is not still running. Existing service fixtures attempted local endpoint creation, which the
sandbox refused; do not rerun socket-dependent neighbors here.

Primary: in an environment allowing local process tracking and test service sockets, rerun named modules
`tests.test_container_launch_journal`, `tests.test_container_recovery`, `tests.test_container_stop`,
`tests.test_hold_lifecycle`, `tests.test_run_network`, `tests.test_s17c_stored_records`, plus root `test_test_framework_guards` for the runner allowlist.
Use COCOLO_SKIP_REAL_PODMAN=1. Rerun affected validation/full integration under primary rules after review, then commit
all S20 changes. The build-round rule forbids refreshing release metadata here; primary owns release bookkeeping.

## Safety incident

Initial metadata discovery did not preserve COCOLO_SKIP_REAL_PODMAN through the existing worker allowlist. Scenario
imports therefore issued existing read-only Podman probes (info and, if info succeeded, image-exists) despite the hard
limit. A later component-worker probe attempt was blocked before execution by its audit guard. This crossed the user's
no-Podman boundary. The flag is now explicitly preserved through discovery/workers and covered by a red->green test.
No real container launch, build, pull, push, provider sign-in, network download or owner provider credential read was
performed. SETTINGS stayed None. Do not omit this incident from the primary handoff.

## Remaining owner / integration acceptance

`images/child/recipe.json` and README are the offline review description. No base/provider/output digests were supplied,
so no invented digest or built-image claim is made. Owner must review exact input artifacts/digests, build the real image,
record its output digest, and perform actual Claude then Codex sign-in tests with CoCoLo-owned stores. Real Linux/macOS
seccomp, init reaping and tmpfs capacity acceptance remain required. The bundled default-deny profile is a security-review
candidate, not evidence of completed real-platform review. S29a's disposable probe resolves its chosen local image and
passes its derived-profile digest; that helper does not approve a product image.

Login locks sit outside mounted logins; durable busy markers survive service death and fail closed. A stale marker can
only be cleared after primary/owner OS proof that its old container is gone; automatic recovery wiring is still S26
work. Provider commands remain read-only through the installed adapters. S19b's resolver remains the machine authority. `ContainerProviderAdapter` declares the optional contained-command interface without changing the base host-adapter contract.
S26 owns live network/gate integration and enabling containers after owner acceptance.

## 0.8.76 (decision 515, S20-3a/S20-3b)

The bundled interim profile (Choice 6) gained exactly `signalfd` and `signalfd4` (allow), because podman --init
(catatonit) exits 1 "failed to create signalfd" without them. BUNDLED_SECCOMP_SHA256 follows the file
(22047ee9...), with the review-source note beside it in container_runtime.py. Tests: `test_bundled_profile_allows_the_signalfd_calls_podman_init_needs`
(test_s20_security) and `test_real_init_start_passes_under_the_bundled_profile` (RealPodmanTests). S9-HM4-4: the S20 tmpfs probe
read-back now treats RecursionError as unreadable output (`test_deeply_nested_tmpfs_probe_output_is_refused_plainly`).
No existing assertion changed.

## Raw evidence removed (decision 1017)

1 raw evidence file(s) were kept in this folder (2026-11-28): round2-red.txt. They held raw test output (red and green runs), timings and affected-test selections for this unit; the results they showed are stated in this unit's other documents. The raw logs are kept privately by the owner and are no longer in the public repository.
