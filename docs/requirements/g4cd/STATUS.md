# Cd status: Fix round 1 — candidate, native acceptance pending

COCOLO-EXCEPTION via tools/cocolo-builder.sh. Worktree g4cd, branch fix/114-cd,
starting HEAD cd3c9bdbb; branch base 3ddb2e6bd (0.8.113). Codex sandbox: changes
remain uncommitted; no commit attempted. Runner and containers remain OFF.
Fakes only; no real credentials, installed services, SETTINGS, activation blockers,
release records, codex_preparation.py or contained_custody.py were changed.
Read the complete worker reply and vresult.json from review run
040-g4-cd-review-run-20261218-081920 plus the external builder/control/lifecycle rules.

## Repairs and deterministic witnesses

The accepted requirements are H-G4C-1..4 / G4C-1/G4C-2 in REQUIREMENTS.md and the
2026-12-18 fix brief. The following tests were observed RED before their repair,
then GREEN in focused wrapper runs (final validation below). Test names are in
`packages/codex-agents/tests/test_container_launch.py` unless qualified.

| Finding | Repair and red witness |
| --- | --- |
| Shared-runtime deadline / G4C-2 | Thread-local, nested custody budgets replace the runtime-global deadline; complete_custody, owner retirement and gone consume the calling operation's budget. `test_overlapping_shared_runtime_cleanup_keeps_each_budget` forced one cleanup to finish while another remained inside reconciliation. |
| Inspect metadata / G4C-2 | Missing fields preserve valid known metadata; malformed identity refuses delivery and a conflicting inspected ID refuses before changing descriptors. `test_partial_inspection_preserves_created_identity` and `test_conflicting_inspection_preserves_created_identity` inspect metadata at the read-back boundary and test a later partial stop. |
| H-G4C-3 / G4C-1/2 | Stop-record acquisitions are bounded, including primitive recording; timed-out stops queue retries. Every retry timestamp uses one dedicated short lock and coherent due checks. Filesystem snapshots and login/journal I/O run outside registry/map locks. Admission/identity operations use bounded per-dispatch/session locks. Red: `test_record_lock_timeout_queues_retry_and_launch_cleanup_is_bounded`, `test_primitive_recording_never_waits_without_deadline`, `test_preparation_identity_inspection_runs_outside_registry_lock`; profiles tests `test_runner_login_io_runs_outside_map_lock`, the before/after/restore identity I/O tests, and `test_slow_login_reservation_does_not_block_unrelated_session`. |
| Changed workspace / G4C-1 | Retain the registered absolute spelling alongside canonical path/inode. The original pathname becoming a symlink still selects its custody row and refuses changed custody before claiming success or closing the row. `test_changed_workspace_spelling_refuses_cleanup_with_live_child`. |
| Runner retirement / G4C-2 | Invocation-local create state drives retirement independently of another journal read. Writer finish runs on proven pre-create failures; only that writer's matching runtime leases are removed after finish. Profiles: `test_persistent_journal_read_failure_finishes_runner_writer`, `test_postclaim_argument_failure_removes_only_matching_runner_lease`. Existing uncertain-create retention witness passes. |
| Determinism / G4C-1/2 | Switch witness now synchronizes after the second guard; removing only the under-lock guard was observed RED with one forbidden create, then restored. Unrelated-stop witness requires the second primitive, not merely thread completion. Outer waits are generous; lock acquisition uses an injected 0.05-second timeout. `test_launch_lock_timeout_queues_first_stop_and_retry_runs_primitive` holds a launch with no prior stop and proves the later retry invokes the primitive and removes the child. |
| Retirement LOW / G4C-2 | Reference-counted run locks include waiters and disappear only after the last user leaves. Completed custody prunes create attempts and full generation metadata; stop/death proofs remain available for repeat stops and preparation retirement. `test_retirement_prunes_operation_maps_without_repeating_stop` was RED before pruning. |

The initial expanded red wrapper had 143 tests, eight failures and one error in
29.844 seconds (including the unchanged activation failure); the incomplete
inspection fixture was corrected to reach read-back, and its two separate tests
then failed on lost/conflicting IDs. The Busy-lock fixture was corrected to have
both context-manager methods; its red result then explicitly identified the
unbounded wait. Additional map-lock and retirement red witnesses ran separately.
No raw logs or evidence files were added to the repository.

## Validation and matched base

- Clean, separate base checkout: `/private/tmp/g4cd-fix1-base`, detached at
  **3ddb2e6bd**, no source/test overlays. Wrapper ran launch, machine wiring,
  profiles, host slots, recovery, runtime, stop, contained preparation, project
  runtime, launch journal, identity, activation, lifetime and inventory:
  **450 tests / 364.304 seconds; 99 failures, one error**.
- Intermediate candidate broad wrapper: the same modules except inventory:
  **470 tests / 363.644 seconds; 97 failures, one error**. Every one of its 98
  failing identities (including parameterized subcases and the error) also failed
  on the clean branch base. No candidate-only failure. This supersedes comparisons
  against 0.8.112. Final candidate validation is recorded below.
- The four host-slot failures (M1_M3_M4 and all three PREPCLEAN preparation-cleanup
  cases) and recovery C4 lost-service stop failure reproduce on base with
  `collector endpoint could not be created`. Machine wiring's `machine_memory`
  versus `guest_mounts_incomplete`, activation's missing boot identity, runtime's
  early effective-mount refusals/error, and stop/journal process-tracking/watchdog
  failures likewise reproduce on base. No assertion was changed to conceal them.
- Transient candidate setup failures were corrected: catalogue generation initially
  used Python without Hypothesis; rerunning with the required read-only test venv
  succeeded. The pending catalogue/inventory mismatches were fixed, including
  preserving the embedded process-site key when adding the thread-local import.
- Catalogue regenerated twice byte-identically, SHA256
  `09dd3b6e52ed69bc0305d81d87fd61ae6a9b4ce135abbe7f2a2cc17317ba2501`.
  Root metadata + S1 catalogue wrapper: **nine tests / 21.494 seconds, PASS**.
  Catalogue execution: **149 tests**, `metadata_errors: []`, `budget_failures: []`;
  only failed unit was activation on the same base-reproduced boot assertion.
- Runtime inventory changes and existing assertion old -> new mappings are in
  assertions.md. Only the two touched modules' hashes change, across four rows;
  process-site keys and expressions were compared unchanged. Whole-tree pinned
  Ruff and git diff --check pass.

### Final frozen-source validation

- Required final **16-module codex wrapper: 545 tests / 364.077 seconds;
  97 failures, one error**. Compared every failing identity, including every named
  subcase and the runtime error, against the clean 3ddb2e6bd run: **all 98 match;
  zero candidate-only failures**. Launch, profiles, identity, inventory,
  review-verdict/catalogue, dispatch, contained preparation, project runtime and
  lifetime modules pass, including every new or strengthened witness.
- Final root metadata/S1 wrapper: **nine tests / 21.411 seconds, PASS**.
- Final catalogue execution: **149 tests**, slowest module 47.0 seconds;
  `metadata_errors: []`, `budget_failures: []`. Only failed unit is activation's
  base-reproduced missing boot identity. Run records were directed to /dev/null.
- Every final failure below also fails on clean base 3ddb2e6bd; counts include
  parameterized subcases. None is classified only by resemblance to an older base.

| Final failing module | Final outcome | Also fails on 3ddb2e6bd |
| --- | --- | --- |
| test_container_stop | 39 failures; process tracking / watchdog process witnesses unavailable in sandbox | Yes, every identity |
| test_host_slots | Four failures: M1_M3_M4 and three PREPCLEAN cases; collector endpoint unavailable | Yes, all four |
| test_container_recovery | One C4 lost-service stop failure; collector endpoint unavailable | Yes |
| test_container_machine_wiring | One machine-memory / incomplete guest-mount refusal mismatch | Yes |
| test_container_runtime | 46 failures and one error following early effective-mount refusal | Yes, every identity/subcase |
| test_container_launch_journal | Five process-tracking / refused-start consequence failures | Yes, all five |
| test_golive_activation | One missing sandbox boot identity | Yes |

Whole-tree pinned Ruff, git diff --check, unchanged process-site key/call checks
and final inventory assertions pass. The clean base checkout still has no changes.
All wrapper/catalogue runs have ended; no test, review or heavy/full run remains
in flight. Native socket/process/mount acceptance remains open to the primary;
this sandbox comparison is not a native acceptance claim.

## Outgoing hand-offs

- **H-G4CD-NATIVE-1** — Source
  `packages/codex-agents/native-package/.codex/orchestration/codex_agents/container_launch.py:2266`
  (`stop`) and `:2117` (`complete_custody`). Obligation: primary native replay of
  the final module list below and review of final candidate bytes; sandbox process
  and socket restrictions prevent native acceptance here. Proof: native + review.
  Receiver: primary, Cd acceptance/batch integration. Open. No activation authority.
- **H-G4CD-BASE-1** — Prior inventory/base-classification obligation is now supported
  by an actual clean 3ddb2e6bd replay. All intermediate candidate failures match
  that base; final inventory pins cover only this unit's two touched modules.
  Primary still confirms native classification of socket/process/mount failures.
  Proof: native + review. Receiver: primary, batch affected acceptance. Open.

Primary final native command (from the external control repository):

```text
tools/run-tests.sh ~/Code/temp/g4cd fix/114-cd codex tests.test_container_launch tests.test_container_machine_wiring tests.test_golive_profiles tests.test_host_slots tests.test_container_recovery tests.test_container_runtime tests.test_container_stop tests.test_contained_preparation tests.test_project_runtime tests.test_container_launch_journal tests.test_golive_identity tests.test_golive_git_inventory tests.test_review_verdict_required tests.test_s26_container_dispatch tests.test_lifetime_cap_guard tests.test_golive_activation
tools/run-tests.sh ~/Code/temp/g4cd fix/114-cd root test_generate_test_metadata tests.test_s1_launch_metadata
```

Inherited mounted-object identity through start, production G2 and orphan/restart
acceptance remain with the primary in their original receiving units. No new owner
decision or activation is requested. No heavy/full run was started.

Red-test files for the primary's red/green commit handling:
`packages/codex-agents/tests/test_container_launch.py` and
`packages/codex-agents/tests/test_golive_profiles.py`.
