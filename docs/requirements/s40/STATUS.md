# S40 M6 CoCoLo standard: C1 spec + C2 schemas (status)

- Branch feat/s40-cocolo-standard, worktree cocolo-s40. Author: Claude Opus 5.5 high.
- Round 1 (458500c0): spec, four schemas, STD-1..24. Codex spec review: NOT-READY (1 HIGH, 9 MED).
- Round 2 (decision 737): every finding addressed; where each is closed: docs/standard/REVIEW-r1-RESPONSE.md.
  STD-1..STD-32 (new STD-25 usage recovery, 26 consumer inputs, 27 lifecycle, 28 status/cancel relay,
  29 recording and QA, 30 label binding, 31 capacity release, 32 money/secrets/transcripts).
  New schema `consumer-lifecycle.schema.json`; the host contract is the shipped consumer lifecycle
  local-routing uses; `project.status`/`project.cancel` are CoCoLo's own host wire.
- Product change: `contracts.validate_result` refuses non-integer usage counts (schema is right).
- Tests: packages/codex-agents/tests/test_s40_standard.py (39 tests, ~6 s). Red first round 2:
  docs/requirements/s40/red-r2.txt (14 failures, 15 errors) -> green.
- Generator: `python3 -B scripts/cocolo_standard.py --check` also reports drift (unclassified constants,
  field inventories, lifecycle commands).
- NEXT: Codex spec re-review; then C3 (Codex) from docs/standard/CONFORMANCE-PLAN.md under L20.1.
- No existing assertion changed (assertions.md).
- Note: tests.test_bridge BridgeLifecycleTests.test_schema_valid_child_axes_always_leave_a_committable_result fails 2 sub-tests (usage_exhausted, 'result' != 'invalid_result') at 458500c0 too, with or without the contracts change: pre-existing, not S40.
