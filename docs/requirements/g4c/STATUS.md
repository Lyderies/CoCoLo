# G4C status — Fix round 2 (LAST)

COCOLO-EXCEPTION via tools/cocolo-builder.sh. Worktree `g4c`, branch `fix/113-c`,
base `959da4510`. **Uncommitted: no git commit attempted.** This section supersedes
all current-status claims in the historical records below. Runner and containers
remain OFF; SETTINGS, ACTIVATION_BLOCKERS, release records and version are unchanged.
All named runs finished; no full/heavy run was started. Native acceptance is OPEN.

Read the latest confirmed review `040-g4-c-confirm-run-20261218-024030`, including
authoritative vresult.json and worker result.json. Implemented only the six requested
findings, preserving registered-export admission, cleanup retry, prepared snapshots
and the common off-state guard.

## Fixes and evidence

The launch witnesses below are in `test_container_launch.ContainedPreparationLaunchTests`.
The requirements were recorded before the red run; the primary can commit the three
red-test files separately from product changes.

| Finding / requirement | Implementation and red -> green evidence |
| --- | --- |
| 1 / G4C-1 | Resolve the actual per-launch runtime once and use its namespace. Unknown namespace refuses before create. A process-wide weak preparation registry enforces exclusive ownership independently of namespace classification, including descendant paths. `test_unbound_classification_uses_actual_runtime_and_resolves_it_once` and `test_unresolved_namespace_refuses_before_create` RED -> GREEN. |
| 2 / G4C-1/2 | Prepared inputs carry their creator owner; an atomic registry claim prevents another launcher or another preparation claiming the same trees. Owner authority survives local-row removal. Removal permanently retires the preparation; foreign no-row cleanup is false. `test_registration_is_exclusive_even_after_owner_removes_its_row` and `test_removed_preparation_cannot_be_registered_again_by_its_owner` RED -> GREEN. |
| 3 / G4C-1 | Convert the supplied PathLike with fspath once, resolve that source once, authorize it and place that exact string in ContainerSpec. Contained sources must still equal the stored canonical registered export. `test_workspace_fspath_is_the_authorized_and_mounted_source` RED -> GREEN (previously __str__ selected a different export). |
| 4 / S19b-2c, G4C-1/2 | Trusted `preparation_runtime()` rechecks activation/config/owner and approves the newly resolved available machine. Production `CodexPreparationLane.submit` captures that runtime per job, and build/registration use the job runtime. Existing jobs/children keep theirs. Restored `test_a_machine_set_after_the_service_started_is_used_without_a_restart` to successful started journal on cocolo, and restored exact removed/corrupt-setting reasons: RED -> GREEN. New `test_fresh_preparation_moves_machine_but_old_exports_and_children_do_not` RED -> GREEN; stale export refused, fresh child starts on cocolo-b, both stop on their recorded machines. Separate unregistered-workspace negative PASS. |
| 5 / G4C-1, GL-LAUNCH-1 | start_runner also retires its receipt on PreparationError with proven no-create (no generation for the intent). Post-create generations retain the session and writer. `test_golive_profiles.RunnerWriteProfileTests.test_precreate_preparation_refusal_retires_runner_session` RED -> GREEN; paired `test_postcreate_preparation_error_keeps_runner_session_and_writer` PASS. |
| 6 / G4C-2 | Primitive death is a separate generation fact for preparation-tree cleanup; it never sets composite stop success. A refused primitive stop schedules the normal stop/cleanup retry. Queued stop descriptors refresh at create, when inspected metadata becomes available (before fallible journalling), and on successful launch. `test_primitive_death_does_not_skip_composite_stop_and_cleanup` and `test_queued_stop_receives_full_started_metadata` RED -> GREEN. Existing stop-success assertions are unchanged. |

## Validation and limits

- Initial wrapper RED: **157 tests / 27.057 s, 9 failures / 3 errors**.
  Expanded RED against unchanged HEAD product bytes (candidate restored afterward):
  **160 tests / 26.303 s, 10 failures / 4 errors**. Failures include the requested
  defects plus the unchanged boot-identity and machine-memory baseline failures.
- Focused candidate wrapper: **195 tests / 41.659 s, 2 failures / zero errors**;
  only those two baseline failures. Subsequent final run includes all final witnesses.
- Final complete named wrapper: **383 tests / 363.382 s, 46 failures / zero errors**.
  All eleven new witnesses and restored S19b-2c assertions PASS. Launch, contained
  preparation, dispatch, profiles, inventory, runner acceptance/fix2, review-verdict
  and lifetime checks PASS (one launch real-engine skip retained). Failure breakdown:
  39 container-stop process/watchdog/probe failures (including explicit
  `process_tracking_unavailable`, matching the prior sandbox failure class), four
  host-slot setup collector-endpoint failures, one recovery setup collector-endpoint
  failure, unavailable activation boot identity, and unchanged machine-memory test
  receiving `guest_mounts_incomplete` rather than `machine_memory`. These are not
  native green proof; no assertion was weakened to accommodate them. The added
  stop coverage took 363 s because sandbox process witnesses reached failure waits.
- Final touched-module `parallel_tests.py --jobs 2` execution, with lifetime and
  activation: **160 tests / 33.4 s**, `metadata_errors: []`. Only failed units are
  machine_wiring and activation, on the same two baseline assertions. All new
  checks ran through the catalogue. No new/renamed module or requirement ID.
- Root wrapper `test_generate_test_metadata tests.test_s1_launch_metadata`:
  **9 tests / 27.938 s PASS**, `metadata_errors: []`. Codex review-verdict catalogue
  validation in the complete run also reports `metadata_errors: []`.
- Catalogue regenerated twice byte-identically: SHA256
  `e920587fc434f4e16df5bbe9a5df1be69cc8745e32ef7599a1e3a4b73718f511`.
  Whole-repository pinned Ruff and `git diff --check` PASS.

The outside-sandbox required-module replay was rejected by automatic approval
review: **`approval request failed`**. No native replay started. The primary must
run this final complete socket/process module list natively before acceptance
(using the external control repository wrapper):

```text
tools/run-tests.sh ~/Code/temp/g4c fix/113-c codex tests.test_container_machine_wiring tests.test_container_launch tests.test_contained_preparation tests.test_s26_container_dispatch tests.test_host_slots tests.test_container_recovery tests.test_container_stop tests.test_golive_profiles tests.test_golive_git_inventory tests.test_golive_acceptance2 tests.test_golive_fix2 tests.test_review_verdict_required tests.test_lifetime_cap_guard tests.test_golive_activation
```

## Assertions and hand-off

`assertions.md` records both restored expectations old -> new: preparation refusal
-> exact machine_not_set / machine_setting_unreadable, and refused/intent -> fresh
preparation/successful started on the newly set machine. The unregistered refusal
is separate. Exactly two module AST hashes were re-pinned old -> new there:
codex_preparation and container_launch; no process call/site or historical release
pin changed. No persistent schema, reason code, operation or count limit changed.

Red-test files (all uncommitted):
- `packages/codex-agents/tests/test_container_launch.py`
- `packages/codex-agents/tests/test_container_machine_wiring.py`
- `packages/codex-agents/tests/test_golive_profiles.py`

Existing H-G4C-1/2/3/4 remain open, including G2 mounted-object-through-start proof,
production/native acceptance, inventory review and receiving orphan/restart cleanup.
No new hand-off, activation exception or owner decision is requested. Temporary
logs/scripts remain under `/private/tmp/g4c-fix2-*` for owner cleanup, including
wrapper folders `rt-g4c-{26914,34988,36550,37788,39490,41252,43918}` under
`/private/tmp/claude-501/`, root/metadata wrapper folders printed in their private
logs, and catalogue execution folder `/private/tmp/ptna4twsql`.

---

Historical records below are retained for provenance; Fix round 2 above is current.

# G4C status — Fix round 1

COCOLO-EXCEPTION via tools/cocolo-builder.sh. Branch `fix/113-c`, base
`ef8ead423ff671c524623d5807189dc0c96bc455`. Codex sandbox: all fix-round changes
are **uncommitted**; no git commit attempted. Runner and containers remain OFF;
SETTINGS, ACTIVATION_BLOCKERS, version and release records are unchanged.
This section supersedes the historical build records below. No test run is in flight.

Reviewed both worker result.json and authoritative vresult.json from
`040-g4-c-review-run-20261218-004052`; fixed only the six requested findings.
The accepted G4C-1/2 clarification preceded red tests in REQUIREMENTS.md.

## Fixes and production-entry witnesses

All test names below are methods of
`tests.test_container_launch.ContainedPreparationLaunchTests` (G4C-1 / G4C-2).

| Review finding | Change and evidence |
| --- | --- |
| 1 / HIGH / G4C-1 | Mounts derive from the registered export. Admission rejects alternate/noncanonical spellings. `test_noncanonical_symlink_dotdot_cannot_select_another_mount` RED -> GREEN. |
| 2 / HIGH / G4C-1/2 | Direct contained lanes require their runtime's bound launch owner; every launcher checks both lexical and resolved export namespaces. Ownerless contained cleanup retains both trees. `test_unbound_launcher_refuses_export_even_when_runner_is_on`, `test_contained_lane_requires_bound_owner_and_runner_on`, `test_ownerless_contained_cleanup_retains_trees` RED -> GREEN. The alternate launcher has an independently constructed runtime. |
| 3 / HIGH / G4C-2 | Lock order is preparation row -> creation -> stop record. Synchronous stops, requested stops and retries all serialize with the complete launch. Per-create generation identity invalidates stale death proof; refused-launch proof is retained before fallible journal writes. `test_independent_stop_waits_between_intent_check_and_create`, `test_requested_stop_waits_between_intent_check_and_create`, `test_retry_stop_waits_between_intent_check_and_create`, `test_stale_death_generation_cannot_authorize_tree_removal`, and both `test_refused_child_death_survives_*` witnesses RED -> GREEN. |
| 4 / HIGH / G4C-1 | Shared `require_contained_owner` guards construction, registration, start, the acquired row, and the hook immediately before engine start. `test_registration_and_bound_and_unbound_start_refuse_runner_off`, `test_runner_off_while_waiting_for_preparation_lock_refuses_before_create`, `test_runner_off_after_verification_refuses_at_engine_start_boundary`, plus constructor-off subtest RED -> GREEN. The after-create switch-off witness also passes (it already passed at base). |
| 5 / MED / G4C-2 | Cleanup exceptions produce retryable `unknown`, keeping the slot thread alive. `test_cleanup_owner_exception_keeps_slot_alive_for_retry` RED -> GREEN. |
| 6 / MED / G4C-2 | Save the worker snapshot immediately after handoff, before fallible contained identity checks, so refusal can withdraw the worker and clean custody. `test_identity_failure_during_worker_handoff_withdraws_and_cleans` missing-snapshot TypeError RED -> GREEN. |

There are 16 new witnesses. No persisted schema, reason code, operation, count limit,
module name or requirement ID changed. Sealing and writable spec construction remain
in ContainerLauncher.start; the production launcher still derives its trusted config.

## Validation

All wrapper invocations use the external control repository's `tools/run-tests.sh`
with this worktree, branch `fix/113-c`, suite `codex` (or root as specified).

- Initial RED: launch/lifetime/activation, **96 tests / 22.652 s**, 10 failures / one
  error, including the independent known boot-identity failure. Expanded baseline
  RED: **100 tests / 25.266 s**, 14 failures / one error. Separate death-proof RED:
  **27 tests / 8.903 s**, three failures (two new plus boot identity). Final independent
  runtime fixture RED: **27 tests / 8.435 s**, three failures (two new plus boot identity).
  Product files were restored from Git only for these baseline reproductions, then
  the candidate bytes were restored before green runs. No commits were made.
- Required broader named run plus preparation/stop coverage: **340 tests /
  361.743 s**, **45 failures / 32 errors**. Modules: `test_container_launch`,
  `test_codex_preparation`, `test_contained_preparation`, `test_host_slots`,
  `test_s26_container_dispatch`, `test_golive_profiles`, `test_golive_git_inventory`,
  `test_container_recovery`, `test_container_stop`, `test_lifetime_cap_guard`,
  `test_golive_activation` (all prefixed `tests.`). This is NOT native green proof.
  Failures: 39 container-stop outcomes, including unavailable process tracking and
  watchdog/process probes; four host-slot signature-worker teardown failures;
  one recovery collector-endpoint startup refusal; one missing activation boot
  identity. All 32 codex-preparation errors are teardown `ps` PermissionError.
  No native baseline comparison of this run was possible; primary must replay it.
- Final focused wrapper after independent-runtime fixture refinement:
  **221 tests / 65.338 s**, **one failure / zero errors**. Modules: launch,
  contained_preparation, s26_container_dispatch, golive_profiles,
  golive_git_inventory, review_verdict_required, lifetime_cap_guard,
  golive_activation. All new witnesses, R1, sealed-launch, writable-route,
  inventory and lifetime assertions PASS. Sole failure remains
  `test_u1k2_each_control_route_succeeds_with_its_effect_and_starts_nothing`
  (`custody['boot'] is None`). Real-engine skip retained; metadata_errors empty.
- Final required catalogue execution, `parallel_tests.py --jobs 4 --module
  codex:tests.test_container_launch --module codex:tests.test_contained_preparation`:
  **115 tests / 43.1 s PASS**, `failed_units: []`, `metadata_errors: []`,
  G4C-1 and G4C-2 `demonstrated` at unit level. Earlier candidate run also passed
  115 tests / 39.4 s. Catalogue regenerated twice byte-identically, SHA256
  `cef6e31b40a614c25c37065f20b7320bf8185a3038cc0b44b229a61a574281bf`.
- Root wrapper `test_generate_test_metadata tests.test_s1_launch_metadata`:
  **9 tests / 17.974 s PASS**, `metadata_errors: []`.
  Review-verdict/lifetime/activation wrapper: **36 tests / 17.596 s**, only the
  same activation boot failure; review catalogue check reports empty metadata_errors.
- Whole-repository pinned Ruff PASS; final `git diff --check` PASS.

## Assertions, custody and hand-off

Only existing behavior expectation changed: off-state contained construction now
raises `preparation_not_authorized`, replacing a later submitted job's `failed`
assertion. No-allocation and unchanged-tree assertions remain. Two on-state
contained lane fixtures now provide the real bound owner. Exactly two runtime AST
pins changed, with full old -> new values in assertions.md; all other inventory
bytes and process call expressions are unchanged. No release pin was overwritten.

Red-test file for the primary's red commit:
`packages/codex-agents/tests/test_container_launch.py` (requirements/catalogue
accompany it). Existing assertion/fixture adaptation is in
`packages/codex-agents/tests/test_contained_preparation.py`.

The native wrapper escalation was rejected by the approval system with
`approval request failed`; no native run started. **Native acceptance remains OPEN.**
Existing H-G4C-1/2/3/4 below remain open for mounted-object-through-start, real G2
production caller proof, native/review inventory proof, and lane A3 orphan/restart
cleanup. Primary must replay the full named list above outside the sandbox,
including the new deterministic stop routes, before security acceptance. No new
owner decision or activation exception is requested. The primary retains normal
native orphan/process cleanup checks because sandbox process enumeration is denied.

Temporary evidence is retained for owner cleanup under `/private/tmp/g4cf-*`,
wrapper directories `/private/tmp/claude-501/rt-g4c-{15697,19742,28234,33596,39789,52497}`
and the additional red/proof/guard wrapper paths printed in their logs, plus catalogue
logs `/private/tmp/ptqt8x_84w` and `/private/tmp/pt7f5461z5`. The durable summaries
above do not depend on those private logs surviving. No full/heavy run was started.

## Historical build round b (primary committed at ef8ead423)

Read the primary's entire 82-module native log: **2634 tests / 783.659 s,
11 failures**, `metadata_errors: []`. Dispositions below refer to that native run,
not the additional sandbox failures. No existing test assertion was changed;
the only expectation edits are the six runtime AST hash rows listed in assertions.md.

| Native failing test(s) | Class | Evidence / disposition |
| --- | --- | --- |
| `test_host_slots`: `test_M1_M3_M4_four_runs_end_on_their_failure_exits_then_a_fifth_dispatches_without_a_restart` | c | Teardown fails at `service_harness.py:284` on six **signature-fixed-worker** threads, after the test body. The driver at `project_driver.py:625` binds host preparation with no launch owner; `codex_preparation.py:677` short-circuits to the identical original `_remove` call. No signature worker code changed in lane C. Native isolated replay remains needed. |
| `test_host_slots`: `test_PREPCLEAN_4_a_refused_removal_never_keeps_a_withdrawn_host_alive`, `test_PREPCLEAN_4_replacement_proceeds_and_the_successor_resumes_the_removal`, `test_PREPCLEAN_pending_cleanup_defers_idle_replacement_then_removes_and_replaces` | c | All three have the exact same teardown-only six signature-worker failure, not a preparation cleanup assertion. Same unchanged host path as above. Harness account workers come from `account_host.py:146-155`, not CodexPreparationLane. Do not infer their origin solely from their names; signature-pool fault fixtures deliberately retain workers (`test_signature_worker_pool.py:134,168`), but the native log does not give stacks. |
| `test_s26_container_dispatch.DefaultTests.test_r1_production_launcher_call_never_passes_explicit_settings` | a | Removed the binder's direct launcher-class import/reference. `container_launch.bind_preparation_launcher` validates a genuine ContainerRuntime and its existing custody-owner association, recorded by the launcher constructor, then invokes the original activation/runtime/config checks. Production `launcher_for` remains exactly its original two-argument call in project_driver. No explicit settings or launcher construction was added. R1 and both U1r2 seam tests now PASS. |
| `test_container_recovery.ContainerRecoveryHoldTests.test_C4_a_lost_services_running_container_is_stopped_and_its_slot_freed_by_the_next_service` | c | Native traceback is in collector startup before the recovery body: `test_s15_failure_matrix.py:51-52` permanently installs a process-wide socket audit hook, which raises at `learning_store.py:14485`; `start()` times out at 14477. Both files are unchanged from 731b59aab. This is test-process ordering, not launch/stop behavior. Primary should isolate S15 and recovery. |
| `test_golive_profiles.RunnerWriteProfileTests.test_runner_write_profile_is_the_only_writable_route`; `SealedLaunchTests.test_a_sealed_launch_is_made_only_by_the_launch_module_and_consumed_once_by_start` | a | Restored all sealing, single sealed-open and writable spec construction to `ContainerLauncher.start`. `_preparation_start` supplies the lock and registration check as a context manager held through the entire launch. Both original assertions PASS; all contained production-entry witnesses still PASS. |
| `test_golive_git_inventory`: `test_C1_every_runtime_module_has_a_hash_even_without_spawns`, `test_Y7_Z8_runtime_spawn_inventory_rejects_planted_second_sites` | b | Re-pinned four changed module hashes and the two existing container_runtime spawn rows' enclosing-module hashes. Spawn sites/call expressions unchanged. Both original tests PASS, including their planted-spawn rejection checks. Exact old -> new values in assertions.md. Primary review of these pins is still required. |
| `test_s47d_claude.VersionRecordTests.test_s47d_ships_as_0_8_89_and_the_installed_0_8_88_record_is_unchanged` | b, deferred | Runtime identity changed with lane C, while VERSION/release history remain 0.8.112. Computed 731b59aab's digest from Git bytes using runtime_digest's exact length-prefix algorithm: `741b71a994034dc59e82696f356619ef09d54567c606da7e2d047def99b15066`, equal to its 0.8.112 record. This equality does not fail at base; no native base test was run here. Primary's native confirmation remains pending. Do not overwrite historical 0.8.112; primary integrates the 0.8.113 bump and previous Claude release record. |

Validation through the required external `tools/run-tests.sh` wrapper:

- Before fixes: all nine requested modules, **236 tests / 144.951 s,
  22 failures / 11 errors** in this sandbox; private log `/private/tmp/g4cb-before.log`.
- After first correction and pins: all nine modules, **236 tests / 149.363 s,
  19 failures / 11 errors**; `/private/tmp/g4cb-final.log`. Besides the known socket,
  process and release failures, this caught two U1r2 seam assertions on a new
  launcher-class reference. Those caused the final custody-association correction.
- Final unchanged-assertion replay: `tests.test_s26_container_dispatch`,
  `tests.test_golive_profiles`, `tests.test_golive_git_inventory`,
  `tests.test_container_launch`, `tests.test_lifetime_cap_guard`,
  `tests.test_golive_activation`: **156 tests / 32.286 s, one failure / zero errors**.
  Only `test_u1k2_each_control_route_succeeds_with_its_effect_and_starts_nothing`
  fails on unavailable sandbox boot identity (`custody['boot'] is None`). Launch:
  61 tests, 60 PASS / one real-engine SKIP; profiles 11 PASS; inventory 4 PASS;
  dispatch 55 PASS; lifetime 7 PASS; activation 17 PASS / one known sandbox FAIL.
  Private log `/private/tmp/g4cb-stable.log`.
- Whole-repository pinned Ruff **PASS**; `git diff --check` **PASS**.
  No new test, requirement, schema, record code or count limit in round b, so no
  metadata registration or catalogue content changed in this round.

The native wrapper retry was rejected by the approval system (`approval request
failed`); it did not start. Native acceptance is OPEN. The primary must replay the
82-module list below on the final candidate, including isolated host-slot/recovery
checks, before review. H-G4C-3's hash-update implementation is done; its native/review
proof and the primary-owned 0.8.113 release work remain open.

Existing red-test files for primary review: `packages/codex-agents/tests/test_s26_container_dispatch.py`,
`test_golive_profiles.py`, `test_golive_git_inventory.py`; none edited in round b.
Round-a new red witnesses remain in `packages/codex-agents/tests/test_container_launch.py`.
Only `golive_spawn_inventory.json` expectations changed. Product changes in round b
are `container_launch.py` and `project_runtime.py`; `codex_preparation.py` is unchanged
from 4826f0bde. Temporary evidence retained under `/private/tmp/g4cb-*` and wrapper
`/private/tmp/claude-501/rt-g4c-{65244,71136,76787}` for owner cleanup.

## Round-a historical hand-off (recorded before the primary committed it)


COCOLO-EXCEPTION via tools/cocolo-builder.sh; branch fix/113-c, base 731b59aab.
Codex sandbox: **all changes uncommitted; no git commit attempted**. All wrapper
commands and catalogue runs finished. No full/heavy run is in flight.
Runner/containers remain OFF; SETTINGS and ACTIVATION_BLOCKERS were not changed.

## Incoming obligations and scope

H-U21C2-WS / AB3 and AB4, from PLAN-G4-UNITS.md lane C, sub-gate 4.2, and
reviews/040-g4-units-plan/n094-activation-register.md:16,87-92. Unit wiring is
implemented; native production-caller closure remains H-G4C-2. AB2 is H-G4C-1.
Restart/orphan/sweeper integration remains lane A3 / H-G4C-4. No activation blocker
is declared closed by this sandbox build.

## Requirement -> red -> green

Accepted requirements were written in REQUIREMENTS.md before tests, then code.
The G4C-2 settled-journal clarification was written before its additional red test.
All witnesses are in `tests.test_container_launch.ContainedPreparationLaunchTests`.

| Requirement | Production-entry evidence |
| --- | --- |
| G4C-1 / AB3 | `test_production_binding_refuses_while_blocked_or_switch_off`; `test_production_binding_and_launch_use_same_runtime_config_and_only_export`; `test_production_mismatch_removes_created_child_and_never_starts`; `test_production_mismatch_removal_error_keeps_custody_and_prevents_start`; `test_effective_mount_inspection_still_refuses_before_start`; `test_unregistered_private_workspace_cannot_be_used_as_child_export`; `test_preparation_runtime_cannot_override_a_newly_selected_launch_machine`. Initial missing production-binder arguments RED -> all GREEN. |
| G4C-2 / AB4 | The removal-error witness above; `test_production_child_stop_precedes_cleanup_and_failed_stop_is_retryable`; `test_shutdown_stops_every_associated_child_before_cleanup`; `test_discard_waits_for_inflight_create_then_stops_child_before_cleanup`; `test_recorded_child_death_allows_cleanup_after_production_journal_pruning`; `test_missing_journal_without_child_death_proof_retains_custody`. Missing production binding / retained `unknown` after proven death RED -> all GREEN. |

- Initial red, before product edits: named launch/lifetime/activation wrapper,
  **79 tests / 18.837 s**, six missing-argument subtest errors in the new cases;
  separate known activation boot failure. New fixture corrections supplied the
  private workspace arguments and synthetic trusted scratch base, preserving the
  real protected-root and effective-mount checks.
- Additional machine-selection RED: **35 tests / 10.405 s**, cached preparation
  runtime wrongly overrides a newly selected machine. GREEN refuses before create
  when current machine/spec differs, is unavailable, or config identity differs.
- Additional settled-journal RED: **37 tests / 8.162 s**, `cleaned != unknown`.
  Source `project_driver.py:2746,2755` removes the journal before preparation discard.
  GREEN accepts only an existing positive launcher stop-record proof; missing journal
  state without death proof retains both trees. No journal/schema change.
- Final stable named launch/review/lifetime/activation wrapper: **97 tests /
  20.053 s**. Launch **61 tests: 60 PASS, one real-engine SKIP**, all **12 new
  production-entry witnesses PASS**; review **11/11 PASS**, lifetime **7/7 PASS**.
  Activation **17 PASS / one known sandbox boot-identity failure** at
  `test_u1k2_each_control_route_succeeds_with_its_effect_and_starts_nothing`.
  `metadata_errors: []`. This is not a wholly green native run.
- Final root wrapper `test_generate_test_metadata tests.test_s1_launch_metadata`:
  **9 tests / 18.635 s PASS**, `metadata_errors: []`.
- Final required catalogue runner `--module codex:tests.test_container_launch`:
  **61 tests / 19.9 s**, `failed_units: []`, `metadata_errors: []`, G4C-1 and G4C-2
  **demonstrated** (real-engine skip retained). Catalogue regenerated twice with
  cocolo-tfvenv Python -B, byte-identical SHA256 **3eb098c8555229605450b3590efcb90eb285fac86ec82bf5551d4c4397d055f3**.
- One earlier validation raced regeneration and saw the previous catalogue. It was
  rerun only after generation completed; the final stable runs above supersede it.
- Whole-repository pinned Ruff **PASS**. No new count limit, so lifetime_caps.json
  is unchanged. Existing assertions **unchanged -> unchanged**; see assertions.md.

Red-test file for primary's red commit:
`packages/codex-agents/tests/test_container_launch.py` (requirements/registry and
catalogue accompany it). Product changes are `project_runtime.py`,
`container_launch.py`, `container_runtime.py`, and call-only lane integration in
`codex_preparation.py`. No forbidden lane file, digest or inventory pin was edited.

## Runtime behavior

The trusted binder accepts explicit contained mode with the existing switch open,
no blockers, and the launcher's exact runtime. Every runtime the launcher builds
gets its same trusted launch_config; the unit witness uses different Linux config
and runtime bases and proves config precedence in preparation AND the real guard.
The lane registers its original prepared export with that runtime. Start requires
that registration, serializes with cleanup, keeps current machine approval, mounts
only the export, and performs create -> effective inspection -> contained verifier
-> start. Refusal removes this labelled created child; uncertain removal prevents
start and retains custody. Provider/caller environment supplies no admission.

Before worker tree removal, the launch owner closes the preparation against late
starts and proves every associated child gone through the existing stop action.
Failed stop retains custody and supports cleanup retry. Shutdown, two children,
in-flight create, failed create verification and journal pruning have witnesses.
The new call integration does not alter contained-custody internals or its formats.

The new class doubles original input/export decoding (`_build`) and uses fake
engines. Binder, lane/worker handoff, real contained allocation/identity checking,
real planned/effective mounts, launcher, journal, and stop paths are production
code. No direct verifier call is used as production-caller closure. Native proof
and global recorded/orphan cleanup are explicitly open below.

## Broader named runs — NOT native green proof

The grep-derived list includes constructors/binder, prepared/lane callers, launcher
and runtime launch callers. **73 modules** were invoked in seven checked wrapper
groups, each with lifetime and activation guards. These runs preceded only the
localized positive-stop-record correction in `stop_preparation`; grep for that
changed function finds only `test_container_launch`, rerun on the final candidate.
The primary must replay the whole list on the final candidate natively.

| Group | Wrapper wall seconds | Reported tests | Failures / errors | Completion |
| --- | ---: | ---: | ---: | --- |
| 1 | 900.3 | 78 | 80 / 35 | Three lanes hit 900 s and have no test summary; counts are partial. |
| 2 | 362.5 | 422 | 104 / 44 | Finished |
| 3 | 59.9 | 308 | 11 / 11 | Finished |
| 4 | 102.2 | 506 | 21 / 3 | Finished |
| 5 | 86.0 | 383 | 148 / 10 | Finished |
| 6 | 174.0 | 451 | 86 / 29 | Finished |
| 7 | 16.2 | 69 | 17 / 0 | Finished |

Counts include repeated guards, subtests and teardown errors; they are not unique
test totals or native acceptance evidence. The script finishes even when a group
fails; every failure/timeout is retained here. Sandbox process/socket suites can
overrun native timing estimates; group 1 was bounded by the wrapper's hard alarm.

Additional source-obligation wrapper (`test_bridge`, `test_bridge_deadline_delivery`,
`test_bridge_liveness`, `test_workspace`, `test_golive_git_inventory`,
`test_s1_launch_inventory`, lifetime, activation): **265 tests / 280.0 s**,
**199 failures / 132 errors**, including subtests/teardown. Observed causes include
denied `ps`, collector endpoint creation, unavailable native process tracking,
missing boot identity, unknown native scratch, the existing AB5 mount mismatch,
and changed-runtime inventory pins. Failures were not papered over by assertion
or inventory changes. These runs require native replay before review/acceptance.

## Primary native replay

Use `tools/run-tests.sh <candidate-worktree> <candidate-branch> codex <modules...>`;
split into bounded named groups by native timings and include lifetime/activation
in each S26 run. These **82 codex modules** are the affected plus source-obligation
list (includes every socket/process module attempted by this builder):

```text
tests.test_account_billing_admission
tests.test_account_billing_admission_p2
tests.test_account_billing_jobs
tests.test_account_lane_restart
tests.test_b4t_takeover_store
tests.test_billing_gate
tests.test_billing_gate_named
tests.test_billing_probe_worker
tests.test_billing_rejudge
tests.test_billing_rejudge_b
tests.test_billing_rejudge_c
tests.test_billing_writers
tests.test_bridge
tests.test_bridge_deadline_delivery
tests.test_bridge_liveness
tests.test_codex_preparation
tests.test_codex_verifier_preparation
tests.test_contained_preparation
tests.test_container_launch
tests.test_container_launch_journal
tests.test_container_machine
tests.test_container_machine_wiring
tests.test_container_recovery
tests.test_container_runtime
tests.test_container_runtime_2
tests.test_container_runtime_3
tests.test_container_stop
tests.test_deadlines_retention
tests.test_golive_activation
tests.test_golive_custody
tests.test_golive_exchange
tests.test_golive_fix1
tests.test_golive_git_inventory
tests.test_golive_helper_bodies
tests.test_golive_identity
tests.test_golive_identity_markers
tests.test_golive_logins
tests.test_golive_mounts
tests.test_golive_network
tests.test_golive_network_accept
tests.test_golive_network_fix1
tests.test_golive_network_fix2
tests.test_golive_orphans
tests.test_golive_probe
tests.test_golive_profiles
tests.test_golive_recovery
tests.test_golive_store
tests.test_golive_transport
tests.test_health_containers
tests.test_health_workspaces
tests.test_hold_lifecycle
tests.test_host_slots
tests.test_launch_signature_preparation
tests.test_lifetime_cap_guard
tests.test_memory_holds
tests.test_memory_holds_crash
tests.test_memory_holds_lane
tests.test_open_withdrawal
tests.test_project_driver
tests.test_project_holds_schema
tests.test_project_runtime
tests.test_project_start_drain
tests.test_publication_replay
tests.test_result_diagnostics
tests.test_result_lifetime_b
tests.test_review_verdict_required
tests.test_run_driver_retries
tests.test_run_network
tests.test_s15_failure_matrix
tests.test_s15_owner_caps
tests.test_s1_launch_inventory
tests.test_s20_image
tests.test_s20_security
tests.test_s26_container_dispatch
tests.test_s37_r8b_close_after_update
tests.test_s40_stored_legacy
tests.test_s47d_claude
tests.test_signature_worker_pool
tests.test_test_receipt
tests.test_u4_probe_execution_capacity
tests.test_unfreeze_refusals
tests.test_workspace
```

Also run root `test_generate_test_metadata tests.test_s1_launch_metadata` and the
catalogue runner for `codex:tests.test_container_launch`, requiring empty
metadata_errors. Replaying fake-engine units natively does not close the real G2
mounted-object or production native hand-offs.

## Outgoing hand-offs

Runtime file references below are under
`packages/codex-agents/native-package/.codex/orchestration/codex_agents/`.

- **H-G4C-1** — Source `reviews/040-g4-units-plan/n094-activation-register.md:87`
  (AB2), `container_runtime.py:2155` (gate-to-start boundary). Receiver: primary /
  G4 lane N, after G2 and before contained activation / sub-gate 4.2 acceptance.
  Prove the mounted object stays the approved object THROUGH start, including
  the gate-to-start race, on the G2 machine. Proof: **native + review**. Final
  pathname verification alone does not close AB2.
- **H-G4C-2** — Source `reviews/040-g4-units-plan/n094-activation-register.md:16`
  (H-U21C2-WS), `project_runtime.py:116`, `container_launch.py:1382,1408` and
  `codex_preparation.py:677`. Receiver: primary / G4 lane N, after G2, before
  sub-gate 4.2 acceptance/activation. Supply real G2 production binder -> launcher
  -> effective mounts -> verifier -> start proof, replacement/removal-error custody,
  and child-stop-before-cleanup including shutdown, in-flight create and settled
  journal pruning. Proof: **native production caller**; direct helper calls and
  fake-engine replay are supporting evidence only. All blockers remain in force.
- **H-G4C-3** — Source `packages/codex-agents/tests/test_s1_launch_inventory.py:25`
  and `packages/codex-agents/tests/test_golive_git_inventory.py:16` in the source
  wrapper. Receiver: primary / batch integration, before review/acceptance.
  After native proof, review/re-pin affected AST sites and the four changed runtime
  module hashes (`project_runtime`, `container_launch`, `container_runtime`,
  `codex_preparation`); replay inventory, spawn-free and metadata guards. Proof:
  **native + review**. Digest/version work remains primary-owned.
- **H-G4C-4** — Source `codex_preparation.py:233` (`remove_recorded_workspace`),
  `project_driver.py:3298`, `health_workspaces.py:811`, AB6/H-N094-ORPHAN.
  Receiver: **G4 lane A3 / primary integration before contained activation**.
  Recorded/orphan/restart cleanup must preserve custody until every old child is
  proven gone AND shared removal is proven, in coordination with lane A's AB6
  obligations. The live-lane barrier must not be bypassed by those callers.
  Proof: **unit + native + review**. Global restart/orphan acceptance is not
  inferred from this lane's in-memory live-run bindings.

No real-engine call, install, push, commit or activation was performed. All wrapper
processes finished; sandbox `ps` restrictions prevented native helper enumeration,
so the primary retains normal native cleanup checks. Temporary evidence is kept
for owner cleanup under `/private/tmp/g4c-*`, `/private/tmp/g4c_affected.py`,
`/private/tmp/g4c_finish_status.py`, wrapper `/private/tmp/claude-501/rt-g4c-*`, and
the catalogue runner's temporary log directory named in its JSON. The summaries
and exact receiving obligations above are durable; acceptance does not depend on
private scratch logs surviving.

## Accepted dark (D1884, 18 Dec): independent decision A (Claude and Codex ready-with-corrections) at 684c91422
No production regression with the runner and containers off (SETTINGS None; launcher_for refuses explicit configs; contained construction
and registration need runner admission; host preparation unchanged). Native 2661 tests (expected version record; load-sensitive modules
pass alone, 160 OK). ACTIVATION BLOCKERS (follow-up unit Cd, failing tests first):
- H-G4C-1 ownership registry: reject overlapping trees; one filesystem identity/canonicalization (Darwin case aliases) for admission,
  registry lookup and cleanup; consistent workspace matching in stop_preparation row selection.
- H-G4C-2 generation tracking: full stop metadata; generation presence only after create; retire every proven pre-create failure.
- H-G4C-3 guard-before-lock switch-off window; launcher-wide serialization; listener lock inversion (one lock order, bounded waits).
- H-G4C-4 tests: restore exact machine-set equality and the post-start journal-machine assertion; restore negative-test
  preparation_not_authorized / journal assertions; keep a separate ordinary-launch compatibility witness (unregistered shared workspace);
  actual-runtime classification witness with an unregistered source.
- Inherited hand-offs stay: mounted-object identity, native production proof, inventory review, orphan/restart cleanup.
