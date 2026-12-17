# Existing assertion replacements

GL-TEST-1: named Claude test formerly asserted a test-written handoff text/provider, raw JSON equality and fake-engine creation. It now delegates to the existing real-dispatch fixture, which asserts the complete expected result, engine creation, exactly one real LearningLedger dispatch_result, matching bridge_run_id, kept raw answer and exact artifact/result JSON equality. The test-side provider handoff assertion is replaced by the real production ledger record and dispatch route. No requirement is weakened.

GL-CON-5 / H-U17F: no existing scrubbing assertion removed or weakened. New matrix asserts every offset 0–3, standard/URL-safe encoding, LF/CRLF, every internal wrap position and repeated wraps (widths 1/4/8), callbacks, raw answer and recorded handoff, plus safe prose and exactly one redaction per encoded copy. Split frames cover immediately before, inside and after each newline, and preserve the original two callback frames.
