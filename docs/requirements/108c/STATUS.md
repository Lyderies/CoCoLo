# 108c STATUS (fix/108-real-tests)

## D1724 (review fix round 2 of 2): implemented, tests only (no product change)
- NEW MED (passing body + failed cleanup): `real_probe.finish_service_checked` returns (note, failed); `failed` is True only
  when the reap `wait` timed out or raised, or a stream could not be closed. `service_cleanup.__exit__`: body raised ->
  original exception kept, note added (as before); body passed and `failed` -> AssertionError "[R-REAL-4] service cleanup
  failed after a passing test body: <note>"; harmless notes (reaped leader, refused group with fallback kill and clean
  reap) do not fail. `finish_service` still returns the note only.
- Tests (test_real_probe_helpers.CleanupNeverReplacesTheFailureTests): passing body + wait TimeoutExpired fails with the note;
  passing body + stream close OSError fails; passing body + harmless notes passes. RED on a543d062a (2 failures), GREEN now.
- Inspect elapsed behaviour: `test_R_REAL_5_a_hanging_inspect_delays_the_forwarded_command_by_at_most_two_seconds` (the engine
  inspect really hangs under a real subprocess timeout; the forwarded rm starts <= 2.5 s later). It passes on a543d062a too
  (the bound already existed; this pins it as elapsed behaviour, not an argument).
- No accepted assertion or timing changed (seconds=4 and the s26 pin untouched).
- Commands (COCOLO_SKIP_REAL_PODMAN=1): `tools/run-tests.sh ~/Code/temp/r108 fix/108-real-tests codex
  tests.test_real_probe_helpers tests.test_container_stop tests.test_container_launch_journal tests.test_health_containers
  tests.test_lifetime_cap_guard tests.test_golive_activation` -> Ran 178 tests in 56.963 s, OK. ruff check . clean.
- Full `_safe` implementation (real_probe.py), for the reviewer:
```python
def _safe(what, call):
    try:
        return call()
    except Exception as error:  # noqa: BLE001 - evidence gathering must never mask the failure it describes
        return f"<{what} unavailable: {type(error).__name__}: {error}>"
```

## D1723 (review fix round 1 of 2): implemented, tests only (no product change)
- M1a: `real_probe.service_cleanup(service)` (context manager) runs `finish_service` and adds the note to the reported failure
  (`add_note`) and keeps it as `.note`; the stop test appends it to the evidence message.
- M1b: `end_service_group` signals the group (pgid = leader pid, start_new_session) only while the leader is unreaped
  (`returncode is None`); a reaped leader's pid is never signalled and the note says "group members may remain".
- M-cleanup: group kill (any OSError), `wait(10)` (TimeoutExpired / OSError) and stream close are each recorded, never raised.
- M-health: `real_probe.remove_container` (checked, only real absence tolerated) is the health test's per-container cleanup.
- M-inspect: the evidence runner's extra inspect is bounded to `EVIDENCE_INSPECT_SECONDS = 2` (was 30).
- M-exists: RealContainerStopTests.exists already raised on rc 125 (assertIn (0,1)); RealContainerLaunchTests.exists did NOT
  (returncode == 0, rc 125 = absent): both now use `real_probe.exists` (raises PodmanFailed outside 0/1).
- L5/L6: docstring now true; `STOP_WAIT_SECONDS` shared by the wait and the evidence.
- RED (old real_probe.py, new tests): 2 failures + 11 errors; GREEN after: see the commands below.
- Commands (COCOLO_SKIP_REAL_PODMAN=1): `tools/run-tests.sh ~/Code/temp/r108 fix/108-real-tests codex
  tests.test_real_probe_helpers tests.test_container_stop tests.test_container_launch_journal tests.test_health_containers
  tests.test_lifetime_cap_guard tests.test_golive_activation` -> Ran 174 tests in 57.4 s, OK. ruff check . clean.
- The primary reruns the real podman-e2e (not run here).

## D1721 (R-REAL-5, fix round 2 of 2): implemented, tests only; the primary reruns the real podman-e2e
Causes from run 4 (reviews/040-108-real3b-analysis/run4-evidence.txt):
1. Watchdog tests: confirmed. The watchdog is a fresh interpreter (bridge._WatchdogOwner.start, bridge.py:707-730, bare env,
   isolation flags, protected copy's process_tree.py); ENGINE_DIGESTS is empty in the copy (installed_helpers.py:24), so
   checked_engine raised "no recorded digest" (record exit 2). Fix: real_probe.watchdog_command/watchdog_pinning_popen
   (literal pins, same pattern as helper_pins.engine_bootstrap). No product change.
2. Health sweep podman_unavailable: NOT the digest (checked_engine failure is a ValueError, never the Refusal). The sweep's
   client `Guarded` built a plain SubprocessPodman, which captures os.environ at construction, not the import-time Podman
   environment (the D1717 R-REAL-1 gap; sweep_decisions used real_probe.runner and listed fine). Fixed. Second cause found
   in the same test, which would have surfaced next: the "live" container was started by `podman run` with no `--timeout`, so
   runtime.deadline_problem (container_runtime.py:2003-2004) returns the positive-loss text "effective engine timeout is
   missing" and health_containers.py:219-221 marks it 'ended' (the sweep would STOP the container the test expects kept).
   Fixed: `--timeout=300` on the kept container (admitted deadline is 600 s). Findings now print their text.
3. Launch test (4 s deadline): cause identified, NOT fixable test-side without changing the accepted 4 s timing. The launch
   gives the engine `--timeout=floor(remaining - min(10, remaining/2))` (container_launch.py:909-914). With ~3.5 s left after
   the child's start-up that is 1 s, so conmon kills the container 1 s after it starts while the start check (several
   podman/ssh round trips, ~3 s) still reads cgroups: every check "missing", exec "container state improper" (container not
   running). The 4 s deadline includes the child's own import/start-up (run 4: refused after 2.97 s). Added evidence for the
   real rerun: the child prints "[R-REAL-5] podman create carries [--timeout=N]" and the container's State (ExitCode, Error,
   StartedAt, FinishedAt, OOMKilled) before the product removes it. PRIMARY DECISION: a longer deadline for this test
   (changes the accepted `seconds = 4`) or accept as budget limit; the product behaviour (short run -> short engine timeout)
   is by design.

D1717 (R-REAL-1..3) committed d0d83affa. D1720 (R-REAL-4: failure diagnostics, test-side only) implemented; see the commit
"D1720 ..." on this branch. Resume point: the primary reruns the real podman-e2e to capture the new evidence.

## What "watchdog exit 4" means
`WATCHDOG_EXIT_DEADLINE = 4`, native-package/.codex/orchestration/codex_agents/process_tree.py:93, returned by `_stop_and_end`
(process_tree.py:1181) when the stop answered "deadline" or the 17 s total ran out, "whatever else is true". Other statuses:
0 gone and tree ended, 1 not taken on (child not identified), 2 stop answered but not proven gone, 3 gone but tree end not
confirmed (process_tree.py:89-93). The console line "[decision 49] hung stop: watchdog exit 4 after 14.29 s (total 17.0 s)" is
printed by test_container_stop.py:1176 from an earlier FAKE hung-stop test, not from either real failure.

## Real stop budget vs the tests' 20 s wait
Watchdog (what tests 1-2 wait on): poll WATCHDOG_INTERVAL_SECONDS 0.5 s (process_tree.py:71) + WATCHDOG_STOP_TOTAL_SECONDS 17.0
(:85; the stop gets 17.0 - 2.0 reserve = 15.0 s, tree end the rest) = 17.5 s worst case, plus process start/exit scheduling.
The test waits 20 s after `service.wait`, so 2.5 s of slack: not shorter, but thin under load. The unbounded form of
`ContainerRuntime.stop` (no deadline) would be grace + gone 10 + 4 x command 30 = 131 s (container_runtime.py:2319), but the
watchdog always passes a deadline, so that sum does not apply. Inside the stop: grace = min(1 configured, int(15 - 4 margin)) = 1 s.
`real_probe.stop_budget()` computes the 17.5 s from the product constants and every failure message states it.
The watchdog's process exit code is NOT reachable from the test (it is detached; the service that spawned it is dead); the
record file's `exit` field (journal `<token>.watchdog`, launch_journal.py:410) is the only source, now printed.

## R-REAL-4 evidence
- Tests 1-2: `real_probe.stop_evidence` (record, watchdog ps, inspect State+labels, kill-to-assertion seconds, budget).
- Test 3: `RealPodmanTests.sweep_decisions` (live set, orphan_outcome per container, deadline_problem for a kept one) taken
  read-only BEFORE the sweep, plus the findings, appended to the failure.
- Test 4: `real_probe.end_service_group` never raises (poll first: an already-exited service is not signalled, killpg
  EPERM/ESRCH recorded, fallback process.kill); the child prints "[R-REAL-4] launch began at monotonic X, failed at Y"
  against its deadline; the parent adds seconds since spawn.
- Unit proof (no Podman): tests/test_real_probe_helpers.py, EndServiceGroupTests (the old unconditional killpg shape raises
  PermissionError over the original failure = the RED shape; the helper keeps the original AssertionError = GREEN),
  StopEvidenceTests, RealTestsUseTheEvidenceTests.
- Test 4 cause (analysis, not fixed): the start check hit "container is not running" within a 4 s absolute deadline that also
  covers the child's launch work; the new timestamps will show how much of the 4 s was used. EPERM on killpg: the service had
  exited unreaped (macOS refuses killpg on a zombie group leader); `poll()` now reaps it first.

## Test 5 pin (test_s26_container_dispatch r1): NOT refreshed
Expected 12 entries (REVIEWED_COMPUTED_ACCESS), actual 15; all 12 expected are present in order, 3 are new:
1. scripts/linux_limits_check.py:745 `importlib.import_module(cr.__package__ + ".installed_helpers")` (computed-import), added
   by D1707 (d1fbb9246). The module name is the suffix literal ".installed_helpers" on the isolated probe copy's own package;
   it cannot name container_launch, so it cannot reach launcher_for or settings. It writes ENGINE_DIGESTS[podman] only.
2. scripts/test_worker.py:214 `importlib.machinery.PathFinder.find_spec(name, path)` (computed-import), in
   `_OwnerStateIsolation.find_spec` (D1710, 1b292c759/9f1f71c02): returns None unless `name in _TARGETS`
   ({codex_agents.child_launch, codex_agents.git_admission}), so it never loads container_launch.
3. scripts/test_worker.py:310 `sys.modules.get(name)` in `install_owner_state_isolation`, iterating the same two _TARGETS
   names only; wraps child_launch.runner_sessions_root and git_admission, never the launcher or settings seam.
Assessment: all three are confined (1 by the D1707 path-C review; 2 and 3 are test-worker-only and fixed to two named
modules). None reaches the launcher or the settings seam. Refreshing the pin (add the three entries, scripts sorted order:
linux_limits_check.py after its existing two; test_worker.py after setup_wizard/inproc.py, in os walk order) is a primary
decision; I did not edit the accepted assertion. Scratch script that printed the diff: scratchpad pin.py (not kept in repo).
