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
