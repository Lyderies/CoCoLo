# Assertion changes (audit A3)

No existing assertion was edited, removed or weakened. Existing modules pass unchanged (STATUS.md).

## Proposal for the owner (not applied)
P1 (A3-RECORDER-UNKNOWN): tests/test_b2_service_outcome.py:515 and :715 pin that deleting EVERY recorder row makes a
recorded receipt read `primary (before B2)`. Without a trusted record of when step 20 ran, that case cannot be told
apart from a genuine pre-B2 project, so this unit keeps it. Proposed: record the step-20 migration time (schema step)
and change both assertions to `unknown` when the receipt is newer than that boundary; old -> new:
`assertEqual('primary (before B2)', entry['recorded_by'])` -> `assertEqual('unknown', entry['recorded_by'])` for a
receipt ingested after the recorded boundary, keeping `primary (before B2)` for one ingested before it.
