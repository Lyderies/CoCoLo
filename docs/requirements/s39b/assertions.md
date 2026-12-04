# Existing assertion proposals (UNAPPLIED)

No existing assertion changed or removed.

Known inherited S39a B2 operation pin, owner question 670:
`packages/codex-agents/tests/test_b2_service_outcome.py`, AuthorityTests.OPERATIONS.

Old:
```python
        'history.routing_evidence', 'history.learning_feedback', 'history.learning_review_case',
        'history.orchestration_report', 'history.capacity_report', 'history.result_reference',
```
New:
```python
        'history.routing_evidence', 'history.learning_feedback', 'history.learning_review_case',
        # S39a P1 project-owner evaluation, also used by S39b P2.
        'history.learning_evaluation',
        'history.orchestration_report', 'history.capacity_report', 'history.result_reference',
```
Reason: the existing equality pin omits S39a's registered operation. Left unapplied.

P2 uses the same operation and reply fields. Contract and record shapes remain closed.

## P2 pin audit

No additional existing assertion edit is needed. The module list in `modules.txt`
contains every located codex operation-set and reply-shape pin, every contract-named
module, and every migration/backup/restore-named module, plus the S39a recovery and
record-copy list. `test_crashed_account` and `test_holds_report` are included because
they also reference the dynamic reply catalogue. `test_reply_shape_live` is a
separate soak invocation in native-rerun.sh. No frozen prior-release reply fixture
is changed. P2 reuses `history.learning_evaluation` and its exact `record, stored`
reply. The reference-only action validators and response type switch are runtime
code, not test pins. `history_canary_paid_usage` is covered by the exhaustive
reason-code union in test_refusal_steps; its plain next step is registered.

All pre-existing test Python files are byte-unchanged. The lifetime-cap registry
has one additive P2 request-validation entry; no existing entry is changed.

## Fix round 1 (decision 717)

No existing assertion changed or removed. `fix-round-1-assertion-audit.txt`
compares every original test method's assertion AST with HEAD. The B2 op-set
proposal above remains UNAPPLIED; no other pin edit is proposed.

Fixture adaptations only in test_s39b_project_lifecycle.py:
- `setUp` now stores champion baselines before the grant. `start` performs no
  extra setup writes, preserving the existing no-write assertions.
- `paired` reuses those baselines, can build only the champion half, and has a
  separate real-builder option with the production unknown-cost usage shape.
- Existing synthetic custody explicitly stubs the new billing resolver with
  subscription / paid / unknown categories. ProductionBillingTests separately
  exercise real original account admissions, consumed grants, protected host
  opens, host outcomes and committed QA, without that stub.

M2 extends S39a's new, not-yet-released operation with `canary_report` only for
completion. It is registered as optional in reply_shapes.py and required/bound
by history_api's action-specific validator. P1 replies stay `record, stored`.
The prior-release fixture lacks this S39a operation and remains untouched.


## Fix round 2 (decision 722, S39B-7)

No existing assertion changed or removed, and no additional pin edit is proposed.
`fix-round-2-assertion-audit.txt` compares all pre-existing test methods with HEAD.
Only `MovedRoutingTests` is added. The inherited B2 proposal above stays UNAPPLIED.
The moved route adds the plain `learning_routing_note` field; non-moved replies
are checked for exact equality with the previous candidate-application behavior.
No stored record, schema, operation or reason-code catalogue changes.
