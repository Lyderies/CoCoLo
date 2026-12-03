# S35 / S34b contracts and evidence

**Round 2 (decision 641) supersedes this file where they differ: see the last section.** Settings no longer
live in `.orch/records/spiral-settings.json` and `orch record settings` is refused.

Authority: original plan HM-SPIRAL; v2 S35 and S34; decisions 52, 310, 341,
555–558. This is fake-only Phase 6 run-ahead, not a release or live proof.

| Signal / ID | Named test in tests.test_s35_health_spiral |
| --- | --- |
| HM-S1 | test_HM_S1_fake_reviews_third_round_and_nonfalling_severity |
| HM-S2 | test_HM_S2_requirements_or_diff_growth_during_fix |
| HM-S3 | test_HM_S3_at_Q2_90_minutes_while_running_and_after_merge |
| HM-S4 | test_HM_S4_uses_existing_automatic_rollover |
| HM-S5 | test_HM_S5_70_warning_90_blocks_and_unchecked_launch; test_runner_usage_readings_feed_monitor_and_mark_unknown_without_zero; test_runner_records_step_and_end_and_usage_gate_precedes_adapter_start |
| HM-S7 | test_HM_S7_11_minutes_alerts_9_and_closed_do_not |
| HM-S8 | test_HM_S8_results_without_close_names_refusal_and_offers_closing |
| S34b-WRITERS | test_priority_follows_durable_project_record_merge_and_intervals_complete; test_owner_record_commands_publish_project_and_settings; test_launch_retention_past_row_and_byte_limits_retires_only_completed |
| S35-LIMITS | test_owner_settings_validated_reloaded_and_all_limits_configurable; test_no_merge_and_scope_limits_change_without_restart_and_bad_settings_block_launch; test_owner_drift_limits_apply_and_priority_projection_repairs_after_interruption |
| S35-WIRING | test_same_site_registers_S1_to_S8_and_S6_once_per_project; test_collector_registration_uses_active_project_roots_without_sockets; test_project_removal_drops_the_registration_and_other_project_visibility |
| S35-RECORDS | test_bounded_records_invalid_input_and_symlinks_are_not_followed; test_pinned_writer_does_not_follow_directory_or_lock_symlinks; test_project_record_bounds_closed_types_and_settings_bounds; test_new_files_survive_runner_backup_restore; test_runtime_inventory_and_inert_imports |

HM-S4's manual handoff/resume refusal is superseded by SW-4/decision 310.
Only the existing automatic soft/hard rollover contract is retained and tested;
there is no additional context alarm or manual owner step. Context thresholds
remain in the existing runner policy, rather than competing settings here.

The source for reviews, scope, release merges, child progress/results/refusals
and priority order is `<project>/.orch/records/project.json`. The primary/owner
publishes that explicit record with the installed `orch record` interface:

```
orch record 'project {"v":1,"steps":[{"id":"S35","merged":false}],"reviews":[],"runs":[],"last_merge_ms":null,"usage":null}' --project PROJECT
orch record 'settings {"no_merge_ms":5400000,"stall_ms":600000,"review_rounds":3,"usage_warn_pct":70,"usage_stop_pct":90}' --project PROJECT
```

`project` accepts a complete replacement snapshot. It atomically publishes the
source, then `priority.json`; the next drift pass repairs an interrupted
projection from the source. Mark merged steps in this durable source and update
`last_merge_ms` on release-branch merges. No repository plan path is built in.

Review entries have `branch`, increasing `round` per branch, `severity` (0 clean,
1 low, 2 medium, 3 high, 4 critical), `requirements`, `diff_lines`, `fix_round`
and `merged`. Comparisons stay within the same branch; a merged entry ends its
history. Run entries have `id`, `last_step`, `last_step_ms`, `closed`,
`worker_result`, `verifier_result`, `refusal` (reason code or null), and
`waiting_queue` (identifier or null). Text content is never copied to findings.
Usage is null/unknown or `{used_pct, checked_ms, handoff_planned}`. The runner
also projects its actual normalized plan readings here; unknown stays null.
Other usage sources can publish the same closed usage record.

Owner settings live in `.orch/records/spiral-settings.json`, version 1 with a
`limits` object. `orch record settings` validates the overrides and fills
omitted keys from `spiral_records.DEFAULTS`. Every pass and launch reloads them.
Defaults: no merge 5,400,000 ms; stall 600,000 ms; third review; usage 70/90%;
usage check freshness 600,000 ms; scope growth ratio 1.0; drift window 24 h,
off-priority share 0.5, minimum agent time 600,000 ms. All are configurable.
Unknown keys, booleans as numbers, nonfinite values, nonpositive time/round
limits, inverted usage thresholds, and invalid ratios are refused. An unsafe
settings/source file refuses a launch. Missing usage permits a launch but marks
it unchecked, so the monitor reports it; unknown is never treated as zero.

S34b's launch writer publishes an interval **before** adapter start, using the
declared step ID; a missing step remains missing for S34 to report. Confirmed
end, shutdown and observed session death complete that same interval atomically,
without an appended duplicate that S34's first-row dedup would ignore. Failed
stops remain open. Completed intervals retire oldest-first at the byte/row
limits; live intervals are retained. Exhausting capacity with live intervals
refuses the next launch rather than dropping evidence. A crash with no proven
end remains open evidence; no end time is invented.

Collector sweeps publish the active project registry while already holding the
ledger; health consumes that snapshot without another ledger read or wait.
`health_spiral.register_project` is the shared S1–S8/S6 site, with one combined
check per project. Repeated registration is idempotent; removal drops the check.
The existing monitor pass/check/finding ceilings still apply. S34's standalone
registration API and reader format remain compatible.

New record readers are bounded; writers pin the owner-controlled directory,
use a nonblocking no-follow regular-file lock, write owner-only temporary files,
fsync and rename relative to that descriptor. Runner backup/restore covers all
four new data files and excludes the lock. No database schema, collector op,
provider routing or existing public reply shape is changed. New reason codes
are health findings, covered by the existing generic Finding schema/status view.

## Round 2 (decision 641) contracts

| Finding | Sub-ID | Test (red on c30ac24c -> green) |
| --- | --- | --- |
| HIGH-1 | S35-R2-H1 | test_R2_H1_one_provider_at_90_stops_only_its_own_launches; test_R2_provider_entries_past_the_limit_retire_the_oldest_reading |
| HIGH-2 (+LOW-2) | S35-R2-H2 | test_R2_H2_unknown_reading_and_project_snapshot_never_clear_a_known_90; test_R2_H2_unknown_is_the_cautious_two_launch_rule_never_zero; test_R2_H2_newer_runner_reading_survives_an_older_published_snapshot_and_reset_ends_a_stop |
| HIGH-3 | S35-R2-H3 | test_R2_H3_child_stall_and_unclosed_run_come_from_the_ledger_without_any_published_run; test_R2_H3_a_stalled_primary_triggers_S7_from_the_runner_records; test_R2_H3_no_merge_reads_the_release_branch_history_not_the_published_time (tests.test_s35_spiral_git, real git); test_R2_H3_a_named_release_branch_takes_its_merges_from_history_not_the_snapshot; test_R2_H3_review_rounds_come_from_the_review_runner_records; test_R2_review_records_past_the_row_and_byte_limits_keep_the_newest_rounds |
| HIGH-4 (+LOW-3) | S35-R2-H4 | test_R2_H4_limits_live_in_the_shared_user_settings_validated_and_shown; test_R2_H4_the_watched_primary_cannot_change_the_limits_through_orch; test_R2_H4_the_collector_status_shows_the_limits_once_for_many_projects |
| MED-1 | S35-R2-M1 | test_R2_M1_a_held_lock_is_waited_for_not_a_failed_launch_or_false_drift |
| MED-2 | S35-R2-M2 | test_R2_M2_a_crashed_runners_open_interval_gives_no_permanent_no_merge |
| MED-3 | S35-R2-M3 | test_R2_M3_a_launch_after_idle_minutes_within_the_window_is_checked |
| LOW-1 (+LOW-3) | S35-R2-L1 | test_R2_L1_exactly_ten_and_exactly_ninety_minutes_alert |
| LOW-4 | S35-R2-L4 | test_R2_L4_crash_leftover_temporary_files_are_swept_and_never_backed_up (+ lifetime_caps entries) |

**Limits (HIGH-4).** All spiral limits are `user_settings.UserSettings` fields in the account state folder's
`user-settings.json` (the S9/S10/S19b file): no_merge_warning_ms, run_stall_ms, review_round_limit,
usage_warning_percent, usage_stop_percent, usage_check_max_age_ms, scope_growth_percent, drift_window_ms,
drift_share_percent, drift_min_total_ms, each in a closed range (`user_settings.SPIRAL_RANGES`; warning below
stop). Out of range or invalid -> the whole file is invalid -> decided defaults + the shared warning. The
runner reads them from `--state-root` (`Runner(settings_root=...)`), the collector from its state root, every
pass and launch. `orch record settings` is refused; nothing in `.orch` holds limits. The collector status
summary shows the values in force once (first project check) and how many differ from the defaults;
the monitor caps the whole summary at 200 characters (client_runtime's limit).

**Usage (HIGH-1/2, MED-3, LOW-2).** `.orch/records/usage.json` holds one entry per provider (used_pct,
checked_ms, handoff_planned, resets_ms, unknown_ms). The runner records its readings for the session's
provider; a missing reading only sets unknown_ms; an older reading never replaces a newer one; a
`record project` snapshot's per-provider usage merges in newest-wins (its handoff_planned is always taken).
State: `stop` (known value >= usage_stop_percent, window not reset), `known`, `unknown` (none, window reset,
or no reset time and older than usage_check_max_age_ms). A stop with no reset time holds until a newer
reading (fail closed). `begin_session` asks `launch_block(dir, now, provider, limits, live)` after the
provider is known: stop -> refused for that provider only; unknown with two live launches on it -> refused;
otherwise allowed. A launch is `usage_checked` when the state was `known`. Findings are per provider.

**Durable sources (HIGH-3).** Children: the account ledger through the ledger owner (`ledger_reader`, the
pass deadline, a progress handler, LIMIT 16): pending bindings with last progress at or past the stall limit
-> run_stalled naming the run and its orchestration; active orchestrations with >= 2 terminal and 0 pending
bindings -> run_unclosed (no_close_record). Primary: a live launch plus the runner records' state.json
`updated` (and step) at or past the stall limit -> run_stalled subject `primary`. Merges: when project.json
names `release_branch`, its tip commit's committer time from hardened read-only git (`git_merge_ms`), and the
published last_merge_ms is ignored; an unreadable named branch -> merge_history_unreadable and the alarm
counts from the launch. Reviews: the review command's `verify` step writes `.orch/records/reviews.jsonl`
(review id, the primary's declared step, time, highest LOW/MED/HIGH/CRITICAL word in the two results'
evidence, never text); per step, rounds since the last merge (or until the step is merged) reaching
review_round_limit, or a non-falling nonzero severity -> review_spiral.

**Records (MED-1/2, LOW-4).** The lock is waited for in 10 ms steps up to 2 s (LockBusy after); the drift
pass waits at most 0.25 s within its share and otherwise skips its repair. Launch rows carry provider and
runner_pid; the check ignores open rows whose runner process is gone, and a runner that takes the runner
lock closes other runners' open rows at their last recorded state (`close_orphans`). Each writer sweeps
leftover `.spiral-*.tmp` files (at most 64 per pass); backups already skip `.tmp`. Usage provider entries
past 16 retire the oldest; review rows keep the newest 512 / 128 KiB.
