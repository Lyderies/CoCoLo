# fix/m11b assertions

No existing assertion was changed or removed.

- Added (M11-2, pin, no red step expected; existing behaviour): `tests/test_run_driver_retries.py::RecordDueBoundTests.test_M11_2_a_cancelled_runs_record_due_holds_the_exhausted_host_for_the_hold_only`.
- Added (M11-2, red on 70c06b20, green after): `RecordDueBoundTests.test_M11_2_a_held_run_whose_result_is_not_recorded_holds_the_exhausted_host_for_the_hold_only`.
- Added (M11-2, pin): `RecordDueBoundTests.test_M11_2_a_held_run_whose_result_is_recorded_does_not_hold_the_exhausted_host`.
- Harness, no assertion: `tests/test_host_slots.py::HostSlotHarness.start_project_host` waits for its own serve thread's host to be listed (not `len(hosts) > before`, which a concurrent replacement host could satisfy).
