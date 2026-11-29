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

## Additional accepted migration pin (UNAPPLIED)

`test_learning_migration.LearningMigrationTests.test_retired_ledger_refuses_learning_records_but_not_other_work`
currently expects `LEARNING_MOVED_ERROR` from `trusted_routing_evidence_refs`.
Old: `with self.assertRaisesRegex(LedgerError, LEARNING_MOVED_ERROR):` around
`self.source.trusted_routing_evidence_refs(self.project, cited)`.
New: mock the project-service read, assert its exact trusted refs and exact
state/project/task/owner-label call; when it returns unavailable, assert
`LedgerError("project routing evidence could not be checked")`.
Reason: S39c explicitly replaces that interim refusal with a project-store
read; all shared-ledger writes and cycle-refusal assertions stay unchanged.
The exact owner patch for this and B2 is owner-pin-edits.patch. It is NOT applied.

assertion-audit.json enumerates every changed pre-existing assertion AST. All
entries are the explicitly authorized S39b MovedRoutingTests; no other existing
assertion changed. New test/helper setup and catalogue entries are additive.
