# Audit A4-T custody part: status

Builder: code-writing exception (NATIVE-LAUNCHES.md). Worktree ~/Code/temp/cocolo-a4tc, branch fix/a4t-custody,
base fix/audit-a4-runner 7c71b022. Requirements: REQUIREMENTS.md here (A4T-2, A4T-3). Assertion changes:
assertions.md (none edited). A4T-1 (records/authority) is NOT built: it waits for owner decision 1048.

## State
- 2026-12-05 resume (second builder): the first builder's uncommitted product edits were reviewed and kept, with three
  fixes: (1) ProcGroup identity at launch accepts the leader's record when its parent is this process (an unreaped
  child, a zombie too) instead of requiring pgid == pid (a fast-exiting child's zombie may not report its group on
  macOS, which would have made every short git call unknown for good); (2) Runner.shutdown clears the custody journal
  in a finally (a failed save_state must not leave a dead runner's writer set for later groups); (3)
  _earlier_sessions_ended first settles restored records already proven ended (released, no longer journalled).
  Committed as WORK IN PROGRESS, NOT YET RUN (tests paused by the primary for the 0.8.86 full run).
- Written: requirements, registry source tests/requirements/a4t-custody.json, test module
  packages/codex-agents/tests/test_a4t_custody.py (registered in test-layers/stages/timings), product code
  (runner_proc custody, runner restore/journal/blocking, runner_archive SKIP). ruff clean.
- NOT YET RUN: the primary paused all test runs (0.8.86 full run). Next steps when allowed, one at a time:
  1. red on the base: stash runner_proc.py, runner.py, runner_archive.py; run
     `TMPDIR=<short> COCOLO_SKIP_REAL_PODMAN=1 $PY -B -m unittest tests.test_a4t_custody` from packages/codex-agents;
  2. green with the product files back; then tests.test_audit_a4r_runner, test_s32_runner*, test_s1_child_launch,
     test_s36e_goal_runner, test_codex_gate_transport (named modules, small);
  3. regenerate scripts/test-requirements.json twice (byte-identical) and parallel_tests --module metadata check;
  4. record-shape change (custody.json, runner_archive SKIP): also test_s32_runner_records (backup/restore) and the
     runtime digest/integrity module the primary names (the runtime digest is NOT refreshed here, by the brief).

## Design (for review)
- runner_proc: identity = pid + kernel start time (process_tree.process_record) + parent (runner pid/start time),
  session id and boot id, recorded at launch through the journal (strict: a launch that cannot be recorded is ended
  and refused). A tracker thread (TRACK_INTERVAL_S 0.5) and every fresh check adopt descendants listed under tracked
  processes (both records verified) and members of the leader's session while it is unreaped. Signals to anything but
  the unreaped leader's group follow a fresh record read with a matching start time (_signal_verified).
- Custody(state, reason, pids): live / empty / unknown. Unknown: leader reaped elsewhere (`lost`), unidentified
  leader, group listing denied/failed, process list unreadable, a descendant not inspectable. end() True only on
  EMPTY; a lasting unknown stops waiting early and stays in unfinished() (retried, journalled).
- RecordedGroup / restore(): custody.json (version 1) from an earlier runner; legacy state.json unfinished_groups
  (numeric) are unknown unless the pid is free and its group empty. A recorded leader whose pid now has a different
  start time is UNKNOWN (brief: mismatched identity) and nothing is signalled through that number. A changed boot id
  retires records. Group/session members are signalled individually only while the leader is the same process or its
  pid is provably free.
- Runner: _restore_custody() right after load_state; _earlier_sessions_ended() first in the try block (before
  _close_orphan_launches, so launch accounting stays open while earlier processes may live); _replacement_allowed()
  also blocks on orch_proc.outstanding(). The plain alert tells the owner to stop the processes, and that deleting
  .orch/custody.json is the way past a record that can never be proven (decision for the primary: an explicit owner
  command instead).

## Open for the primary / owner
- A same-boot pid reuse of a recorded leader blocks until the owner removes custody.json (the brief's "mismatched
  identity is unknown"). Kernel rules (a pid is not reused while it is a live group or session id) would allow
  treating it as proof; not done, by the brief.
- TODO (A3X3-1, from fix/a2a3-followups 1b1f2a2e): runner.py's `record project` path
  (spiral_records.write_project call, ~:2296 here) must pass now_ms=int(time.time()*1000) once that unit's now_ms
  parameter is merged. This base's write_project has no now_ms parameter, so the call is unchanged here.
