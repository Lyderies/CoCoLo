# Astra 6.3 status

## 0.8.91 pre-publish acceptance corrections (2026-12-12)

- Updated the two version-chain tests for 0.8.91, retaining fixed records for 0.8.87 through 0.8.90 and the current runtime digest check. The focused version and catalogue tests pass (3 tests).
- Claude process fixtures now report each route's model, preserving the memory, plugin and successful-result outcome assertions. Native process verification remains required; this sandbox refuses `ps` before dispatch can reach those outcomes.
- The installed catalogue test compares all loaded model IDs against the installed source (13 IDs), including retained retired identities, while keeping the historical identity checks.
- The S15 socket audit hook now applies only during its owner-cap cases. Its 60 focused tests pass; the two later socket tests require native rerun because this sandbox refuses socket creation.
- All existing assertion edits are listed in `assertions.md`. No runtime product file changed and no commit was made, as requested.

## Setup verification blocker (2026-12-12)

- A committed fresh install's `verify` returned Codex package error `critical risk changed the evidence-based planning route`. The shipped critical planning smoke route is `gpt-6.3-astra/low`, while `model-catalogue.json` still named `gpt-6.1-sol` and `validation.py` expected high effort.
- `test_shipped_planning_smoke_matches_current_route` failed against cfc0a593e on the catalogue mismatch and passes after aligning the catalogue and validation check. The 0.8.91 runtime digest was refreshed. `tests.test_validation` and `tests.test_runtime_release`: 18 passed; metadata errors: none; Ruff passed.
- A fresh install and verify in the restricted sandbox now reports `codex.package_ready=true` and no package errors. Its sole Codex project error is the expected sandbox preflight refusal. The root wizard terminal test cannot start here because the sandbox denies writing `~/.cache/agent-orch-tests`; native rerun remains required.

- AS-1/AS-2/AS-4: new routing tests were red against the previous catalogue and policy in continuation 1; implementation is in place.
- AS-3: old Astra model remains in catalogue, policy vocabulary and learning schema enums; new Astra model added.
- AS-5: VERSION 0.8.91, CHANGELOG and runtime release entry added. Runtime digest updated from the release test failure to `6fd6691598035d0ee856922243babeb0a0d52918a72f5ef6f14da472e7ac8240`; targeted recheck passed (routing, risk, judgment, review routing, runtime release, and root metadata).
- Requirement source and test annotations are registered; catalogue regenerated twice with identical SHA-256 `61ed8e5e946bb71aa0b72a2a25b2c415a13f991693b25adea7d256c32fec1269`.
- The full named module run completed in 50.2 seconds with `metadata_errors: []`; policy and routing modules passed. Ruff passed. Socket/process and operational sandbox modules failed under restricted execution. Initial run found golden policy expectation drift and a legacy Astra replay guard defect, now fixed. Socket and operational sandbox tests fail under this restricted environment.
- `tests.test_golive_activation` is named in builder rules but does not exist in this branch; metadata preflight confirmed absence.

## Outgoing hand-offs

- H-ASTRA63-1: `packages/codex-agents/tests/test_learning_store.py:3659` and other socket/process tests in the named run need native rerun to establish green evidence. Proof class: native. Receiver: primary, acceptance stage. The sandbox rejects local socket bind with `PermissionError: Operation not permitted` and process tracking; no production fix is indicated.
- H-ASTRA63-2: `packages/codex-agents/tests/test_learning_engine.py:1253` operational sandbox preflight fails in this restricted environment. Proof class: native. Receiver: primary, acceptance stage.

## Step 2 hand-off (uncommitted, incomplete)

- AS-6 review job model test was red (25 cases) before policy edits. Bounded research uses the research bounded cell; code review uses coding judgment. Provider order was restored after an initial regression.
- AS-7/AS-8/AS-9: current policy now lists gpt-6.2-sol and retains old model vocabulary, but the named run has routing and golden assertion failures. They require reconciliation before acceptance.
- AS-10: learning candidate guard now reads catalogue hard_end_to_end routes; legacy Astra is marked in that catalogue. No dedicated new regression test yet.
- Named run: 9.4 seconds, metadata_errors []; routing, risk, judgment, review routing, learning engine and runtime release failed. Learning operational sandbox failures include restricted-environment preflight. See /private/tmp/c091_named.log locally (ephemeral); rerun the brief command for durable evidence.
- No commit; primary must continue, repair assertions and golden hashes, rerun named and model-matching modules, and refresh digest.

## Step 2 final hand-off (uncommitted)

- AS-6: `test_research_first_choices_for_every_review_type_and_risk` red (25 cases) -> green for every REVIEW_TYPES job and applicable risk; bounded research and code review shapes now reach their dedicated cells. The security review remains high risk.
- AS-7: `test_retired_models_are_known_but_never_picked` green; legacy Codex names remain in catalogue and schema vocabulary, while current picks and fallback use gpt-6.2-sol/gpt-6.3-astra as appropriate.
- AS-8: `test_top_models_start_only_the_approved_cells` green; non-review research and coding cells start on Sonnet tiers.
- AS-9: `test_confirmed_quality_failure_escalates_once_to_next_rung` red -> green on the table's policy ladders.
- AS-10: `test_candidate_replay_binds_policy_and_rejects_unobserved_targets` checks both legacy and current protected Astra models from the catalogue; the new current-model assertion passed on its first run.
- Final named nine-module run: 8.9 s, `metadata_errors: []`; eight modules green. `test_learning_engine` has only seven operational sandbox preflight failures in this restricted environment (six errors, one failure); its remaining 63 tests pass. Extra model-matching modules `test_dispatch_preflight`, `test_review_verdict_required`, `test_event_shapes` passed; `test_learning_store` and `test_learning_cli_records` failed on restricted socket/process operations (`PermissionError` for bind and `ps`). Native rerun hand-offs H-ASTRA63-1 and H-ASTRA63-2 remain open for primary acceptance.
- Runtime release 0.8.91 digest: `02becabe2efd02647f93164b67ffac1ae91df4ea48e74af89d2394e3191f5c26`; `test_runtime_release` green. Catalogue regenerated twice byte-identical at `75628c0489dbcc9e2dbc0b090a148d9d0f718e0aa0bf73641c7a0978556fb5d7`; ruff clean. Every changed expectation and golden hash is in assertions.md.
- No commit: this sandbox leaves the worktree uncommitted for the primary.

## 0.8.91 bridge follow-up

- Native 770-test follow-up: the two planning-route bridge cases failed because `BridgeTestCase.setUp` did not install the planner definition. The test bundle now includes the inert planner fixture, preserving the distinct Haiku helper premise. A sandbox rerun of both cases passed artifact loading but could not verify dispatch: `ps` is denied, causing bridge-report assertion failures and teardown errors. Native rerun remains required. The fixture matches the existing Claude package fixture byte for byte; targeted Ruff and `git diff --check` passed.
- Fixture follow-up (2026-12-12): contracts assignment model/effort now come from its route, restoring the bounds, attempts, ownership and CLI test subjects. The installed research task matches the D1361 `research.bounded_research` cell, whose first Claude pick is Haiku; its assertion was corrected. Bridge's dispatch-refusal mismatch now always uses a different model, preserving the API-key subcase's unused host handle. Two Codex committed-outcome assertions now compare with their route. The 52 runnable contracts/installed-evidence tests passed in 3.6 s. Socket bridge tests remain for native rerun.

- The native bridge failures came from fake Claude init frames reporting fixed Opus while the research route now requests Sonnet. The fixture now reports the route's model; explicit mismatch and reroute cases still report a different model. Native bridge rerun remains required (H-ASTRA63-1).
- AS-6 correction: bounded_research is read-only research, so its REVIEW_TYPES row is restored to exploration, independent_judgment, deterministic False. A version-6 `research.bounded_research` policy cell selects Haiku high / Luna high for its declared task shape. This changes other tasks with the same declared shape, including the mapped project-agent research test; it does not pretend the review job writes code.
- The `load_policy` legacy-fallback catalogue equality check remains scoped to policy version >= 6. Archived version-5 fixtures pin gpt-5.6-sol, while the current installed catalogue pins gpt-6.2-sol; rejecting the archived fixture would prevent replay of historical decisions. All versions still validate that the fallback model and effort exist in their own policy, and current policies must match the catalogue. The legacy-v5 golden and current-policy rejection tests pass.
- Requested model modules: 80 tests, 8 sandbox failures: seven `test_codex_activity_execution` process-tracking outcomes and one `test_project_operational_qa` Unix-socket bind. The other four modules passed within the combined run. Primary native rerun required for both failing modules.
- Focused routing/review/risk/judgment/release run: 104 tests OK in 6.3 s; final digest-only recheck: 4 tests OK. Runtime release digest refreshed to `766f91664d6b63cdddf841e5a061c66011379df1b899d4cf925a90c97c539c3a`. Bridge happy-path probe could not complete here because `ps` is denied; the primary must rerun all `tests.test_bridge` natively. Ruff and `git diff --check` passed.

## Fix round 1 (2026-12-12)

- Native fix 1 follow-up: the shared contract assignment fixture now loads policy when constructed without `setUpClass`; the review verdict class and contracts module pass locally. AS-2's Astra count includes the two T1 verifier floors. T1 now compares the risk-selected verifier against its cell floor and keeps the stronger choice and its `risk_band`; the synthetic R3 fixture isolates per-risk selection, with an added floor interaction check. The shipped route golden was refreshed for 81 affected buckets, with old/new digests in assertions.md. Deterministic routing, risk, verdict and review-routing class: 109 tests OK in 4.3s; contracts: 51 tests OK in 3.7s. The review runner's stateful tests report `review_state_unavailable` in this sandbox and still need native verification. Metadata registration is deferred to the primary as directed.

- T1/AS-6: `test_judgment_review_verifier_floor_in_production_order` was red on low/medium code and design reviews (and high design); per-cell verifier floors now pass for confirmation, code, design, and security at every applicable risk, including the actual verifier child. Shipped golden changed in 105 buckets because the verifier is part of the route digest; exact old/new hashes are in assertions.md.
- R1: v5 loading and routing require an explicit replay flag; `test_v5_policy_is_replay_only_for_live_routing` proves the default live route rejects a v5 policy containing retired models. The v5 golden remains unchanged.
- A1/A2: v5 bounded coding pins six fixed tuples, and v5 high/critical routes compare to the historical golden. D1361 supersedes RT-RX-21 for v6 high/critical routes.
- A3: the legacy fallback allowlist refusal is tested again. A4: AS-2 wording now defers effort and cell changes to D1361. T2: the per-provider cell test is named as such. T3: Codex baseline alternatives remain provider-local; cross-provider Sonnet high escalation is in the coding ladder.
- Focused non-socket run: 58 tests passed in 7.074s. Ruff passed. No commit or socket run, per primary brief.
