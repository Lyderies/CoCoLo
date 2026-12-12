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

## 0.8.93 Codex 0.177.1 admission (2026-12-12)

- `test_s47c_clients.GateRuleTests`: candidate 0.174.0 and its executable hash
  → 0.177.1 and its executable hash. The other-build examples now include the
  neighboring 0.177.0 and the prior 0.174.0 candidate. Gate success
  `>=0.164.0,<0.175.0` → `>=0.164.0,<0.178.0`. Gate failure
  `>=0.164.0,<0.170.0` → `>=0.164.0,<0.175.0`, the last published interval.
  The existing identity, mutation and five-probe assertions still apply.
- `test_s47c_clients.ShippedPinTests.test_status_boundaries_and_equivalence_of_both_formats`:
  maximum `0.175.0` → `0.178.0`, 0.174.0 and 0.174.3 top → reviewed,
  0.175.0 outside → reviewed. Added 0.176.0 reviewed, 0.177.0/1/2 top
  and 0.178.0 outside. The new runner test covers both boundaries and
  the reviewed Codex version syntax.
- `test_s47c_clients.LaunchIdentityTests`: comment upper bound 0.175.0 →
  0.178.0. The expected candidate hash now comes from the 0.177.1 gate
  record and the prior 0.174.0 hash is asserted explicitly. Added the
  0.177.1 identity, multi-agent text, and absence of a spawn tool to the
  comment check. The launch option check now also asserts all four new flags
  are absent.
- `test_providers.AdmissionTests.test_client_version_must_be_inside_the_reviewed_range`:
  0.175.0 refused → admitted under the widened interval. Added 0.177.1
  admitted and 0.178.0 refused.
- `test_routing.ProviderRoutingTests.test_policy_validates_admission_settings` and
  `test_s17c_installed_catalogue.test_low4_admission_range_comes_from_catalogue`:
  expected maximum 0.175.0 → 0.178.0. The routing invalid-range mutation
  uses minimum 0.178.0 in place of 0.175.0 to keep testing equal bounds.
- The current release check in `test_runtime_release.RuntimeReleaseTests`
  extends the digest lookup by VERSION to assert VERSION equals 0.8.93, its
  digest matches the runtime, and the last two keys are 0.8.92 → 0.8.93 with the
  exact published 0.8.92 digest. AS-5 still pins the published 0.8.90 and 0.8.91 digests.
- In `test_s47d_claude.VersionRecordTests`, the current version and digest key
  move from 0.8.92 to 0.8.93. The final release key check expands from 0.8.92
  to the 0.8.92 → 0.8.93 tail.
  The historical digest checks now include the published 0.8.92 digest
  and require that it differs from the current digest. The Claude
  bridge fixtures still use the routed model in their init frames.
- In `test_upd0888_older_install_bytecode.VersionBumpTests`, current VERSION
  moves from 0.8.92 to 0.8.93. The version chain gains the 0.8.92 → 0.8.93 tail and
  pins the published 0.8.92 digest alongside the existing 0.8.87 check.
  The runtime digest must match the current version and differ from both
  published digests.
- Existing CC-1 coverage in `test_routing.RoutingTests` still expects
  GPT-6.3-Astra with 0.177.1 and an audited GPT-6-Astra fallback with 0.169.0.
- The check in `test_b4t_takeover_store.test_a_store_written_by_this_build_refuses_earlier_releases_from_0868`
  moves the floor written by the current build from 0.8.92 to 0.8.93.
  The earlier-release refusal loop now includes 0.8.92.

## 0.8.93 batch correction 1

- `test_claude_init_plugins.ChildInitTests` reports the routed model in fake
  Claude init frames. Each rejection case still supplies its original plugin,
  permission mode, or extra directory. The direct init check still compares
  a Sonnet frame against Haiku to exercise `model_mismatch`.
- `test_claude_structured_output.StructuredOutputTests` reports the routed model
  in fake init and assistant frames. The result equality check still compares
  against the final structured result. The tool, version, and malformed or
  missing output cases retain their original inputs. Existing assertions in
  both files are unchanged.

## 0.8.93 batch correction 2

- `test_b4t_record_after_handover.ClaudeChildRecordAfterHandOverTests.run_child`
  changes `init_frame()` to `init_frame(model=model)`, using the model from the
  route passed to dispatch. The replay reaches the hand-over checks with the
  routed model in its init frame and the same result frame.
- `test_trial_run_driver_bugs.ClaudeChildRunClosingTests.test_a_claude_run_denied_at_claim_closes_by_itself`
  expands the `open_claude_run()` unpack from four values to five, discarding the
  returned model with `_`. The claim denial still occurs before client launch.

All assertions and deliberate mismatch inputs in both modules are unchanged.

The diagnostic delivery replay now supplies the routed Claude model to the init frame. The empty evidence input and every validation, history and report assertion remain unchanged. Partition 5 previously stopped before result validation.

In test_b4t_native_p69 the exact stored floor assertion and successful check_floor input advance from 0.8.90 to 0.8.93, the version performing the update. Partition 6 observed 0.8.93 in the adopted store. The older 0.8.69 refusal is unchanged.
