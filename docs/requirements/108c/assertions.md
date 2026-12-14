# 108c assertion changes (D1720)

No assertion was changed, removed or loosened, and no timing changed. Message-only changes (same condition, same wait):

- test_container_stop.kill_service_once_armed: `assertTrue(wait_until(... not self.exists(name), 20), 'the watchdog did not
  stop the container')` -> the same wait (20 s) stored in `stopped`, then `assertTrue(stopped, <same text + R-REAL-4 evidence>)`.
  The finally clause calls `real_probe.end_service_group(service)` instead of an unconditional `os.killpg` (cleanup only).
- test_container_launch_journal.test_real_deadline_fires_with_the_service_killed: `assertTrue(line, stderr)` -> same condition,
  message adds the launch timestamps; the finally clause uses `end_service_group` (cleanup only).
- test_health_containers orphan test: the same three assertions, unchanged, now inside `try/except AssertionError` that
  re-raises with the sweep findings and the pre-sweep orphan decisions appended.

# D1721 (R-REAL-5)

No assertion was changed, removed or loosened, and no timing changed. Fixture changes only: test_health_containers `Guarded`
uses the import-time Podman environment; the kept container of the orphan test is started with `--timeout=300`; the failure
message of the sweep findings adds each finding's text; the launch service child's runner reports evidence lines.

# D1723 (review fix round 1)

No product assertion was changed, removed or loosened; seconds=4 (launch test) and the s26 computed-access pin are untouched.
Changed in this branch's own D1720 helper tests (tests/test_real_probe_helpers.py, RealTestsUseTheEvidenceTests):
- old: `assertIn("real_probe.end_service_group(service)", text)` (stop and launch modules) -> new: `assertIn("real_probe.service_cleanup(service)", text)`
  (the cleanup is now the context manager that wraps end_service_group; behaviour is covered by CleanupNeverReplacesTheFailureTests).
- EndServiceGroupTests exited-service test keeps its assertions and adds `members may remain` in the note.
- RealContainerStopTests.exists: `assertIn(code, (0, 1), ...)` -> `real_probe.exists(...)` (same rule, raises PodmanFailed on rc 125);
  RealContainerLaunchTests.exists (was `returncode == 0`, rc 125 read as absent) now uses the same helper (stricter).
- Health test per-container cleanup: unchecked `podman rm` -> `real_probe.remove_container` (checked; only real absence tolerated).
- The wait of 20 s in the stop test is now `real_probe.STOP_WAIT_SECONDS` (= 20), shared with the evidence text (same value).
