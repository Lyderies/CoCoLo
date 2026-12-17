# F4 requirements (sub-gate 4.7; runner remains OFF)

- GL-TEST-1 / BLK-11: the named `tests.test_golive_results.test_contained_claude_result_is_recorded` must exercise the real bridge, registered Claude adapter and production LearningLedger recording with a fake engine. Removing adapter result propagation must make it fail; restore the mutated file byte-for-byte.
- GL-CON-5 / H-U17F (U21-CHECKLIST.md:56, STATUS-u17f.md carry-over): known login secrets encoded in standard or URL-safe base64, embedded at byte offsets 0, 1, 2 and 3 and wrapped at every interior encoded position with LF or CRLF, must be scrubbed through both production provider result entries before callbacks, raw answer and recording. Preserve safe prose and successful result propagation. This closes an existing requirement; no new ID.

Baseline: 731b59aab, existing result tests 3/3 and lifetime guards 7/7 pass. Activation has one sandbox baseline failure (`custody['boot']` is None); primary native verification required. Existing named Claude test uses test-side recording; existing wrapped-base64 coverage is isolated and offset zero only.

The strengthened named GL-TEST-1 uses the existing real-dispatch fixture and its temporary Git workspace; classify test_golive_results as scenario/integration, matching the existing fix1/fix2 dispatch modules. The metadata runner must execute it successfully with `metadata_errors: []`.
