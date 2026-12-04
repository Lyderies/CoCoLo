# Audit A4-T custody part: status

Builder: code-writing exception (NATIVE-LAUNCHES.md). Worktree ~/Code/temp/cocolo-a4tc, branch fix/a4t-custody,
base fix/audit-a4-runner 7c71b022. Requirements: REQUIREMENTS.md here (A4T-2, A4T-3). Assertion changes:
assertions.md (none edited). A4T-1 (records/authority) is NOT built: it waits for owner decision 1048.

## State (2026-12-05, second builder: DONE, green; not pushed, not installed, runtime digest NOT refreshed)
- Commits: 14d924c2 tests first (A4T-2/A4T-3); 0171bd2a product code; 3ecfb382 A4T-4 tests first; c641da20 A4T-4
  release-custody; then the fixture race fix + registry + this file.
- Red on the base (worktree at 14d924c2 = base 7c71b022 + tests, added and removed with git worktree):
  tests.test_a4t_custody 10 of 10 fail (7 failures, 3 errors), 4 s. A4T-4 red before its code: 4 of 4 error
  (release-custody is not a command), 0.2 s.
- Green on the branch: tests.test_a4t_custody 14/14 (8 s; three repeat runs 14/14). tools/run-tests.sh, one module
  at a time: test_audit_a4r_runner 38 OK 15 s; test_s32_runner 13 OK 2 s; test_s32_runner_git 13 OK 2 s;
  test_s32_runner_lifetime 11 OK 5 s; test_s32_runner_records 8 OK 1 s; test_s32_runner_socket 1 OK 2 s;
  test_s32_runner_usage 2 OK 1 s; test_s36e_goal_runner 50 OK 1 s; test_codex_gate_transport 13 OK 0 s;
  test_s1_child_launch 9/10, 18 s: test_package_launch_inventory fails on the BASE too (enforce_guard.py, S53g
  17bbb95d, is missing from tests/fixtures/s1-launch-inventory.json: builder _Analysis.command, sink
  default_ancestry:run); nothing of this unit is in that difference.
- Metadata: scripts/test-requirements.json regenerated twice with --catalogue (byte-identical); parallel_tests
  --module codex:tests.test_a4t_custody: failed_units [], no A4T metadata error (the remaining metadata errors are
  base S53g modules: why_not_scenario missing, test_s53g_health_enforce stage/layer).
- A fixture race found in the parallel run (the setsid fixture printed the child's pid before the child had called
  setsid) is fixed in the fixture: the leader waits for a byte the child writes after setsid; no assertion changed.
- Resume fixes kept from the first review: identity at launch by parent (zombie-safe); shutdown clears the journal
  in a finally; restored records already proven ended are settled first.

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
  .orch/custody.json was the way past a record that can never be proven; A4T-4 replaced it with
  `orch_runner.py release-custody` (proof required: pid absent with group and session empty, or a different start
  time; refuses with plain reasons, never signals, refuses while a runner holds the lock, logs custody_released).

## Open for the primary / owner
- A same-boot pid reuse of a recorded leader blocks the runner (the brief's "mismatched identity is unknown") until
  the owner runs `orch_runner.py release-custody`, which accepts a different start time as proof (A4T-4).
- release-custody cannot release an UNREADABLE custody.json (nothing in it can be checked): it refuses with that
  reason. Whether the owner gets a further override for that case is a decision for the primary/owner.
- TODO (A3X3-1, from fix/a2a3-followups 1b1f2a2e): runner.py's `record project` path
  (spiral_records.write_project call, ~:2296 here) must pass now_ms=int(time.time()*1000) once that unit's now_ms
  parameter is merged. This base's write_project has no now_ms parameter, so the call is unchanged here.

## Fix round 1 (2026-12-05; worktree ~/Code/temp/cocolo-a4rr1, branch fix/a4r-r1 after A4-R round 1 61d67da8)
Findings: reviews/040-a4t-custody-review-run-20261205-093049 (result.json, vresult.json; verifier followed where they
differ). Tests first: tests/test_a4t_custody.py FixRound1Custody, 9 tests, all red on 61d67da8 (14 failures incl.
subtests, 4.2 s), then green. Code: runner_proc.py only.
- HIGH restart adoption (A4T-2): RecordedGroup._adopt adopts descendants of verified live recorded processes by parent
  chain, and members of groups/sessions a recorded descendant led; journalled (_publish) in custody() before end()
  signals; the tracker adopts for restored groups. Test: a_restarted_runner_adopts_a_late_setsid_child_...
- HIGH unidentified records (A4T-3): `_id_absent` (gone + group empty + session empty) for legacy/unverified records.
  Test: an_unidentified_record_is_not_empty_while_its_session_has_a_process (legacy and unverified subtests).
- HIGH persisted uncertainty: ProcGroup.uncertain journalled (`uncertain`), restored and checked by release_check;
  cleared only by adoption, a complete rescan or proof (verifier MED: no longer sticky). Test:
  inspection_uncertainty_is_journalled_and_survives_a_restart.
- MED descendant's own group/session (verifier NEW): checked/adopted in both custody paths. Test:
  a_session_left_by_a_recorded_descendant_is_checked_after_it_exits (daemon double fork without a second setsid).
- MED stale ownership: signal_group re-checks waitid(WNOWAIT) before killpg; _adopt checks exited() before session
  adoption (verifier NEW: reused session id). Test: a_group_is_never_signalled_through_stale_ownership.
- MED journal failure: outstanding() reports a failed custody write as unknown until a write succeeds (truncation was
  already marked by A4T-5/6). Test: a_failed_custody_journal_write_blocks_new_sessions_until_a_write_succeeds.
- MED release_check: every descendant checked independent of the leader record; malformed/oversized lists refused;
  restore uses the same validation. Test: release_checks_every_descendant_and_refuses_malformed_records.
- Possible HIGH boot id: macOS kern.bootsessionuuid; old "darwin:" ids never proof; a changed boot is never proof
  while a recorded identity is alive. Test: a_changed_boot_id_is_no_proof_while_the_recorded_process_lives.
- MED pid-0 unreadable record: release-custody releases it only on a trusted boot change. Test:
  release_custody_retires_an_unreadable_record_after_a_restart.
- Runs (tools/run-tests.sh): test_a4t_custody 28 OK x3 (15.4 s each); 15 runner modules incl. test_audit_a4r_runner,
  s32 x9, socket, s1_child_launch, s36e, codex_gate_transport, audit_a3, s35: 273 OK (42.8 s). ruff clean.
  scripts/test-requirements.json regenerated twice, byte-identical. Runtime digest NOT refreshed.

### Follow-ups (not fixed in round 1)
- Keep a copy of an unreadable custody.json before it is overwritten by the `unverified` pid-0 entry (verifier MED,
  evidence preservation); boot_id() None still makes a pid-0 block permanent until the file is removed by the owner.
- Fixture cleanup `reap()` ignores gone_within's result (LOW); HOLDER_FIXTURE comment says "own process group" but the
  Popen does not set one (LOW, comment).
- Documented residuals unchanged (double fork between polls, fork-to-journal window, check-then-signal race,
  child-writable records = A4T-1 at S26).
