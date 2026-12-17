# PR #18 CI round 2 — b-113ci2, 2026-12-18

Base of changes: batch/0.8.113, dd11015d1. Changes are uncommitted as required for
the Codex builder. Runner activation remains off. No production code changed.

## Cause and decision

Choice **(b): invalid test fixtures**, under G4F6-OWNER. Commit **494f08570** added
the unconditional pre-factory `_require_contained_owner()` in runner.py **line 724
at that commit**, now **line 769** in
`packages/codex-agents/native-package/.codex/orchestration/codex_agents/runner.py`.
It also routes both begin_session construction branches through that check.
Health fixtures invoked begin_session outside Runner.run without its selected
store, thread scope or lock. Goal handoff explicitly mocked open_owner_store to
None. The socket subprocess had no registered owner store. These are not legitimate
registered runners holding production authority. The later descriptor evidence
(54fb0d956) and publication/shutdown serialization (8246b4fd7) are retained intact.

## Changes

- `packages/codex-agents/tests/runner_owner_support.py`: disposable ledger registration,
  protected store selection and Runner construction. Health exercises enter real
  Runner.run and execute after its real lock acquisition and thread publication;
  no owner fields are fabricated and no authority/lock method is replaced.
- `test_s35_health_spiral.py`: four failing scenarios use that fixture, read/write
  their protected records, and provide concrete fake adapter shutdown state.
- `test_orch_16_goal.py`: both GL13 scenarios use registered owner runners instead
  of disabling owner-store resolution.
- `test_s32_runner_socket.py`, `s32_runner_process.py`: register the disposable project,
  select its protected store in the subprocess, and point the core at the same records.
- All 319 existing regression-module assertions are unchanged; see assertions.md.

## Verification

All tests used the live install's tools/run-tests.sh with this worktree and
batch/0.8.113; no real provider/engine was enabled.

- **Red before changes:** the three regression modules ran 95 tests in 64.460s,
  exactly seven failures (four health, two GL13, one socket). Red-test files are
  test_s35_health_spiral.py, test_orch_16_goal.py and test_s32_runner_socket.py.
- **Final isolated green:** health (52), F6 owner (21), lifetime-cap guard (7):
  **80 tests OK**, slowest lane 7.140s. This includes all four health red -> green
  assertions and real owner construction / external-unlock / replacement / shutdown
  authority checks. The first isolated health attempt exposed nonserializable Mock
  shutdown fields; concrete fake metering/liveness values fixed them.
- Root **test_generate_test_metadata: 8 tests OK**, 10.218s. No requirement IDs,
  test names or test modules were added/retagged, so catalogue regeneration was not
  necessary. The new support file is not a test module.
- **Full requested module attempt, plus mandatory lifetime-cap/activation guards:**
  completed lanes reported **233 tests, 21 failures, zero errors**, slowest completed
  lane 888.738s; the audit lane was killed by the wrapper at 900s without a count.
  This was before the final fake shutdown-field correction. The sandbox reports
  process-list access unavailable, no boot identity and failed socket readiness;
  retained unconfirmed process cleanup also contaminates later tests in the same
  lane. Goal/socket and the broader process suite are **not verified green**.
  The native rerun escalation was rejected with `approval request failed`.
- Full repository ruff check and git diff --check pass. AST comparison against
  dd11015d1 confirms unchanged assert/fail calls in all three regression modules.
  No test run remains active. No raw logs/evidence were added to this worktree.

## Outgoing hand-offs

**H-113ci2-1** — Source: this STATUS.md verification section and
runner.py:769 (production construction gate). Receiving unit/stage: PR #18 primary,
native acceptance before review/merge. Proof class: **native**. Run the command
below outside the Codex sandbox, require every named module green, and investigate
any remaining failure without weakening G4F6-OWNER. This hand-off is **open**; the
builder's sandbox results do not accept the goal/socket fixtures.

```sh
~/Code/temp/orchestrator-child-liveness/tools/run-tests.sh ~/Code/temp/b113 batch/0.8.113 codex tests.test_s35_health_spiral tests.test_orch_16_goal tests.test_s32_runner_socket tests.test_g4f6_owner tests.test_s32_runner tests.test_s32_runner_lifetime tests.test_audit_a4r_runner tests.test_golive_routing tests.test_lifetime_cap_guard tests.test_golive_activation
```
