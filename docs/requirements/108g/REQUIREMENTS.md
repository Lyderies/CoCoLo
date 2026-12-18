# 108g: a starting project host is waited for long enough on slow machines (fix/108-hs, base 10e056cc9)

CI runs 9 and 11 (GitHub runners, 3-7x slower than the dev Mac) intermittently refused `learning-start-project-service`
(`project_service_unavailable`, "this project's service did not start") and `learning-open-orchestration`
(`orchestration_client_unavailable`; tests test_project_service_startup, test_account_host).

## Measurement (macOS, 18 cores, test_S1_U8a, temporary timing, not committed)

Client wait = the time from the host process spawn (`os.posix_spawn`) to the first `serving()`; the 8 s deadline covers
only that interval. The runtime selection, digest verification and pin run BEFORE the spawn, outside the deadline.

| load | verify+pin (before spawn) | spawn -> host code starts | host imports + collector + publish | spawn -> serving |
|---|---|---|---|---|
| idle (3 runs) | 1.2 s | 2.0 s | 0.1 s | 2.1 s |
| 18 CPU burners (= cores, 3 runs) | 1.5-1.7 s | 2.6-2.8 s | 0.1 s | 2.8-2.9 s |
| 36 burners (2x cores, 2 runs) | 3.8 s | 6.0-6.3 s | 0.3 s | 6.1-6.6 s |
| 54 burners (3x cores), deadline 8 s | 5.2-5.8 s | host not up at 8 s | | refused in 3/3 runs: `project_service_unavailable` |
| 54 burners (3x cores), deadline 60 s | 5.4-5.8 s | 9.3-9.4 s | 0.4 s | 9.6-9.7 s, served, 3/3 runs green |

Findings: the host is slow to start rather than failing; nearly all of the time is before the host's own code runs
(interpreter start, runtime bytecode activation, the process-lifetime runtime pin); its imports and publication are ~0.1-0.4 s.
Under 3x CPU oversubscription the spawn -> serving time (9.6 s) exceeds 8 s, the client refuses, and the host still publishes
afterwards. `learning-open-orchestration` ignores the result of the start (`cli.py` "best effort"), then
`orchestration_client` finds no hint, raises `DispatchError`, reported as `orchestration_client_unavailable`: the same
start wait, not a second mechanism.

## Requirement

- HS-WAIT-1: a newly spawned project host that is still alive and has not failed is waited for up to 60 s
  (`START_TIMEOUT_SECONDS = 60.0`) before the start is refused.
- HS-WAIT-2: if the spawned host process EXITS, the refusal is immediate (its fixed reason is read from its report file),
  with two exceptions that wait for another start's host, both unchanged in kind: CI2 (another live host holds the host
  lock and has not served yet: waited for until it serves or its lock is released, within the same 60 s deadline counted
  from the spawn) and R4 (a collision reason, `history_writer_busy` or `history_service_unavailable`, with no live lock
  holder: a 3 s grace). A host that reports a failure but stays alive is not detected early: the report is read only after
  the process exits (the host exits straight after printing it), so such a host is waited for to the deadline.
- HS-WAIT-3: integrity checks (runtime digest, pin, launch target), the host lock, the hint lock and publication
  validation are unchanged; only the deadline value changes.
- Cost accepted: a host that hangs alive without ever publishing delays the refusal up to 60 s (instead of 8 s).

## Caller audit and wait paths: see CALLERS.md. HS-WAIT-3 is verified by the diff (the only product change is the constant
`START_TIMEOUT_SECONDS`) and by the existing integrity, lock and publication tests named in CALLERS.md.
