# UPD-0888-7 fix round 1 (fresh fixer). Source: reviews/040-upd0888-stop-review-run-20261206-124512 (Codex + Claude: NOT READY).
The enrollment repair itself (client_paths) was verified correct. Fix these:

M1 (MEDIUM) Making `service.stop_for_update` work for the first time removed an accidental safety: under an IDLE (stop_op) plan, a child
admitted after T0 is an expected case (stop_collector expects 'a child admitted since T0', takeover_owner :127-135), yet the stop_op path
does no admission re-check (:197-225). Before the fix the request was always refused (fail closed by accident). Required: the final
"no child" decision for an idle-plan stop is made by the SERVICE under its own lock at stop time (refuse stop_for_update when a child is
starting/alive or a claim is in flight, unless the journal's plan is the busy/consented one that documents the child ends as lost); the
hand-over then fails or waits cleanly with a named reason, nothing half-done, and a re-run resumes. Tests: a child admitted between plan
and stop -> refused, child keeps running; consented busy plan behaves as documented (docs/troubleshooting.md "Update hand-over").
T1 (LOW-MEDIUM) Tests set stop_op directly and skip entry_b64/directory_digest: build the journal through the REAL planning/preflight pass
(or include entry_b64 and directory_digest) so _old's endpoint-to-project binding is exercised; add a cross-project rejection case (a
service answering for another project / directory digest mismatch -> refused, nothing stopped).
L1 The StateError/OSError fallback to the unenrolled call cannot happen in production and reverts to an always-refused enrollment: remove
it (explicit failure) and fix the unit-test fixtures instead.
L2 The blanket HistoryError swallow hides deterministic refusals (service_refused_enrollment): record the refusal reason in the hand-over
failure so this class cannot recur silently.
Note: feat/0889-self-unfreeze (another branch) adds a similar service-side final check for its own restart; keep yours self-contained in
this branch (they are reconciled at merge). BUILDER-RULES apply; red first; no assertion weakened; ruff; commit; report <10 lines.
