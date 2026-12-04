# F4-ONE assertions changed (engine repo)

Round 0 (d20ed6bd): none; one test added.

Review round 1 (decisions 607, 834: no trusted control-project record = UNKNOWN = refused; a real engine has none today).
Every change below has the same reason: decision 607 (fail-closed until a trusted control-project source exists), applied by 834.

tests/test_engine_session.py
- test_session_open_reports_an_authoritative_control_project_flag
  - case (None, "/p/control", False) -> (None, "/p/control", None): no adapter now answers null (unknown), not false.
  - case (Adapter(None), "/p/control", False) -> (Adapter(None), "/p/control", None): an unreadable report answers null.
  - `assertIs(False, got[2]["error"]["data"]["control_project"])` -> `assertIs(expected_refused, ...)` with expected_refused
    False for the readable adapter cases and None for the no-adapter / unreadable cases (the refusal carries the same answer).
- test_update_run_is_refused_by_the_engine_for_the_control_project_and_an_unreadable_control_read
  - case (None, "/p/other", False) -> (None, "/p/other", True): without a record the engine refuses update.run.
- test_a_set_up_over_the_protocol_authorises_apply_only_by_this_previews_answer_and_the_engine_survives_runs (real engine)
  - REMOVED: update.run (id 11) asks its own preview once (`len(previews) == 1`), the id carries the plan digest
    (`count(":") == 2`), status "done", `apply_count() > before`; and the SIGTERM-cancelled update.run (id 12) is "stopped".
    The real engine now refuses update.run before any question. REPLACED in the same test by: update.run asks nothing
    (`questions == []`), ("failed", "none"), the summary names `./setup.sh --update`, apply_count unchanged. The cancelled
    set-up (id 14) in the same process stays. Still covered elsewhere: an update applies only on its own preview answer
    and the digest-carrying id -> the set-up part of this same test (ids 10, same JsonTerminal/question path) and the
    ./setup.sh --update pty tests (test_setup_w13_starts.test_an_update_adds_at_most_one_python_start, test_setup_sh
    update cases); update.run pausing/verifying around the wizard in the engine -> the three unit tests below, now given a
    known record. ONE-9c's why_not_scenario text says "a refused update" instead of "a cancelled update".
- Fixture only (no assertion changed): test_an_update_pauses_the_session_first_and_verifies_it_after_even_when_stopped,
  test_an_update_verifies_the_session_after_terminal_loss_and_construction_failure and
  test_an_update_whose_session_cannot_be_paused_does_not_start now pass
  `reviewed=KnownControlRecord()` (a trusted record naming another folder), so their update.run may start as before.

Added: test_update_run_without_a_trusted_control_record_is_refused_with_the_setup_update_command,
test_setup_run_on_an_installed_project_meets_the_same_control_refusal_before_the_installer.
