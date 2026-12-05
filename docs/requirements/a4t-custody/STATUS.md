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

## Fix round 2, the last (2026-12-05; worktree ~/Code/temp/cocolo-a4rr1, branch fix/a4t-r2 from batch/0887 d77c5392)
Findings: reviews/040-a4r-a4t-r1-confirm-run-20261205-133006 (result.json, vresult.json). Principle: anything
uncertain counts as live and blocks; nothing is signalled unless its identity is re-proven. Tests first:
FixRound2Custody, 8 tests, all red on d77c5392 (12 failures with subtests, 1.2 s), then green.
- HIGH unpublished uncertainty (both classes): _adopt returns True on any change of owned identities or uncertainty,
  so custody()/the tracker journal it. Tests: uncertainty_reaches_the_journal_writer_for_a_live_group / _restored_group
  (assert on the JSON the writer received; the live case restores from it after the leader is collected).
- HIGH reused descendant pid: a parent-chain-verified process replaces the obsolete birth, is journalled and stopped.
  Test: a_reused_descendant_pid_takes_its_new_identity_and_is_stopped.
- HIGH (verifier) failed descendant-led scan clearing itself: scan uncertainty is set for every scanned id and clears
  only by a complete scan over that id or proof (`_scan_settled`, `_id_absent`). Test:
  a_failed_scan_of_a_descendant_led_session_never_clears_itself (RecordedGroup, real daemon double fork; scan failure
  injected at _members_of).
- MED uncertainty cut: `uncertain_truncated` mark; outstanding() unknown; restored unknown for good; release refuses.
  Test: uncertainty_past_the_cap_is_marked_and_blocks.
- MED malformed unidentified record: `malformed` mark persists across record/restore; release_check checks
  descendants_truncated / uncertain_truncated / malformed outside the leader branch and the uncertainty list length.
  Test: a_malformed_unidentified_record_stays_malformed_across_restarts_and_release_refuses_it (5 subtests).
- MED journal failure: outstanding() retries the failed write first. Test:
  a_failed_journal_write_is_retried_and_the_next_write_carries_everything.
- MED unreadable custody evidence: kept byte for byte before replacement. Test:
  unreadable_custody_bytes_are_kept_before_the_record_is_replaced.
- Runs (tools/run-tests.sh, one module at a time): test_a4t_custody 36 OK x2 (17.5 s); test_audit_a4r_runner 52 OK
  (18.4 s); s32 runner, round2, round3, round4, runner_records, usage, lifetime, git, socket all OK; test_lifetime_cap_guard
  7 OK (registry updated); test_runtime_release 3 OK (0.8.87 digest refreshed in place); root test_generate_test_metadata
  8 OK; root test_s1_launch_metadata OK; parallel_tests --module codex:tests.test_a4t_custody metadata_errors [].
  scripts/test-requirements.json regenerated twice, byte-identical. ruff clean.

### Follow-ups after round 2 (LOW or by design)
- boot_id() None: a pid-0 (unreadable) record cannot be proven ended and keeps blocking until the owner removes it;
  this is the fail-closed choice (no proof is possible), the unreadable bytes are now kept for the owner.
- A crash between a failed custody write and its retry still loses what changed in between (same class as the
  documented fork-to-journal window); the runner starts no session meanwhile.
- LOW (verifier): led-session adoption has a check-then-scan pid-reuse window (same class as check-then-signal).
- LOW (verifier): _members_of returns None when any listed process fails getsid/getpgid (fails closed, availability).
- Earlier LOWs stand (fixture reap result ignored; HOLDER_FIXTURE comment).

## Round 2 refused; runner off (D1078, 2026-12-05; branch fix/runner-off from batch/0887)
The independent decision (decision 1037) refused round 2 (reviews/040-a4t-r2-confirm-run-20261205-134850). Per D1078
and owner decision 1048 A, 0.8.87 does not offer the runner: `orch run` refuses with one plain line, starts nothing,
writes no records (RUNNER-OFF-1; RunnerOff tests red on batch/0887: 4 subtest failures, then green). Open findings and
the evidence-preservation gap: GO-LIVE-INPUT.md here. Runs: test_a4t_custody 36 OK, test_audit_a4r_runner 54 OK, all 9
s32 runner modules, b4m_compatibility, health_holds, lifetime_cap_guard, runtime_release (digest refreshed),
root test_generate_test_metadata, test_s1_launch_metadata, test_install_journal: all OK. ruff clean; registry
regenerated twice, byte-identical.
