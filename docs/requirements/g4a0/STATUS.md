# G4 A0 fix round 1 — AB1 / AB11

COCOLO-EXCEPTION builder g4-a0-fix1, branch fix/113-a0, base 1b01ee19d.
Runner stays OFF. No install, push, merge or real engine run. Only the requested
T1/T2/R1/R2/R3 corrections are in scope. Primary committed the tests-first state
as 96a761bed ("G4 A0 fix1 red"). Continuation g4-a0-fix1b completed only the
pending T2 fixture and R2 comment corrections; the primary committed that green
state as c0da401d0 ("G4 A0 fix1 green"). No commit was attempted by the
sandboxed continuation. The chronological red/green evidence below is retained.

## Requirement and red evidence

- T2: new ResolverTests.test_running_machine_fixture_never_masks_extra_inspect_or_direct_run
  is red on the original fixture: the out-of-resolver inspection fails to raise.
  Initial targeted run: 11 tests / 2.404 s, one failure, zero errors.
- T1/R2: new ContainedPreparationTests.test_name_only_machine_nonprotected_accessor_alias_never_enters_allocation
  is green with A0 and red when only the name-only raw alias input is disabled
  (`raw = None`): 1 test / 2.367 s, one failure. Mutation restored immediately.
  The alias points to the otherwise accepted, non-protected shared root. The
  test supplies it at the accessor boundary, checking the exact alias refusal
  and asserting folder_identity, custody marking and allocation are not called.
  This is defensive boundary coverage: production contained_share_root
  (container_runtime.py:1744–1750) delegates to egress_share_root
  (container_launch.py:768–793), which calls machine_workspace_root
  (container_runtime.py:1270–1298). That function canonicalizes with _canonical
  at :1279 and returns the resolved path at :1298. Thus production name-only
  roots are already canonical; this test deliberately preserves alias spelling
  at the boundary so other protected-root refusals cannot mask guard removal.
- R1: StoredMachineResolutionTests.test_missing_podman_with_empty_path_returns_plain_refusal
  already green on A0: missing fixed-path engine plus empty PATH returns
  podman_missing, never raises, creates a container or invokes run_guarded.
  No product change needed: SubprocessPodman.path (container_runtime.py:818–826)
  uses PODMAN_PATHS (:208), never PATH. Production ProjectDriver calls
  launcher_for without runtime_options (project_driver.py:653); launcher_for
  (:854–863) passes no runner, runtime_for (:758–765) constructs the runtime,
  whose default is the same SubprocessPodman() (container_runtime.py:1776).
  MachineBoundPodman (:1362–1365) preserves its podman_path. The watchdog
  receives runner.path() (container_launch.py:1772–1776), then constructs the
  explicitly pinned client (process_tree.py:1158). Injected engines belong to
  test seams; production launch does not configure a different binary.
- Existing assertion changes: none; see assertions.md. No new modules/IDs.

## R3: Linux name-only runtimes are reachable

ContainerRuntime accepts machine without machine_spec without a platform gate
(container_runtime.py:1753–1755, :1785–1808). HealthContainers._sweep converts
MachineSpec to its name (:163–164), then constructs a runtime using only machine
(:194–197); _network_maintenance also does so (:262). These paths are not gated
to Darwin. A stored setting on Linux returns its spec unchanged
(container_launch.py:379–389). egress_share_root handles a name-only runtime
independently of platform (:775–783). Existing preparation/guard coverage
exercises the name-only branch. No additional behavior change is required.

## Validation

- Previous red A0 named wrapper (all ten modules listed below): 298 tests / 39.731 s;
  15 failures + 22 errors, metadata_errors: []. Contained preparation 41 PASS;
  launch 49 PASS (one platform skip). The new T2 regression remains red;
  remaining failures include guest mount expectations, native scratch/socket
  restrictions and activation identity. This is not native green evidence.
- Root metadata gates: 9 PASS / 18.173 s, metadata_errors: [].
- Required parallel metadata run: all three touched modules / 39.8 s,
  metadata_errors: []; machine 52 tests (11 failures), wiring 37 tests
  (2 failures, 9 errors), preparation passes. No run remains in flight.
- Ruff 0.16.3 and diff --check pass.
Catalogue regenerated twice byte-identically: SHA256
`b30a69a1cc23493f8695e9ef3ea20fa41bdd321070d0a667f84c73f266c46ed5`.
Completed pending T2 and R2 after the primary's tests-first commit:
- T2: inspect_machine is patched only inside the machine_for wrapper. Both
  synthetic and original runners forward *args/**kwargs to the real inspection;
  runtime engines and SubprocessPodman type checks are unchanged. The regression
  test_running_machine_fixture_never_masks_extra_inspect_or_direct_run is GREEN
  (previously RED); no existing assertions changed.
- R2: contained_export comment now explains canonical production name-only
  machine roots, defensive accessor checks and explicit-base alias refusal.
  Every first-statement custody guard and all product behavior are unchanged.
- Continuation A0 named wrapper, all ten modules below: 298 tests / 41.634 s,
  14 failures + 22 errors, metadata_errors: []. Contained preparation: 41 PASS;
  launch: 49 PASS (one platform skip). The remaining guest-mount, scratch/socket
  and activation failures still require the primary's native disposition;
  this is not native green evidence. Ruff 0.16.3 and diff --check pass.
  No run remains in flight. Runner remains OFF; no real engine run.
  Continuation raw evidence: /private/tmp/claude-501/rt-g4a0-73055/lane*.log.
Raw run transcripts remain in wrapper temporary directories for owner cleanup.

## Fix round 2 (last) — T2 only, 2026-12-17

COCOLO-EXCEPTION builder g4-a0-fix2, base c0da401d0, branch fix/113-a0.
Runner remains OFF. Builder left changes uncommitted; the primary committed them as dec76aa09. Native 298 OK; confirmation 220851 ready-with-corrections x2: ACCEPTED (D1874).
No product code change, new module, requirement ID or test retagging.

- Requirement: synthesize only the first expected resolver inspection, matching
  the stored spec and exact forwarded arguments (no extra positional/keyword
  arguments). The regression pins name `cocolo`, the exact runner and full spec,
  inspection count == 1 and `assert_called_once_with(runner, expected)`.
  Further resolver inspections fail before synthesis; extra inspection outside
  resolution and direct `run` remain forbidden by the real runner seam.
- Assertion strengthened: name-only resolution equality -> full MachineSpec
  equality, with explicit `cocolo` name, exact single inspection and arguments;
  see assertions.md. No existing assertion was removed or weakened.
- RED first: temporarily duplicated the production
  `state = inspect_machine(SubprocessPodman(), spec)` statement in machine_for.
  The named T2 regression failed with `1 != 2 : duplicate resolver inspection`.
  Wrapper also ran lifetime-cap and activation guards: 26 tests / 8.582 s,
  2 failures, zero errors (the other failure was activation boot identity).
  Immediately restored container_launch.py byte-for-byte; SHA256
  `d46af028e855f28da1eaebf82d8276ddb3d81e3287e66e5bc81b41e2853e7d0c`.
- Restored candidate: T2 GREEN, required four-module wrapper 114 tests / 8.552 s,
  13 failures + 9 errors. Baseline c0da401d0 replay with the original test file:
  114 tests / 9.563 s, same 22 failing test identities (guest-mount refusal and
  activation boot identity). Candidate test file restored byte-for-byte after
  baseline replay. This is not native green evidence. Native retry could not
  start: escalation returned `Rejected("approval request failed")`.
- Exact required invocation (RT_VERBOSE=1):
  `~/Code/temp/orchestrator-child-liveness/tools/run-tests.sh ~/Code/temp/g4a0 fix/113-a0 codex tests.test_container_machine_wiring tests.test_container_machine tests.test_lifetime_cap_guard tests.test_golive_activation`.
  Ruff 0.16.3 (`ruff check .`) and `git diff --check` pass. No run remains in flight.
- Red-test file: `packages/codex-agents/tests/test_container_machine_wiring.py`.
  Mutation driver/backup: `/private/tmp/g4a0-fix2-mutation.py`,
  `/private/tmp/g4a0-fix2-container_launch.original`.
  Raw logs: `/private/tmp/g4a0-fix2-red.log`,
  `/private/tmp/g4a0-fix2-required.log`, `/private/tmp/g4a0-fix2-baseline.log`.
  Wrapper evidence directories: `/private/tmp/claude-501/rt-g4a0-7684`
  (red), `/private/tmp/claude-501/rt-g4a0-8054` (candidate).
  Baseline driver and candidate-test backup remain at
  `/private/tmp/g4a0-fix2-baseline.py` and
  `/private/tmp/g4a0-fix2-red-test-candidate.py` for owner cleanup.

## Outgoing hand-offs

**H-G4A0-1** — receiver: primary / N lane at G4 sub-gate 4.2; proof: native.
Source: container_launch.py:367; contained_custody.py:129.
Replay with real Podman skipped, requiring metadata_errors: []:
`tests.test_contained_preparation tests.test_container_launch tests.test_container_machine tests.test_golive_mounts tests.test_host_paths tests.test_container_machine_wiring tests.test_lifetime_cap_guard tests.test_golive_activation tests.test_review_verdict_required tests.test_golive_mounts_socket`.
Socket/process modules: test_container_launch (fork/policy/socket), test_host_paths
(native scratch subprocess), test_golive_activation (boot/process identity),
test_golive_mounts_socket (socket fixture). Primary owns native affected/review
acceptance and disposition of the earlier documented baseline/digest-pin failures.
