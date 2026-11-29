# Assertion and fixture edits — decisions 707, 708 / question 670

No existing assertion was changed or removed in fix round 1. H1 remains **UNAPPLIED** (owner question 670). M2 is **applied, decision 708: builder's own never-accepted test**.

## H1: B2 operation-set pin

File: `packages/codex-agents/tests/test_b2_service_outcome.py`, `AuthorityTests.OPERATIONS`, consumed by `test_operation_set_unchanged`.

Exact old:
```python
        'history.routing_evidence', 'history.learning_feedback', 'history.learning_review_case',
        'history.orchestration_report', 'history.capacity_report', 'history.result_reference',
```
Exact proposed new:
```python
        'history.routing_evidence', 'history.learning_feedback', 'history.learning_review_case',
        # S39a P1 (decision 707): project-owner evaluation of durable project evidence.
        'history.learning_evaluation',
        'history.orchestration_report', 'history.capacity_report', 'history.result_reference',
```
Reason: S39a adds this explicitly registered wire operation. The equality assertion itself stays unchanged. Its expected set is an existing assertion edit, reserved for the owner.

## M2: existing unchecked-QA fixture conflicts with the accepted fix

File: `packages/codex-agents/tests/test_s39a_project_evaluation.py`, `test_review_requires_durable_qa_and_records_verified_project_review`.
The existing successful-review assertion relies on `fixture_review(..., {'accepted': True})` and a manually relinked outcome. This row has neither a valid operational-QA shape nor a valid seal. It must now refuse. Setup/success call edit **applied, decision 708: builder's own never-accepted test** (interim rule, decision 678). Every assertion after the call is unchanged.

Exact old setup / success call:
```python
        fixture_review(self.store, 1, {'accepted': True})
        with self.store._transaction():
            self.store._connection.execute('UPDATE project_operational_qa SET outcome_digest=?',
                                           (trial['outcome_digest'],))
        answer = self.call('review', **arguments)
```
Exact applied new setup / success call (all existing assertions after it unchanged):
```python
        import json
        outcome = json.loads(self.store._connection.execute(
            'SELECT content FROM records WHERE content_digest=?',
            (trial['outcome_digest'],)).fetchone()[0])
        with self.store._transaction():
            self.store._connection.execute('DELETE FROM records WHERE record_id=?', (outcome['record_id'],))
        outcome, _ = self.sealed_review_fixture(outcome)
        with self.store._transaction():
            self.store._connection.execute('DELETE FROM records WHERE record_id=?', (trial['record_id'],))
        trial = self.call('trial', evaluation_assignment_digest=content_digest(self.assignment),
                          trial_id=trial['trial_id'], outcome_digest=content_digest(outcome))['record']
        arguments = {'subject_digests': [content_digest(trial)]}
        answer = self.call('review', **arguments)
```
The now-unused local `fixture_review` import was removed. The new sealed fixture is explicitly synthetic; this is no claim of original runner custody.

## Exhaustive operation / reply / contract pin audit

Searches across `packages/codex-agents/tests`, root `tests`, and runtime for `HISTORY_OPERATIONS`, `OWNER_HISTORY_OPERATIONS`, `LARGE_REPLY_OPERATIONS`, `REPLY_FIELDS`, `operation_set`, `reply_shape`, `frozenset`, `learning_review_case`, and `learning_evaluation` found no additional operation-pin edits required:

- `test_reply_shape_compatibility`: prior-release catalogue must remain frozen; its subset assertion permits new operations, and the runtime-key equality automatically includes this operation. **No edit.**
- `tests/fixtures/reply-fields-8d4a7ce3.json`: frozen old-release contract; do not add a later operation. **No edit.**
- `test_reply_shape_live`: uses dynamic REPLY_FIELDS; the S39a driver is already present, and the in-process wire test emits this operation. **No assertion edit.** Native rerun remains required.
- `test_history_api`, `test_project_service`, `test_project_request_queue`, `test_diagnostic_delivery`: authorizations derive from HISTORY_OPERATIONS; restricted one-operation tests stay restricted. **No edit.**
- `test_b2_service_outcome_hosts`: forbids service-result authority only; the evaluation name does not match. **No edit.**
- `history_api`: operation set, large-reply set, reference-only request and result validators already register the operation. `history_service`, `client_runtime`, `service_host` owner set and host authorization, and `reply_shapes` already register it (`record`, `stored`; no optional fields). **No edit.**
- Learning record/contract pins already include assignments, trials, reviews, comparisons and promotions; these record shapes were not changed. Migration rollback's DERIVED_TYPES was missing these types and is runtime code, now fixed.

L3 is retained as the current P1 host convention; P3/d23 must decide grants. No additional host authority was introduced in this fix.
