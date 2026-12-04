# Phase A2 status — owner 977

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
