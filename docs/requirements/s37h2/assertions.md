# S37h2 assertions changed

None. No existing assertion was changed or removed. Every addition is in new modules
(`tests/test_s37h2_pool_proof.py`, `tests/test_s37h2_plain_input_errors.py`). The CLI keeps `error: "input validation failed"`
and exit status 2 for every refusal; only `reason` and `next_step` are added where fixed wording was written.

## Round 3 (decision 711): my own, never-accepted test
`test_S37_POOL_1c_a_cancel_before_tracking_adopts_a_new_session_member_still_ends_it` (asserted the escaped member is killed) ->
`test_S37_POOL_1c_an_escaped_member_keeps_the_slot_and_the_owner_is_told` (asserts the safe outcome: slot not released, no
cleanup_confirmed, `cleanup_note` shown). Reason: the pid-walk product change that made the old assertion true was removed (it could
signal an unrelated process); the guarantee is now only what is safe. Not an accepted assertion.
