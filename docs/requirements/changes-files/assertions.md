# Changed existing assertions (owner rule 670; requirement changed by decision 697)

| Test | Old | New | Reason |
|---|---|---|---|
| test_s32_runner_git `unavailable()` helper (line 69) and ChangeViewUpgradeTests (line 292) | changes.json == {"worktrees": "unknown", "reason": "Changes are not available yet in this version."} | {"v": 2, "agents": [], "dropped_agents": {"count": 0, "files": 0, "commands": 0, "outside": 0, "unreadable": 0}} | CH-7 format 2; dropped_agents carries commands/outside/unreadable too per CH-11 (the design table listed only count/files). Stale-format replacement, no-repository-read and empty diffs.jsonl assertions kept. |

Core and Go assertion changes belong to CH-U2 and CH-U3.
