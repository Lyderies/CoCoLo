"""Which of WizardTerminalTests' tests each test_setup_wizard_direct*.py module drives in-process (0.8.75, decision 490).

test_setup_wizard_direct.py ran every inherited test in one module (220 s). It is now split by test into the home module
(whatever no part below lists, so a new WizardTerminalTests test lands there) and the parts named here. Each module
subclasses WizardTerminalTests unchanged and `restrict` removes the tests that are another module's, so every test body
runs exactly once, with the same driver and the same assertions.
"""

PARTS = {
    "b": (
        "test_a_stale_rule_left_unchanged_keeps_its_undo_instruction",
        "test_cannot_open_without_a_home_match_offers_no_guess",
        "test_declining_the_move_registers_nothing",
        "test_no_move_no_records_sentence",
    ),
    "c": (
        "test_C6_any_other_reason_still_fails_at_once",
        "test_a_modified_orchestrator_is_never_run",
        "test_summary_defaults_to_the_home_folder",
    ),
    "d": (
        "test_a_collector_that_did_not_start_after_registration_is_not_called_an_unfinished_registration",
        "test_another_folder_asks_for_a_path",
        "test_old_records_are_shown_and_moved_only_when_approved",
        "test_path_starting_with_a_dash_is_resolved",
    ),
    "e": (
        "test_H1a_6c_setup_waits_for_a_collector_whose_ledger_is_busy",
        "test_a_failed_path_helper_stages_and_commits_nothing",
        "test_a_failure_after_the_upgrade_is_never_described_as_records_left_unchanged",
    ),
    "f": (
        "test_an_unsupported_codex_home_is_explained_with_its_fix",
        "test_an_untrusted_python_is_explained_and_nothing_is_written",
        "test_going_back_does_not_leak_the_last_attempts_choices_into_the_next",
    ),
    "g": (
        "test_a_failed_attestation_offers_try_again_and_succeeds_on_retry",
        "test_an_upgrade_that_failed_before_changing_anything_says_so",
        "test_an_upgrade_whose_outcome_cannot_be_read_tells_the_owner_to_keep_everything",
    ),
    "h": (
        "test_projects_set_up_before_are_offered_in_a_list",
        "test_started_from_the_orchestrator_it_suggests_no_project_and_refuses_itself",
        "test_the_wizard_only_ends_on_quit_after_failures",
    ),
    "i": (
        "test_summary_says_not_committed_and_lists_what_is_left",
        "test_the_commit_never_runs_project_hooks",
    ),
    "j": (
        "test_question_mark_shows_what_ran_in_the_step",
        "test_the_one_time_move_of_the_records_is_explained",
        "test_verify_retry_back_and_the_summary_return_to_the_menu",
    ),
    "k": (
        "test_a_project_codex_session_is_not_warned_about",
        "test_declining_the_upgrade_changes_nothing",
        "test_summary_inside_a_git_working_tree_asks_first",
    ),
    "l": (
        "test_home_markers_in_the_project_path_are_expanded",
        "test_the_hooks_are_offered_for_trust_only_after_the_runtime_check",
    ),
    "m": (
        "test_replace_a_lost_owner_key_is_offered_and_can_be_backed_out_of",
        "test_verify_reports_the_codex_commands_rule_without_writing_it",
    ),
}


def restrict(cls, part=None):
    """Keep in `cls` only the tests of `part` (None: the home module's, every test no part lists)."""
    listed = {name for names in PARTS.values() for name in names}
    mine = set(PARTS[part]) if part else set()
    for name in dir(cls):
        if not name.startswith("test"):
            continue
        if (name in listed and name not in mine) or (part is not None and name not in mine):
            setattr(cls, name, None)  # not callable: the loader leaves it out
    return cls
