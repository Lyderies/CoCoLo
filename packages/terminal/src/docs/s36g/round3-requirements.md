# S36g round 3 (head 17c8309)

Authority: user round 3 brief and `reviews/040-s36g-build/RESULT-review.md`,
`## Round 2 confirm` (read and confirmed). The primary clarified that
`core.stop('goal_stopped')` only appends a stop history row; it does not stop
the orchestrator or running work. No further review round, no commits.

- MED-1: draft cancellation confirmation says exactly: "The draft is kept in
  the goal history as stopped; nothing has run."
  TestS36gR3DraftCancelExplainsHistory.
- MED-2: first-run unavailable/missing goal invites "No goal yet. Press n for
  a new goal or i to import one." Keep the core's plain reason alongside it.
  Timeouts and malformed reads do not become absent goals; a last good goal
  remains visible on failure. TestS36gR3AbsentGoalInvitesNewOrImport.
- LOW: one evidence-complete gate for Goal and Step, using evidence references
  rather than runner check status. When Step detail is read, use that same
  projection in the Goal row. TestS36gR3GoalAndStepShareEvidenceGate.
- LOW: accept complete step lists longer than 40 and make every row reachable
  through scrolling, including the last row at 41 and 100 steps. Incomplete
  replies still retain last data; the core's 40-item write limit still blocks
  oversized reorder requests. TestS36gR3LargeGoalsScrollAllSteps.

Each new test failed before implementation (ROUND3-RED.log). No existing
assertion or snapshot may change. The single permitted fixture adjustment is
actual evidence added to TestS36gR2CoreBulkCheckStatus: its existing DONE and
two-call assertions remain byte-identical. Status alone is now explicitly
rejected by the new regression test.

Use check_go.py for the socket-free package and race checks with host-tool
failure shims. No real tools, providers, network, or other-worktree writes.
