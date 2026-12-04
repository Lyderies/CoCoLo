# S37g R8b — stopped on design/code conflicts

Base: `9451a734e9e2476bb4ad7f5c1e5b668fa979145a` (0.8.77), branch `feat/s37g-r8b`.
Authority read: `BUILDER-RULES-0.4.0.md`, reviewed
`DESIGN-0.4.0-R8b-close-after-update.md`, and review 2 in the primary's worktree.
Stopped as explicitly required by the build brief when the design conflicts with the code.
No product code, existing tests/assertions, VERSION, runtime digests, registry or Git metadata changed.
No sockets, provider CLIs, podman, network, installed runtime or real project stores used.

## Corrections needed before building

Design line numbers below refer to the reviewed file in
`~/Code/temp/orchestrator-child-liveness/DESIGN-0.4.0-R8b-close-after-update.md`.
Code paths below are relative to this repository; CA means
`packages/codex-agents/native-package/.codex/orchestration/codex_agents`.

1. **S37-R8b-2, design line 77: every unfinished-work refusal leaves `total_changes` unchanged.**
   `CA/orchestration_store.py:570` calls `_result_now()` before entering the close transaction at line 573.
   `CA/project_history.py:1414` unconditionally updates `result_identity.last_observed_at_ms`.
   A real reserved-lease close returns `history_orchestration_pending`, but `total_changes` increases by 1.
   At the same clock, the complete persisted database dump stays identical; with an advancing clock,
   the persisted clock floor changes from 1000 to 1001 even though the close is refused.
   This is existing store behavior; the design says the store close stays unchanged (lines 46, 161–164).
   **Proposed change:** explicitly allow the existing trusted-clock-floor update on store-level refusals,
   and assert identical orchestration/checkpoint/request/hold and work records instead of unchanged
   `total_changes`. Preserve the strict original-scope `_unfinished` transaction check. If literal
   zero writes are required, the design needs an explicit store/clock change before implementation.

2. **S37-R8b-9, design line 123: `history_orchestration_state` always says “already ended”.**
   `CA/orchestration_store.py:616–617` returns this same code when a close lowers stored usage on an
   active orchestration. Lines 601–602 and 606–609 cover other nonterminal state failures.
   S37-R8b-14 itself retains the decreasing-usage refusal (design lines 150–151).
   Reproduction: store usage 10; try close with usage 9; receive `history_orchestration_state`;
   status remains `active` with usage 10. The proposed text would incorrectly report it ended.
   **Proposed change:** retain the code and use a general fixed message, for example:
   “This change does not fit the orchestration's current state or recorded usage. Nothing was changed.
   Run learning-orchestration-status to check it.” Alternatively specify contextual terminal-only
   wording separately in the design.

3. **S37-R8b-9, design lines 120–122: the required other-scope text breaks an existing text contract.**
   Its exact joined text is 282 characters. `packages/codex-agents/tests/test_refusal_steps.py:37`
   requires every next step to match `^[A-Z][^/\\\\]{9,239}[.)]$`, at most 241 characters
   (`LEGACY-H1B`). The design permits no existing assertion changes except a comment (lines 184–185).
   **Proposed change:** approve a shorter exact text within the existing limit, for example:
   “Opened before a CoCoLo update: try learning-close-orchestration with the same handle. Without
   update hand-over, it ends after 24 idle hours. Open a new one with learning-open-orchestration.”
   Do not silently relax the existing text-shape assertion.

## Evidence and progress

- Baseline named module: `COCOLO_SKIP_REAL_PODMAN=1 ~/Code/temp/cocolo-tfvenv/bin/python -B -m unittest tests.test_project_orchestration`
  from `packages/codex-agents`: **38 tests passed in 0.494 seconds**.
- Additional direct disposable-fixture reproductions: [evidence.txt](evidence.txt).
- S37-R8b-1 through S37-R8b-15: not implemented; named acceptance red-to-green work has not started.
  The baseline pass and diagnostic reproductions are not claimed as R8b acceptance evidence.
- Assertions changed: none. No new test modules or requirement IDs added, so no metadata regeneration performed.
- Vocabulary, backup/restore/upgrade suites, requirements-twice check and full lint: not run; build halted before changes.
- Socket modules identified for the primary once the design is corrected: `codex:tests.test_service_host`
  and `codex:tests.test_lifecycle_cli_runtime` (the latter launches `tests.project_runtime_fixture`).
  Neither was run here. This is the identified directly relevant socket set, not a completed coverage-map audit.
- Live proof remains owner-gated for the first installation containing S37g; no install attempted.

## Reproduce the two store conflicts without sockets

Run from `packages/codex-agents` with `COCOLO_SKIP_REAL_PODMAN=1`
and `~/Code/temp/cocolo-tfvenv/bin/python -B -`:

```python
from tests.test_project_orchestration import ProjectOrchestrationTests
from tests.learning_support import assignment
from codex_agents.history_contracts import HistoryError

for mode in ('decreasing_usage', 'reserved_fixed_clock', 'reserved_advancing_clock'):
    case = ProjectOrchestrationTests()
    case.setUp()
    try:
        snapshot = case.opened()
        if mode == 'decreasing_usage':
            snapshot = case.call('checkpoint', case.target(snapshot, goal_tokens_used=10,
                                 goal_time_used_seconds=2), 'usage')['current']['snapshot']
        else:
            case.store.reserve_result_lease(case.lease_binding(snapshot), assignment())
        db = case.store._connection
        before_changes = db.total_changes
        before_dump = list(db.iterdump())
        floor_before = db.execute('SELECT last_observed_at_ms FROM result_identity').fetchone()[0]
        if mode == 'reserved_advancing_clock':
            case.now += 1
        try:
            case.call('close', case.target(snapshot, status='completed',
                      goal_tokens_used=9 if mode == 'decreasing_usage' else None,
                      goal_time_used_seconds=2 if mode == 'decreasing_usage' else None), 'refused-close')
        except HistoryError as error:
            print(mode, 'reason:', error.reason_code)
        print('total_changes delta:', db.total_changes - before_changes)
        print('persisted database dump identical:', before_dump == list(db.iterdump()))
        floor_after = db.execute('SELECT last_observed_at_ms FROM result_identity').fetchone()[0]
        print('persisted clock floor:', floor_before, '->', floor_after)
        current = case.call('status', {'orchestration_handle': snapshot['orchestration_handle']},
                            'after-refusal')['current']['snapshot']
        print('status:', current['status'], 'usage:', current['goal_tokens_used'])
    finally:
        case.doCleanups()
```
