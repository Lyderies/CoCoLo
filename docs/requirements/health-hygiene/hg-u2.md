> ROUND 2 (scope freeze): the command is a DRY RUN ONLY in 0.4.0; `--apply` refuses; see assertions.md and STATUS.md. The text below is the original design.

# HG-U2 (requirement HG-3): the owner command that removes leftover preparation folders it can prove unused

Branch fix/hg-cleanup (worktree ~/Code/temp/cocolo-hg2) from version/0.4.0 145e391c.

Command: `cleanup-leftover-folders [--apply]` (owner CLI; refused to agent sessions like every other CLI command not on the
allowed list). Without --apply it only lists. Code: health_workspaces.py `cleanup_leftover_folders`, `LeftoverCleanup`,
`services_live`.

A folder is removed only when ALL hold: it carries a valid CoCoLo owner marker (any project or instance, not provable-by-lock),
it is a real folder of this user directly inside the scratch container (pinned descriptors, no link followed, the container
itself must not be a link), and NO CoCoLo service runs on this machine: every launch-journal instance lock under every project of
our state root and of every state root a marker names is free (the services' own liveness proof, never age). A held lock, or
anything that cannot be read, means nothing is removed and each folder is listed with the reason. Unmarked folders, links, files
and foreign folders are left and listed.

Tests: packages/codex-agents/tests/test_hg_cleanup.py (11, real scratch layout and real held flocks). Red proof: the module
imports `cleanup_leftover_folders`, which did not exist at 145e391c (ImportError for every test).

Assertions changed (requirement changed, owner rule 670):
| Test | Old | New |
|---|---|---|
| test_health_workspaces PREP-1 (many) | `assertIn('scratch folder', text)` and `assertIn('no CoCoLo service runs on this Mac (any project)', text)` | `assertIn('cleanup-leftover-folders', text)` (the owner_unknown step is now the command) |
| test_host_commands OWNER_COMMANDS | set without the command | set gains `cleanup-leftover-folders` |
| lifetime_caps.json | `_owner` site | `_marker_value` (moved), plus `_clean` and `services_live` with past-the-limit tests |

Do NOT run the command against the live install without the owner: it removes folders. How many of the control project's 253 leftovers it can prove is unknown until the dry run is made
(owner): the command lists exactly which it can and cannot prove.
