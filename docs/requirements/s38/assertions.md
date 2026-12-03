# S38 existing assertions changed

Authority: Q5(b) and owner decision 344 require a mid-run usage cutoff to end `usage_exhausted`, retaining no partial work.

- `packages/codex-agents/tests/test_bridge.py`, `ClaudeBridgeTests.test_run_is_contained_and_a_late_rejection_stops_it_and_blocks_until_reset` (locate by method name): expected tuple terminal state `failed` -> `usage_exhausted`; provider, model, containment, existing `provider_rejected` outcome and file-count assertions retained.
- Same method: expected `output['result']['execution_state'] == 'failed'` -> `'usage_exhausted'`.

The new production fencing test `tests.test_s38_usage_recovery.UsageProductBoundaryTests.test_usage_terminal_fences_and_discards_even_a_partial_result` demonstrated the prior `failed` terminal red, then the required terminal green. The existing native bridge module cannot be run in this sandbox and is explicitly deferred to the primary. No validated reason/outcome was removed; `provider_rejected` remains supported and emitted.

- `tests/test_result_diagnostics.py`, `VerifierInvalidResultTests.test_the_verifier_schema_only_offers_what_the_host_would_accept` (locate by method name): schema expected enum excludes only `timed_out` -> excludes `timed_out` and `usage_exhausted`. The new host-only execution fact must not be offered to a child. `UsageAuthorityTests.test_a_child_cannot_self_report_an_authoritative_usage_cutoff` was red (`None` instead of `invalid_result`) -> green. All other schema and axis combination assertions remain.

## P6 integration fix step (group A, int/p6-runahead; brief: "add it to the catalogue's pinned vocabulary additively")

- No assertion changed. One pinned fixture gained the new code additively:
  `packages/codex-agents/tests/fixtures/s17c-read-only-transcripts.json` (read by
  `tests/test_s17c_installed_catalogue.py` `ReadOnlyTranscriptTests.test_launch_argv_environment_control_bytes_and_records_match_round_one`):
  the child prompt's "Contract guidance" `execution_states` list, for both providers,
  old `[..., "invalid", "timed_out"]` -> new `[..., "invalid", "timed_out", "usage_exhausted"]`. S38 added the state to
  `contracts.EXECUTION_STATES`, which the prompt lists (as it lists the host-only `timed_out`); nothing else in either
  transcript changed. Red before (both subtests), green after.
- Not fixed, recorded as docs/p6-integration/CONFLICTS.md C4: `tests/test_bridge.py`
  `test_schema_valid_child_axes_always_leave_a_committable_result` vs `UsageAuthorityTests` (S38-2/S38-4).

## Decision 691 fix step

- No existing assertion changed or removed. New tests only (tests.test_s38_usage_recovery, S38-6..12). test_bridge#5 (C4)
  untouched (owner question 670).

## Decision 669 (C4) — applied 2026-12-03 on int/p8-owner-edits (owner decision 670)
tests/test_bridge.py `test_schema_valid_child_axes_always_leave_a_committable_result`:
OLD `if execution_state == "timed_out":` -> invalid_result / `child_set_timeout`.
NEW `if execution_state in {"timed_out", "usage_exhausted"}:` -> invalid_result with `child_set_timeout` (timed_out) or
`contract_validation_failed` (usage_exhausted). Reason: a usage_exhausted child result is not committable under the current
result contract (the test was red on b7deafd9 as test_bridge#5); all other execution states unchanged.
