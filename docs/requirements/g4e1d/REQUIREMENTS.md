# E1d requirements — D1876, sub-gate 4.7

COCOLO-EXCEPTION via tools/cocolo-builder.sh; fix/113-e1d from 67bc23e5d.
Runner remains OFF. Codex leaves tests and implementation uncommitted.

- H-G4E1-2 / U21C2-R3: A sent request is not cleaned up until its completion
  is persisted. If worker and helper both fail, retain the operation, ownership
  lease, TLS and network custody, and its tracked retry obligation. Forward
  refuses replacement. Stop retries via a tracked helper within its deadline,
  returns False while persistence fails, and releases only after persistence.
  Deterministically exercise double failure through forward and stop, then
  restore persistence and prove exactly one completion and successful cleanup.
- H-G4E1-3 / U21C2-R3: Helper construction, helper start and worker start failure
  each produce only ProxyRefused. Cleanup signals any waiting helper and never
  dereferences None or joins an unstarted thread. A subsequent stop succeeds.
- H-G4E1-4 / U21C2-R3: Assertions in schedule callbacks (including verify,
  recorder and wait fakes) must be captured and asserted in the test thread,
  even when production catches the exception. Demonstrate an existing schedule
  test falsely passes with capture disabled and fails with capture enabled.
- H-G4E1-5: Cite the production CLI EgressProxy -> RecordLog path and its
  runner-off reachability in STATUS.md; poisoned-tail refusal remains fail closed.

Merge bar: red tests before production edits; full required E1 codex module
list through tools/run-tests.sh; metadata validation and catalogue regeneration;
lock-order graph retained; primary native socket/process proof before acceptance.
No existing evidence assertion is weakened or removed.

Fix round 1 (2026-12-18, review vresult): contained transports require a callable
recorder at construction. A missing retry recorder retains the outstanding
obligation and custody. Successful append followed by descriptor or lock close
errors must not cause a second row, for either main or fallback logging. An
expired stop budget starts no retry and releases no custody. Retry-start failure
retains the operation and permits recovery on a later stop. Retry schedules must
prove entry, exit, termination and attempt count before restoring the recorder.
