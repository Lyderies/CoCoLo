# P6 goal integration — S36b + S36c

Authority: primary decision 577 and the P6 integration brief; merged base fd312b9b. Work stays uncommitted.

## Metadata and partial proofs

S36b sources already survived in tests/requirements/s36b.json (S36B-MED1/2 and LOW1..5) and s36a.json (GL-19.G1/GL-26.G1). The merged generated catalogue omitted them and GL-1 links. Regenerate from these authorities; register the G4 part IDs in s36a.json too, where the pending-test guard expects graduated GL tags.

GL-2/7/8/17/19/26/27 still have pending engine tests, so their core checks move to G4. GL-15/16/18 have no pending parts and retain whole tags. Remove only migrated core links from the old generated rows before regeneration: GEN-1 intentionally preserves prior hand registrations. No requirement gate or pending assertion fingerprint changes.

Each tag change in packages/codex-agents/tests/test_core_api_goal.py:

- `GL2OwnerOnlyStart.test_GL2_only_the_owner_starts_a_goal_and_nothing_runs_before_approval`: `GL-2` -> `GL-2.G4`.
- `GL2OwnerOnlyStart.test_GL2_owner_create_needs_no_confirm`: `GL-2` -> `GL-2.G4`.
- `GL7CeilingCap.test_GL7_a_ceiling_over_6_in_goal_update_is_refused`: `GL-7` -> `GL-7.G4`.
- `GL17Proposals.test_GL17_a_proposal_lands_in_proposals_jsonl`: `GL-17` -> `GL-17.G4`.
- `GL17Proposals.test_GL17_open_proposals_are_capped_at_100`: `GL-17` -> `GL-17.G4`.
- `GL17Proposals.test_GL17_open_proposals_are_capped_at_100`: `GL-19` -> `GL-19.G4`.
- `GL17Proposals.test_GL17_an_unknown_kind_or_a_named_model_is_invalid`: `GL-8` -> `GL-8.G4`.
- `GL17Proposals.test_GL17_an_unknown_kind_or_a_named_model_is_invalid`: `GL-17` -> `GL-17.G4`.
- `GL19Bounds.test_GL19_a_goal_with_3x_the_log_cap_still_reads_bounded`: `GL-19` -> `GL-19.G4`.
- `GL19Bounds.test_GL19_step_text_and_checks_are_clipped_on_read`: `GL-19` -> `GL-19.G4`.
- `GL26Import.test_GL26_import_asks_the_runner_for_a_draft_and_the_core_writes_no_goal_file`: `GL-26` -> `GL-26.G4`.
- `GL26Import.test_GL26_an_oversized_import_is_too_large`: `GL-26` -> `GL-26.G4`.
- `GL27PauseStop.test_GL27_pause_is_a_command_the_runner_acks`: `GL-27` -> `GL-27.G4`.
- `GL27PauseStop.test_GL27_stop_is_owner_only_and_needs_a_plain_reason`: `GL-27` -> `GL-27.G4`.
- `GL27PauseStop.test_GL27_a_goal_stop_record_is_served_by_history`: `GL-27` -> `GL-27.G4`.
- `GoalIntakeBoundaries.test_proposals_continue_after_runner_applies_more_than_three_caps`: `GL-17` -> `GL-17.G4`.
- `GoalIntakeBoundaries.test_proposals_continue_after_runner_applies_more_than_three_caps`: `GL-19` -> `GL-19.G4`.
- `GoalIntakeBoundaries.test_two_services_share_the_open_cap_and_ids`: `GL-17` -> `GL-17.G4`.
- `GoalIntakeBoundaries.test_two_services_share_the_open_cap_and_ids`: `GL-19` -> `GL-19.G4`.
- `GoalIntakeBoundaries.test_proposal_reserved_fields_and_nested_routes_are_refused_before_intent`: `GL-17` -> `GL-17.G4`.
- `GoalIntakeBoundaries.test_goal_directory_symlink_is_never_read_or_written`: `GL-17` -> `GL-17.G4`.
- `GoalIntakeBoundaries.test_damaged_proposals_refuse_and_log_damage_is_incomplete`: `GL-17` -> `GL-17.G4`.
- `GoalIntakeBoundaries.test_damaged_proposals_refuse_and_log_damage_is_incomplete`: `GL-19` -> `GL-19.G4`.
- `GoalIntakeBoundaries.test_confirm_is_bound_to_goal_method_and_body_and_consumed_once`: `GL-27` -> `GL-27.G4`.
- `GoalIntakeBoundaries.test_goal_intake_backup_restore_upgrade_preserves_bytes_and_ids`: `GL-17` -> `GL-17.G4`.
- `GoalIntakeBoundaries.test_goal_intake_backup_restore_upgrade_preserves_bytes_and_ids`: `GL-19` -> `GL-19.G4`.
- `GoalIntakeBoundaries.test_goal_intake_backup_restore_upgrade_preserves_bytes_and_ids`: `GL-26` -> `GL-26.G4`.
- `GoalReviewRound3.test_sanitized_proposal_body_keeps_its_byte_limit`: `GL-17` -> `GL-17.G4`.
- `GoalReviewRound3.test_non_scalar_kinds_are_plain_invalid_params`: `GL-17` -> `GL-17.G4`.
- `GoalReviewRound3.test_proposal_reviewer_probe_and_per_kind_allow_lists`: `GL-17` -> `GL-17.G4`.
- `GoalReviewRound3.test_proposal_text_is_bounded_quoted_untrusted_data`: `GL-17` -> `GL-17.G4`.
- `GoalReviewRound3.test_routing_keys_are_case_insensitive_at_every_depth`: `GL-8` -> `GL-8.G4`.
- `GoalReviewRound3.test_deep_requests_are_plain_invalid_params`: `GL-17` -> `GL-17.G4`.
- `GoalReviewRound3.test_proposal_rate_window_survives_runner_drain_and_reconnect`: `GL-17` -> `GL-17.G4`.
- `GoalReviewRound3.test_retention_open_failure_preserves_unavailable`: `GL-17` -> `GL-17.G4`.
- `GoalReviewRound3.test_list_summaries_are_one_line_bounded_and_counted`: `GL-19` -> `GL-19.G4`.

## Fixture / expectation change (decision 577)

`GoalIntakeBoundaries.test_goal_intake_backup_restore_upgrade_preserves_bytes_and_ids`:
old -> new: archive the hand-seeded goal files directly (spaced JSONL, no runner metadata) -> call `orch_goal.GoalStore(self.records / 'goal', self.clock).upgrade()` before proposal intake and the byte snapshot, producing canonical files through the runner writer. The expectation changes from preservation of hand-seeded bytes to preservation of runner-produced bytes. `self.assertEqual(data, (restored / 'records' / relative).read_bytes(), str(relative))` and the proposal ID non-reuse assertion remain exactly unchanged. No production runner code or other fixtures change.

## Validation

Baseline: the archive test failed at goal/units.jsonl (spaced vs compact bytes); metadata reported 37 missing/unknown links. The initial targeted unittest invocation also named a nonexistent regression class; that invocation error is not product evidence. The actual catalogue regression is root `GeneratorTests.test_record_proofs_do_not_pass_requirements_with_pending_engine_tests`.

Final: seven named modules, 137 tests (86 passed, 51 expected failures), 33.892 worker elapsed seconds / 33.869 job seconds; metadata_errors, budget_failures and over_budget all empty. All worker exits zero. GL-1/15/16/18 pass; the seven affected whole IDs remain unchecked, their G4 parts pass, and GL-19.G1/GL-26.G1 pass. Root GeneratorTests.test_record_proofs_do_not_pass_requirements_with_pending_engine_tests is green.

Round4: all 42 in-process cases pass in 2.569 s through the existing S36c R2 adapter, which blocks socket audit events. Six socket cases and the whole test_s32_runner_socket module are deferred to primary, along with the native core socket gate in s36c/PRIMARY.md; no socket tests were run here.

The archive test independently passed in 0.049 s after its baseline byte mismatch. Assertion ASTs match HEAD for all 46 goal tests. Ruff (CI pin 0.16.3) and git diff --check pass. Two consecutive catalogue generations are byte-identical, SHA-256 `199a100f4406856b3cd513ca83087eec234ad5f945ad24ee6ac51799d3a6c513`.

Durable per-worker evidence, all 37 baseline metadata errors, requirement outcomes, exact rerun commands and deferred case names are in [p6-goal-int-validation.json](p6-goal-int-validation.json). All tests have finished; no test run is in flight. Changes remain uncommitted as requested.
