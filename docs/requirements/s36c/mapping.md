# G0 core graduation

26 existing methods; only decorators/import/docstring changed. Assertions unchanged.

- GL-15: `tests.test_core_api_goal.GL15Reads.test_GL15_get_steps_step_equal_the_record_files_field_for_field` (red → green).
- GL-15: `tests.test_core_api_goal.GL15Reads.test_GL15_goal_get_reports_progress_and_slots` (red → green).
- GL-15: `tests.test_core_api_goal.GL15Reads.test_GL15_list_is_active_plus_last_5_plus_summaries` (red → green).
- GL-15: `tests.test_core_api_goal.GL15Reads.test_GL15_log_pages_are_bounded` (red → green).
- GL-15: `tests.test_core_api_goal.GL15Reads.test_GL15_unit_routes_are_neutral_under_extra` (red → green).
- GL-16: `tests.test_core_api_goal.GL16Scopes.test_GL16_agent_scope_reads_and_context_push_only` (red → green).
- GL-16: `tests.test_core_api_goal.GL16Scopes.test_GL16_confirm_scope_pauses_and_resumes_through_a_confirm` (red → green).
- GL-16: `tests.test_core_api_goal.GL16Scopes.test_GL16_goal_actions_are_never_run_by_the_core_itself` (red → green).
- GL-16: `tests.test_core_api_goal.GL16Scopes.test_GL16_orchestrator_scope_may_propose_and_nothing_that_changes_the_goal` (red → green).
- GL-16: `tests.test_core_api_goal.GL16Scopes.test_GL16_owner_scope_runs_the_owner_methods_behind_a_confirm` (red → green).
- GL-16: `tests.test_core_api_goal.GL16Scopes.test_GL16_read_scope_reads_only` (red → green).
- GL-17: `tests.test_core_api_goal.GL17Proposals.test_GL17_a_proposal_lands_in_proposals_jsonl` (red → green).
- GL-8, GL-17: `tests.test_core_api_goal.GL17Proposals.test_GL17_an_unknown_kind_or_a_named_model_is_invalid` (red → green).
- GL-17, GL-19: `tests.test_core_api_goal.GL17Proposals.test_GL17_open_proposals_are_capped_at_100` (red → green).
- GL-18: `tests.test_core_api_goal.GL18Events.test_GL18_each_new_kind_carries_only_its_allow_listed_fields` (red → green).
- GL-18: `tests.test_core_api_goal.GL18Events.test_GL18_the_new_kinds_are_published_in_the_event_kinds` (red → green).
- GL-19: `tests.test_core_api_goal.GL19Bounds.test_GL19_a_goal_with_3x_the_log_cap_still_reads_bounded` (red → green).
- GL-19: `tests.test_core_api_goal.GL19Bounds.test_GL19_step_text_and_checks_are_clipped_on_read` (red → green).
- GL-26: `tests.test_core_api_goal.GL26Import.test_GL26_an_oversized_import_is_too_large` (red → green).
- GL-26: `tests.test_core_api_goal.GL26Import.test_GL26_import_asks_the_runner_for_a_draft_and_the_core_writes_no_goal_file` (red → green).
- GL-27: `tests.test_core_api_goal.GL27PauseStop.test_GL27_a_goal_stop_record_is_served_by_history` (red → green).
- GL-27: `tests.test_core_api_goal.GL27PauseStop.test_GL27_pause_is_a_command_the_runner_acks` (red → green).
- GL-27: `tests.test_core_api_goal.GL27PauseStop.test_GL27_stop_is_owner_only_and_needs_a_plain_reason` (red → green).
- GL-2: `tests.test_core_api_goal.GL2OwnerOnlyStart.test_GL2_only_the_owner_starts_a_goal_and_nothing_runs_before_approval` (red → green).
- GL-2: `tests.test_core_api_goal.GL2OwnerOnlyStart.test_GL2_owner_create_needs_no_confirm` (red → green).
- GL-7: `tests.test_core_api_goal.GL7CeilingCap.test_GL7_a_ceiling_over_6_in_goal_update_is_refused` (red → green).
