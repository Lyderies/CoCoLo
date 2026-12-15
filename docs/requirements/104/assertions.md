# Changed existing assertions (local 0.8.104)

Same pattern as docs/requirements/099/assertions.md "Local 0.8.103". No production assertion is weakened.

- test_runtime_release.test_current_runtime_is_recorded_for_the_current_version, test_s47d_claude VersionRecordTests,
  test_upd0888_older_install_bytecode VersionBumpTests: version `0.8.103` -> `0.8.104`; release suffix list of 11 (`[-11:]`) ->
  12 (`[-12:]`) with `0.8.104` appended; (s47d) current digest lookup `releases['0.8.103']` -> `releases['0.8.104']`.
  Reason: new local package. ADDED (not a change): previous 0.8.103 digest pinned `b457e602...` and asserted different from current.
- test_b4t_native_p69 (floor `0.8.103` -> `0.8.104`, three assertions and two comments) and test_b4t_takeover_store (`floor = '0.8.103'`
  -> `'0.8.104'`): the store floor is the current version. All older-version refusal expectations unchanged.
- golive_spawn_inventory.json: installed_helpers.py `module_ast_sha256` `4aeb41bc...` -> `c23baeed...` (module source changed: new
  history table, current cli.py digest).
- Added test test_golive_helpers.AcceptanceProvenanceTests.test_helper_digest_history_keeps_the_recorded_0896_cli_digest.

## D1619: two B4t-0871 tests skipped (owner decision 2026-12-13)

Owner D1619: "Treat 0.4.0 as a fresh release. Defer earlier-version upgrades, interrupted upgrade recovery and the real-records
upgrade rehearsal to 0.5.0."

- tests.test_b4t_native_p69 RealP69LaunchCopyTests.test_B4t_0871_idle_real_P69_service_is_taken_over_without_a_signal_and_the_floor_rises
  and test_B4t_0871_after_adoption_released_P69_cannot_reopen_the_store: old = active and failing (phase `authorized`, expected
  `account_done`, already red on a97a1cc27); new = `@unittest.skip('D1619: ...')`. No assertion changed, deleted or weakened; red
  evidence kept in the file. Reason: taking over the earlier installed 0.8.69 service is deferred to 0.5.0.
- test_B4t_0871_busy_service_that_cannot_be_proven_refuses_write_free_with_the_busy_wording stays active and passing.

## S47E-1 S47C-2 0.177.3: S47e gate record follows the 0.8.93 range (2026-12-13)

Precedent: 0.8.93 replaced the s47c codex gate entries (0.174.0 -> 0.177.1). Same here for `codex-gates.json` (0.174.0 -> 0.177.3).
- `test_s47e_codex_instructions` helper `admitted` and `RecordedGateTests.passing`: comparison/live build `0.174.0` -> `0.177.3`
  (sha256 via new `GATE_BUILDS`, = `BUILDS` plus 0.177.3 `cc838918...`; `BUILDS` unchanged because the before/after instruction-record tests
  still cover 0.174.0 and 0.169.0). Reason: the record is on 0.177.3.
- `test_both_builds_passed_the_s47c_checks_under_the_current_launch`, `test_a_failed_or_stale_check_does_not_keep_the_widened_range`:
  widened range `>=0.164.0,<0.175.0` -> `>=0.164.0,<0.178.0`. Reason: policy since 0.8.93.
- Same test, probe d failed case: fallback `>=0.164.0,<0.170.0` -> `>=0.164.0,<0.175.0` (the previous published range).
- `test_both_pin_formats_follow_the_recorded_gate` boundary rows: 0.175.0 False -> True; added 0.177.3 True, 0.177.9 True, 0.178.0 False.
  Rows 0.163.9 F, 0.164.0/0.169.0/0.174.0/0.174.9 T unchanged.
- Bridge-comment needle test unchanged (launch digest f8575679 unchanged). No assertion removed.
- `test_s47c_clients.ShippedPinTests.test_both_pin_formats_follow_the_recorded_gate`: s47c record under its own launch selects
  `>=0.164.0,<0.175.0` -> `>=0.164.0,<0.178.0`. Reason: the s47c record itself was widened to 0.177.1 in 0.8.93 (this line was stale
  and only reached after the s47e half of the test passes).
