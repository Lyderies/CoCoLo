# 108c STATUS (fix/108-real-tests)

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
