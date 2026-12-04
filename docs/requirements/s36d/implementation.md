# G2 deterministic engine

The engine fills runnable steps in recurring/order order, counts native agents
without double counting its own native units, serializes opens and Claude
children, enforces reserves at launch, and preserves running routes. External
blocks use the checker adapter with a 60-second deadline and never send a
session turn. Recurring analysis holds other launches for its start iteration.

Finished results update unit state, author, commit and review evidence through
one records transaction, including while paused or draining a stop. Build
commits queue other-provider reviews; findings queue tests-first fixes; ready
reviews of the exact commit/checks queue one merge. Merge proposals and launches
both recheck the gate. Evidence on another step cannot authorize a merge.

DONE is derived from evidence of each check's kind. Executable checks run with
300-second limits and wait for review work. A failed check queues one escalated
fix, records its reason, and persists the one-shot flag across restart. Routing
owns the effort settings; the engine has no model literals. Core controls check
target goal existence before recording confirmation or commands, and the engine
checks again when applying pause/resume/stop.

Adapters own actual bounded command execution and account-level launch admission.
This G2 implementation uses only the supplied fakes. G3/G5 follow-on work and
record retention/upgrade details are in records-upgrade.md and STATUS.md.
