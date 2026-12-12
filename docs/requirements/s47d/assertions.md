# S47d: existing assertions changed (old -> new, with the reason)

Every change below follows from a requirement of this unit (S47D-1: no setting source; S47D-2: cc-plugin-verbs off;
S47D-4: both Claude pins widened after both checks passed on one identity) or from G1 (a launch change invalidates the
earlier evidence). No assertion was removed without its replacement named.

## S47D-1 / S47D-2 (launch)
- A1 `tests/test_bridge.py` `ClaudeBridgeTests.test_run_is_contained_and_a_late_rejection_stops_it_and_blocks_until_reset`.
  Old: `assertEqual("project", argv[argv.index("--setting-sources") + 1])`. New: `assertEqual("", ...)`.
  Reason: S47D-1 (the project source loaded the working folder's CLAUDE.md, S47c probe d).
- A2 `tests/test_claude_init_plugins.py` `DISABLED_NAMES` (read by `test_CI_1_every_name_COCOLO_disables_is_one_the_check_names`
  and the CI tests that loop over it). Old: agents-md, telemetry, plugin-authoring, easel. New: the same plus
  `cc-plugin-verbs`. Reason: S47D-2. The module docstring still describes the 2.1.323 capture as it was made.
- A3 `tests/test_s1_child_launch.py` module `CLAUDE_DISABLED_PLUGINS` (read by
  `RunnerPluginTests.test_P7_7_the_s1_property_refuses_a_claude_child_with_builtin_plugins_on` and the S-1 property).
  Old: the four names. New: the four plus `cc-plugin-verbs@builtin`. Reason: S47D-2 (the property now also requires
  verbs off in every Claude model child's settings: stricter).
- A4 `tests/test_s1_child_launch.py` `phase_b_violations` (the S-1 property over every built launch). Old: a Claude
  model child passed with exactly one `--setting-sources` value naming nothing or only `project`
  (`set(sources[0].split(',')) - {''} <= {'project'}`). New: the value must be exactly `''` (`sources != ['']` is a
  violation, message "user/project/local settings (plugins, instructions) not excluded"). Reason: S47D-1; stricter.
- A5 `tests/fixtures/s17c-read-only-transcripts.json`, Claude transcript (read by
  `test_s17c_installed_catalogue.ReadOnlyTranscriptTests.test_launch_argv_environment_control_bytes_and_records_match_round_one`).
  Old: argv `--setting-sources`, `project`; control `settings.json` enabledPlugins with four names. New: argv
  `--setting-sources`, `""`; enabledPlugins with the same four plus `"cc-plugin-verbs@builtin": false`. Nothing else
  in the transcript changed (2 lines). Reason: S47D-1, S47D-2.

## G1 / S47D-4 (`tests/test_s47c_clients.py`): the S47c Claude record stands for the launch it was made on
The Claude launch digest changed from `0c2cf31c...` (S47c) to `b8035935...` (S47d), so S47c's Claude record no longer
names the current launch, exactly as its G1 binding intends. The S47c Claude assertions are now judged against the
launch S47c checked (`S47C_CLAUDE_LAUNCH`, the S47c record's own digest, fixed in the test), and the current-launch
and shipped-pin assertions for Claude are made by `tests/test_s47d_claude.py` (`RecordedGateTests`). Codex assertions
are unchanged.
- A6a `GateRuleTests.setUpClass`. Old: `cls.digest = {p: current_launch_digest(p)}`. New:
  `recorded_launch_digest(p)` (Codex: current; Claude: `S47C_CLAUDE_LAUNCH`). The rule tests
  (`test_only_two_passes_on_one_identity_admit`, `test_a_failed_or_inconclusive_check_keeps_codex_and_excludes_claude_2_1_336`,
  `test_a_record_for_another_candidate_is_refused`, `test_each_check_records_its_resolved_private_executable`) then
  test the same rule on the record's own identity. Replacement for the current Claude launch:
  `test_s47d_claude.RecordedGateTests.test_the_newest_build_passed_both_checks_on_one_identity` and
  `test_a_failed_inconclusive_or_stale_check_keeps_the_pins_below_2_1_333`.
- A6b `GateRuleTests.test_a_stale_record_is_refused_once_the_launch_changes`, last line per provider. Old:
  `assertEqual(self.digest[provider], current_launch_digest(provider))` (the mocks are restored). New:
  `assertEqual(unmutated, current_launch_digest(provider))`, `unmutated` taken before the mutations: the same check
  (mocks restored) without asserting the Claude record is current. CORRECTED in fix round 1 (R2): as first written
  this weakened the test for Claude: each mutation was compared only with the S47c record's digest, which the current
  Claude launch already differs from, so a mutation that no longer changed the launch still passed (shown: a no-op
  mutation passed). The earlier text "the mutations still change both digests" was untrue for Claude. Now see A12.
- A6c `ShippedPinTests.test_both_pin_formats_follow_the_recorded_gate`. Old: both providers' shipped pins equal the
  S47c selection. New: Codex unchanged; Claude: the S47c record under its own launch selects `>=2.1.0,<2.1.333`.
  Replacement: `test_s47d_claude.RecordedGateTests.test_both_pin_formats_follow_the_recorded_gate`.
- A6d `ShippedPinTests.test_claude_2_1_336_is_not_admitted_until_its_checks_pass`. Old: the S47c record does not
  admit (current launch); 2.1.336 and 2.1.337 are outside (`version_reviewed` false, `OUTSIDE` message). New: the S47c
  record admits under neither launch; the S47d record admits on the current launch; 2.1.336 and 2.1.337 are inside
  (`version_reviewed` true). Reason: S47D-4 replaced the S47C-4 candidate ("2.1.336 or the newest released") and both
  its checks passed on one identity.
- A6e `ShippedPinTests.test_status_boundaries_and_equivalence_of_both_formats`. Old: Claude range `>=2.1.0,<2.1.333`
  and its status rows (2.1.332 TOP, 2.1.333-2.1.337 OUTSIDE). New: Codex rows only here. Replacement:
  `test_s47d_claude.RecordedGateTests.test_status_boundaries_follow_the_widened_range` (`>=2.1.0,<2.2.0`: 2.0.99,
  2.2.0, 3.0.0 OUTSIDE; 2.1.0 to 2.1.999 IN, quoting client_check's messages).
- A6f `LaunchIdentityTests.test_recorded_evidence_names_the_current_effective_launch`. Old: both records name the
  current launch. New: Codex unchanged; Claude: the S47c record names `S47C_CLAUDE_LAUNCH`, the current launch differs,
  and the S47d record names the current launch.
- A6g `RecordedLiveCheckTests.test_claude_pins_stop_below_the_first_build_with_cc_plugin_verbs`. Old: fallback range
  equals the shipped catalogue range; each excluded build is not reviewed by it; the record does not admit (current
  launch). New: the fallback range is what the S47c record selects under its own launch; each excluded check names
  `S47C_CLAUDE_LAUNCH`; the record does not admit under it. Replacement for the shipped range:
  `test_s47d_claude.RecordedGateTests.test_both_pin_formats_follow_the_recorded_gate`.
- A6h `RecordedLiveCheckTests.test_claude_newest_admitted_build_was_compared_and_its_live_check_recorded`. Old: 2.1.332
  status TOP; both checks name the current launch. New: 2.1.332 status IN (the range was widened); both checks name
  `S47C_CLAUDE_LAUNCH`. Its failed probe (d) assertion is unchanged; the rerun under the S47d launch is
  `test_s47d_claude.RecordedGateTests.test_the_working_folder_probe_passed_on_2_1_332_under_the_current_launch`.

## S47D-4 (shipped pin)
- A7 `tests/test_routing.py` `test_policy_validates_admission_settings`, Claude admission settings. Old:
  `client_versions {"minimum": "2.1.0", "maximum_exclusive": "2.1.333"}`. New: `"maximum_exclusive": "2.2.0"`
  (max_admissions_per_window 40 unchanged). Reason: S47D-4 widened both Claude pins after both checks passed.

## S47D-F1 (managed instructions) - no existing assertion changed
- Fixtures only (no assertion): `tests/test_bridge.py` `BridgeTestCase.setUp` and `tests/crash_host_fixture.py` also
  point `MANAGED_INSTRUCTION_PATHS` at the test's own temp folder, as they already do for `MANAGED_SETTINGS_PATHS`,
  so the host's real `/Library/Application Support/ClaudeCode` never decides those tests.

## S47D-F2 (rebase onto batch/0888 d6049246; version 0.8.89)
- A8 `tests/test_upd0888_older_install_bytecode.py` `VersionBumpTests.test_this_build_is_a_new_version_and_the_published_0887_record_is_unchanged`.
  Old: `assertEqual('0.8.88', version)`. New: `assertEqual('0.8.89', version)`. Reason: 0.8.88 is installed (D1143), so
  this runtime change ships as 0.8.89 (F2). Its 0.8.87-unchanged and digest-matches-current assertions are unchanged;
  the 0.8.88-unchanged replacement is `test_s47d_claude.VersionRecordTests`.
- A9 `tests/test_b4t_takeover_store.py` `FloorTests.test_a_store_written_by_this_build_refuses_..._0886_and_0887`
  renamed `..._0886_0887_and_0888`. Old: floor `(1, '0.8.88')`, refused list ends at 0.8.87. New: floor `(1, '0.8.89')`,
  0.8.88 added to the refused list. Reason: the takeover floor is this build's PACKAGE_VERSION (decision 370), moved
  by the 0.8.89 bump exactly as in the 0.8.88 bump (be1399f2).
- A10 `tests/test_b4t_native_p69.py` `RealP69LaunchCopyTests`: floor `'0.8.88'` -> `'0.8.89'` (assertEqual and
  check_floor), docstring/why text 0.8.88 -> 0.8.89. Same reason as A9.
- A11 `packages/claude-agents/tests/test_previous_release_catalogue.py` `test_the_shipped_catalogue_is_accepted` and
  `test_cl1_a_catalogue_up_to_2_mib_is_accepted`: 48 -> 49 records. Reason: the 0.8.88 Claude bundle (source d6049246,
  compiled from `git archive d6049246`: bundle_sha256 eb34209d..., the same as 0.8.41-0.8.87) is recorded so 0.8.88
  projects can upgrade (test_previous_release_recorded requires it once 0.8.89 is in runtime-releases.json).

## Fix round 1 (R1-R3)
- A12 (R2) `tests/test_s47c_clients.py` `GateRuleTests.test_a_stale_record_is_refused_once_the_launch_changes`, inside
  the mutation loop. Old: only `assertNotEqual(GATES[provider]['comparison']['launch_digest'], changed)` and
  `assertFalse(admitted(...))`. New: also `assertNotEqual(unmutated, changed)` first (every mutation changes the
  CURRENT launch digest, Codex and Claude); tagged `S47D-R2`. Stricter. Red shown with a temporary no-op Claude
  mutation (passed before, failed after; removed).
- A13 (R1) `tests/test_s47d_claude.py` helper `passed_on`. Old: `passed_on(check, build, digest)` accepted a check
  without a `probes` key, so `admitted()` admitted a live record with its probes deleted. New:
  `passed_on(check, build, digest, *, live)`: a live record must carry exactly `{a..e: passed}`; only a comparison
  record may omit probes (any it carries must all have passed); `admitted()` passes `live=False` for `comparison`,
  `live=True` for `live`. Callers in `test_the_working_folder_probe_passed_on_2_1_332_under_the_current_launch`:
  `baseline` -> `live=False`, `baseline_live` -> `live=True` (both still assertTrue). Stricter.
- A14 (R1) `RecordedGateTests.test_a_failed_inconclusive_or_stale_check_keeps_the_pins_below_2_1_333`: one assertion
  added (`selected(...)` stays `<2.1.333` for an inconclusive probe d). Stricter; nothing removed.
- A15 (R3) `tests/fixtures/s17c-read-only-transcripts.json`, Claude transcript control `settings.json` (read by
  `test_s17c_installed_catalogue.ReadOnlyTranscriptTests.test_launch_argv_environment_control_bytes_and_records_match_round_one`).
  Old: ends `"cc-plugin-verbs@builtin": false}}`. New: `... false}, "autoMemoryEnabled": false}` (1 line). Reason:
  S47D-R3 (auto-memory off in every Claude child's settings).
- A16 (R3, G1) `tests/fixtures/s47d/claude-gates.json`: every `launch_digest` `b8035935...` -> `75fe7e9b...` (the R3
  launch), after the comparison and live probes a-e were rerun on both builds under it (EVIDENCE.md R3); the
  baseline_live reason notes the auto-memory plant. No assertion in the tests changed for it.
- A17 (R3) `packages/codex-agents/runtime-releases.json` `0.8.89`: `5f3281fb...` -> `ab952077...` (the runtime changed;
  0.8.89 is not installed anywhere; read by `test_s47d_claude.VersionRecordTests`).

## S47D-R4 (primary decision: init check for memory sources)
- A18 `tests/test_billing_probe_worker.py` `init_cases` (read by `test_CI_3_each_init_violation_is_the_probe_reason`,
  which asserts `PROBE_INIT_REASONS == set(cases)`). Old: 8 reasons. New: + `'init_memory_present':
  frame_2_1_323(memory_paths={'auto': '/x'})`. Reason: the contract names a new init reason; every one is driven.
- A19 `tests/test_bridge.py` `test_CI_3_each_init_reason_reaches_the_reply_and_survives_a_replay` cases (asserts
  `PROBE_INIT_REASONS == set(cases)`). Old: 8 reasons. New: + `"init_memory_present": frame_2_1_323(memory_paths=
  {"auto": "/x"})`. Same reason.
- A20 `packages/codex-agents/runtime-releases.json` `0.8.89`: `ab952077...` -> `4369a3e2...` (runtime changed again;
  0.8.89 not installed). No other assertion changed; the launch digest is unchanged (`75fe7e9b...`).

## Fix round 2 (K1-K4)
- A21 (K3) `RemainingSourceTests.test_no_caller_variable_moves_or_reopens_a_claude_source`: every old assertion kept;
  added: for all six Claude model launch paths, the child environment each product path builds from the hostile
  caller carries none of the R3 variables except CLAUDE_CONFIG_DIR, and the client's auto-memory switch
  (`client_auto_memory_on`) is off with that path's settings; four checks of the switch model. Tag `S47D-K3` added.
  Stricter. Red: gate path (10 variables passed through); red again with the R3 setting reverted (all six paths).
- A22 (K3/K1) `RemainingSourceTests.test_the_remaining_managed_policy_channel_is_stated_where_it_is_relied_on`: every
  old assertion kept; added: a memory-reporting init stops the bridge run (`memory_present`) and the runner session
  (`init_memory_present`), four visible-control changes stop the bridge run with their own reasons, and the code
  comment and security-model.md no longer claim the init checks everywhere and name the bridge run, billing probe,
  runner session, in-image container command and S26. Tags `S47D-K3`, `S47D-K1` added. Stricter. Red: the old
  wording; red again with the memory detector reverted.
- A23 `packages/codex-agents/runtime-releases.json` `0.8.89`: `4369a3e2...` -> `7235c79c...` (runtime changed; 0.8.89
  not installed). The launch digest is unchanged (`test_s47c_clients` green).
- No other existing assertion changed. The R4 detector cases in `InitMemoryTests` (memory_stores, auto_memory, ...) all
  still stop the child.

## Acceptance corrections (A1, A2; review 040-s47d-r2-confirm-run-20261206-175844)
- A24 `packages/codex-agents/runtime-releases.json` `0.8.89`: `7235c79c...` -> `1d745d6d...` (runtime changed:
  `adapters/claude_runner.py`; 0.8.89 not installed). Read by `test_s47d_claude.VersionRecordTests`.
- No existing test assertion changed or removed. New: `RunnerManagedSourceTests` (2, S47D-A1),
  `RemotePolicyResidualTests` (1, S47D-A2).
