# Memory guard — decision 1003 (Phase A1 follow-up)

Requirement: preserve D943 admission against actual memory scarcity without refusing
stale allocated swap. Worktree fix/memory-guard, base 6cbd17b4; no commit authorized.

Red first: root:test_test_framework_integration, 17 tests / 2.737 s,
8 failures and 4 errors on the old implementation. Healthy macOS stale-swap and
Linux MemAvailable cases were rejected by swap usage; low-current-memory cases
received the obsolete swap diagnostic.
Green: same module, 17 tests / 2.750 s.

Implementation: named 20% minimum, memory_pressure -Q on macOS, MemAvailable /
MemTotal on Linux; no swap admission. CI bypass, old override alias, unreadable
probe refusal (skip heavy run, decision 999), default jobs and custody preserved.
Assertion migrations are recorded in assertions.md.
Validation (required run-tests.sh wrapper, one module at a time):
- test_test_framework_integration: 17 / 2.750 s green (red 2.737 s above).
- test_test_framework_guards: 50 / 23.560 s green.
- test_test_framework_affected: 26 / 0.056 s green.
- test_generate_test_metadata: 8 / 7.183 s green.
Total green: 101 tests / 33.549 s. Guards report the existing macOS EpollSelector
not_run control; no failures. Custody fixture leak messages are expected controls.

Catalogue: generate_test_metadata.py --catalogue run twice, cmp identical;
SHA256 bfc5163d01afd3d8a0be688051e1d8f9c1186f3a9100db2b8d26e2f18ce383cf.
Ruff check . and git diff --check clean. No new modules or requirement IDs.
Only named modules run, per this task's instruction; no heavy affected/full run.
Other-provider review remains a primary acceptance step. No commit made.
