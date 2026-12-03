# Changed existing assertions (owner rule 670; requirement changed by decision 697)

| Test | Old | New | Reason |
|---|---|---|---|
| test_s32_runner_git `unavailable()` helper (line 69) and ChangeViewUpgradeTests (line 292) | changes.json == {"worktrees": "unknown", "reason": "Changes are not available yet in this version."} | {"v": 2, "agents": [], "dropped_agents": {"count": 0, "files": 0, "commands": 0, "outside": 0, "unreadable": 0}} | CH-7 format 2; dropped_agents carries commands/outside/unreadable too per CH-11 (the design table listed only count/files). Stale-format replacement, no-repository-read and empty diffs.jsonl assertions kept. |

Core and Go assertion changes belong to CH-U2 and CH-U3.

## CH-U2 (core API)

| Test | Old | New | Reason |
|---|---|---|---|
| test_core_api_terminal ChangesTests.test_term2_changes_list_and_diff | list `worktrees: unknown` + CHANGES_UNAVAILABLE | stored format-2 listed per agent; format-1 -> `agents: unknown`; diff unknown + DIFF_UNAVAILABLE | CH-8, CH-9 |
| same, test_decision_674_..._shows_its_plain_reason | core's fixed reason in `reason` | `agents: unknown` + `note` DIFF_UNAVAILABLE; stored reason never passed on | CH-8 |
| same, test_term2_missing_is_unknown_... | `worktrees` unknown; diff reason unchanged | `agents` unknown; diff reason DIFF_UNAVAILABLE added | CH-8, CH-9 |
| test_core_api_round4 method table | changes.list answers key `worktrees` | key `agents` | reply key renamed |
| scripts/e2e_checks_core_records.py seed | format-1 changes.json | format-2 seed (diff check unchanged) | CH-8; not run here |
round5/round6 diff tests: unchanged (assert only `diff == unknown`, no reason text).

## CH-U1 fix round 1 (Codex review)

- test_ch_touched_files (own test, same unit): replay-exhaustion test expected 5 `changes_unreadable` events, now one coalesced event with count 5 after `_flush_unread()` (review H2).
- activity.jsonl (H3, requirement: commands never named): the runner's activity text for Bash is now the fixed label `Bash` (old: the command text); for Write/Edit/MultiEdit/NotebookEdit it is the project-relative path when accepted, else the tool name (old: the first string operand, even outside the project). No existing test asserted the old text (the 170 runner/goal tests passed unchanged).

## CH-U1 round 2 / CH-U2 round 1 (Codex review)

- test_ch_touched_files inputs (not assertions): three Codex `command_execution` items (replay-dedupe test, replay-bound test) had no `status`; they now carry `status: 'completed'` (old: status absent) because a missing/null Codex status is now unreadable (M6). Assertions unchanged.
- Behaviour change, no existing assertion edited: present non-boolean `is_error` (incl. null) -> unreadable; malformed envelope/agent/counter metadata -> `agents: "unknown"` (old: zeros/empty list); NaN/Infinity/bool/non-finite `ts` rejected.
- tests/goal_core_contract.py: dead `check_changes` and CHANGES_* specs removed (no callers).
