# Changed existing assertions (local 0.8.106, D1655)

Same pattern as docs/requirements/105/assertions.md. No production assertion is weakened.

- test_runtime_release.test_current_runtime_is_recorded_for_the_current_version, test_s47d_claude VersionRecordTests,
  test_upd0888_older_install_bytecode VersionBumpTests: version `0.8.105` -> `0.8.106`; release suffix list `[-13:]` (13 entries) ->
  `[-14:]` with `0.8.106` appended; (s47d) current digest lookup `releases['0.8.105']` -> `releases['0.8.106']`.
  ADDED (not a change): previous 0.8.105 digest pinned `456061cf...` and asserted different from current.
- test_b4t_native_p69 (floor `0.8.105` -> `0.8.106`, assertions, comments, why_not_scenario) and test_b4t_takeover_store
  (`floor = '0.8.105'` -> `'0.8.106'`): the store floor is the current version.
- Added tests in test_p9b_attestation_followups.P9bAttestationTests:
  test_supersession_waits_for_an_in_flight_admission_and_resumes_when_idle and
  test_a_genuinely_changed_input_is_still_refused_while_supersession_waits (registered under P9b-3 in scripts/test-requirements.json).
- No existing P9b or admission-comparison assertion changed; G1 in the E2E harness stays strict (no code marked expected).

## Fix round 1 (D1657)
- No existing assertion changed. Added tests: test_account_billing_admission.test_D1657_maintenance_supersession_does_not_change_a_probe_in_flight;
  test_p9b_attestation_followups: test_the_open_comparison_runs_while_its_job_is_still_held,
  test_an_expired_or_cancelled_job_does_not_hold_supersession_back, test_sweep_does_not_guess_when_the_intake_hook_is_missing.
- test_a_genuinely_changed_input_is_still_refused_while_supersession_waits (added in this unit, never merged): strengthened, not weakened.
- Runtime digest of 0.8.106 refreshed in place (never installed): `391c59dd...` -> `d9cb54b5...`.

## Fix round 2 (D1657 round 2)
- No existing assertion changed or removed. Added: test_p9b_attestation_followups: test_deferral_is_bounded_and_publishing_past_the_cap_fails_the_held_admission_closed,
  test_deferral_window_resets_when_the_job_is_released, test_a_second_intake_on_the_same_ledger_is_refused_and_the_first_stays_consulted,
  test_jobs_held_is_safe_while_the_owner_thread_reserves_and_releases; test_account_original_open: test_D1657_a_real_open_holds_its_job_from_capture_to_comparison_and_supersession_waits,
  test_D1657_negative_control_without_the_deferral_the_real_open_is_refused_fail_closed.
- Runtime digest of 0.8.106 refreshed in place (never installed): `d9cb54b5...` -> `c27d78f8...`.
