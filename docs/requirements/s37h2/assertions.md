# S37h2 assertions changed

None. No existing assertion was changed or removed. Every addition is in new modules
(`tests/test_s37h2_pool_proof.py`, `tests/test_s37h2_plain_input_errors.py`). The CLI keeps `error: "input validation failed"`
and exit status 2 for every refusal; only `reason` and `next_step` are added where fixed wording was written.

## Round 3 (decision 711): my own, never-accepted test
`test_S37_POOL_1c_a_cancel_before_tracking_adopts_a_new_session_member_still_ends_it` (asserted the escaped member is killed) ->
`test_S37_POOL_1c_an_escaped_member_keeps_the_slot_and_the_owner_is_told` (asserts the safe outcome: slot not released, no
cleanup_confirmed, `cleanup_note` shown). Reason: the pid-walk product change that made the old assertion true was removed (it could
signal an unrelated process); the guarantee is now only what is safe. Not an accepted assertion.

## Decision 712: my own, never-accepted test
`test_S37_POOL_1c_an_escaped_member_keeps_the_slot_and_the_owner_is_told`: the weak check (no 'released' entry in `stopped_runs`) ->
the real capacity count admission uses: while the escaped member runs, three new submissions give exactly two launches and one
`preparation_full` refusal. Proof it is sensitive: with the release path forced (project_driver.PUBLISHED_VIEW_SECONDS = 0 and
ProcessTree.cleanup_after_owned_wait -> True, a local patch since reverted) the test FAILED (`result_capacity_busy` instead of
`preparation_full`); with only the 120 s hold removed it still passed, because the unconfirmed cleanup alone keeps the slot.

## Decision 716: my own, never-accepted test
`test_S37_POOL_1c_an_escaped_member_keeps_the_slot_and_the_owner_is_told`: ran under the default 120 s publication hold, which could mask an
erroneous release -> now patches `project_driver.PUBLISHED_VIEW_SECONDS = 0` for the test (restored after), so only the unconfirmed cleanup holds
the slot. Proof: with only `ProcessTree.cleanup_after_owned_wait` forced True (hold still 0, local patch reverted) the test FAILED
(`result_capacity_busy` instead of `preparation_full`); unforced it passes.
