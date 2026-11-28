# S38 existing assertions changed

Authority: Q5(b) and owner decision 344 require a mid-run usage cutoff to end `usage_exhausted`, retaining no partial work.

- `packages/codex-agents/tests/test_bridge.py`, `ClaudeBridgeTests.test_run_is_contained_and_a_late_rejection_stops_it_and_blocks_until_reset` (locate by method name): expected tuple terminal state `failed` -> `usage_exhausted`; provider, model, containment, existing `provider_rejected` outcome and file-count assertions retained.
- Same method: expected `output['result']['execution_state'] == 'failed'` -> `'usage_exhausted'`.

The new production fencing test `tests.test_s38_usage_recovery.UsageProductBoundaryTests.test_usage_terminal_fences_and_discards_even_a_partial_result` demonstrated the prior `failed` terminal red, then the required terminal green. The existing native bridge module cannot be run in this sandbox and is explicitly deferred to the primary. No validated reason/outcome was removed; `provider_rejected` remains supported and emitted.

- `tests/test_result_diagnostics.py`, `VerifierInvalidResultTests.test_the_verifier_schema_only_offers_what_the_host_would_accept` (locate by method name): schema expected enum excludes only `timed_out` -> excludes `timed_out` and `usage_exhausted`. The new host-only execution fact must not be offered to a child. `UsageAuthorityTests.test_a_child_cannot_self_report_an_authoritative_usage_cutoff` was red (`None` instead of `invalid_result`) -> green. All other schema and axis combination assertions remain.
