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
