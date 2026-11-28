# S37h2 assertions changed

None. No existing assertion was changed or removed. Every addition is in new modules
(`tests/test_s37h2_pool_proof.py`, `tests/test_s37h2_plain_input_errors.py`). The CLI keeps `error: "input validation failed"`
and exit status 2 for every refusal; only `reason` and `next_step` are added where fixed wording was written.
