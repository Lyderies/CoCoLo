# Existing assertions changed or removed

None. No old -> new assertion changes.

Fixture additions only (no assertion changes):
- FakeCore: previously routing.get/set fell through to method_not_found; now returns the current core's
  unknown read, owner confirmation and saved reply shape, including op_id. No test expectation changed.
- testdata/core-replies.json: append only routing.get unknown and routing.set confirm/confirmed cases,
  captured from the actual core with sockets blocked. All old cases remain byte-equivalent JSON objects.
- All original snapshots and other existing test files remain unchanged.

Round 2: NONE. Every existing test file, assertion, snapshot and captured fixture remains unchanged.
All 17 round-2 tests are new in s33f_round2_test.go; the complete core capture is a separate artifact.
