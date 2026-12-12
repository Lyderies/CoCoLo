# UNFREEZE fix round 2 (LAST; fresh fixer). Source: reviews/040-unfreeze-r1-confirm-run-20261206-134529 (Codex NOT READY with one
# MEDIUM; Claude READY WITH CORRECTIONS). H1, M1, M2 and the targeted L-M items were confirmed closed.
P1 (MEDIUM/LOW-MEDIUM, disputed) A markerless same-user process with its own PTY passes the owner-terminal check. Decided trust model
   (owner 2026-11-13): anything able to read the owner-only state root is a trusted caller; SANDBOXED review children cannot read it.
   Required: make the restart's owner enrollment depend on that boundary explicitly (the enrollment material lives only in the owner-only
   state root), prove with a test that a caller in a child's sandbox profile / without access to the owner-only state cannot obtain the
   enrollment and is refused (markerless + its own PTY), and document the residual (an unsandboxed same-user process is a trusted caller
   by design) in docs/troubleshooting.md and STATUS.md. Do not widen anything.
P2 Server-side decision deadline: the service must not act on a restart decision after the client has given up (late decision stops the
   service after the client said "serves on as before"); bound the decision server-side or make the reply text accurate. Test.
P3 Refusal accounting: refused callers must not evict genuine use records, blank an unreadable record, or learn registration from the reply;
   separate refusal accounting; test the boundary at ten genuine uses.
P4 Tests: host-level withdraw branch; real stopping_for_update past the window (flag reset, launches work); COCOLO_RUN_TAG in the harness
   markers; MAX_ENTRIES bound.
LOW (record, fix if cheap): launches refused during the window may strand a slot (show the existing rules settle it, or record);
   "not running" depends on one runtime folder's lock.
Rules: BUILDER-RULES; only ~/Code/temp/cocolo-unfreeze (feat/0889-self-unfreeze, head 8bae1493); no version bump; no assertion weakened;
register tests; ruff; commit; STATUS.md; report <10 lines.
