# Existing assertions updated for 0.8.92

| Test | Old assertion | New assertion | Reason |
| --- | --- | --- | --- |
| `test_routing.RoutingTests.test_AS_1_astra_63_catalogue_capability` | The Astra 6.3 entry equals the Astra entry with the new ID and client alias. | The expected entry also has `minimum_client_version: "0.177.0"`. | CC-1 adds the catalogue capability. |
| `test_runtime_release.RuntimeReleaseTests.test_AS_5_astra_63_release_retains_previous_digest` | `VERSION == "0.8.91"` and the 0.8.91 entry equals the current runtime digest. | The 0.8.91 entry exists and equals its exact published digest. | AS-5 remains a historical release check. The current runtime assertion lives in the adjacent release test and the version-chain tests. |
| `test_s47d_claude.VersionRecordTests` | Version and last release key are 0.8.91, and the 0.8.91 digest equals the current runtime. | Version and last release key are 0.8.92, and the 0.8.92 digest equals the current runtime. The 0.8.91 entry is pinned to its published digest and compared to the current digest. | The new runtime ships as 0.8.92. |
| `test_upd0888_older_install_bytecode.VersionBumpTests` | Version is 0.8.91. | Version is 0.8.92. | The new runtime ships as 0.8.92. |

The D1361 route and golden assertions retain their expected values. Their policy fixtures supply a capable Codex build explicitly. The planning smoke assertions retain their previous expected values for that build and add the admitted build's expected fallback.

## Review 1 assertions

| Test | Assertion |
| --- | --- |
| `test_eligible_alternatives_use_each_models_resolved_client` | Codex 0.169.0 omits the gated Codex alternative and retains the ungated Claude alternative. When the test catalogue adds a Claude minimum, the Claude alternative passes or fails according to the Claude version. |
| `test_advertised_and_dispatched_verifiers_use_resolved_client` | Both routes carry the same complete fallback audit for an old or unknown Codex version, including when no snapshot exists. A capable client routes the configured verifier directly. |
| `test_verifier_substitution_preserves_the_floor_and_independence` | Both routes skip runnable Sol below the design-review floor and accept Astra on the other provider. If only Sol qualifies on client capability, both routes refuse, including when the project model list excludes the original Astra. |
| `test_dispatch_checks_resolved_client_before_claiming_or_launching` | With Codex 0.169.0, bridge dispatch refuses GPT-6.3-Astra before the durable claim and launcher call. GPT-6-Astra completes dispatch through the simulated launcher. |
| `test_learning_candidate_refuses_a_model_the_resolved_client_cannot_run` | Candidate application refuses GPT-6.3-Astra for unknown or old Codex versions and accepts it at 0.177.0. |

## Acceptance corrections 2

| Test | Old assertion or fixture | New assertion or fixture |
| --- | --- | --- |
| `test_project_driver` Claude child tests | Fake init and assistant frames reported a fixed Claude model. A different route model triggered `init_model_mismatch` before the behavior under test. | Fake frames report the selected route model. The existing assertions, including `claude_tool_not_allowed` and `rate_limit_event_invalid`, still require their original outcomes. |
| `test_b4t_takeover_store.FloorTests.test_a_store_written_by_this_build_refuses_earlier_releases_from_0868` | The store floor was `0.8.90`. The test required `HistoryError` for releases `0.8.68` through `0.8.89` and checked the final database bytes. | The store floor is `0.8.92`. The test requires `HistoryError` for earlier releases from `0.8.68` in `runtime-releases.json`, through `0.8.91`, and checks the database bytes after each refusal. |
