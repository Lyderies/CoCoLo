# TFAST3-C status (T-FAST part 3 lane C, decision 897; branch test/tfast3-c, base 85aaede2)

## Profile (cut 4), setUp vs test body, each module alone, COCOLO_SKIP_REAL_PODMAN=1
| module | tests | wall s | setUp s |
|---|---|---|---|
| test_project_driver | 109 | 455 | 41 (9%) |
| test_host_commands | 43 | 50 | 3 |
| test_lost_run_settlement / _b / _c | 11 / 8 / 8 | 42 / 41 / 43 | 6 / 4 / 4 |
| test_project_start_backoff_2 / _drain | 3 / 7 | 39 / 38 | 0.3 / 1.2 |
| test_learning_store | 100 | 50 | 19 |
| test_run_holds | 71 | 49 | 38 (ledger fixture, 0.5 s each) |
| test_open_withdrawal / test_result_lifetime | 50 / 12 | 41 / 38 | 9 / 4 |
| test_container_stop | 55 | 41 | 0.1 |

Finding: setUp is 3-12% of these modules (run_holds and learning_store are ledger fixtures); the time is in the test bodies.
Class-level ServiceHarness/DriverHarness services were NOT done: best case ~40 s of 455 s in the driver, and each test
registers its own project, state root, ledger and sockets and asserts on that state (leakage certain, not just possible);
run_holds/learning_store/lost_run mutate the ledger itself, which is the thing under test. Cut 4 is dropped.

## Cut 5 (done): Claude-primary dedup in test_project_driver
25 inherited runs dropped from the Claude-primary subclasses (`codex_primary_only`); mapping in assertions.md.
Kept in every variant: lifecycle, live status/cancel, other-commands, client-changed, undispatched-abandon, all
`verified()` users, provider-family refusal, non-bridge route refusal, rate-limit-to-account, live Claude cancel.

## Cut 6 (nothing to shorten): waits
The named "waits" are not sleeps in the current code. The `time.sleep(30/60/120/600/3600)` hits are child processes the
tests kill, not waited out. Real per-test wall in the named modules is process and ledger work (run_holds 48 s over 71
tests, result_lifetime 38 s / 12 tests, open_withdrawal 41 s / 50, backoff 14 s each with an injected clock already).
The one true wait is test_container_stop WatchdogProductionPathTests (14.3 s, decision 49): it asserts the production
17 s total in a real watchdog process, so shortening it would change the requirement. Left alone. Bridge frame-variation
tests are ~1 s each with no shared repeated setup to batch. No change.
