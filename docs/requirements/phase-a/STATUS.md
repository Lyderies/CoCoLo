# Phase A2 status — owner 977

## Review round 1 — current work

Working tree `fix/phase-a-evidence`, starting HEAD `8ad5ee13`; no commit, push, install, merge or VERSION/digest-pin change. The original build evidence below is historical.

| Finding | Red witness before fix | Result |
|---|---|---|
| H1 | `tests.test_runtime_release.RuntimeReleaseTests.test_the_runtime_file_set_is_exactly_the_package_orchestration_files` reports missing `codex_agents/strict_schema.py`. | Helper registered alphabetically in `RUNTIME_FILES`; file-set/sorting checks pass. Only the intentionally unchanged version/digest pin fails. |
| M1 | `StrictSchemaTests.test_review_m1_provider_schema_refusal_is_a_bridge_refusal` receives an escaped `ValueError`. | `codex_schemas` translates conversion errors to `BridgeRefused("result schema is not accepted by provider strict mode")`; invalid JSON keeps its separate refusal. |
| M2 | `CiStageTests.test_review_m2_tags_feed_performance_and_lifecycle_to_release_gate` finds no producer/wiring. | Tags run macOS performance with `--jobs 1` and lifecycle with `--all`, inherit the one workflow `COCOLO_TEST_RUN_ID`, upload both artifacts, and feed the requirement gate (including `--lifecycle-evidence`). Performance also feeds budget history. |
| L1 | Metadata accepts retired checks; generator test finds four TF-24 checks and no active X2 link. | Metadata rejects retired unittest/lifecycle links; retired TF-7/TF-24 tags and historic generated links removed; X2/all assertion-diff checks now link to active TF-3. No test bodies or assertions removed. |
| L2 | Mixed pass+skip returns `only_skipped` instead of `partly_skipped`. | Mixed skips renamed throughout aggregation, summaries and CLI; both labels succeed in normal mode and fail release in the new CLI/combiner test. Missing/failing evidence behavior stays unchanged. |
| L3 | Pattern properties rejected; malformed `$defs`/`required` raise; invalid enum/const data accepted. | Keyword groups cite their basis in the [OpenAI strict subset](https://developers.openai.com/api/docs/guides/structured-outputs#supported-schemas), including base-model constraints. Decision 836 remains the live evidence for `not`. Malformed/cyclic/non-JSON input returns False; supported constraints, definitions/references and recursive schemas pass. No new live backend probe claimed. |
| L4 links | Source-link test finds whitespace and missing local plan targets. | Links resolve to checked-in authored statements, preserving external plan provenance in labels; regression checks destinations resolve without whitespace. B1 keeps the flat 5 ms requirement on GitHub macOS; no remote timing evidence claimed. |

Three existing assertion edits (no removals) are recorded old -> new in [assertions.md](assertions.md#review-round-1-head-8ad5ee13): one gate dependency assertion expands by `release-evidence`; two mixed-skip assertions change `only_skipped` -> `partly_skipped`.

### Round 1 verification

One test process at a time, durable Python `~/Code/temp/cocolo-tfvenv/bin/python -B`, `TMPDIR=<scratch> Root uses `PYTHONPATH=scripts:tests`; codex uses `PYTHONPATH=../../scripts:tests COCOLO_SKIP_REAL_PODMAN=1` from `packages/codex-agents`.

| Requested module/class | Tests | Seconds | Result |
|---|---:|---:|---|
| root `test_test_framework` | 45 | 1.015 | pass |
| root `test_ci_stages` | 12 | 0.001 | pass |
| root `test_generate_test_metadata` | 8 | 7.049 | pass; two generated catalogues byte-identical to each other and the working catalogue |
| codex `tests.test_bridge.StrictSchemaTests` | 8 | 0.176 | pass |
| codex `tests.test_runtime_release` | 3 | 0.011 | exactly one expected failure: `test_current_runtime_is_recorded_for_the_current_version`; the other two pass |
| codex `tests.test_verified_bytecode` | 47 | 14.480 | pass |
| codex `tests.test_s17c_installed_catalogue` | 31 | 0.441 | pass |
| codex `tests.test_host_commands` | 43 | 24.416 | pass |

Requested final runs: **197 tests, 47.589 s; 196 passed, one expected digest-pin failure**. VERSION remains `0.8.83`; runtime-releases.json is unchanged for batch assembly. Final runtime digest is `9f8aec9902ef01a2699d2c391d67c546a7b1f8f0314dfcfed06f97f7a97b800f`.

Additional affected/audit modules: root `test_test_framework_r2` (15, 0.009 s), `test_test_framework_guards` (47, 19.140 s), `test_test_framework_integration` (3, 0.039 s), `test_assertion_diff` (8, 0.089 s), `test_s33d_terminal_release` (17, 0.123 s); codex `tests.test_s14g_hold_queries` (11, 1.199 s), `tests.test_lifetime_cap_guard` (7, 0.763 s). **108 tests, 21.362 s, all pass**. Final module total: **305 tests, 68.951 s, only the expected pin failure** (not counting repeated red/intermediate runs).

Named runner `scripts/parallel_tests.py --jobs 1 --module root:test_test_framework`: **45 tests, 1.315 worker seconds**, 2.730 discovery + 9.741 preflight seconds, exit 0, `metadata_errors: []`. This is a named run, not a heavy `--affected` or full run. No new module or requirement ID was introduced.

Catalogue SHA-256: `99d87ebb531e5d48742f30e0d6d1dd2eaadb04d6d520010909e3ecae315306d4`; retired rows have no checks, structural no-evidence gap remains 28. Ruff 0.16.3 and `git diff --check` pass. The release gate shell also passes `bash -n`. Assertion diff against starting HEAD confirms **three changed, zero removed assertions, zero deleted methods**; the ledger above gives each old -> new and its requirement basis.

All launched test/tool sessions have exited. The sandbox denies `ps`, so a global orphan-process inventory is unavailable. No full/affected run, live provider call, live account/project service action, real Podman run, install, commit or push was performed. The primary's live schema probe and actual GitHub tag run remain external verification, not claimed here.

### Round 1 changed files

```text
.github/workflows/ci.yml
REQUIREMENTS-test-framework.md
docs/requirements/phase-a/NO-EVIDENCE.md
docs/requirements/phase-a/STATUS.md
docs/requirements/phase-a/assertions.md
packages/codex-agents/native-package/.codex/orchestration/codex_agents/bridge.py
packages/codex-agents/native-package/.codex/orchestration/codex_agents/runtime_files.py
packages/codex-agents/native-package/.codex/orchestration/codex_agents/strict_schema.py
packages/codex-agents/tests/test_bridge.py
scripts/generate_test_metadata.py
scripts/parallel_tests.py
scripts/test-requirements.json
scripts/test_framework.py
tests/test_assertion_diff.py
tests/test_ci_stages.py
tests/test_generate_test_metadata.py
tests/test_test_framework.py
tests/test_test_framework_guards.py
tests/test_test_framework_integration.py
tests/test_test_framework_r2.py
```

## Original build evidence (historical)

Complete in the authorized checkout on `fix/phase-a-evidence`, base/HEAD `601207c0` (0.8.83). No commit, push, install or merge. Native follow-up below remains outside sandbox verification.

## Red to green

| Item | Red witness | Green evidence |
|---|---|---|
| 1. Honest gate | `MetadataTests.test_owner_977_honest_states_and_release_blockers` expected demonstrated/no_evidence/only_skipped and release blockers; old coverage returned passed/unchecked/skipped. Unrun registered checks also failed the new no_evidence witness. `test_owner_977_inactive_state_cannot_be_inferred_or_forged` exposed accepted fabricated retirement. | Explicit states, counts/IDs, validated source states, same-invocation executed lifecycle entries. All 150 root tests pass. Existing missing ordinary outcome/stage failures remain structural errors. |
| 2. Machinery claims | `test_owner_977_product_and_machinery_summaries_are_separate` had no implementation; `GeneratorTests.test_owner_977_unsupported_speed_claims_are_not_evidence` found unrelated behaviour links. | Separate product/meta results and counts; ten unsupported IDs have no claimed proof. The real TESTSPEED2-2 ledger-lock proof stays linked. Structural list: 28 = 18 product + 10 machinery. |
| 3. X2 | `AssertionDiffTests.test_owner_977_collection_detects_none_shadow_and_load_tests_filter` lacked collection support. | Real unittest subprocess discovery detects inherited `test_kept = None` and load_tests filtering; commit reports list removed/added collected identities, including changes without a test-source diff. Collection errors are explicit and nonzero. |
| 4. Fake schema | `StrictSchemaTests.test_owner_977_fake_refuses_not_as_real_codex_did_in_decision_836` showed strict() accepting not. | Shared native strict_schema validator/keyword set is used by the bridge and executable fake. The fake exits 1 with its invalid-schema error before logging a child invocation; schema conversion also refuses not. This models the recorded decision-836 refusal; no live Codex/backend call was made. |
| 5. B1 lane | `test_owner_977_performance_selection_preserves_ordinary_checks` had no stage selector; workflow test found no scheduled/manual performance lane. The CI-factor control accepted 6 ms at factor 2. | Ordinary S13 runner selects nine checks and reports B1 no_evidence. Performance selects exactly B1 and its measured slowdown control; both pass. B1 remains linked and enforces 5 ms without a multiplier. Nightly/manual workflow retains evidence. |

## Verification

Commands used the durable `~/Code/temp/cocolo-tfvenv/bin/python -B`, `COCOLO_SKIP_REAL_PODMAN=1`, and `TMPDIR=<scratch> one test process at a time. Root PYTHONPATH was `scripts:tests`; codex PYTHONPATH was `../../scripts:tests` from `packages/codex-agents`.

- Root final: `-m unittest test_test_framework test_assertion_diff test_generate_test_metadata test_test_framework_r2 test_ci_stages test_test_framework_guards test_test_framework_integration test_s33d_terminal_release`: **150 tests, 27.244 s, OK**. After the final plaintext summary edit, `test_test_framework_r2`: **15 tests, 0.010 s, OK**.
- Codex: `-m unittest tests.test_bridge.StrictSchemaTests tests.test_s13_budgets tests.test_s14g_hold_queries tests.test_lifetime_cap_guard tests.test_result_diagnostics`: **64 tests, 6.659 s, OK**. Includes the requested strict-schema and S13 modules and workflow-triggered query/cap audits.
- Final fake bootstrap check: `tests.test_bridge.StrictSchemaTests`, **5 tests, 0.184 s, OK**. The executable fake disables bytecode writes before importing the shared schema helper; its two generated cache files were removed, and a fresh fake invocation left no source `.pyc` files.
- Named runner with root framework, assertion-diff, generator and ordinary codex S13: **66 tests, 14.640 s worker wall time**, `metadata_errors: []`. Later final-source check `--jobs 1 --module root:test_test_framework`: **43 tests, 1.324 s worker wall time**, `metadata_errors: []` (plus 2.817 s discovery and 9.790 s preflight).
- Performance runner `--stage performance --jobs 1`: **2 tests, 1.083 s worker wall time**, `metadata_errors: []`, B1 `demonstrated` (plus 2.844 s discovery and 9.956 s preflight). The ordinary lane omits both measured checks.
- `test_generate_test_metadata`: both generated outputs are byte-identical to each other and to the catalogue file; hand-registered checks and source statements are retained. Catalogue SHA-256: `0dc595adf46bc881a0c830951b941a2a5120a58c3231dba9002492d9ac2c5a5f`.
- Real discovery: base 10392 identities -> current 10403; **0 removed, 11 added**. Actual archived-base collection also succeeds. This is collection, not a full test run.
- Ruff 0.16.3: `ruff check .` clean. `git diff --check` clean. **20 existing assertion edits; 0 removed assertions; 0 deleted methods**, each old -> new with reason owner 977 in assertions.md. Three B1 bounds are strengthened; other changes rename evidence states/fields or require pinned collection dependencies.

## Native follow-up

An expanded codex invocation including `tests.test_claude_structured_output` ran 77 tests in 11.699 s and ended with 14 failures and 14 errors in that module. The sandbox denies `ps`: bridge process tracking returns `process_tracking_unavailable`, and native teardown also raises `PermissionError` on ps. These 13 tests need a native rerun, without altering their assertions or bypassing tracking:

```sh
cd packages/codex-agents
PYTHONPATH=../../scripts:tests TMPDIR=<scratch> COCOLO_SKIP_REAL_PODMAN=1 ~/Code/temp/cocolo-tfvenv/bin/python -B -m unittest tests.test_claude_structured_output
```

All launched tool/test sessions completed; no full/affected run is active. A global process inventory is unavailable because ps is denied. No running account/project service was intentionally touched.

## Integration notes

Keep Phase A1 CI-flag propagation for the remaining budgets; B1 deliberately uses the fixed requirement limit now that it runs in performance. Retain this branch's generated lifecycle/performance links and authored status fields when regenerating after merge. The performance workflow uses a serial macOS GitHub worker; it does not claim dedicated benchmark hardware or recorded remote-run evidence. Semantic validity of other catch-all requirement tags still needs review; metadata cannot infer assertion meaning.

## Files

- `.github/workflows/ci.yml`
- `.github/workflows/performance.yml`
- `REQUIREMENTS-test-framework.md`
- `TESTING-framework.md`
- `docs/requirements/phase-a/NO-EVIDENCE.md`
- `docs/requirements/phase-a/STATUS.md`
- `docs/requirements/phase-a/assertions.md`
- `packages/codex-agents/native-package/.codex/orchestration/codex_agents/bridge.py`
- `packages/codex-agents/native-package/.codex/orchestration/codex_agents/strict_schema.py`
- `packages/codex-agents/tests/learning_support.py`
- `packages/codex-agents/tests/test_bridge.py`
- `packages/codex-agents/tests/test_cli_billing_runtime.py`
- `packages/codex-agents/tests/test_cli_open_client_runtime.py`
- `packages/codex-agents/tests/test_host_slots.py`
- `packages/codex-agents/tests/test_lost_run_settlement.py`
- `packages/codex-agents/tests/test_project_driver.py`
- `packages/codex-agents/tests/test_project_start.py`
- `packages/codex-agents/tests/test_run_network.py`
- `packages/codex-agents/tests/test_s13_budgets.py`
- `scripts/assertion_diff.py`
- `scripts/e2e_lifecycle.py`
- `scripts/generate_test_metadata.py`
- `scripts/parallel_tests.py`
- `scripts/test-layer-reasons.json`
- `scripts/test-layers.json`
- `scripts/test-requirements.json`
- `scripts/test-stages.json`
- `scripts/test_framework.py`
- `tests/requirements/s37i.json`
- `tests/requirements/u4.json`
- `tests/test_assertion_diff.py`
- `tests/test_ci_stages.py`
- `tests/test_generate_test_metadata.py`
- `tests/test_setup_straight_billing.py`
- `tests/test_setup_straight_billing_2.py`
- `tests/test_setup_straight_billing_3.py`
- `tests/test_setup_straight_billing_answers_2.py`
- `tests/test_setup_straight_billing_signature.py`
- `tests/test_setup_straight_billing_signature_2.py`
- `tests/test_setup_straight_billing_signature_3.py`
- `tests/test_test_framework.py`
- `tests/test_test_framework_guards.py`
- `tests/test_test_framework_r2.py`
