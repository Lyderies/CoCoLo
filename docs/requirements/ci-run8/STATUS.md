# CI run 8 fixes (fix/ci-run8, base c6108cac)
Source: reviews/ci-0878/ROOT-CAUSES.md "Run 8" (primary repo). Test-harness only; no product change.
- R8-1 DONE: billing hand-off start test runs its driver on TRUSTED_PY (skip when None).
- R8-2 DIAGNOSTIC: the unknown-start assertion now prints unknown.log and starts.log (bounded, scrubbed). Cause unproven; not reproducible on macOS (trusted Homebrew Python). Read the next CI log.
- R8-3 DONE: StarterBase.stop_all waits up to 20 s for host_pids() to be empty, then fails naming the pids.
- R8-4 DONE: check_due and check_b6_budget use ci_factor().
- R8-5 DIAGNOSTIC: second-start assertion message adds check_project_runtime's text and a bounded .codex/orchestration listing. Product session.py:101 untouched.
Modules green: root:test_setup_w13_starts, codex:tests.test_project_start_stranded_b, codex:tests.test_s13_budgets, root:test_engine_session.

## Run 9 (fix/ci-run8 on 745532d6; ROOT-CAUSES.md "Run 9")
- R8-2 DONE (proven): inproc_shim.instrument: the Popen wrapper records an unrewritable (`-m`) launch once and sets a thread-local flag around the original call; the posix_spawn/exec wrappers it reaches (Linux, CPython 3.13+) no longer append the same line to unknown.log. New test test_a_launch_that_passes_through_popen_and_posix_spawn_is_recorded_once (ONE-3): red first (unknown.log 2 lines), green after.
- R8-5 DONE (mechanism indicated, not byte-proven): the second-start stand-in python3 execs the interpreter by its own path (no `exec -a "$0"`), so both starts share one interpreter identity on Linux. why_differs now also lists the .cocolo-bytecode/<digest>/<key> folders and the key the engine's python computes (lazy: only on failure, since the probe starts a Python).
- R8-3 DONE (unproven): StarterBase.stop_all kills every process group in the 'spawned' events and waits up to 20 s for them to be gone, naming survivors. ignore_cleanup_errors stays off.
Test-harness only; no product change. Confirm on the next CI run.
