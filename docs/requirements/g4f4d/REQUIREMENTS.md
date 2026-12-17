# F4d — close F4 activation blockers (Runner OFF)

Authority: accepted F4 at 497251d25, D1881 and incoming H-G4F4-1..5 in docs/requirements/g4f4/STATUS.md; decision, confirm2 and acceptance-confirm verdicts dated 2026-12-18. These refine existing GL-CON-5; no new requirement ID or module. Product changes are confined to result_scrubbing.py. Fake credentials only; no commits, install or service changes.

1. H-G4F4-4 FIRST: discover matches and unresolved credential/encoded-form suffix candidates against original source. Preserve any completed match overlapping an unresolved candidate until it resolves; merge overlapping original intervals. Credentials abcdefghijklmnop and ijklmnopqrstuvwx over frames abcdefghijklmnop + qrstuvwx yield exactly [removed], every split and both credential orders. Preserve safe prose, callback order and exact pending accounting.
2. H-G4F4-1: undecided short-token prefixes have bounded incremental retained state; empty fragments perform no retained-token rescans or retained-slot growth. Keep the existing aggregate byte cap, refusal and lifecycle cleanup.
3. H-G4F4-2: decide whether released encoded context applies once per input, with no per-token normalization of the preceding prefix.
4. H-G4F4-3: batch every _resolve replacement against original coordinates; each field is copied and JSON-sized once per resolution, independent of occurrence count.
5. H-G4F4-5: add a discriminating reverse-overlap regression that is red on 493b724cd and green here; record summarized results in STATUS.md.

Each CPU blocker has a deterministic operation-count budget. Run all F4 modules/consumers named in the F4 STATUS, lifetime/activation guards, metadata/catalogue checks and lint. Existing assertion re-pins are pre-approved and recorded old -> new in assertions.md. Primary native verification is required for sandbox-only failures.

## Fix round 1 (2026-12-18)

Discover all overlapping occurrences on original text before any mutation, including continuation and short encoded-tail discovery. Merge intervals once and batch output once. Retain bounded original suffix evidence independently of already covered intervals so cyclic credentials and auth continuations have amortized linear work. Preserve leading prose before deferred shapes, release resolved auth frames promptly, and match complete and partial uppercase escape forms. Add deterministic carry/text/suffix-copy budgets; the auth-occurrence budget must fail on accepted 497251d25. Existing GL-CON-5 and catalogue re-pins are pre-approved.
