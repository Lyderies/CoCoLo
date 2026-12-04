# S40 assertions changed

Round 1: none. Round 2 (decision 737): none. Round 3 (decision 739): none.

- No existing assertion was edited or removed. The round-1 tests in `tests.test_s40_standard` are unchanged;
  round 2 adds the `Round2*` classes.
- Product change (MED 2): `contracts.validate_result` now refuses a non-integer usage count or `latency_ms`
  (`invalid_usage`), matching the shipped `schemas/result.schema.json`, which is unchanged. No existing test
  pinned the old acceptance (searched: test_contracts, test_bridge, test_result_diagnostics,
  test_bridge_contract_boundary, test_evaluation, test_learning_analysis); all pass after the change.
- No owner proposal is needed: the shipped schema did not have to change.

Round 3 (decision 739):
- No existing assertion was edited or removed. Round 3 adds `StoredLegacyUsageTests` (STD-33) and two
  `Round2DriftTests` mutation tests (STD-24); the round-2 boundary test still pins the strict default.
- Product change: `contracts.validate_result(..., stored=False)` and
  `result_contracts.checked_result_body(..., stored=False)`; the strict integer rule applies unless `stored=True`.
  `learning_engine.build_outcome` / `build_host_result_records` (`stored_result`) and
  `build_operational_qa_records` (`stored_results`) pass it through. Defaults keep every existing caller as it was.
