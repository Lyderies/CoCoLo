# Assertion audit and owner pin proposals

No accepted existing assertion is changed. The user explicitly authorizes changing
S39b's own never-accepted S39B-7 pause tests (decision 728 lifts the pause).

Applied in test_s39b_project_lifecycle.py, MovedRoutingTests:
- moved promotion: baseline execution/selection, empty learned digests and exact
  pause note -> candidate execution/selection, its digest and no pause note.
- project rollback: baseline and exact pause note -> baseline and no pause note;
  empty candidate assertions stay.
- moved CLI: baseline, empty digests and pause note -> promoted candidate, its
  digest and no pause note.
- empty release fast route: baseline plus pause note -> same baseline, no note.
- release authority: refusal to consult the signed versioned registry after move
  -> consult it and route only its released candidate using project lifecycle.
- baseline cutover helper: after-move pause note -> no note; configuration/digest,
  admission reason and changed-selection binding assertions remain unchanged.
Fixture move() supplies an in-process authenticated-service seam, backed by the
real migrated ProjectHistory reader, instead of socket enrollment in the sandbox.
S39B-7's statement is updated to its successor behavior under S39C-4.

UNAPPLIED owner operation pin (inherited question 670 plus S39c):
packages/codex-agents/tests/test_b2_service_outcome.py AuthorityTests.OPERATIONS:
Old:
```python
        'history.routing_evidence', 'history.learning_feedback', 'history.learning_review_case',
        'history.orchestration_report', 'history.capacity_report', 'history.result_reference',
```
New:
```python
        'history.routing_evidence', 'history.learning_feedback', 'history.learning_review_case',
        # S39a evaluations and S39c project lifecycle routing.
        'history.learning_evaluation', 'history.learning_routing',
        'history.orchestration_report', 'history.capacity_report', 'history.result_reference',
```
The new read operation has a closed request and exact candidates/case reply;
calibration reuses history.learning_evaluation's record/stored reply. No frozen
previous-release fixture is edited. Further pin audit and exact owner proposals
will be appended after compatibility checks.

RQ: The brief's L18 candidate pipeline was renumbered L19 by decision 447.
The new P1-P3 pipeline test is tagged L19.1, L19.2 and L19.3. The generated
requirement catalogue reports all three passed in final-focused.json.run.json.
No accepted tests/e2e/requirements.json assertion is edited; its installed-scene
deferrals remain historical and are distinct from these executable owner-store tests.

The four renamed S39B-7 test catalogue links are replaced with their successor
names, as part of the same explicitly authorized never-accepted assertion edits.
The `test_reply_shape_live.DRIVERS` tuple adds test_s39c_project_routing so the
new routing operation has a REAL service producer. Its assertions are unchanged.
The native module inventory is derived from both audits, every matching filename,
and S39b's full native list; nonexistent guessed names are recorded separately.

## Fix round 1: preserve the accepted shared-ledger refusal

The proposed migration assertion edit is withdrawn. The accepted
`test_learning_migration.LearningMigrationTests.test_retired_ledger_refuses_learning_records_but_not_other_work`
remains unchanged: shared `trusted_routing_evidence_refs` raises exactly
`LEARNING_MOVED_ERROR` for a moved project's cited evidence. The migration
hunk has been removed from owner-pin-edits.patch; only the B2 proposal remains.

S39c's own `test_moved_trusted_refs_use_project_authority_and_never_frozen_ledger`
now targets the separate CLI reader, retaining the same trusted-reference,
project-root and unavailable-service assertions:
- Old: `self.p2.ledger.trusted_routing_evidence_refs(self.store.project_id, task)`.
- New: `cli._trusted_route_evidence(self.p2.ledger, self.store.project_id, self.p2.fixture.project_a, task)`.
The mock targets that reader's imported service client instead of the shared
ledger's former delegation. This corrects S39c's unaccepted reader-boundary
assumption; no accepted migration assertion changes.

The added regression
`test_shared_refs_refuse_after_move_while_route_uses_project_evidence` checks
both boundaries independently: exact moved refusal with no project-service
lookup, and promoted routing using project-service refs with no shared-reader
call. `fix-round-1-red.txt` records both subtests failing before the fix.


## Fix round 2 — decision 731

No existing test assertion is changed or removed. The S39b fixture only consumes
host_client separately from the wire payload and mocks project-host startup.
New tests add the missing nonempty-but-omitting release, canary ledger/CLI,
unavailable-baseline, distinct-refusal, host-label and calibration-type coverage.
The calibration conflict wire regression is green on the original runtime.

The user explicitly requested registration of real L19 checks. Applied metadata
edits to tests/e2e/requirements.json, with all accepted statements unchanged:

- L19.1 old checks=[]; deferred=true; reason="Not built yet: the check is added by
  plan step S39a, which turns this requirement green (SW-15, decision 447)."
  New checks=["l19_1_pipeline_accepts_within_bounds_and_refuses_beyond"]; remove
  deferred and reason. The check proves successful P1 admission plus a bounded
  read refusal and the CLI's plain request-budget reason, with no append.
- L19.2 old checks=[]; deferred=true; reason="Not built yet: the check is added by
  plan step S39b, which turns this requirement green (SW-15, decision 447)."
  New checks=["l19_2_pipeline_records_steps_in_order"]; remove deferred and reason.
  The check proves assignment, trials, comparison and ordered lifecycle records.
- L19.3 old checks=[]; deferred=true; reason="Not built yet: the check is added by
  plan step S39c, which turns this requirement green (SW-15, decision 447)."
  New checks=["l19_3_project_pipeline_records_and_routes_end_state"]; remove
  deferred and reason. The check runs the existing P1-P3 owner-store end-state
  regression against the installed scene's product code with import-origin pins.

scripts/e2e_checks_candidate_pipeline.py declares these checks and the lifecycle
runner imports them. Each requires the exact named test to run, pass, and skip
nothing. The relocated-copy execution is verified; the full installed lifecycle
scene is pending the primary native run. L20.1 conformance remains S40-deferred.
This supersedes the earlier paragraph treating L19's deferrals as historical.
