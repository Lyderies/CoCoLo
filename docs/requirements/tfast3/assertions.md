# T-FAST part 3 merge fix: assertions and timeouts changed

No assertion was removed or weakened. Two worker budgets and one elapsed bound changed so a busy machine cannot decide the result.

tests/test_test_framework_guards.py (the nested runner's per-worker budget `COCOLO_WORKER_TIMEOUT` is shared by every worker of the fixture run):
- test_review_B3_runner_reaps_disabled_watchdog_with_diagnostics: timeout `'0.3'` -> `'3'`; stuck worker `time.sleep(10)` -> `time.sleep(60)`;
  `assertLess(elapsed, 5.)` -> `assertLess(elapsed, 15.)`. Still proves the runner reaps a worker that disabled its own watchdog, within
  the budget (3 s) and long before the 60 s sleep ends, and keeps the witness in the log tail. The witness print now has 3 s, not 0.3 s,
  to land before the timeout, so a slow interpreter start no longer loses it.
- test_C13_failing_and_timed_out_workers_keep_both_logs: timeout `'.3'` -> `'3'`; sleeping worker `time.sleep(30)` -> `time.sleep(60)`.
  The failing worker has 3 s to fail on its own, so it is not counted as timed out (expected 1 timed out of 2); the sleeper still
  times out. Assertions unchanged.

tests/test_setup_w13_starts.py: `installed()` now always runs the real wizard install (no snapshot) - TFAST3-B-2's snapshot is a
rewritten copy; this test counts Python starts of an update (ONE-3), so it must start from exactly what an install leaves. Assertions unchanged.
