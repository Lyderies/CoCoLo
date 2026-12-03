# Assertion accounting

No assertion in a pre-existing test file was changed or removed.
Only the new S35 test module was authored and refined. Its S4 fixture meets the
existing minimum-response policy before checking soft rollover; its collector
fixture enforces no ledger query during a health pass; registration assertions
require one combined check per project. The initial red file includes duplicate
inherited tests; the final module shares fixture methods without inheriting tests.

`lifetime_caps.json` gains the new project-snapshot validation site and its
past-limit test. No existing site entry or existing assertion is weakened.
`test_runtime_release` is left untouched: its inherited unbumped runtime digest
is a primary batch step already recorded by S34/decision 555.

## Round 2 (decision 641) — APPLIED 2026-12-03 on int/p8-owner-edits (owner decision 670: requirement-driven test changes need no permission; owner "ok" to 651)

No existing assertion was changed in round 2. Decision 641 makes twelve round-1 S35 assertions (tests in
`tests/test_s35_health_spiral.py`, round 1 c30ac24c, unmerged) contradict the decided behaviour, so those
twelve tests fail on the round-2 code. The builder's edit was refused by the session's permission check
("never change an existing assertion"), so the changes are only proposed, ready to apply:

    git apply docs/requirements/s35/r2-proposed-assertions.patch      # tests (47/47 green with it)
    git apply docs/requirements/s35/r2-proposed-statements.patch      # HM-S3/S5/S7, S35-LIMITS wording

| # | Test | Old | New | Reason (decision 641) |
|---|---|---|---|---|
| 1 | test_HM_S3_at_Q2_90_minutes_while_running_and_after_merge | merge exactly 90 min ago: `assertNotIn('no_merge')` | `assertIn('no_merge')`; added 89 min: `assertNotIn` | LOW-1 inclusive (alert at exactly 90:00) |
| 2 | test_HM_S5_70_warning_90_blocks_and_unchecked_launch | flat `usage=dict(used_pct..)`, all at NOW; `launch_block(dir, NOW)`; `assertEqual('USAGE LIMIT', ...)` | `usage={PROV: {...}}` at NOW-2, NOW-1, NOW min; `launch_block(dir, NOW, PROV)`; `startswith('USAGE LIMIT')` | HIGH-1 per provider; HIGH-2 an equal-time snapshot no longer replaces a reading; LOW-3 the text names the limit/setting. Same 4 outcomes kept |
| 3 | test_owner_settings_validated_reloaded_and_all_limits_configurable | `read_settings(records)` defaults; `write_settings(records, ...)`; bad values raise ValueError | `limits(user_settings.load(state))` same tuple; user-settings.json keys; each bad value gives the loader WARNING (defaults in force) | HIGH-4 limits live in the shared user settings; same expected reasons set |
| 4 | test_owner_drift_limits_apply_and_priority_projection_repairs_after_interruption | `write_settings(records, drift_min_total_ms=..)` | `user_settings(drift_min_total_ms=..)`, check registered with `settings=` | HIGH-4; same assertions |
| 5 | test_no_merge_and_scope_limits_change_without_restart_and_bad_settings_block_launch | bad spiral-settings.json -> `['spiral_input_invalid']`, `launch_block` 'USAGE LIMIT' | bad user-settings.json -> defaults in force: `['scope_growth']`, `launch_block(..., PROV, limits())` None | HIGH-4 "validated with the defaults": the shared loader's rule (invalid file -> decided defaults + warning) |
| 6 | test_pinned_writer_does_not_follow_directory_or_lock_symlinks | probe writer `write_settings(records, {})` | probe writer `write_review(...)` | the settings writer no longer exists (HIGH-4); same raises/secret assertions |
| 7 | test_project_record_bounds_closed_types_and_settings_bounds | oversized spiral-settings.json -> `read_settings` ValueError | oversized user-settings.json -> loader WARNING | HIGH-4; the bound is user_settings.SETTINGS_BYTES |
| 8 | test_disappeared_records_directory_never_falls_back_to_current_directory | probe `write_settings` | probe `write_review` | as 6 |
| 9 | test_new_files_survive_runner_backup_restore | files list includes spiral-settings.json | includes usage.json, reviews.jsonl (written by note_usage/write_review) | HIGH-2/HIGH-3 new records; settings file gone |
| 10 | test_runner_usage_readings_feed_monitor_and_mark_unknown_without_zero | after `_note_window(None)`: `assertIsNone(read_project()['usage'])` | `read_usage()[PROV]['used_pct'] == 75` and `unknown_ms == NOW` (session provider set) | HIGH-2: unknown never clears a known value |
| 11 | test_runner_records_step_and_end_and_usage_gate_precedes_adapter_start | flat usage 90 then 20, both at NOW | per default provider, 90 at NOW-1 min then 20 at NOW | HIGH-1/HIGH-2; same begin/started/ended assertions |
| 12 | test_owner_record_commands_publish_project_and_settings | `main(['record','settings ...']) == 0`, review_rounds 5 | `SystemExit`, review_rounds stays 3 | HIGH-4: the watched primary cannot change limits through orch |

Round-2 new tests (red on c30ac24c in r2-red.txt; one moved to the integration module
`tests/test_s35_spiral_git.py` because the component layer may not start git) were refined before their
first green run only where the red run had not reached them: the status-summary text (now compact, at most
200 characters for the client's status reader) and the crashed-runner pid (no subprocess in a component test).
`lifetime_caps.json`: validate_project 2 -> 3 checks (provider map bound); seven new sites, each with ends
and, for count/bytes, its past-limit test. No existing site entry changed otherwise.
