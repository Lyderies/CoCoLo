# UPD-0888-7 fix round 2 (LAST; fresh fixer). Source: reviews/040-upd0888-stop-r1-confirm-run-20261206-132239 (Codex + Claude NOT READY,
# no HIGH). L1, L2, T1 and the narrow M1 guard were confirmed. Fix:
C1 (MEDIUM) Consent: the busy mark comes from the hand-over's own child count, not from what the setup wizard SHOWED and the owner
   ACCEPTED, so a child starting after an "idle" screen can be ended (lose_running / bare stop) without the warning. Carry explicit loss
   consent from the displayed and accepted plan (e.g. the count the wizard showed and the owner's yes) into the journal; a plan that became
   busy without that consent must NOT send a destructive stop: it waits (bounded) and ends with a named, resumable result. Test the
   idle-screen -> child starts -> hand-over transition (no destructive stop, child keeps running) and the consented busy path.
C2 (MEDIUM, pre-existing) Signal-only predecessors: the signal path kills a child admitted after an idle plan. Apply the same consent gate
   (no consent -> no signal, wait, named resumable result). Test it.
C3 (LOW/possibly MEDIUM) The idle-only grant is a snapshot from the previous pass and 'if_idle' is indistinguishable from a destructive stop
   where the flag is acted on. Where the stop is ACTED on, re-check held work atomically (under the lock admission uses) and treat if_idle as
   non-destructive (cancel if work exists). Also withdraw an if_idle grant on the exception path. Deterministic same-pass cancellation test.
T  Tests: a full retained-journal RESUME through child completion (recorded child outcome, hand-over completes, cleanup); busy mark and stop_op
   derived by read_plan (not set by the test); the foreign-folder test without withdraw_hint first; the L1 test asserts the specific error.
D  Docs: make docs/troubleshooting.md and the service_still_finishing text match the behaviour exactly (no promise broader than the code).
Rules: BUILDER-RULES; work only in ~/Code/temp/cocolo-0888upd (fix/0888-update-bytecode, head e7145171); refresh the 0.8.88 digest record if
runtime files change (never installed); no assertion weakened; register tests; ruff; commit; STATUS.md; report <10 lines.
