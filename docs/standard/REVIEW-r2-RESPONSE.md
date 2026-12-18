# CoCoLo standard 0.1: response to the round-2 Codex spec review

Review: `reviews/040-s40/RESULT-spec-review2.md` in the primary checkout (NOT-READY, 1 HIGH, 1 MED, 1 LOW, on
bdfd09c4). Decision 739. Round 3 author: Claude Opus 5.5 (high). `S` = COCOLO-STANDARD-0.1.md,
`P` = CONFORMANCE-PLAN.md, `G` = scripts/cocolo_standard.py, `T` = packages/codex-agents/tests/test_s40_standard.py.

| # | Finding | Closed in | Evidence (red -> green) |
|---|---|---|---|
| HIGH | Stored results with `latency_ms` 0.5 fail after upgrade | `contracts.validate_result(stored=)`, `checked_result_body(stored=)`; six stored-read callers pass `stored=True` (docs/requirements/s40/STATUS.md lists every caller); S 4 and new STD-33; P STD-33 | `T` `StoredLegacyUsageTests` (6 tests): all red at bdfd09c4, each caller reverted alone is red, all green (red-r3.txt (raw file, kept privately by the owner)) |
| MED | `initialize_result` hand-built; an added field passes `--check` | `G` `_core_drift`: runs `CoreService._initialize`, the `schema.get` handler and `_public_event` and compares their real keys; STD-24 now names exactly the objects compared | `T` `test_an_added_initialize_result_field_fails_the_check`, `test_an_added_schema_get_or_event_field_fails_the_check`: red on bdfd09c4's generator, green |
| LOW | SC-03, SC-09, SC-14 overstated | P scenario table: each labelled "Partial analogue", evidence limit says what it omits | `test_each_local_routing_scenario_is_mapped_to_a_check_or_deferred` |
