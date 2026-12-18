# UNFREEZE fix round 1 (fresh fixer). Source: reviews/040-unfreeze-security-run-20261206-131049 (Codex NOT READY, Claude NOT READY).
Fix all of these; red first; real entry points where possible:
H1 An accepted stop that does not finish leaves the launch gate CLOSED while the reply says nothing changed: the project is frozen in a
   way this command cannot clear (service_restart.py :393-394; product.diff :422). Reopen the gate when the stop does not complete (or
   report the true state with a named reason and leave it clearable by a re-run). Test: incomplete stop -> gate open (launches work) or
   accurate reply + a re-run clears it.
M1 Service-side final check: stop_for_restart must itself refuse while any journal entry is spawning or launched, or any container
   intent is admitted, independent of the digest (today it trusts digest equality). Test by calling the op directly with a matching
   digest on a busy journal -> refused, nothing stops.
M2 Containers: prove container launches cannot start once the gate is closed (check_intent -> container creation race); and a
   container-mode freeze must be clearable or refused with a plain reason (service_restart.py :176-192 today never clears it).
M3 Child check: an environment with no markers is treated as the owner (:82-90). Use the existing host-class resolution so an unknown
   or child launch environment is refused; add tests for a child without markers.
M4 The freeze test mocks the service's process identity (test_unfreeze_restart :56-73): prove the clear with the real identity check
   where feasible; assert the specific capacity refusal (result_capacity_busy) before, admission after.
L-M Digest computed under the journal writer lock with unbounded I/O: bound it or move the read outside the lock safely. Unreadable
   service discovery must not be reported as "not running" (fail closed, named reason). Every exception gets a named outcome and a use record.
LOW (fix if cheap, else record): HistoryError swallowed as incomplete stop; a child can write use records / learn registration; docs current.
Rules: BUILDER-RULES; work only in ~/Code/temp/cocolo-unfreeze (feat/0889-self-unfreeze, head b35b6331); no version bump; no assertion
weakened (assertions.md); register tests; ruff; commit; STATUS.md current; report <10 lines.
