# S47c status — 2026-12-06 (builder, branch feat/s47c-clients from batch/0887 10e556ca)

## Outcome
- Codex: S47C-1 comparison of 0.174.0 PASSED; S47C-2 live NOT RUN (no sign-in can exist in a disposable Codex home
  without copying credentials; brief: stop and report) -> G4 fail -> NOT widened. Pins stay `>=0.164.0,<0.170.0`
  (catalogue) / `0.164.0`..`0.170.0` (routing policy), with the existing 0.169.0 live-check publication condition.
- Claude: S47C-4 comparison of 2.1.336 FAILED (new default-on built-in plugin `cc-plugin-verbs`; new
  `system/ui_invalidate` frame before init; CoCoLo stops the child on both), live NOT RUN -> both pins exclude 2.1.336:
  catalogue `>=2.1.0,<2.1.336`, routing policy `2.1.0`..`2.1.336` (S47C-5 satisfied for this branch).
- Phase B (S47C-7, report-only): unavailable for both new builds (recorder refusals; see EVIDENCE.md).
- Details, identities and digests: [EVIDENCE.md](EVIDENCE.md). Gate record read by the tests:
  `packages/codex-agents/tests/fixtures/s47c/client-gates.json`.

## Fix round 1 (FIX-R1.md; review 040-s47c-build-review-run-20261206-134002, READY WITH CORRECTIONS) — done
- M1: `test_s47c_clients.admitted(provider, gate, launch_digest)` binds both records to the REQUIRED candidate
  (`CANDIDATES`: version + sha256 fixed in the test, not read from the record) and to the CURRENT launch digest.
  Red -> green: `GateRuleTests.test_a_record_for_another_candidate_is_refused` (wrong version / sha256 / launch on
  both records), `test_a_stale_record_is_refused_once_the_launch_changes` (6 launch mutations).
- M2: every check in `client-gates.json` records `executable_path` (resolved, worktree-relative, private prefix
  `build/s47c/clis/<provider>-<version>/`); red -> green `test_each_check_records_its_resolved_private_executable`.
- L1: raw outputs, the Phase B export and leftover disposable homes deleted from `build/s47c/` (EVIDENCE.md, Cleanup).
  The four private CLI installs in `build/s47c/clis/` (ignored, ~1.4 GiB) stay ONLY until the live checks run (they need
  these exact builds); delete them right after.
- L2/L5: CHANGELOG.md S47c entry: baseline sha256 (0.169.0, 2.1.323); 0.164.0's live check recorded no sha256 (none in
  any repository ref; not inferred); the Codex publication condition with its `<0.164.1` fallback; the pre-release live
  recheck stated as NOT run, pending the owner's sign-in step.
- L3: `InitFieldsFailClosedTests.test_a_missing_additional_directories_is_still_accepted` (red under a temporary
  mutation refusing a missing list, green on the real code); assertions.md item 2 corrected.
- L4: EVIDENCE.md states exactly what the launch digest covers and does not; the stale-record test is the binding going red.
- Assertion changed: assertions.md item 7 (stricter); fixture item 8.

## Requirement -> evidence
| ID | Evidence |
| --- | --- |
| S47C-1 | EVIDENCE.md (passed on 0.174.0 sha256 5a636cfe..., launch d9a9dd44...); `--ephemeral` required: `bridge.CODEX_REQUIRED_EXEC_OPTIONS`; tests `test_s47c_clients.RuntimeRefusalTests.test_a_codex_build_missing_ephemeral_is_refused_before_launch`, `LaunchIdentityTests.test_every_option_the_codex_launch_needs_is_required` (red -> green) |
| S47C-2 | not run (sign-in); recorded `not_run` in client-gates.json -> no widening |
| S47C-3 | not widened; bridge.py Codex comment rewritten per build; `GateRuleTests.*`, `ShippedPinTests.test_both_pin_formats_follow_the_recorded_gate`, `LaunchIdentityTests.test_bridge_comments_state_what_stands_behind_each_build` |
| S47C-4 | comparison failed (EVIDENCE.md), init frame recaptured (summary); pins `<2.1.336`; bridge.py Claude comment; `ShippedPinTests.*` (red -> green) |
| S47C-5 | `ShippedPinTests.test_claude_2_1_336_is_not_admitted_until_its_checks_pass` (red -> green) |
| S47C-6 | adapters/claude.py `bridge__check_claude_init`: missing permissionMode -> `permission_mode_mismatch` (missing plugins already `plugin_not_allowed`); `InitFieldsFailClosedTests.test_missing_fields_fail_closed`, `RuntimeRefusalTests.test_a_claude_child_whose_init_omits_permission_mode_stops` (red -> green) |
| S47C-7 | EVIDENCE.md: Phase B unavailable on both builds (reasons recorded) |
| S47C-8 | inventory below; `ShippedPinTests.test_status_boundaries_and_equivalence_of_both_formats`; gate-failure `GateRuleTests`; missing-option refusal; changed assertions in [assertions.md](assertions.md) |
| S47C-9 | CHANGELOG.md "S47c" entry (ranges; exact builds + sha256; accepted limits; pre-release live recheck; owner's CLI updates) |

## Inventory of every place that pins or tests these ranges (S47C-8)
- Pins: `config/model-catalogue.json` `provider_policy.{codex,claude}.reviewed_client_range` (admission authority,
  `routing.reviewed_client_versions`); `config/routing-policy.json` `providers.{claude,codex}.client_versions` (mirror).
- Not pins (left unchanged): `tests/fixtures/routing-policy-v5.json` (legacy v5 golden for routing judgment),
  `tests/fixtures/learning/admission-metadata-vectors.json` (self-contained decode vectors), Go
  `packages/terminal/src/testdata/core-replies.json` (sample reply), `routing-policy.json` `validated_client`
  (evaluation record: codex-cli 0.164.0).
- Prose: bridge.py comments (Codex and Claude), `adapters/claude.py` gate comment, `docs/security-model.md`,
  `docs/getting-started.md`, `.agents/skills/orchestrate-agents/references/routing.md`, CHANGELOG.md.
- Tests reading the shipped ranges: `test_s47c_clients` (new), `test_routing.test_policy_validates_admission_settings`,
  `test_s17c_installed_catalogue.test_low4_admission_range_comes_from_catalogue` (Codex),
  `test_providers.test_client_version_must_be_inside_the_reviewed_range`, `test_bridge.test_client_change_before_launch_aborts`.
  Literal-range tests (not the shipped pins): `test_s33g_check_client`, `test_s17c_provider_adapters`,
  `test_s17c_stored_records`, `test_admission_inputs`/`_decode`, `test_signature_inputs`, `test_p9b_attestation_followups`.

## Needs a decision (primary/owner)
1. Live checks (S47C-2, S47C-4 live, and the pre-release recheck) need a provider sign-in inside the disposable
   homes G2 requires; the production launch uses the account's real home. Options: the owner signs in interactively
   inside a disposable HOME/CODEX_HOME/CLAUDE_CONFIG_DIR prepared for the probe run; or G2 is revised for the sign-in
   only. Until then no build can be widened.
2. Claude 2.1.336 needs product work before it can pass: handle (or refuse by design) the `ui_invalidate` frame
   before init, and decide `cc-plugin-verbs` (add to `CLAUDE_DISABLED_PLUGINS` after reading what it does), then rerun
   the comparison and the live check (a launch change changes the launch digest: both reruns, G1).
3. Phase B recorder refusals on the new builds (privacy regex false positive on "bearer token" help text; new
   `written_at` field) are Phase B tool issues (0.5.0 hardening per 1090 A).
4. `test_runtime_release.test_current_runtime_is_recorded_for_the_current_version` fails as expected: runtime files
   changed and the version was not changed (brief). The primary sets the version and records the runtime digest at
   merge (`packages/codex-agents/runtime-releases.json`).

## Resume
Private CLIs (kept only until the live checks; see fix round 1 L1):
`build/s47c/clis/{codex-0.169.0,codex-0.174.0,claude-2.1.323,claude-2.1.336}` (ignored; reinstall with
`npm install --prefix build/s47c/clis/<name> --cache build/s47c/npm-cache <package>@<version>` under a disposable HOME).
Comparison: `docs/requirements/s47c/compare_clients.py <phase-b export> <clis> <out.json>` and `capture_claude_init.py` (export: `git archive
test/phase-b-cli-contract`). Launch digest: `cd packages/codex-agents && python -B -m tests.s47c_launch`.
Tests: `cd packages/codex-agents && $PY -B -m unittest tests.test_s47c_clients` (+ the module list in the report).

## Test runs (2026-12-06, PY = cocolo-tfvenv, COCOLO_SKIP_REAL_PODMAN=1, fresh TMPDIR)
- Red first (before any product change): `tests.test_s47c_clients` 11 tests, 8 failing (all S47C-1/3/4/5/6/8 checks
  on code, pins and comments); the gate-rule tests and the launch-digest binding passed (they test the rule and the
  recorded evidence). 2 s.
- Green: `tests.test_s47c_clients` 11 OK (2 s). Directly affected before fixture updates: 34 failures + 1 error in
  init-frame fakes (mapped in assertions.md), then 297 OK (59 s).
- `parallel_tests.py --jobs 3` over 23 codex modules (test_bridge, test_s47c_clients, test_claude_init_plugins,
  test_s33g_check_client, test_routing, test_providers, test_s17c_installed_catalogue, test_billing_probe_worker,
  test_billing_probe_api, test_claude_structured_output, test_project_driver, test_s44a_usage_install,
  test_diagnostic_delivery, test_b4t_record_after_handover, test_status_write_frequency, test_event_shapes,
  test_claude_activity, test_lifetime_cap_guard, test_s1_child_launch, test_a2a3_followups,
  test_launch_signature_preparation, test_runtime_release, test_s14g_hold_queries) + root test_generate_test_metadata,
  test_test_framework: 80 units, 252 s, only `test_runtime_release` failed (expected, item 4 above).
  Metadata proof after adding the scenario rationale: `metadata_errors: []`, `failed_units: []` (23 s).
- Catalogue `scripts/test-requirements.json` generated twice, byte-identical. ruff clean; `git diff --check` clean.
- NOT run: `--affected` (bridge.py is imported almost everywhere; the primary runs it before merge).
- Fix round 1 (only test, fixture and doc files changed; no runtime file): red first `tests.test_s47c_clients`
  15 tests, 10 failing subtests in the 3 new gate tests (2 s); L3 test red under a temporary mutation of
  `adapters/claude.py` (restored, no diff). Green: 15 OK (2 s). `parallel_tests.py --jobs 3 --module` over
  codex:test_s47c_clients, codex:test_claude_init_plugins, codex:test_b4m_compatibility (reads CHANGELOG),
  root:test_s53g_off (reads CHANGELOG), root:test_generate_test_metadata, root:test_test_framework: 6 units,
  `failed_units: []`, `metadata_errors: []`, 31 s wall. Catalogue (`generate_test_metadata.py --catalogue`) twice
  byte-identical (+11 lines: the 4 new tests). ruff clean.
