# Existing assertions

None changed or removed. The only edit in an existing test file is the explanatory comment in `test_service_host.py` above its unchanged known-generation-gap assertion. New acceptance fixtures were corrected during development; their final baseline and green evidence are retained separately.

No existing reason code, operation vocabulary, schema assertion, response-shape assertion, 241-character text limit or generation-gap test was relaxed. The decoder, lifecycle store and stored record formats are unchanged.

## Fix round 2 (review HIGH-1, LOW-1, LOW-2)

None changed or removed. `test_R8b_8_publish_and_reader` (which substitutes `_writer_store` and `_stored`) is unchanged and still passes: the fix keeps `_publish` asking through `_stored`, and makes the real `_stored` run the read on the writer. New checks only: `tests.test_s37g_native_close_after_update` (native, S37-R8b-8a), and in `tests.test_s37_r8b_close_after_update` the real-lane tests `test_R8b_8a_owner_thread_hint_read_runs_on_the_real_writer`, `test_R8b_8a_owner_thread_read_is_bounded_while_the_writer_is_busy` and the exact-cell test `test_R8b_refusals_before_the_store_keep_every_cell_including_the_clock_floor` (LOW-2: authorizer refusals compare every cell, `result_identity.last_observed_at_ms` included, after a 5 s clock advance; the existing `records()` helper, which drops only that cell for store refusals under decision 640, is unchanged).
