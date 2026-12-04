# fix/m11-race assertions

No existing assertion was changed or removed.

- Added (M11-2): `tests/test_host_slots_2.py::DispatchSlotAdmissionTests.test_M11_2_an_exhausted_host_waits_for_the_cancelled_runs_result_to_be_recorded`.
- Added (harness, no requirement ID): `tests/test_host_slots_2.py::HostSlotHarnessListingTests.test_the_harness_lists_the_started_host_before_a_test_reads_it`.
- Harness, no assertion: `tests/test_host_slots.py::HostSlotHarness.start_project_host` now also waits until the
  started host is listed in `self.hosts` (the host publishes its hint inside its constructor).
- Fixture, no assertion: `tests/test_run_driver_retries.py::driver()` builds a bare RunDriver with "only the parts these
  steps touch". `exhausted()` now reads `_record_due`, so the fixture sets `value._record_due = {}` (empty: no released
  run awaits its record). This is the same pattern as the `_forgetting` and `_cleanup_retry` attributes beside it.
- Catalogue: `scripts/test-requirements.json` regenerated (`generate_test_metadata.py --catalogue`, twice,
  byte-identical). It adds the new check to M11-2.
