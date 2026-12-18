# Audit A4-T custody part (A4T-2, A4T-3): runner process custody without a new privilege boundary

Code-writing builder exception (logged by the primary in NATIVE-LAUNCHES.md). Worktree cocolo-a4tc, branch
fix/a4t-custody, base fix/audit-a4-runner 7c71b022 (A4-R fixes). Lifecycle path C. Brief:
reviews/040-audit-a4t-custody/brief.md (control project). Findings: CoCoLo run
reviews/040-audit-a4t-design-run-20261205-001936 (result.json + vresult.json, custody and tests sections).
NOT in this unit: A4T-1 (authoritative records out of the child's reach); it waits for owner decision 1048.

## Accepted requirements (from reviews/040-audit-a4-fix/REQUIREMENTS.md, refined by the brief)
- A4T-3 (P4, MED-LOW). Custody results are explicit: live, empty or unknown, each with a plain reason. An externally
  reaped leader, denied inspection (PermissionError at the enumeration seam), an incomplete scan (the process list
  cannot be read) or a mismatched identity is UNKNOWN, never empty. Unknown blocks any replacement or new session and is
  reported with a plain reason. ProcGroup.end() returns True only when emptiness is proven.
- A4T-2 (P3, HIGH, the part possible without a new privilege boundary). Every session's processes are identified by
  pid plus kernel start time and by descent (the parent chain and the session id are recorded at launch). A descendant
  that calls setsid is still found by descent while it lives and is stopped only after its identity is re-verified
  (never by a saved numeric pid alone). Unfinished groups are saved (custody.json, written at launch and on every
  change) AND restored after a runner crash; a restarted runner starts no session while any recorded process of a
  previous session may still live (unknown counts as live).
- A4T-4 (primary, 2026-12-05; replaces "delete custody.json by hand"). A plain owner command,
  `orch_runner.py release-custody [--project DIR]`, releases the recorded custody only after proving every recorded
  process is gone: its pid is absent, or that pid now has a different kernel start time (the kernel does not hand a
  pid to a new process while it is still a live process group or session id). A recorded leader whose pid is absent
  also needs its process group and session empty. While any recorded process may still live (same start time, a
  record that cannot be read or checked, a group or session member left) it refuses with a plain reason per pid and
  changes nothing. It never signals anything, refuses while a runner holds the project, and records what it released
  (events.jsonl `custody_released`).
- A4T-5 (batch 0.8.87 round 3, decision 1055). A truncated custody record never drops custody silently. `snapshot()` keeps at most
  CUSTODY_GROUPS_MAX groups; past it the record says so (`truncated`: {limit, groups}) and `outstanding()` adds an unknown entry
  with a plain reason, so every new session is blocked as in A4T-3 until the record is whole again. `restore()` turns a
  cut record into an unknown entry for good (kept first, written back as an `unverified` entry, so it survives the next
  restart) and `release_check()` refuses a cut record with a plain reason (release-custody changes nothing). Tests:
  tests/test_a4t_custody.py TruncatedCustody (limit patched to 2, real groups).
- A4T-6 (batch 0.8.87 round 3b). The same for one group's started processes: past CUSTODY_DESCENDANTS_MAX the group
  record is marked (`descendants_truncated`: {limit, descendants}), `outstanding()` adds an unknown entry for that
  group, a restored marked group is unknown for good (the mark is written back) and `release_check()` refuses it.
  Tests: tests/test_a4t_custody.py TruncatedDescendants (cap patched to 1, a real leader with two children).

## What this cannot catch (residual for the S26 boundary)
- Tracking is by polling (every TRACK_INTERVAL_S and at every check). A descendant that double-forks and whose
  intermediate parent exits between two polls is reparented to launchd/init before it is ever seen; if it also calls
  setsid it is in no recorded group, session or parent chain and is not found. Only a real containment boundary (a
  per-session execution identity, cgroup, container or VM: S26 / decision 1048) closes this.
- The window between fork and the launch record: a runner killed after Popen returned but before custody.json was
  written leaves an unrecorded child (one durable write; the child is still in its own session and process group).
- A check-then-signal race: every signal follows a fresh kernel record read of that pid (start time must match), but
  the pid could still be reused between that read and the signal. While the leader is unreaped its group and session
  ids cannot be reused; for other processes the window is microseconds.
- custody.json lives in the child-writable .orch folder (A4T-1 is out of scope): a child can delete or edit it. An
  unreadable file blocks (unknown); a deleted file looks like "nothing recorded".
- A process that the runner's user cannot inspect (another user) is never adopted; a reboot ends every recorded process
  (custody records carry the boot identity, and a changed boot retires them).
