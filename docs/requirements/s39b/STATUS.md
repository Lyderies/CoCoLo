# S39b P2 project lifecycle

Accepted before tests, 2026-11-29. Work only in cocolo-s39b; no git writes.

- S39B-1: Separate owner-authorized canary and promotion transitions run on project stores, consume durable project evidence and record their results there; the shared ledger still refuses moved learning.
- S39B-2: Canary completion replays only bounded durable paired outcomes with checked QA and known zero cost; any paid or unknown-cost evidence is refused with a plain reason and no writes or provider launch.
- S39B-3: Rollback records exact failback to the previous promoted configuration and refuses invalid lifecycle states.
- S39B-4: Drift uses a bounded indexed slice of later durable rejecting comparison evidence, records detection in the project store, and fails back to the previous champion.
- S39B-5: Migration rollback protects every P2 record type, including canary reports and owner grants, in empty and activated-import cutovers.
- S39B-6: The owner CLI and existing project evaluation wire route all P2 actions to the project owner, fail closed on authorization/evidence/capacity failures, and perform no I/O at import.

Implementation is complete. Existing assertions are immutable; proposals are in assertions.md.

## Implemented

P2 is replay-only. `project_learning_owner.project_lifecycle` derives transitions from
project evidence, using S39a's indexed, bounded dependency reader and activated import.
`learning_engine.require_free_canary_outcome` requires known zero-cost durable outcomes;
no P2 operation has a provider/launch adapter. Completion requires the exact bounded
case set, paired configuration/case/fixture bindings, checked QA and an accepted durable
review of exactly those outcomes. Reports and their lifecycle transitions commit together.

Canary and promotion retain separate signed owner grants. The native host asks the
account owner's existing verification endpoint to verify the exact grant against its
current key; the authenticated adapter binds that proof to the project request. The
project owner enforces project/candidate/champion/review/bounds/time/single use and appends
the grant with its transition atomically. A missing proof fails closed. Grant time must
postdate both evidence ingestion and its claimed observation. No new wire operation,
table, index or record shape is introduced. One refusal code has a plain explanation and
next step. P3 remains responsible for its broader grants/calibration work; ordinary
review/rollback/drift retain S39a's enrolled-primary authorization convention.

The immutable candidate base is the previous champion configuration. Reverted and
`drift_detected` lifecycles resolve to that exact base; drift requires later durable
rejecting comparison evidence. All P2 types are migration rollback guarded, including
`canary_report` and `owner_grant`. The shared ledger's moved refusal is unchanged.

## Requirement evidence

- S39B-1: `test_canary_and_promotion_record_in_project_shared_refuses`, plus exact-grant,
  failed-atomic-commit and grant-ingestion-time tests.
- S39B-2: `test_paid_or_unknown_canary_refused_plainly_without_writes`,
  `test_canary_requires_checked_qa_and_complete_review`, and the CLI refusal test.
- S39B-3: `test_rollback_restores_previous_promoted_configuration`.
- S39B-4: `test_drift_reads_indexed_evidence_past_lifetime_cap_and_fails_back` uses
  10,001 unrelated outcomes and checks the actual SQL plans for indexed LIMIT reads,
  no table scan and no temporary sort.
- S39B-5: `test_migration_rollback_protects_each_p2_type` tests each P2 type under
  both cutovers. `migration-guard-red-replay.txt` restores only the original guard
  in memory and reproduces four unsafe rollbacks; production guard passes.
- S39B-6: `test_cli_routes_all_p2_commands`, exact authorized-grant wire tests,
  native host/account verifier test and request-capacity release test.

`red.txt`: six initial tests fail before implementation (five absent P2 methods and
all five CLI routes). `grant-time-red.txt` and `cli-failed-canary-red.txt` isolate two
additional defects before their fixes. All existing assertions remain unchanged.
Fixtures are explicitly synthetic sealed/attested evidence, not claims of original
runner custody or paid provider execution. Initial green: 12 tests, 26.724 s.

## Final verification

**All 15 S39b checks PASS**, including the final missing/unchecked/owner-rejected
canary evidence regressions. `p2-final-evidence.json` lists the registered checks;
`stable-results.json` records the final frozen-source selection: 24 modules,
391 tests, 73.1 s, `metadata_errors: []`. P1, P2, evaluation and GEN all pass.
Six service/socket/CLI-upgrade modules still fail in this sandbox and require the
primary's native rerun; their complete traces are in `stable-failures/`.
Unlike the superseded compat-3 selection, stable has **zero package-integrity
failures**. Every selected test process has finished; no run remains in flight.

The earlier three compatibility selections exercised 67 modules, 1,280 tests,
in 122.3 / 143.7 / 70.1 s. All have `metadata_errors: []`. They include every
migration/backup/restore-named module and all located op-set/reply/contract pins.
Core and the separate Claude contracts check bring the unique selected total to
77 modules. The inherited B2 op-set failure remains exactly the known S39a
`history.learning_evaluation` omission. See assertions.md; it is UNAPPLIED.
The expensive live reply producer is deferred to the primary's native run.

Functional lifetime-cap and RS-F S2 checks pass, but their two-module isolated
runner still exceeds unit timing budgets on this machine; isolated-budget-results.json
preserves the measured overruns. Broader selections also have socket/process wait
budget overruns. These are **not claimed green**. Do not change existing budget
assertions: rerun natively. No full suite was run.

Final catalogue regeneration is twice byte-identical (metadata-idempotence.txt);
GEN passes. Repo-wide pinned Ruff, git diff --check and native shell syntax pass.
No pre-existing test Python file or assertion was changed. The cap registry has
one additive entry only. native-rerun.sh contains exactly all 77 listed modules
plus the live reply producer. Apply the owner-only B2 pin first; the script stops
on failures. The primary commits and runs native verification.

The checkout remains `feat/s39b-learning-p2` at a029d3ef, uncommitted. A reopen probe
passes (1.730 s): promotion survives closing/reopening the actual project store,
then rollback restores the champion. The import probe blocks explicit file/database
I/O for all four learning modules after the existing collector runtime source-digest
initialization. A separate retained trace identifies that pre-existing source hash
boundary; no new module-level persistence access was added.

## Final fail-closed refinement

Two added red tests (`canary-feedback-red.txt`, `canary-missing-qa-red.txt`) prove that
promotion must revisit the report's exact outcome references. The shared bounded
reader now follows only those references; promotion refuses later owner rejection,
missing outcomes or unchecked QA. This adds no index, table or count check. The
new P2 module now has 15 tests. The completed stable selection reran all 19 modules from the
source-overlapped compatibility batch plus P1, P2, evaluation, lifetime caps and GEN.
No runtime file is edited during that selection. Its final result supersedes the
older 13-test focused selection and the overlapped compat-3 result.
