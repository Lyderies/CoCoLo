# CH-U1 status (worktree ~/Code/temp/cocolo-ch, branch feat/changes-files, base 3810ca84)

Done: ChangeSet/touched_path/format-2 sync_changes in runner_core_records.py; Runner.feed routes events;
CodexTransport._observe_item emits files_changed / command_observed / changes_unreadable.
Tests: packages/codex-agents/tests/test_ch_touched_files.py; fixtures tests/fixtures/changes/ (recorded codex-cli 0.169.0).
Finding: codex 0.169.0 reports a move (*** Move to) as ONE update of the OLD path only (no new name, no move_path), so
"a move lists both names" cannot be met from exec --json; a dict kind is treated as unreadable.
Left: nothing for CH-U1. core_api.py still has CHANGES_UNAVAILABLE and the old list/diff tests (CH-U2).
