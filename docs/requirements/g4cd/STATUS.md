# Cd status: candidate, native acceptance pending

COCOLO-EXCEPTION via tools/cocolo-builder.sh. Worktree g4cd, branch fix/114-cd,
base 3ddb2e6bd (0.8.113). Codex sandbox: all changes uncommitted; no commit attempted.
Runner and containers remain OFF. No changes to SETTINGS, ACTIVATION_BLOCKERS,
contained_custody.py, codex_preparation.py, runtime release/version records or
installed services. All workloads/engines in this unit are fake.

Read the external builder/control/lifecycle rules, Accepted dark (D1884) and both
worker/verifier confirm2 results plus the independent decision verifier. Requirements
were written before tests and implementation. H-G4C-1..4 below refer to D1884's Cd
activation blockers, not the older same-number mounted-object/native/orphan hand-offs.

| Incoming blocker | Implementation / production-entry evidence |
| --- | --- |
| H-G4C-1 / G4C-1 | Launcher registration checks pending lane claims and registered preparations atomically under the lane registry lock. Weak identity snapshots use the runtime's Darwin-aware canonicalizer, device/inode and ancestor identities for overlap/alias recognition. Admission, cleanup lookup and row selection use the same representation. Tests: `test_overlapping_tree_claims_are_rejected_in_both_directions`, `test_alias_identity_cannot_bypass_foreign_custody`, `test_darwin_case_alias_keeps_foreign_owner`, `test_cleanup_equivalent_workspace_string_still_stops_live_child`. All RED -> GREEN through launcher calls on the production ProjectRuntime-bound lane; Darwin case-alias witness ran on this filesystem, engine fake. Internal lane claims remain reservation inputs; successful launcher registration is the admission gate. |
| H-G4C-2 / G4C-2 | Runtime record callback checks intent only. `record.creating` books uncertain engine effects; `record.created` establishes the generation only after successful create. `record.observed` preserves inspected ID/cgroup before checks/journal/delivery can fail. Every stop merges independently retained metadata; failed composite cleanup remains retryable. Generic proven pre-create exceptions retire runner receipts/writers; uncertain creates keep custody. `test_precreate_argument_failure_does_not_establish_generation`, `test_late_stop_after_recorded_keeps_full_metadata_on_failed_delivery`, `test_precreate_fspath_typeerror_retires_runner_receipt_and_writer`: RED -> GREEN; paired post-create receipt retention and existing primitive/composite proof witnesses PASS. |
| H-G4C-3 / G4C-1/2 | Per-token creation locks replace launcher-wide serialization. Guard runs after acquisition. Row/run/record acquisition waits are bounded (5 seconds, uncertainty retains custody; timed-out stop queues retry). Documented order: row -> run -> record; registry/map locks never wait for those locks. Thread-local deferral releases listener callbacks only after the calling thread has released its row/run locks; stop/retry also notify outside record locks. `test_switch_off_while_waiting_for_creation_lock_refuses_before_create`, `test_slow_stop_does_not_block_unrelated_run`, `test_contested_run_stop_has_bounded_wait_and_retains_retry`, `test_stop_listener_runs_outside_creation_and_record_locks`: RED -> GREEN. Existing direct/request/retry intent-create interleavings PASS and collect both threads' exceptions. |
| H-G4C-4 / G4C-1 | Restored exact machine-set equality, post-start journal machine, precise negative reason and journal machine/intent. Classification witness now uses an unregistered source in the actual namespace (ownership cannot supply the refusal). Separate ordinary-launch witness successfully launches an unregistered bridge-input leaf inside the shared root, without binding/registration, on exactly cocolo with started journal. All restored/new witnesses PASS. |

## Evidence

- Initial RED wrapper: 170 tests / 32.588 s, 9 failures / 1 error; corrected/expanded
  RED: 131 tests / 57.089 s, 11 failures / 0 errors. Expanded baseline RED against
  unchanged HEAD product bytes: 173 tests / 39.009 s, 13 failures / 2 errors.
  Candidate product bytes were restored afterward. Red results include the two
  unchanged sandbox baseline failures below. New fixture corrections are recorded
  here, not hidden as product regressions: journal state uses `gone` rather than a
  helpers-only `container_gone` field; late-stop removal must be uncertain; unrelated
  stop needs a real journal intent; ordinary layout compatibility uses a permitted
  bridge-input leaf. Darwin alias baseline fails with the wrong late runtime
  refusal; candidate refuses at preparation admission before create.
- Latest required seven-module wrapper: 218 tests / 45.003 s, 2 baseline failures,
  zero errors. Launch, contained preparation, project runtime, runner profiles and
  lifetime PASS, including all new witnesses. Only failures: activation control
  route lacks sandbox boot identity (`custody['boot'] is None`) and machine wiring
  expects `machine_memory` but receives `guest_mounts_incomplete`; both reproduced
  against unchanged HEAD. Real-engine skip retained.
- Inventory pins and all assertion restorations are listed old -> new in
  assertions.md. Process-site keys and call expressions are unchanged.
- Final expanded wrapper: **394 tests / 94.653 s, 55 failures / 1 error**.
  All Cd witnesses and unchanged seam scans PASS. Expanded HEAD replay (runtime,
  launch journal, inventory, lifetime, activation): **134 tests / 13.278 s,
  54 failures / 1 error**, reproduces every final failure identity except the
  separately HEAD-reproduced machine-memory assertion above. The runtime failures
  are early mount-inspection refusals; journal failures include explicit
  process_tracking_unavailable; the runtime error follows a refused/removed fake
  container. Inventory has eight unchanged HEAD modules with stale hashes
  (contained_transport, contained_custody, egress_proxy, login_proxy, login_store,
  result_scrubbing, review_runner, runner). These pins were not altered. The two
  initial expanded seam-scan failures were Cd regressions: explicit _Tree
  construction fixed both without changing either assertion.
- Catalogue regenerated twice byte-identically: SHA256
  dfa031eb9874eeec2adabde269e9250225ad6e9ca6b54d2e75bc15674281a4ea.
  Final root metadata wrapper passed **9 tests / 17.966 s**. Final catalogue
  execution of all three touched test modules plus lifetime/activation:
  **173 tests / 30.6 s**, **metadata_errors: []**, budget_failures: []. Only failed
  units are activation and machine wiring on the same two HEAD baseline assertions;
  every new/changed witness passes through the catalogue. Review-verdict catalogue
  validation also reports metadata_errors: [] in the expanded run.
- Whole-repository pinned Ruff and git diff --check PASS on the final candidate.
  All runs have ended; no test/review/full run remains in flight.

## Remaining acceptance

This is unit proof, not permission to activate. Primary native affected/review
acceptance remains required. Inherited G4C mounted-object-through-start, G2
production caller, inventory review and recorded/orphan/restart cleanup obligations
remain open in their original receiving units; this unit does not reassign them.
No new owner decision is requested. No full/heavy run has been started.

The outside-sandbox named replay was rejected by automatic approval review:
`approval request failed`; no further reason was supplied and no native run started.
Primary native command, from the external control repository (includes the full
container-stop module for native stop/process acceptance before review):

```text
tools/run-tests.sh ~/Code/temp/g4cd fix/114-cd codex tests.test_container_launch tests.test_container_machine_wiring tests.test_contained_preparation tests.test_project_runtime tests.test_container_runtime tests.test_container_launch_journal tests.test_s26_container_dispatch tests.test_golive_profiles tests.test_golive_git_inventory tests.test_review_verdict_required tests.test_lifetime_cap_guard tests.test_golive_activation tests.test_container_stop
```

## Outgoing hand-offs

- **H-G4CD-NATIVE-1** — Source this STATUS.md native-command block and
  packages/codex-agents/native-package/.codex/orchestration/codex_agents/container_launch.py:2156
  (`stop` bounded/serialized paths). Obligation: native
  replay of the complete list above after the primary commits the candidate;
  investigate any non-baseline failure before accepting. Proof: native + review.
  Receiver: primary, Cd acceptance/batch integration. Open; automatic approval
  rejection prevented this builder's native replay.
- **H-G4CD-BASE-1** — Source
  packages/codex-agents/tests/golive_spawn_inventory.json:259 and the eight unchanged
  module rows listed in Evidence. Obligation: review/reconcile the batch's stale
  inventory pins, and classify the HEAD runtime/journal failures natively. Proof:
  review + native. Receiver: primary, batch inventory/affected acceptance. Open;
  not a request to weaken or bypass inventory assertions.

Red-test files for the primary's separate red commit:
`packages/codex-agents/tests/test_container_launch.py`,
`packages/codex-agents/tests/test_container_machine_wiring.py`,
`packages/codex-agents/tests/test_golive_profiles.py`.
Temporary evidence is retained under /private/tmp/g4cd-* and wrapper folders
/private/tmp/claude-501/rt-g4cd-* for owner cleanup; durable results are summarized here.
