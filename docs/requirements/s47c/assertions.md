# S47c changed assertions and fixtures (old -> new, with the requirement that permits each)

1. `tests/test_bridge.py::CodexBridgeTests.test_children_load_no_execpolicy_rules` (S47C-1: add `--ephemeral` to the
   runtime-required options)
   old: `assertEqual(("--ignore-user-config", "--ignore-rules"), bridge.CODEX_REQUIRED_EXEC_OPTIONS)`
   new: `assertEqual(("--ignore-user-config", "--ignore-rules", "--ephemeral"), bridge.CODEX_REQUIRED_EXEC_OPTIONS)`
   The refusal sub-cases of that test are unchanged (a help listing only `--ignore-user-config --json`, and empty help,
   are still refused before launch). New refusals for a help lacking `--ephemeral` (or either other option) are in
   `test_s47c_clients.RuntimeRefusalTests`.
2. `tests/test_claude_init_plugins.py::InitCheckTests.test_CI_2_an_older_client_without_those_keys_still_passes`
   (S47C-6: a missing permissionMode fails closed) renamed
   `test_CI_2_S47C_6_a_client_without_permission_mode_stops_the_child`
   old: frame without permissionMode -> `assertNotIn("permissionMode", frame)`; `assertIsNone(self.check(frame))`
   new: the same frame (from `init_frame`, permissionMode deleted) -> `assertNotIn("additional_directories", frame)`;
   `assertEqual("permission_mode_mismatch", self.check(frame))`. That frame stops at the permission mode before
   `additional_directories` is examined, so this test does NOT show that a missing `additional_directories` is accepted
   (verifier finding, fix round 1 L3). That is shown by the new test
   `test_s47c_clients.InitFieldsFailClosedTests.test_a_missing_additional_directories_is_still_accepted` (permission mode
   and plugins reported, no `additional_directories` -> `None`; a non-empty list -> `additional_directories_present`);
   shown red under a temporary mutation that refused a missing list, green on the real code.
3. `tests/test_routing.py::ProviderRoutingTests.test_policy_validates_admission_settings` (S47C-4/5 fallback: both
   Claude pins exclude 2.1.336)
   old: claude `{"minimum": "2.1.0", "maximum_exclusive": "2.2.0"}`
   new: claude `{"minimum": "2.1.0", "maximum_exclusive": "2.1.336"}` (Codex expectation unchanged)

Fixtures (no assertion text changed; S47C-6 makes an init frame without permissionMode stop the child, so the shared
fakes now report the mode CoCoLo sets, as every real client since 2.1.323 does):
4. `tests/test_bridge.py::init_frame` default gains `"permissionMode": "dontAsk"` (used by every Claude bridge,
   billing-probe and client-check fake, incl. `PROBE_INIT`).
5. `tests/test_s33g_check_client.py` inline init frame of the production-probe fake gains `'permissionMode': 'dontAsk'`.
6. `tests/fixtures/s33g-healthy-stream.json` init frame gains `"permissionMode": "dontAsk"`.

Fix round 1 (FIX-R1 M1/M2, test-side gate rule, stricter only):
7. `tests/test_s47c_clients.py::GateRuleTests.test_only_two_passes_on_one_identity_admit`
   old: both records changed to the same wrong value -> `assertEqual(value is not None, admitted(gate), key)` (a matching
   wrong version '0.0.1', sha256 'f'*64 or launch digest 'e'*64 was ADMITTED)
   new: `assertFalse(self.admitted(provider, gate), key)` (refused: `admitted(provider, gate, launch_digest)` now
   requires the required candidate's version and sha256 from `CANDIDATES`, the CURRENT launch digest, and a resolved
   private executable path on both records). The other assertions of the test are unchanged; `admitted`/`selected` gain
   the provider and the current launch digest as arguments (call sites only). New red-first tests:
   `test_a_record_for_another_candidate_is_refused`, `test_a_stale_record_is_refused_once_the_launch_changes`,
   `test_each_check_records_its_resolved_private_executable`.
8. Fixture `tests/fixtures/s47c/client-gates.json`: every check (baseline, comparison, live) gains `executable_path`
   (M2; null for the live checks that did not run). No result, version, sha256 or digest changed.

Live checks (LIVE-CHECKS.md; S47C-3 widening after S47C-1 and S47C-2 passed on one identity; S47C-8 derived values):
9. `tests/test_s47c_clients.py::ShippedPinTests.test_status_boundaries_and_equivalence_of_both_formats`
   old: `assertEqual('>=0.164.0,<0.170.0', catalogue_range('codex'))`; rows 0.169.0/0.169.7 TOP, 0.170.0/0.174.0/0.174.3
   OUTSIDE
   new: `assertEqual('>=0.164.0,<0.175.0', ...)`; 0.169.0/0.169.7/0.170.0 IN (new row 0.173.9 IN), 0.174.0/0.174.3 TOP,
   0.175.0 and 1.0.0 still OUTSIDE (S47C-8: "0.169.x top -> reviewed, 0.174.x outside -> top, 0.175.0 outside").
10. `tests/test_s47c_clients.py::LaunchIdentityTests.test_bridge_comments_state_what_stands_behind_each_build`
   old needle: 'up to, but not including, 0.170.0'; new: 'up to, but not including, 0.175.0' (stricter otherwise: adds
   'checked live', the 0.169.0 sha256, '2.1.335' and its sha256).
11. `tests/test_routing.py::ProviderRoutingTests.test_policy_validates_admission_settings`
   old: codex `{"minimum": "0.164.0", "maximum_exclusive": "0.170.0"}`; mutation `versions(minimum="0.170.0")` must raise
   "ascending semantic version range"
   new: codex `{"minimum": "0.164.0", "maximum_exclusive": "0.175.0"}`; mutation `versions(minimum="0.175.0")` (the same
   case: a minimum equal to the shipped upper bound; 0.170.0 is now a valid minimum below it).
12. `tests/test_s17c_installed_catalogue.py::...test_low4_admission_range_comes_from_catalogue`
   old: `{'minimum': '0.164.0', 'maximum_exclusive': '0.170.0'}`; new: `{... 'maximum_exclusive': '0.175.0'}` (the
   catalogue still wins over the policy mirror's 99.0.0..100.0.0).
13. `tests/test_providers.py::...test_client_version_must_be_inside_the_reviewed_range` (Codex rows)
   old: ("codex-cli 0.170.0", False) "the upper boundary is outside"
   new: ("codex-cli 0.170.0", True) inside the widened range; added ("codex-cli 0.174.0", True), ("codex-cli 0.174.99",
   True), ("codex-cli 0.175.0", False) "the upper boundary is outside". Other rows unchanged.
14. Fixture `tests/fixtures/s47c/client-gates.json`: codex `live` now `passed` with the 0.174.0 identity and per-probe
   results; new `codex.baseline_live` (0.169.0, passed); claude `live` (2.1.336) reason updated (still `not_run`); new
   `claude.in_range` (2.1.335: comparison and live `failed`). New tests: `RecordedLiveCheckTests` (3).

Claude narrowing below 2.1.333 (primary decision: S47C-4 failure rule + owner 1128 A; S47C-8 derived values):
15. `tests/test_s47c_clients.py::GateRuleTests.test_a_failed_or_inconclusive_check_keeps_codex_and_excludes_claude_2_1_336`
   old: claude fallback `'>=2.1.0,<2.1.336'`; new: `'>=2.1.0,<2.1.333'` (2.1.336 still asserted not reviewed).
16. `tests/test_s47c_clients.py::ShippedPinTests.test_status_boundaries_and_equivalence_of_both_formats`
   old: `assertEqual('>=2.1.0,<2.1.336', catalogue_range('claude'))`; rows 2.1.334 IN, 2.1.335 TOP
   new: `'>=2.1.0,<2.1.333'`; rows 2.1.331 IN, 2.1.332 TOP, 2.1.333/2.1.334/2.1.335 OUTSIDE (2.1.336, 2.1.337, 2.2.0,
   3.0.0 still OUTSIDE; 2.0.99 OUTSIDE, 2.1.0/2.1.311/2.1.323 IN unchanged).
17. `tests/test_s47c_clients.py::LaunchIdentityTests.test_bridge_comments_state_what_stands_behind_each_build`
   old needle 'up to, but not including, 2.1.336'; new 'up to, but not including, 2.1.333' (plus '2.1.333', '2.1.332' and
   every excluded build's sha256).
18. `tests/test_s47c_clients.py::RecordedLiveCheckTests.test_claude_newest_build_in_range_failed_and_the_pins_stay_below_2_1_336`
   (added in commit 23c8dc48 for the earlier `<2.1.336` range) replaced by
   `test_claude_pins_stop_below_the_first_build_with_cc_plugin_verbs` (2.1.333 first excluded, every excluded build
   failed for cc-plugin-verbs and is outside the range) and
   `test_claude_newest_admitted_build_was_compared_and_its_live_check_recorded` (2.1.332: comparison passed, live
   inconclusive, TOP of the range). The 2.1.335 record moved to `claude.excluded_checks`. The old test's two catalogue
   entries (S47C-4, S47C-5) in scripts/test-requirements.json were removed by hand (the generator keeps committed checks).
19. `tests/test_routing.py::ProviderRoutingTests.test_policy_validates_admission_settings`
   old: claude `{"minimum": "2.1.0", "maximum_exclusive": "2.1.336"}`; new: `{"minimum": "2.1.0", "maximum_exclusive": "2.1.333"}`.

20. `tests/test_s47c_clients.py::RecordedLiveCheckTests.test_claude_newest_admitted_build_was_compared_and_its_live_check_recorded`
   old: live result 'inconclusive'; `assertIn('inconclusive', probes.values())`
   new: live result 'failed'; `assertEqual('failed', probes['d'])`; plus `assertFalse(admitted('claude', ...))` (the
   rerun with a valid sign-in replaced the inconclusive record).

No assertion was removed. Unrelated assertions kept: `test_providers` Claude boundary rows (2.1.0, 2.1.123 admitted;
2.2.0, 2.0.99 refused) still hold under `<2.1.333`; `test_s33g_check_client` uses its own literal ranges.
