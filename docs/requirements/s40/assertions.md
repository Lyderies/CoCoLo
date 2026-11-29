# S40 assertions changed

Round 1: none. Round 2 (decision 737): none.

- No existing assertion was edited or removed. The round-1 tests in `tests.test_s40_standard` are unchanged;
  round 2 adds the `Round2*` classes.
- Product change (MED 2): `contracts.validate_result` now refuses a non-integer usage count or `latency_ms`
  (`invalid_usage`), matching the shipped `schemas/result.schema.json`, which is unchanged. No existing test
  pinned the old acceptance (searched: test_contracts, test_bridge, test_result_diagnostics,
  test_bridge_contract_boundary, test_evaluation, test_learning_analysis); all pass after the change.
- No owner proposal is needed: the shipped schema did not have to change.
