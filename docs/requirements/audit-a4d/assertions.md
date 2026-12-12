# Assertion changes (audit A4-D)

No existing assertion was weakened or removed. Changed tests, old -> new, with the reason:

1. tests/test_e2a_wake_wire.py `test_E2a_8_settlement_is_verified_only_when_every_run_is_released` (fixture only):
   `stub._settle_lost.return_value = lost` -> `stub._settle_lost.return_value = SweepResult(lost, complete=True)`.
   The three assertions (held -> False, all released -> True, empty -> True) are unchanged. Reason (A4D-1): a sweep
   answer must now say it reached every entry; a plain mapping is never a clean stop (that case is asserted False in
   test_audit_a4d_driver `test_an_empty_mapping_is_clean_only_when_the_sweep_reached_every_entry`).
2. tests/test_project_driver.py `test_D1_a_result_on_disk_before_its_record_is_recorded_by_the_next_service_from_the_stored_context`
   (A4D-5, restoring the crash window B2 had removed): right after dispatch
   `assertEqual(('recorded', host), stored_context)` -> with the service's own recording stopped
   (`ResultPersistence._record_published`, `service_record.record_pass` patched to do nothing until the stop)
   `assertEqual(('committed', host), stored_context)` and `assertEqual(0, recorder_rows())`; `restart_host()` ->
   `stop_host()` inside the patch, start after it. Added at the end: `assertEqual(1, recorder_rows())`. Every later
   assertion is unchanged. The B2 "recorded at once" behaviour this line used to pin stays covered by B2's own
   modules (test_b2_service_outcome*, B2-OUTCOME).
3. tests/test_project_driver.py `test_l6_2_a_supplied_non_bridge_route_that_resolves_to_bridge_is_refused_before_admission`
   (A4D-5): `assertEqual('dispatch refused', opened.get('error'))` ->
   `assertEqual(('dispatch refused', 'read_path_not_committed'), (error, reason_code))` plus
   `assertEqual(['route', 'read_paths'], order)` (the read-path check ran after route resolution, the first check did
   not fire) and a committed-context control (`['route', 'read_paths']`, reaches the host start, not refused as
   uncommitted). The no-host-start and zero-binding/capacity assertions are unchanged. Fixture: the assignment's
   permissions now grant `draft-l6b.txt:read`. Found on the first run: the old test's 'dispatch refused' was
   `export_path_not_granted` (the path was never granted), not the uncommitted refusal after route resolution, as the
   A4b verifier suspected. The sibling test_l6_2 (`preflight['reason'] == opened['reason']`) has the same ungranted
   path; it is not in this unit's requirement list (follow-up for the primary).
4. tests/test_project_driver.py: the three `codex_primary_only(...)` calls and the helper are removed (A4D-5): the 25
   Claude-primary variants (ClaudePrimaryDriverTests 19, HostClaudeVerificationTests 1, ClaudePrimaryClaudeChildTests 5;
   the finding said 24) run again with every assertion of their Codex-primary originals.
5. New, not a change: tests/test_project_driver.py `HostRedactionBindingTests` (A4D-5, real host refusal of a changed
   digested body). The fake-host `HomeRedactionRunnerTests` in test_review_runner.py is unchanged.

## Fix round 1 (review 040-a4d-review-run-20261205-092727, F1-F3)
No existing assertion was weakened or removed.

6. tests/test_project_driver.py `test_D1_...recorded_by_the_next_service_from_the_stored_context` (review F3, strengthened):
   added right after `start_project_host` (before any `learning-record-host-result`): a bounded wait (30 s) then
   `assertEqual((('recorded', host), 1), (stored_context, recorder_rows()))` and `assertEqual(['service'], recorded_by())`;
   at the end, after the unchanged `assertEqual(1, recorder_rows())`, added `assertEqual(['service'], recorded_by())`. Only
   that line's comment changed ("by whichever recorder came first" -> "exactly one recovered outcome"). Every other
   assertion is unchanged. Mutation proof: with `service_record.record_pass` kept stopped across the restart the new
   assertion fails (`('committed', host), 0`) where the old test passed through the explicit record.
7. New, not a change: tests/test_audit_a4d_driver.py
   `CutoffRetirementGateTests.test_a_resent_run_cut_off_again_gates_on_its_own_retirement_never_an_earlier_runs` (F1) and
   `UsageStepContainmentTests.test_a_send_that_cannot_be_submitted_is_never_left_resending` (F2).
