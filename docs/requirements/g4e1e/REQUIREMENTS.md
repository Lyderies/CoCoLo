# E1e requirements — D1883, sub-gate 4.7

COCOLO-EXCEPTION via tools/cocolo-builder.sh; fix/113-e1e at 466515721.
Runner OFF. Fake credentials only. Codex leaves all changes uncommitted.
Existing U21C2-R3 covers these recorder corrections; no new registry ID.

1. EgressProxy allowed, denied and connection-limit handlers finish their record
   wait within a fixed budget even if fsync stalls. Main writer, fallback writer,
   and every flock acquisition have deadlines. Fallback does not take the main
   writer mutex. Every refused attempt leaves durable or stderr evidence.
2. Successful rollback is recorded and proved under the destination flock.
   A later peer append or rotation cannot leave stale uncertainty blocking writes.
3. Completion-ID lookup and insertion are one cross-process critical section
   across main and fallback destinations. Separate instances and processes writing
   the same ID leave exactly one row, including mixed-destination writers.
4. Busy flocks reach bounded fallback rather than leaking BlockingIOError.
   ID-less records get exactly one fallback row after an internal fallback.

Retain required recorder, post-fsync close-error handling, completion custody,
cleanup-stage deadlines, closer startup recovery, and retry termination checks.
Keep poisoned-tail refusal and standalone CLI reachability. Tests must fail on
base runtime before implementation. Run the nine named codex modules (including
probe, lifetime and activation), metadata checks, catalogue regeneration and lint.
Primary native socket/process run and independent review remain acceptance gates.

## Fix round 1 — review 20261218-054202

5. Ordinary bursts of eight allowed, denied and connection-limit handlers each
   wait for bounded writer admission, persist every row and do not refuse an
   allowed CONNECT merely because two helpers are busy. Saturation attempts
   independent fallback before stderr within the overall record budget.
6. Failed rollback proof and failed truncate both recover after peer append or
   rotation, retaining complete rows and refusing poisoned tails.
7. Direct RecordLog.write callers have the same bounded helper wait; stalled
   direct fsync cannot stall handlers beyond their record budget.
8. Timing checks allow scheduler slack; process dedup waits have a fixed timeout
   and reap their exact child PIDs on failure.
