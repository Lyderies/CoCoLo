# Changed existing assertions (local 0.8.105, D1653 GL-CON-11)

Same pattern as docs/requirements/104/assertions.md. No production assertion is weakened.

- test_runtime_release.test_current_runtime_is_recorded_for_the_current_version, test_s47d_claude VersionRecordTests,
  test_upd0888_older_install_bytecode VersionBumpTests: version `0.8.104` -> `0.8.105`; release suffix list `[-12:]` (12 entries) ->
  `[-13:]` with `0.8.105` appended; (s47d) current digest lookup `releases['0.8.104']` -> `releases['0.8.105']`.
  ADDED (not a change): previous 0.8.104 digest pinned `ea6968e3...` and asserted different from current.
- test_b4t_native_p69 (floor `0.8.104` -> `0.8.105`, assertions, comments, why_not_scenario) and test_b4t_takeover_store
  (`floor = '0.8.104'` -> `'0.8.105'`): the store floor is the current version.
- Added test test_golive_logins.LoginConfidentialityTests.test_start_check_accepts_the_expected_mounts_in_any_order_and_refuses_every_other_set
  (reversed pair accepted; extra, missing, empty, duplicate, duplicate-extra, RW flipped, moved destination, changed source refused).
- No existing mount-check assertion changed (test_golive_logins hostile-login-mount refusal unchanged).
