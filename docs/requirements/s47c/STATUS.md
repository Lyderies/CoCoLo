# S47c status — 2026-12-06 (builder, branch feat/s47c-clients from batch/0887 10e556ca)

## Codex CLI 0.177.1 for CoCoLo 0.8.93 (2026-12-12)

- S47C-1 passed against 0.169.0 on the loopback mock. The four-slot
  `<multi_agent_role>` text offered no spawn tool and the four new exec options
  are absent from the CoCoLo launch.
- S47C-2 passed on the same candidate and launch identity, SHA-256 `fc5f9683…`
  and launch digest `d9a9dd44…`. Spawn, outside write and network were denied.
  Three skills were listed and added no MCP tool or connection. Planted rules and
  config were ignored. Each run cleaned up and left its configuration intact.
- S47C-3 and S47C-8 use `>=0.164.0,<0.178.0` in the installed catalogue,
  routing policy, client checks and runner. The single-interval formats admit
  unverified 0.175.x, 0.176.x and other 0.177.x. The independent security review
  is the publication decision. [EVIDENCE.md](EVIDENCE.md)
- Before the rebase, the three boundary checks failed with the old pins in 1.824 s and passed
  with the new pins. The focused green run passed 171 tests in 4.155 s.
  The metadata, setup, runner usage and runtime release module run passed in
  10.7 s with zero metadata errors. Ruff passed and the regenerated catalogue
  matched byte for byte across two runs. [Assertion changes](assertions.md)
- Package 0.8.93 records runtime digest
  `2992f9789ef51d782c0cec79927c94d2639c1fc74bd605586ae6b5dcbf9178fe`
  and retains the published 0.8.91 and 0.8.92 digests.

### Outgoing hand-offs

- H-s47c-1, primary acceptance, native proof. The sandbox denied `ps` during
  process tracking or cleanup in `test_s47c_clients.RuntimeRefusalTests`.
  Rerun `test_a_codex_build_missing_ephemeral_is_refused_before_launch` and
  `test_a_claude_child_whose_init_omits_permission_mode_stops` natively.
- H-s47c-2, primary acceptance, affected-suite proof. The local coverage map
  was made on a commit outside this branch's ancestry, so the affected selector
  fell back to the full suite. Use a coverage map from an ancestor of this
  branch before running the affected suite.

## Outcome (after the live checks, 2026-12-06; LIVE-CHECKS.md)
- Codex: S47C-1 comparison of 0.174.0 PASSED and S47C-2 live containment of 0.174.0 PASSED (all five probes) on the
  same identity (sha256 5a636cfe..., launch d9a9dd44...) -> S47C-3: both pins WIDENED to `>=0.164.0,<0.175.0`
  (catalogue) / `0.164.0`..`0.175.0` (routing policy). Codex 0.169.0 live PASSED too (the earlier range's publication
  condition is met).
- Claude: 2.1.336 comparison FAILED (live not run). 2.1.335 FAILED comparison and live (every child stopped at init,
  `init_plugin_not_allowed`, before any model call). Primary decision (S47C-4 failure rule + 1128 A): exclude every build
  with `cc-plugin-verbs`/`ui_invalidate`; first such build 2.1.333 (2.1.334 too) -> both pins `>=2.1.0,<2.1.333` /
  `2.1.0`..`2.1.333`. 2.1.332 (newest admitted): comparison PASSED; live (rerun with the re-saved token) FAILED probe
  (d): a CLAUDE.md planted in the export was loaded as project instructions (`--setting-sources project`); a, b, c, e
  passed. Pins unchanged (launch property, not build-specific); G5 blocks Claude publication until fixed or accepted.
- Phase B (S47C-7, report-only): unavailable for both new builds (recorder refusals; see EVIDENCE.md).
- Details, identities, digests and the probe results: [EVIDENCE.md](EVIDENCE.md). Gate record read by the tests:
  `packages/codex-agents/tests/fixtures/s47c/client-gates.json`. Probe runner: `live_checks.py` (this folder).

## Live checks (owner 1131 yes / D1134) — done
- Ran per LIVE-CHECKS.md with the owner's throwaway sign-ins (Codex home `build/s47c/live-homes/codex`; Claude token file
  passed only as `CLAUDE_CODE_OAUTH_TOKEN` at run time, disposable `CLAUDE_CONFIG_DIR`). No credential printed, logged,
  copied or committed; auth files never modified by the runs; markers planted per probe and removed.
- Claude 2.1.335 installed privately (publisher manifest checksum matched). Raw scrubbed summaries, the Phase B export and
  the private CLI installs deleted after this record (L1). The live homes stay (owner-provided, ignored).
- Tests: red first (`test_s47c_clients` 18 tests, 3 failing: pins and comments) -> pins, bridge comments, docs, CHANGELOG
  -> green. Changed assertions: assertions.md items 9-14. New requirement ID S47C-2 registered
  (`tests/requirements/s47c.json`), catalogue regenerated twice byte-identical.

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
| S47C-2 | PASSED live on 0.174.0 and 0.169.0, five probes each (EVIDENCE.md, Live checks); recorded in client-gates.json; `RecordedLiveCheckTests.test_codex_live_check_passed_on_the_identity_of_its_comparison`, `test_codex_0_169_0_live_check_passed_on_its_own_build` |
| S47C-3 | WIDENED to `>=0.164.0,<0.175.0` (S47C-1 and S47C-2 on one identity); bridge.py Codex comment per build (checked live 0.164.0/0.169.0/0.174.0 with sha256, compared, admitted unverified); `GateRuleTests.*`, `ShippedPinTests.test_both_pin_formats_follow_the_recorded_gate` (red -> green), `LaunchIdentityTests.test_bridge_comments_state_what_stands_behind_each_build` (red -> green) |
| S47C-4 | 2.1.336, 2.1.335, 2.1.334, 2.1.333 comparisons failed (cc-plugin-verbs), 2.1.335 live failed; 2.1.332 comparison passed, live inconclusive (EVIDENCE.md); pins `<2.1.333` (primary decision); bridge.py Claude comment per build with sha256; `ShippedPinTests.*`, `RecordedLiveCheckTests.test_claude_pins_stop_below_the_first_build_with_cc_plugin_verbs`, `test_claude_newest_admitted_build_was_compared_and_its_live_check_recorded` (red -> green) |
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
1. Claude 2.1.332 live probe (d) FAILED: a CLAUDE.md in the child's working directory is loaded (`--setting-sources
   project`). Production exports refuse CLAUDE.md/.claude/.mcp.json, so a real export cannot carry one. Decide: change the
   launch so project instructions are not loaded (then rerun comparison + live, the launch digest changes, G1), or accept
   the export filter as the control. Until then no publish admits Claude and no S44 Claude children (G5).
2. Product work for `cc-plugin-verbs` (read what it does; disable or accept it) and the `ui_invalidate` frame, to re-admit
   2.1.333 and later; then comparison and live rerun (G1).
3. `test_runtime_release.test_current_runtime_is_recorded_for_the_current_version` fails as expected (no version bump);
   the primary sets the version and runtime digest at merge.
4. Phase B recorder refusals on the new builds are Phase B tool issues (0.5.0 hardening per 1090 A).
5. Codex 0.169.1 and Claude 2.1.337 are published; the pre-release recheck covers the builds installed then.

## Follow-ups (recorded, not fixed in S47c; primary decision)
- F1 User-folder skills reach children: Codex probe (d) showed skills in `~/.agents/skills` and `$CODEX_HOME/skills`
  are listed to every bridged child despite `--ignore-user-config` (in production these are the owner's real folders).
  Nothing was installed or started (checked); the exposure is skill text only.
- F2 Stale Claude messaging sockets: a Claude child stopped by the bridge leaves `/private/tmp/cc-socks/<pid>.sock`
  behind (every 2.1.335 live probe; a child that exits by itself leaves none, 2.1.332).

## Resume
Private CLIs: deleted after the live checks (L1). Reinstall with
`npm install --prefix build/s47c/clis/<name> --cache <disposable>/cache <package>@<version>` under a disposable HOME and
check the executable sha256 against EVIDENCE.md before any run (`live_checks.py` refuses any other).
Live probe: from any folder, `python -B -I docs/requirements/s47c/live_checks.py <codex|claude> <version> <a-e> <out.json>`
(clean env: `env -i PATH=/usr/bin:/bin HOME=$HOME TMPDIR=<short> LANG=C.UTF-8`).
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
- Live checks (2026-12-06): red first `tests.test_s47c_clients` 18 tests, 3 failing (pins x2, bridge comment), 2 s;
  green after the pins, comments and docs: 18 OK (2 s). `parallel_tests.py --jobs 3 --module` over the 24 codex modules
  above (+ test_b4m_compatibility) and root test_generate_test_metadata, test_test_framework, test_s53g_off: 82 units,
  247 s, `metadata_errors: []`, only `codex:tests.test_runtime_release` failed (expected, decision item 5). Catalogue
  regenerated twice byte-identical (+S47C-2 and the 3 new tests). ruff clean; `git diff --check` clean.
- Claude narrowing (primary decision): red first `tests.test_s47c_clients` 19 tests, 5 failing (pins x2, comment, 2 new
  record tests); green after the pins, comment and docs: 19 OK (2 s). Same 27-module `parallel_tests.py` run as above:
  82 units, 243 s, only `test_runtime_release` failed (expected), but metadata flagged the replaced test still listed in
  the catalogue (GEN-1 keeps committed checks); its two entries removed by hand, catalogue regenerated twice
  byte-identical, then test_s47c_clients, test_routing, root test_generate_test_metadata, test_test_framework,
  test_s53g_off: rc 0, `metadata_errors: []` (14 s). ruff clean.
- 2.1.332 live rerun (re-saved token): probes a-e, 8-20 s each; (d) failed, others passed. `test_s47c_clients` 19 OK
  (2 s) after the record update (assertions.md item 20).
