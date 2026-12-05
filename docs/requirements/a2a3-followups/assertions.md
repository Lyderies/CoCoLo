# Assertion changes (A2/A3 follow-ups)

One existing assertion's data changed; nothing was removed or weakened.

## C1 (A2M2-1): tests/fixtures/s17c-read-only-transcripts.json, codex transcript `environment`
Pinned by codex:tests.test_s17c_installed_catalogue.ReadOnlyTranscriptTests
.test_launch_argv_environment_control_bytes_and_records_match_round_one (exact equality of the whole transcript).
- old: codex bridge child environment == {HOME, LANG, LOGNAME, PATH, TMPDIR, USER, xcrun_nocache}
- new: the same seven keys with the same values, plus `"COCOLO_CHILD_SESSION": "1"`
- why: A2M2-1 requires every non-primary Codex model child to carry the child marker so the protected runtime copy
  can refuse the primary-host commands to it. The comparison stays exact (one added, pinned key); the Claude
  transcript and every other codex field (argv, stdin, files, records) are unchanged byte-for-byte.

## Not changed (checked)
- tests/test_host_commands.py:478-479 (every PRIMARY_HOST_COMMANDS entry allowed by the rule): kept; the fix is a
  caller check in the CLI, not a rule change.
- tests/test_test_receipt.py:693-697 (a tampered receipt is retested and a fresh receipt issued): kept; the tampered
  bytes are now kept aside and reported instead of overwritten.
- tests/test_s1_child_launch.py existing-contract test (claude bridge/billing and codex observation environments
  unchanged): kept; those paths are not marked.
- tests/test_audit_a3_records.py:215/:235/:265 future NOW+1/NOW+9 readings: within the 60 s skew, or write_project
  called without `now_ms` (legacy merge), so unchanged.

## Fix round r1 (A3X3-1 clock and stop rule, A2M2-1 observation path)
- No existing assertion changed or removed. New tests only: test_a2a3_followups
  `test_a_future_stop_entry_stops_even_when_its_reset_has_passed`,
  `test_the_runner_record_command_refuses_a_future_snapshot_by_the_real_clock`,
  `test_the_observation_path_builds_only_the_fixed_read_only_listener`. The existing
  `test_a_future_entry_is_unknown_or_stop_whatever_its_reset` (reset None / future) and the observation acceptance in
  `test_every_codex_child_that_is_not_the_primary_carries_the_marker` (fixed listener, environment unchanged) pass
  unchanged.

## Part B fix (kept-receipts no-replace move, EXDEV)
- No existing assertion changed or removed. New tests: `test_a_file_created_in_the_destination_during_the_move_is_never_overwritten`,
  `test_a_destination_on_another_disk_stops_plainly_and_moves_nothing`.
