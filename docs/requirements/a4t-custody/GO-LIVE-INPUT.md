# A4-T custody: input for the S26 container runner (go-live)

Decision D1078 (in line with owner decision 1048 A): package 0.8.87 does not offer the S32 runner for real use.
`cli.py orch run` / `orch_runner.py run` refuses with "Runner sessions need S26 containers (owner decision 1048); not
offered in 0.8.87.", starts nothing and writes no records (test: test_audit_a4r_runner RunnerOff, RUNNER-OFF-1). The
custody code (runner_proc: ProcGroup, RecordedGroup, restore, release_check) and its tests stay and pass; tests call it
directly. This file is the input for the container-runner design (DESIGN-0.4.0-a4t1-container.md, control repo).

## Why the runner is off
The A4-T custody review reached its last round (round 2, decision 1037) and was refused:
reviews/040-a4t-r2-confirm-run-20261205-134850 (result.json, vresult.json; control repo). Host-side custody by pid,
start time and descent cannot be made complete without a containment boundary; S26 containers give one (the container
is the unit of custody, ended as a whole, and records can live outside the child's reach: A4T-1).

## Open findings at refusal (map each to the container design)
1. HIGH (blocking): RecordedGroup._adopt builds its descendant-session scan with
   `exclude=set(live) | set(self.descendants)`, so a live process in a recorded descendant's session whose pid matches
   an obsolete (stale-birth) descendant entry is never adopted, never made uncertain, and can outlive custody.
   ProcGroup excludes only freshly verified `live`. Container answer: the container's own process set is custody; no
   pid-identity bookkeeping decides whether a session may start.
2. MED-candidate (verifier, unconfirmed): an owned process that reuses the old leader pid is put into `live` but never
   recorded (`pid != self.pid` guard in RecordedGroup._adopt).
3. MED: unreadable-evidence preservation is incomplete. If copying an unreadable custody.json fails, the runner logs
   and continues, and its own record then replaces the original (Runner._keep_unreadable_custody /
   _restore_custody). LOW: the copy name has second resolution (custody.unreadable-<YYYYmmdd-HHMMSS>.json), so two
   copies in one second collide. Container answer: custody records live outside the child-writable project (A4T-1).
4. Test gaps (verifier): no new ProcGroup failed-led-scan regression; the live-group publication test accepts
   `descendants` as well as `uncertain`; malformed-record tests cover unidentified leaders only.
5. Documented residuals that a container removes or must re-check: polling and double fork between polls; the
   fork-to-journal window; check-then-signal and check-then-scan pid-reuse races; child-writable records (A4T-1);
   a crash between a failed custody write and its retry; boot_id() None keeps a pid-0 record blocking for good
   (fail closed, no proof possible).

## Earlier verifier items still relevant
- Round 1 confirm (reviews/040-a4r-a4t-r1-confirm-run-20261205-133006): led-session adoption check-then-scan window
  (LOW); `_members_of` fails the whole scan when any listed process cannot be inspected (LOW, availability).
- Round 0 (reviews/040-a4t-custody-review-run-20261205-093049): macOS boot identity must not move with the clock
  (now kern.bootsessionuuid); a recorded descendant's own group and session must be checked after it exits.

## What stays true in 0.8.87
- `orch status`, `orch handoff-get` and `orch release-custody` work (release only with proof, never signals).
- A4-R fixes (anchored runner writes, stdin write bounds, close-before-replace, answer attribution) stay in the code
  for the go-live runner.
