# F7a status

Requirement recorded before tests/runtime edits. Worktree g4f7a, branch fix/114-f7a.
Runner OFF; containers OFF; fakes only, COCOLO_SKIP_REAL_PODMAN=1 on every run.
No real credentials, sign-in files or containers accessed. No commits permitted
in this Codex sandbox. Red-test file: packages/codex-agents/tests/test_g4_f7a_observe_after.py.

## Outgoing hand-offs

| ID | Source | Obligation | Proof class | Receiver |
|---|---|---|---|---|
| H-G4F7A-LIVE | H-N21; control reviews/040-g4-briefs-b/U21-CHECKLIST-table.md.txt:29 and U21-CHECKLIST-HN21-HN25.md.txt:339-342 | After G3, prove production after-observation with the real driver/ledger: missing-before restart/lost child uncertain without admitted charge, mismatch never admitted, matching control settles; cite production callers on the candidate. | live | U18 Stage F / G4 4.6 |
| H-G4F7A-NATIVE | H-N21; control reviews/040-g4-briefs-b/U21-CHECKLIST-table.md.txt:29 | Resolve the two legacy assertions listed in assertions.md under D1849, run the full named native scope below on the frozen candidate, and collect independent/security review before acceptance. Sandbox approval review rejected the native rerun. | native + review | Primary before U18 Stage F / G4 4.6 acceptance |

Incoming: H-N21 implemented here; H-U21-B-1 / H-N20 prerequisite F8b is in this tree;
its native/owner-live acceptance is not claimed by this unit. H-N25 belongs to F7b.

## Change and baseline proof

Base: 5f96502b8 (batch/0.8.114), branch fix/114-f7a. Changes remain uncommitted;
the primary must preserve the red-test file named above before applying runtime changes.
Only project_driver.py changes at runtime: unavailable recovery restoration now
persists uncertain through the same guarded writer as completion failures. A
current sign-in cannot replace missing/consumed before evidence. Existing durable
before bindings still support trusted recovery; completed decisions are preserved.
No settlement schema, reason code, ledger policy, process sink or launcher change.

Confirmed baseline red run (before any runtime edit): 33 tests / 13.547s,
2 new behavioral failures, 0 errors, plus the existing activation boot-identity
sandbox failure. New regression failures:
- test_restart_without_before_observation_persists_uncertain
- test_child_lost_without_before_observation_persists_uncertain
Both expected persisted uncertain and saw unresolved; both pass after the fix.
The other six new tests passed on the base and remain controls: a real new-launcher
ValueError through completion, unavailable provider after child loss, matching and
mismatch through both production completion and recovery. There was no baseline
mischarge found. The brief's request for every case to be red cannot truthfully be
claimed for already-correct wiring; no controls were falsified or requirements weakened.

## Verification

Every run uses COCOLO_SKIP_REAL_PODMAN=1 and the control tree's tools/run-tests.sh
with this worktree/branch (except the separately required guarded metadata runner).
- New module: 8 / 18.154s, all pass, through _advance or _settle_lost with real
  RunDriver/ContainerLauncher/LaunchJournal/LearningLedger/project settlement store.
  Engine, providers and account/writer transport are synthetic; transport delegates
  settlement and signed closure to real account views and the real project store.
- Guarded parallel_tests --module codex:tests.test_g4_f7a_observe_after: exit 0,
  16.565s test job time; discovery 4.773s, preflight 15.794s; metadata_errors [],
  requirement_failures [], budget_failures []. All eight tests pass.
- Root test_generate_test_metadata + tests.test_s1_launch_metadata: 9 / 26.967s,
  OK, metadata_errors []. Catalogue regenerated; only own requirement entries added.
  Consecutive regenerations byte-identical, SHA256
  d241771d6c7f3ef0bd3fd5156f9569e3c415d80ec0554cb8bbb34cd446bdde11.
- Identity/recovery focused wrapper: 149 / 137.815s, 4 failures, 0 errors.
  Two expected old unresolved -> uncertain assertions are listed in assertions.md
  and await file-scope disposition; the other failures are activation's unavailable
  kernel boot identity and OverlappingRecoveryTests.test_monitor_reaches_deadline_while_launcher_is_live
  (expected live, sandbox reports uncertain). The latter is H-N25/F7b/native scope;
  no overlap assertions were changed. All new tests and golive_identity pass.
- Required 27-module observation/driver/recovery/settlement/lost-run/host-slots/
  inventory/activation run: 386 / 104.655s, 180 failures, 9 errors, 4 skips.
  Collector sockets cannot be created (PermissionError / collector endpoint could
  not be created); mixed-module state then causes activation refusal. The driver
  AST inventory also required the permitted pin refresh recorded in assertions.md.
  These results are not a native pass. The native rerun request was rejected by
  automatic approval review with "approval request failed"; primary must rerun.
- Ruff check . and git diff --check pass.

Final checks after the permitted driver inventory refresh:
- Focused wrapper (new module, golive_git_inventory, lifetime_cap_guard,
  golive_activation): 37 / 15.823s, 1 failure, 0 errors. New module 8 / 15.823s,
  inventory 4 / 8.994s and lifetime guard 7 / 1.364s all pass; activation alone
  retains the same baseline test_u1k2 boot=None sandbox failure (18 / 11.082s).
- Root metadata rerun: 9 / 22.247s, OK, metadata_errors [].
- Expanded lifetime wrapper (the eight lifetime modules named below, new module,
  inventory, activation and review_verdict_required): 147 / 355.031s, 45 failures,
  0 errors. Failures involve collector socket creation, unavailable process
  tracking/boot identity, synthetic signature-worker timeouts, and consequent
  runner/session refusals. All must be verified natively; no blanket pass claimed.
  This run completed normally within the wrapper's limit; none was killed.
- Shared inventory diff changes only project_driver.py's module hash. Measured
  new-module timing registered as 18.2s. All other registry changes are own entries.
- No existing test assertion was changed: scope clarification was requested for
  test_golive_recovery.py:1016 and no expansion was received. Primary disposition
  is explicit in assertions.md and H-G4F7A-NATIVE. No requirement is weakened.
- No wrapper, test run, full run or metadata generator remains in flight.

## Native rerun scope for the primary

Run the following codex modules through tools/run-tests.sh after the assertion
disposition and on the frozen candidate; keep COCOLO_SKIP_REAL_PODMAN=1:
tests.test_g4_f7a_observe_after, tests.test_golive_identity, tests.test_golive_recovery,
tests.test_project_driver, tests.test_container_recovery,
tests.test_account_observation, tests.test_account_observation_backup,
tests.test_account_observation_failure, tests.test_account_observation_jobs,
tests.test_account_observation_runs, tests.test_account_observation_schema,
tests.test_cli_observation_runtime, tests.test_cli_observation_runtime_2,
tests.test_account_settlement, tests.test_account_settlement_driver,
tests.test_account_settlement_lifecycle, tests.test_account_settlement_recovery,
tests.test_account_settlement_wire, tests.test_crashed_settlement,
tests.test_crashed_settlement_socket, tests.test_s15_settlement_matrix,
tests.test_lost_run_settlement, tests.test_lost_run_settlement_b,
tests.test_lost_run_settlement_c, tests.test_host_slots, tests.test_host_slots_2,
tests.test_lifetime_cap_guard, tests.test_golive_activation,
tests.test_golive_git_inventory, tests.test_review_verdict_required,
tests.test_cleanup_receipt_lifetime, tests.test_open_request_lifetime,
tests.test_result_lifetime, tests.test_result_lifetime_b,
tests.test_s32_runner_lifetime, tests.test_u1_orchestration_lifetime,
tests.test_watchdog_lifetime. Root: test_generate_test_metadata and
tests.test_s1_launch_metadata. No live or native acceptance claimed.

Raw wrapper output and generated synthetic test fixtures stay only in temporary
wrapper-owned folders for primary cleanup; no raw logs/evidence enter this tree.
