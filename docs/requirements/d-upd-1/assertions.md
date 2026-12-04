# D-UPD-1 assertions

No existing assertion was changed or removed.

Checked against the original on purpose (they stay true with the fix, unedited):
- tests.test_b4t_native_p68 `test_B4t_0869_idle_service_that_cannot_be_proven_names_a_working_step`: its idle service's
  launch line names another project root (`/elsewhere`), so U2 still refuses it `predecessor_unproven` with the same text.
- tests.test_b4t_native_p69 `test_B4t_0871_busy_service_that_cannot_be_proven_refuses_write_free_with_the_busy_wording`:
  busy keeps the strict refusal (U2).
- tests.test_b4t_takeover_owner `test_B4t_A1_busy_predecessor_without_identity_refuses_write_free`: unchanged path
  (no stop operation in that tree).

Proposal for the owner (not done here): the idle refusal text in update_takeover.py says "Retry ./setup.sh --update. If
it is refused again ...". After U2 an idle refusal only happens for a service that is not this project's own (another
project or state root in its launch line, another uid, or a non-private endpoint), where a retry will not help. The
wording is pinned by test_b4t_native_p68 (above), so it was left as it is; troubleshooting.md now says what it means.
