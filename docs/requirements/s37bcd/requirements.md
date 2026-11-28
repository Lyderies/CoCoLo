# S37b-d accepted requirements
Authority: PLAN-0.4.0.md M4 R4; PLAN-0.4.0-v2.md S37a DONE (decision 631), inventory sections 1-3.

- S37-R4a: A route made before an install is refused with reason `route_stale` and plain guidance containing "route again", never a bare "input validation failed". The route comparison and CLI refusal use fixed text, never input values.
- S37-R4b: Every drained decision obtains its monotonic time from `LearningLedger._capacity_clock_reference`, including source-image capture and revalidation.
- S37-R4c: One ledger admission lock covers the drained check and stop. A claim cannot commit between them; after stop new admission refuses with the existing retryable `claim_unavailable`. Foreign callers may request drain, but cannot stop a collector with an active claim.

Design: shutdown_if_drained holds the ledger's reentrant write/admission lock through the check, an in-memory admission-closed flag and stop publication. Claim preflight and final commit check that flag under the same lock. No record/schema change or new claim reason. Clock reads remain validated by the account helper; no import-time I/O.

B9 refusal display: `route_stale` — "The installed route has changed: route again." The next step is to route again and open with that route. No B9 screen/code list is present in this worktree; this line supplies the display contract for the primary's terminal worktree.

The read-only CLI update check also uses `_drained`; `_capacity_clock_reference` is static (no ledger/DB ownership is needed to read the clock), so it can use that same validated source. An unavailable clock makes update-check unreadable/refused.
