# S35 / S34b contracts and evidence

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
