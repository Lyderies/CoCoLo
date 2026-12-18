# Existing assertion changes

## Native fix round 1 follow-up

- `test_AS_2_policy_references_astra_63_only`: exact current-policy Astra 6.3 count `19` -> `21`; T1 adds two verifier floors that name Astra 6.3. The legacy Astra count remains one.
- `test_a_codex_verifier_follows_the_workers_risk` and `test_the_verifier_record_states_the_risk_it_followed`: assertions unchanged. Their synthetic R3 policy now omits T1 cell floors so each risk-band selection is checked directly; production routing preserves `risk_band` even when a floor raises model or effort.

## 0.8.91 native bridge fixture follow-up (2026-12-12)

- Native follow-up to the two planning-route assertions below: `BridgeTestCase.setUp` now installs an inert `claude_agents_planner.md` definition alongside the researcher and implementation worker definitions. The planning route and its `route["model"] != "claude-haiku-5-5"` guard remain unchanged; the planner fixture removes the installed-artifact error. No assertion changes in this follow-up.
- `test_claude_usage_is_persisted_with_the_run`: default research route with a literal Haiku usage entry that can equal the requested model -> planning route with `route["model"]` as requested and a distinct, recognized Haiku helper. The helper assertion stays `["claude-haiku-5-5"]`; expected per-model usage keeps all three rows and derives the requested row from the route. A new inequality assertion guards the fixture's premise.
- `test_observations_and_usage_are_bound_to_the_run`: requested-model expectation `"gpt-6.1-sol"` -> `route["model"]`; every token, run-binding, and observation expectation stays the same.
- `test_reroute_or_model_mismatch_marks_the_result_unreviewed`: reroute `from_model="gpt-6.1-sol"` -> `route["model"]`; mismatch `model="gpt-6-luna"` -> Luna when different from the route, otherwise Sol. The unreviewed, rerouted, and semantic-verdict assertions stay the same.
- `test_model_fallback_after_init_is_unreviewed`: default research route with literal Haiku helper usage that can equal the requested model -> planning route with the requested model from `route["model"]` and distinct Haiku helper usage. The reviewed/rerouted assertion stays `(True, False)`, and the helper assertion stays `["claude-haiku-5-5"]`; a new inequality assertion guards the fixture's premise.

## Bridge follow-up (2026-12-12)

- `test_contracts.py` assignment model and effort: fixed `(gpt-6.1-sol, low)` -> `(route["model"], route["effort"])`; the fixture now follows the policy while each bounds, attempts, ownership and CLI assertion retains its original expected outcome.
- `test_learning_engine.py` installed Claude research route: `(claude, claude-opus-5-5, claude_agents_researcher)` -> `(claude, claude-haiku-5-5, claude_agents_researcher)` (interim Sonnet expectation replaced); D1361 `research.bounded_research` selects Haiku first for this exact task shape.
- `test_bridge.py` dispatch refusal assignment mismatch: fixed `claude-haiku-5-5` -> a Claude model different from `route["model"]`; the expected contract refusal and no-dispatch assertions remain unchanged.
- `test_bridge.py` two Codex host-result model assertions: fixed `gpt-6.1-sol` -> `route["model"]`; these check that the committed outcome records the selected route while preserving all lifecycle assertions.

- `test_review_task_routing.py` bounded_research cell: `research.bounded` -> `research.bounded_research`; the review remains exploration with independent judgment.
- `test_routing.py` mapped medium research route: `(gpt-6.1-sol, medium)` -> `(gpt-6-luna, high)`; that declared bounded research shape now selects its dedicated cell.
- `test_bridge.py` normal fake init model: fixed `claude-opus-5-5` -> `route["model"]`; mismatch case: fixed Sonnet -> a model different from the route. The mismatch outcome and failed-state assertions remain unchanged.
- `test_bridge.py` containment, usage record, committed outcome, CLI outcome, and Claude-primary lifecycle model assertions: fixed Opus -> `route["model"]` (Claude-primary routing expectation Opus -> Sonnet). These follow the selected route, while preserving assertions about the outcome, usage and custody.
- `test_bridge.py` reroute frames: fixed Sonnet -> model different from route; matching assistant and usage frames: fixed Opus -> route model. Reviewed/rerouted assertions remain unchanged.

Model changes below use `gpt-6.3-astra`; D1361 governs effort and cell changes. In particular, security moves from Astra high to 6.3 Astra medium.

## Review round 1 corrections

- RT-RX-21: D1361 supersedes its unchanged-route expectation for v6 high and critical routes; `test_high_critical_routes_are_unchanged` -> `test_v6_high_critical_routes_match_d1361_golden`. The archived v5 policy still compares to the unchanged v5 golden, including its high and critical subset.
- `test_policy_v6_loads_and_old_policy_still_routes`: v5 `model in legacy models` -> fixed `(codex, gpt-6-sol, medium)` for all six bounded coding cases; v5 loads and routes only with explicit replay.
- `test_worker_advertises_sonnet_verifier_for_codex_worker_low_medium` remains `(codex, gpt-6.1-sol, medium)` because its medium-complexity task uses coding exploratory. Coding judgment now uses high effort.
- `test_a_confirmation_and_a_security_review_route_differently_and_security_stays_strong`: confirmation verifier stays `(gpt-6.1-sol, medium)`; code and design review verifiers gain per-cell floors.
- `test_project_model_allowlist_skips_candidates`: the original no-candidate check remains; `test_legacy_fallback_stays_on_codex_and_obeys_configuration` now additionally expects `legacy fallback is not allowed` when the selected candidate is admitted but the fallback is excluded.
- `test_research_first_choices_for_every_review_type_and_risk` -> `test_per_provider_cell_first_choices_for_every_review_type_and_risk`: name states that its candidate sorting tests each provider cell, while the new verifier test retains production order.
- T3: `routes.families.coding.exploratory.alternatives` is a Codex baseline fallback list. Cross-provider escalation to Sonnet high is encoded in `escalation.ladders.coding` and tested by `test_confirmed_quality_failure_escalates_once_to_next_rung`; adding a Claude model to the Codex baseline alternatives would mix two routing mechanisms.

- `test_review_task_routing.py`: security worker route, review runner worker route, security provider candidate.
- `test_routing.py`: security route, hard end-to-end route, hard end-to-end candidate, security default candidate, duplicate candidate fixture.
- `test_routing_judgment.py`: high security worker, escalation ladder top rung, second failure top rung.
- `test_routing_risk.py`: shipped security worker.
- `test_routing.py` model vocabulary set: `{..., gpt-6-astra}` -> `{..., gpt-6-astra, gpt-6.3-astra}`; legacy model remains valid.
- `test_routing_judgment.py` high/critical golden comparison: `(legacy v5, shipped)` -> `(shipped)` because the current policy intentionally selects a new Astra model; the separate legacy-policy golden test remains.

## Shipped policy golden assertions

Each hash old -> new below reflects a route whose policy choice contains the new Astra model. The legacy v5 fixture stays unchanged.

- `default_codex_primary/research/low/2`: `8e3565b91ae26ca364141359d672022bb22beecce27e57f9acb9a2c9df884856` -> `7c07495a6fb740ada5327f371ed917642b89f8e049b26dbcc8540ef88c9e0f0a`
- `default_codex_primary/research/medium/2`: `95ff540462a85d41bb997eca59f59f296e088a969ee000a3602b9b1810add925` -> `a451c4a7d681d6dc76da997da184a5e411adfab3e0c9d8b941286c369985c0b6`
- `default_codex_primary/planning/low/1`: `0a4d14e201bf38ea8d8b1a165dc9852405ca445776343abd87bbcd50d0133741` -> `7d95f6a0ac970083e0010d1b45331bff2bc6ee40f6c6bfda23d493b7e756f1f4`
- `default_codex_primary/planning/low/2`: `5a1352c98471ad8d691e0522e9d6e3231efef979dcf594e6ba05b4a5a43508e0` -> `c335d59db253015c6b0f9e4e03997f52124eab867c704cec8d151de70c05ce77`
- `default_codex_primary/planning/medium/1`: `e21a43950ebd18eb15ade9b3905c337e7fb47acfb1b9e05611814795a6cabc65` -> `0dba3027af31686fa54bad483d822f7442c33812ed7b1177aacdfc2c45891ddd`
- `default_codex_primary/planning/medium/2`: `ffa3868ee23ea2e349d842d5bea4626bfafb7a8777673f57dd67239a4a7c7067` -> `45b71f5da7a01e44929146bd1c9716483d9604263f20f341238f8f896cd8141f`
- `default_codex_primary/coding/low/2`: `5dbc288a3311e8134dd6fd7434be35167719915641f8e69b4937bb68f6df01dd` -> `4b5303047c456a97794bb09db9725390c3f5896e35c521f5fe5bf9d5c194eef3`
- `default_codex_primary/coding/medium/1`: `a0dabf53e2499ea775e4c05c8c52033e5d8ebc0403cd4a48bfe7018def4be283` -> `ea8ba93175155eb8f75f8f911052ecf615860fae1ba007e285e5dd9f245c771f`
- `default_codex_primary/coding/medium/2`: `e75d7e3d86cecd39988ce033888617fbdf861c009a2a7a189227caf0391b0363` -> `d93bbb333d94495451fba683f3f1fe83010f1dc1665de2e454e37887c0d87ed1`
- `default_codex_primary/security/shapes`: `31b56c4b39ceed86499234f3da4a27b46884c08ce93010c3594d90f88431eacb` -> `8ca846617d23d58c6793ad32045fca978361aae5542fbd461d542c8d2b3ec860`
- `default_codex_primary/security/low/0`: `51473b16faf50fc38940c65cb57eabad913c00b64ab1c392bdf2db371d448c30` -> `b14cb2d836b5c4210aad86a1d816985e40d9fe23d3129a64d5cc13a107bce977`
- `default_codex_primary/security/low/1`: `51473b16faf50fc38940c65cb57eabad913c00b64ab1c392bdf2db371d448c30` -> `b14cb2d836b5c4210aad86a1d816985e40d9fe23d3129a64d5cc13a107bce977`
- `default_codex_primary/security/low/2`: `51473b16faf50fc38940c65cb57eabad913c00b64ab1c392bdf2db371d448c30` -> `b14cb2d836b5c4210aad86a1d816985e40d9fe23d3129a64d5cc13a107bce977`
- `default_codex_primary/security/medium/0`: `6ca533d4331c4ffd91d229756d1cceb180043aab213e65600d314f65b4c7fcb7` -> `4cf86267cdd13c83e247f59af7ee1ba7fb6d9d8df8554503a58e865d3848ab64`
- `default_codex_primary/security/medium/1`: `6ca533d4331c4ffd91d229756d1cceb180043aab213e65600d314f65b4c7fcb7` -> `4cf86267cdd13c83e247f59af7ee1ba7fb6d9d8df8554503a58e865d3848ab64`
- `default_codex_primary/security/medium/2`: `6ca533d4331c4ffd91d229756d1cceb180043aab213e65600d314f65b4c7fcb7` -> `4cf86267cdd13c83e247f59af7ee1ba7fb6d9d8df8554503a58e865d3848ab64`
- `default_codex_primary/security/high/0`: `8137c124108673197cd7f3f39884f4898ea183a4cf114378b4eb9b33c2b1afdd` -> `6deb83263f7d2970b73a0a4ee05c33ba5849303bc41d579696ee4eebd08c6a60`
- `default_codex_primary/security/high/1`: `8137c124108673197cd7f3f39884f4898ea183a4cf114378b4eb9b33c2b1afdd` -> `6deb83263f7d2970b73a0a4ee05c33ba5849303bc41d579696ee4eebd08c6a60`
- `default_codex_primary/security/high/2`: `8137c124108673197cd7f3f39884f4898ea183a4cf114378b4eb9b33c2b1afdd` -> `6deb83263f7d2970b73a0a4ee05c33ba5849303bc41d579696ee4eebd08c6a60`
- `default_codex_primary/security/critical/0`: `8137c124108673197cd7f3f39884f4898ea183a4cf114378b4eb9b33c2b1afdd` -> `6deb83263f7d2970b73a0a4ee05c33ba5849303bc41d579696ee4eebd08c6a60`
- `default_codex_primary/security/critical/1`: `8137c124108673197cd7f3f39884f4898ea183a4cf114378b4eb9b33c2b1afdd` -> `6deb83263f7d2970b73a0a4ee05c33ba5849303bc41d579696ee4eebd08c6a60`
- `default_codex_primary/security/critical/2`: `8137c124108673197cd7f3f39884f4898ea183a4cf114378b4eb9b33c2b1afdd` -> `6deb83263f7d2970b73a0a4ee05c33ba5849303bc41d579696ee4eebd08c6a60`
- `claude_primary/research/low/2`: `63363b4d17993cdd895c0242084efb3222e4601e6b144ee8e0200b368eb2d46a` -> `778eb72238c0c599207c0c99e2da83101c77c53671321b965b09f4ae253dc1ac`
- `claude_primary/research/medium/2`: `1e7ce120ca813ca355faf5eebd0c61d2b308867701f5dba0f5f5e950124b54b7` -> `89713c551c7477c22d0dc3e75d89671aa2d0df8957506a2e1db37cd460ded13a`
- `claude_primary/planning/low/2`: `dcf2e5835c18b8384b51614342662ad35d75fbeb8ab02b26268de07cb2ce3b71` -> `9e54d6d03589fa9fd51e7afdf477170087a4dae0c77d5e2e7a88bc04131820a3`
- `claude_primary/planning/medium/2`: `682c1d38a4663d85d3c097cb607836b6152b62e2a3ce0fa5704516d50b8f58cc` -> `0aa01d222827fe70ad154f920c3701dcbe5148d761e04d6daee5df6e79683399`
- `claude_primary/coding/low/2`: `55b1ae8366b5d368151f4d9638dfabad327c38946f3e0b9f8dce26e4a260e75b` -> `49b09e2f613fa291c5a30ce86fe50a05f743897813be83970f5abf75a4c65699`
- `claude_primary/coding/medium/2`: `4a2e1e637d3a137b4212a70553b087c47dddfbd4eb4f44c0185ec1a5a6766b72` -> `66bd0ebf17f0814740d1a1b63c6771589070821dc8129d363a4896084f176250`
- `claude_primary/security/shapes`: `1af9e4835f79cd5277a1334a76a287f2008be27484ad63b022e8c145e0cc6952` -> `be7dee183637bf00643e5420a73e7271d255e4131d2864707dda45ccd411d190`
- `claude_primary/security/low/0`: `4209f4351e67317a66f96146a1ea7340fcf68c1d9d353ae4a32da969c4427fb4` -> `97b9236880026f346c5b3cd1e1233f1559cd267cb2b509c7a75797903e710f8c`
- `claude_primary/security/low/1`: `4209f4351e67317a66f96146a1ea7340fcf68c1d9d353ae4a32da969c4427fb4` -> `97b9236880026f346c5b3cd1e1233f1559cd267cb2b509c7a75797903e710f8c`
- `claude_primary/security/low/2`: `4209f4351e67317a66f96146a1ea7340fcf68c1d9d353ae4a32da969c4427fb4` -> `97b9236880026f346c5b3cd1e1233f1559cd267cb2b509c7a75797903e710f8c`
- `claude_primary/security/medium/0`: `133da41553205d5e17b3e60e18ec33c52db60404a0c3c8abb8bba2866cb25c90` -> `fec48206d84b72b1ad5ab48844fbeb068ee18aa6c3e053840ffa504b8c2c9664`
- `claude_primary/security/medium/1`: `133da41553205d5e17b3e60e18ec33c52db60404a0c3c8abb8bba2866cb25c90` -> `fec48206d84b72b1ad5ab48844fbeb068ee18aa6c3e053840ffa504b8c2c9664`
- `claude_primary/security/medium/2`: `133da41553205d5e17b3e60e18ec33c52db60404a0c3c8abb8bba2866cb25c90` -> `fec48206d84b72b1ad5ab48844fbeb068ee18aa6c3e053840ffa504b8c2c9664`
- `claude_primary/security/high/0`: `0a6c4130b34d3412d410d7bc7cec3dcb225d331c5baff7120575f8421d6d8d8d` -> `68a59e412a95dc71ec0bc8b3c37da8f7f8216b25f2b3facb4a5e1331b4b48da4`
- `claude_primary/security/high/1`: `0a6c4130b34d3412d410d7bc7cec3dcb225d331c5baff7120575f8421d6d8d8d` -> `68a59e412a95dc71ec0bc8b3c37da8f7f8216b25f2b3facb4a5e1331b4b48da4`
- `claude_primary/security/high/2`: `0a6c4130b34d3412d410d7bc7cec3dcb225d331c5baff7120575f8421d6d8d8d` -> `68a59e412a95dc71ec0bc8b3c37da8f7f8216b25f2b3facb4a5e1331b4b48da4`
- `claude_primary/security/critical/0`: `0a6c4130b34d3412d410d7bc7cec3dcb225d331c5baff7120575f8421d6d8d8d` -> `68a59e412a95dc71ec0bc8b3c37da8f7f8216b25f2b3facb4a5e1331b4b48da4`
- `claude_primary/security/critical/1`: `0a6c4130b34d3412d410d7bc7cec3dcb225d331c5baff7120575f8421d6d8d8d` -> `68a59e412a95dc71ec0bc8b3c37da8f7f8216b25f2b3facb4a5e1331b4b48da4`
- `claude_primary/security/critical/2`: `0a6c4130b34d3412d410d7bc7cec3dcb225d331c5baff7120575f8421d6d8d8d` -> `68a59e412a95dc71ec0bc8b3c37da8f7f8216b25f2b3facb4a5e1331b4b48da4`
- `codex_primary_bridged/research/low/2`: `63363b4d17993cdd895c0242084efb3222e4601e6b144ee8e0200b368eb2d46a` -> `778eb72238c0c599207c0c99e2da83101c77c53671321b965b09f4ae253dc1ac`
- `codex_primary_bridged/research/medium/2`: `1e7ce120ca813ca355faf5eebd0c61d2b308867701f5dba0f5f5e950124b54b7` -> `89713c551c7477c22d0dc3e75d89671aa2d0df8957506a2e1db37cd460ded13a`
- `codex_primary_bridged/planning/low/2`: `dcf2e5835c18b8384b51614342662ad35d75fbeb8ab02b26268de07cb2ce3b71` -> `9e54d6d03589fa9fd51e7afdf477170087a4dae0c77d5e2e7a88bc04131820a3`
- `codex_primary_bridged/planning/medium/2`: `682c1d38a4663d85d3c097cb607836b6152b62e2a3ce0fa5704516d50b8f58cc` -> `0aa01d222827fe70ad154f920c3701dcbe5148d761e04d6daee5df6e79683399`
- `codex_primary_bridged/coding/low/2`: `55b1ae8366b5d368151f4d9638dfabad327c38946f3e0b9f8dce26e4a260e75b` -> `49b09e2f613fa291c5a30ce86fe50a05f743897813be83970f5abf75a4c65699`
- `codex_primary_bridged/coding/medium/2`: `4a2e1e637d3a137b4212a70553b087c47dddfbd4eb4f44c0185ec1a5a6766b72` -> `66bd0ebf17f0814740d1a1b63c6771589070821dc8129d363a4896084f176250`
- `codex_primary_bridged/security/shapes`: `1af9e4835f79cd5277a1334a76a287f2008be27484ad63b022e8c145e0cc6952` -> `be7dee183637bf00643e5420a73e7271d255e4131d2864707dda45ccd411d190`
- `codex_primary_bridged/security/low/0`: `4209f4351e67317a66f96146a1ea7340fcf68c1d9d353ae4a32da969c4427fb4` -> `97b9236880026f346c5b3cd1e1233f1559cd267cb2b509c7a75797903e710f8c`
- `codex_primary_bridged/security/low/1`: `4209f4351e67317a66f96146a1ea7340fcf68c1d9d353ae4a32da969c4427fb4` -> `97b9236880026f346c5b3cd1e1233f1559cd267cb2b509c7a75797903e710f8c`
- `codex_primary_bridged/security/low/2`: `4209f4351e67317a66f96146a1ea7340fcf68c1d9d353ae4a32da969c4427fb4` -> `97b9236880026f346c5b3cd1e1233f1559cd267cb2b509c7a75797903e710f8c`
- `codex_primary_bridged/security/medium/0`: `133da41553205d5e17b3e60e18ec33c52db60404a0c3c8abb8bba2866cb25c90` -> `fec48206d84b72b1ad5ab48844fbeb068ee18aa6c3e053840ffa504b8c2c9664`
- `codex_primary_bridged/security/medium/1`: `133da41553205d5e17b3e60e18ec33c52db60404a0c3c8abb8bba2866cb25c90` -> `fec48206d84b72b1ad5ab48844fbeb068ee18aa6c3e053840ffa504b8c2c9664`
- `codex_primary_bridged/security/medium/2`: `133da41553205d5e17b3e60e18ec33c52db60404a0c3c8abb8bba2866cb25c90` -> `fec48206d84b72b1ad5ab48844fbeb068ee18aa6c3e053840ffa504b8c2c9664`
- `codex_primary_bridged/security/high/0`: `0a6c4130b34d3412d410d7bc7cec3dcb225d331c5baff7120575f8421d6d8d8d` -> `68a59e412a95dc71ec0bc8b3c37da8f7f8216b25f2b3facb4a5e1331b4b48da4`
- `codex_primary_bridged/security/high/1`: `0a6c4130b34d3412d410d7bc7cec3dcb225d331c5baff7120575f8421d6d8d8d` -> `68a59e412a95dc71ec0bc8b3c37da8f7f8216b25f2b3facb4a5e1331b4b48da4`
- `codex_primary_bridged/security/high/2`: `0a6c4130b34d3412d410d7bc7cec3dcb225d331c5baff7120575f8421d6d8d8d` -> `68a59e412a95dc71ec0bc8b3c37da8f7f8216b25f2b3facb4a5e1331b4b48da4`
- `codex_primary_bridged/security/critical/0`: `0a6c4130b34d3412d410d7bc7cec3dcb225d331c5baff7120575f8421d6d8d8d` -> `68a59e412a95dc71ec0bc8b3c37da8f7f8216b25f2b3facb4a5e1331b4b48da4`
- `codex_primary_bridged/security/critical/1`: `0a6c4130b34d3412d410d7bc7cec3dcb225d331c5baff7120575f8421d6d8d8d` -> `68a59e412a95dc71ec0bc8b3c37da8f7f8216b25f2b3facb4a5e1331b4b48da4`
- `codex_primary_bridged/security/critical/2`: `0a6c4130b34d3412d410d7bc7cec3dcb225d331c5baff7120575f8421d6d8d8d` -> `68a59e412a95dc71ec0bc8b3c37da8f7f8216b25f2b3facb4a5e1331b4b48da4`

## Step 2 assertion ledger

The exact old -> new assertion edits below pin D1361 model and effort choices, provider order, escalation rungs, current fallback, and the catalogue-derived learning guard. The v5 legacy golden remains unchanged; its current-policy equality assertion changed because the two policy versions now intentionally choose different tiers. The v5 golden still checks its complete route cross product.

### Shipped policy golden hashes

- `claude_primary/coding/critical/0`: `d201c4c0da25160de10f628856880b0f7363cbd39a9ac630eab814023b7d9580` -> `b92ce8bd8c3089929dfe98d9f82565809291df357e7ef14e5a0e6af2a77d57b6`
- `claude_primary/coding/critical/1`: `d201c4c0da25160de10f628856880b0f7363cbd39a9ac630eab814023b7d9580` -> `b92ce8bd8c3089929dfe98d9f82565809291df357e7ef14e5a0e6af2a77d57b6`
- `claude_primary/coding/critical/2`: `d201c4c0da25160de10f628856880b0f7363cbd39a9ac630eab814023b7d9580` -> `b92ce8bd8c3089929dfe98d9f82565809291df357e7ef14e5a0e6af2a77d57b6`
- `claude_primary/coding/high/0`: `d201c4c0da25160de10f628856880b0f7363cbd39a9ac630eab814023b7d9580` -> `b92ce8bd8c3089929dfe98d9f82565809291df357e7ef14e5a0e6af2a77d57b6`
- `claude_primary/coding/high/1`: `d201c4c0da25160de10f628856880b0f7363cbd39a9ac630eab814023b7d9580` -> `b92ce8bd8c3089929dfe98d9f82565809291df357e7ef14e5a0e6af2a77d57b6`
- `claude_primary/coding/high/2`: `d201c4c0da25160de10f628856880b0f7363cbd39a9ac630eab814023b7d9580` -> `b92ce8bd8c3089929dfe98d9f82565809291df357e7ef14e5a0e6af2a77d57b6`
- `claude_primary/coding/low/0`: `010160d68dfb29df032153ae896eba4166fb58509335f751d4cf23c5946d12d0` -> `65db4ec507573c3ed41f989b56562079a2423860e815c81a3342e704cbb8df60`
- `claude_primary/coding/low/1`: `7c82bebefdfb79fa406420dd99f20e15e0ee0988a211c3a9e99a7b2542787906` -> `ce76a849f380bcd2366e0bbd19f0e9857a33e9b32f11136f1f8ced88821f1ef7`
- `claude_primary/coding/low/2`: `49b09e2f613fa291c5a30ce86fe50a05f743897813be83970f5abf75a4c65699` -> `3429dc8b8b5dfcd25de354aeaa1c55a49c79c8139bc3f9109cb2923a5e492f26`
- `claude_primary/coding/medium/0`: `f76388723f9f51fa63bbb9530c13f923d501cf0a4c6d710e38e50a08b641e0cb` -> `8f4cfacb463e3a1a82f0f8c0a511ec8b93a6a99b4d9950e54c72b43c1711a289`
- `claude_primary/coding/medium/1`: `2603af2e24aa640a26790e5961509b985530d681a18c9f4d5be277be3798b2ad` -> `31dacaaafb6ae05c7c1eaac8f0069daab2c0c2ab7a787ab7f8f34372aef5a852`
- `claude_primary/coding/medium/2`: `66bd0ebf17f0814740d1a1b63c6771589070821dc8129d363a4896084f176250` -> `e1b45d5a32090616e2a76b863f7f70cccbe803b4ea41743ad97bdfd94cf4c238`
- `claude_primary/coding/shapes`: `8e316cf9628f1ef001aec2bed64b3a295d845d5f1916a5d5d0e798d2d42ac49d` -> `6db748206c9862be04e33bade254c782605174b4f873ebec9f91f2c4330e26e3`
- `claude_primary/planning/critical/0`: `1eeb5f18a4aeda44febc88ab4e21c15c15af132c1735d822dc8b447460b1efa4` -> `77bba0d7d18664b711c57e534dcad446e51df668d5feb78c23a140bfe9fb6fea`
- `claude_primary/planning/critical/1`: `1eeb5f18a4aeda44febc88ab4e21c15c15af132c1735d822dc8b447460b1efa4` -> `77bba0d7d18664b711c57e534dcad446e51df668d5feb78c23a140bfe9fb6fea`
- `claude_primary/planning/critical/2`: `1eeb5f18a4aeda44febc88ab4e21c15c15af132c1735d822dc8b447460b1efa4` -> `77bba0d7d18664b711c57e534dcad446e51df668d5feb78c23a140bfe9fb6fea`
- `claude_primary/planning/high/0`: `1eeb5f18a4aeda44febc88ab4e21c15c15af132c1735d822dc8b447460b1efa4` -> `77bba0d7d18664b711c57e534dcad446e51df668d5feb78c23a140bfe9fb6fea`
- `claude_primary/planning/high/1`: `1eeb5f18a4aeda44febc88ab4e21c15c15af132c1735d822dc8b447460b1efa4` -> `77bba0d7d18664b711c57e534dcad446e51df668d5feb78c23a140bfe9fb6fea`
- `claude_primary/planning/high/2`: `1eeb5f18a4aeda44febc88ab4e21c15c15af132c1735d822dc8b447460b1efa4` -> `77bba0d7d18664b711c57e534dcad446e51df668d5feb78c23a140bfe9fb6fea`
- `claude_primary/planning/low/0`: `fd8759ae30b28bcaec3cb41b487e60a88cc080bc6958e766d955c0b0270dd08d` -> `e424bc8b56616f64de349b69888639c6dac3e63f311f4a835bcebf10fca56ce8`
- `claude_primary/planning/low/1`: `ef3591923d87b1107267d293ee08788b9ac043568d0bdc01f94c2f347e7b9d22` -> `08047c3db9e33ec0b7cbab02da784f4b9f025222258ba894941368df6f19df96`
- `claude_primary/planning/low/2`: `9e54d6d03589fa9fd51e7afdf477170087a4dae0c77d5e2e7a88bc04131820a3` -> `69afd2fb9f767ba2567c30327f48e0905c578c6fa677faeba83b9c6065ab664c`
- `claude_primary/planning/medium/0`: `9686f7a4686e987fc964b88b11648e349f3996a39eceb1ddfc73b3b5196ee9b4` -> `85240e1c9df33f33e3b0746d94fd51c0b6d71cdc566de8119b4f87238bc53daa`
- `claude_primary/planning/medium/1`: `f4622c38a1d7047f5886152b6642f7a23dd550073899d937ee0065157bca3dfb` -> `c4e112e132debe60accec24558c1ab64f66b3dc49805d36f9783aac79fe59353`
- `claude_primary/planning/medium/2`: `0aa01d222827fe70ad154f920c3701dcbe5148d761e04d6daee5df6e79683399` -> `92c9e7f8c265aca905a6cd634f6b2fb6daf0d3716602d838db9e474eb93698cf`
- `claude_primary/planning/shapes`: `94f1b90fbbcdc1bf30f691dc0bce8b2d72bbb05ad50928ae23d1950101545436` -> `32c7c2731debc67882c3af17910d868361cbdc647c55628c59bbf74147ea6646`
- `claude_primary/research/critical/0`: `f29a28d8579b6f9d603f61f38d522472533d068d53aa10a4241d99240987d345` -> `ce67de94e9fcd5c664526516065d6c4895602c0729fc23c4de967b48f7de39a2`
- `claude_primary/research/critical/1`: `f29a28d8579b6f9d603f61f38d522472533d068d53aa10a4241d99240987d345` -> `ce67de94e9fcd5c664526516065d6c4895602c0729fc23c4de967b48f7de39a2`
- `claude_primary/research/critical/2`: `f29a28d8579b6f9d603f61f38d522472533d068d53aa10a4241d99240987d345` -> `ce67de94e9fcd5c664526516065d6c4895602c0729fc23c4de967b48f7de39a2`
- `claude_primary/research/high/0`: `f29a28d8579b6f9d603f61f38d522472533d068d53aa10a4241d99240987d345` -> `ce67de94e9fcd5c664526516065d6c4895602c0729fc23c4de967b48f7de39a2`
- `claude_primary/research/high/1`: `f29a28d8579b6f9d603f61f38d522472533d068d53aa10a4241d99240987d345` -> `ce67de94e9fcd5c664526516065d6c4895602c0729fc23c4de967b48f7de39a2`
- `claude_primary/research/high/2`: `f29a28d8579b6f9d603f61f38d522472533d068d53aa10a4241d99240987d345` -> `ce67de94e9fcd5c664526516065d6c4895602c0729fc23c4de967b48f7de39a2`
- `claude_primary/research/low/0`: `e1f8beecc196f6ecee4a109e66fd04ee9c45f1d275444f71e1c2695f16825eb1` -> `b161de6b855efc6f034dacd564a3e005304837c454dfedab9ff87e78c1c39744`
- `claude_primary/research/low/1`: `730813e5120992793f0c8cd47dbe721ce5d9078c4389d715529b049dae918342` -> `e16eea831aa0e31651b8a3473024817d5e564e9e961111ca9f676a017ade8bc1`
- `claude_primary/research/low/2`: `778eb72238c0c599207c0c99e2da83101c77c53671321b965b09f4ae253dc1ac` -> `9bd32b702c96dc7c6db148a3f2828e02ce919e9880f5c89f74aa9828c6bdb34a`
- `claude_primary/research/medium/0`: `c3624faff5143e2647623860749e89b117b37511b5dc7123a6d53cafae9d0ce1` -> `9e82ae82191692c2866cc606a2f385a1d4e1b02cccca799f8e5bc09cbf678258`
- `claude_primary/research/medium/1`: `641f156a60ee6cb89e4217bb831c9b0eeadd0e35caec1195366f04f3dfe6dce7` -> `0dec0d2df2f40a195124edc7d18ac1e08aedfd70558c0783590232e9a97f13a1`
- `claude_primary/research/medium/2`: `89713c551c7477c22d0dc3e75d89671aa2d0df8957506a2e1db37cd460ded13a` -> `78cb9cc73ed6020e2413fe044aae2ab11562ea1ed8f46803c2e8b316e70fa8e7`
- `claude_primary/research/shapes`: `842d36b084d58105e4167d7354433102b20ddb35e8711fbf3f0b470b35950afd` -> `c535b12aa6942f8b9bbd179d410b626ee7f8f44f67112f0016d0d8d4631986ca`
- `claude_primary/security/critical/0`: `68a59e412a95dc71ec0bc8b3c37da8f7f8216b25f2b3facb4a5e1331b4b48da4` -> `a5b06c0b6d9cbcff210647b54db41507aacec51f3c4ae0e8072281844bd84126`
- `claude_primary/security/critical/1`: `68a59e412a95dc71ec0bc8b3c37da8f7f8216b25f2b3facb4a5e1331b4b48da4` -> `a5b06c0b6d9cbcff210647b54db41507aacec51f3c4ae0e8072281844bd84126`
- `claude_primary/security/critical/2`: `68a59e412a95dc71ec0bc8b3c37da8f7f8216b25f2b3facb4a5e1331b4b48da4` -> `a5b06c0b6d9cbcff210647b54db41507aacec51f3c4ae0e8072281844bd84126`
- `claude_primary/security/high/0`: `68a59e412a95dc71ec0bc8b3c37da8f7f8216b25f2b3facb4a5e1331b4b48da4` -> `a5b06c0b6d9cbcff210647b54db41507aacec51f3c4ae0e8072281844bd84126`
- `claude_primary/security/high/1`: `68a59e412a95dc71ec0bc8b3c37da8f7f8216b25f2b3facb4a5e1331b4b48da4` -> `a5b06c0b6d9cbcff210647b54db41507aacec51f3c4ae0e8072281844bd84126`
- `claude_primary/security/high/2`: `68a59e412a95dc71ec0bc8b3c37da8f7f8216b25f2b3facb4a5e1331b4b48da4` -> `a5b06c0b6d9cbcff210647b54db41507aacec51f3c4ae0e8072281844bd84126`
- `claude_primary/security/low/0`: `97b9236880026f346c5b3cd1e1233f1559cd267cb2b509c7a75797903e710f8c` -> `c5807e1b6884a4e4a1abc267564439c3844ea304d141deca07cd22a504d4fab4`
- `claude_primary/security/low/1`: `97b9236880026f346c5b3cd1e1233f1559cd267cb2b509c7a75797903e710f8c` -> `c5807e1b6884a4e4a1abc267564439c3844ea304d141deca07cd22a504d4fab4`
- `claude_primary/security/low/2`: `97b9236880026f346c5b3cd1e1233f1559cd267cb2b509c7a75797903e710f8c` -> `c5807e1b6884a4e4a1abc267564439c3844ea304d141deca07cd22a504d4fab4`
- `claude_primary/security/medium/0`: `fec48206d84b72b1ad5ab48844fbeb068ee18aa6c3e053840ffa504b8c2c9664` -> `ccd7876145784499e30150f6b15f0be3befd53f7f88c3f36c53a4e63f1a9121c`
- `claude_primary/security/medium/1`: `fec48206d84b72b1ad5ab48844fbeb068ee18aa6c3e053840ffa504b8c2c9664` -> `ccd7876145784499e30150f6b15f0be3befd53f7f88c3f36c53a4e63f1a9121c`
- `claude_primary/security/medium/2`: `fec48206d84b72b1ad5ab48844fbeb068ee18aa6c3e053840ffa504b8c2c9664` -> `ccd7876145784499e30150f6b15f0be3befd53f7f88c3f36c53a4e63f1a9121c`
- `claude_primary/security/shapes`: `be7dee183637bf00643e5420a73e7271d255e4131d2864707dda45ccd411d190` -> `7f88d043463970e41a94712e15ae46f7774f19aec242888b1bb27c39a78a5774`
- `claude_primary/verification/critical/0`: `c3b900547491549c07ef07e53bcffb593774f8501fdae52805eaa55ca71b43c7` -> `720cc4620b0005d9b685e236cc343ce3943a86943074a5ade10e73a78dfd6ac1`
- `claude_primary/verification/critical/1`: `c3b900547491549c07ef07e53bcffb593774f8501fdae52805eaa55ca71b43c7` -> `720cc4620b0005d9b685e236cc343ce3943a86943074a5ade10e73a78dfd6ac1`
- `claude_primary/verification/critical/2`: `c3b900547491549c07ef07e53bcffb593774f8501fdae52805eaa55ca71b43c7` -> `720cc4620b0005d9b685e236cc343ce3943a86943074a5ade10e73a78dfd6ac1`
- `claude_primary/verification/high/0`: `c3b900547491549c07ef07e53bcffb593774f8501fdae52805eaa55ca71b43c7` -> `720cc4620b0005d9b685e236cc343ce3943a86943074a5ade10e73a78dfd6ac1`
- `claude_primary/verification/high/1`: `c3b900547491549c07ef07e53bcffb593774f8501fdae52805eaa55ca71b43c7` -> `720cc4620b0005d9b685e236cc343ce3943a86943074a5ade10e73a78dfd6ac1`
- `claude_primary/verification/high/2`: `c3b900547491549c07ef07e53bcffb593774f8501fdae52805eaa55ca71b43c7` -> `720cc4620b0005d9b685e236cc343ce3943a86943074a5ade10e73a78dfd6ac1`
- `claude_primary/verification/low/0`: `2453d41f5a887ae6c2d3e3eeb8a8f73ff8379f5b8c0d8fecbd5830117265dc7d` -> `f5f1cf4fcc8cb451c69b84a0d1b82ac1887ac4349095330da2b0db777f9cc8dc`
- `claude_primary/verification/low/1`: `2453d41f5a887ae6c2d3e3eeb8a8f73ff8379f5b8c0d8fecbd5830117265dc7d` -> `f5f1cf4fcc8cb451c69b84a0d1b82ac1887ac4349095330da2b0db777f9cc8dc`
- `claude_primary/verification/low/2`: `2453d41f5a887ae6c2d3e3eeb8a8f73ff8379f5b8c0d8fecbd5830117265dc7d` -> `f5f1cf4fcc8cb451c69b84a0d1b82ac1887ac4349095330da2b0db777f9cc8dc`
- `claude_primary/verification/medium/0`: `82b6a810ed00c467f96397a41a9282bcd9a145ea08bff3555f5dae2341ba1f8c` -> `0fb89333158f1dac4ff22914cec632382dab7300c4b4d38e222176686075dd2d`
- `claude_primary/verification/medium/1`: `82b6a810ed00c467f96397a41a9282bcd9a145ea08bff3555f5dae2341ba1f8c` -> `0fb89333158f1dac4ff22914cec632382dab7300c4b4d38e222176686075dd2d`
- `claude_primary/verification/medium/2`: `82b6a810ed00c467f96397a41a9282bcd9a145ea08bff3555f5dae2341ba1f8c` -> `0fb89333158f1dac4ff22914cec632382dab7300c4b4d38e222176686075dd2d`
- `claude_primary/verification/shapes`: `84c2eda33830510144ab9f03bb6e9e180472306a059beca672486dd08a9dbafa` -> `2278a32f4a5ee823ccb09c950745d5b3c03e1b151db61798ec27364fac6ccd10`
- `codex_primary_bridged/coding/critical/0`: `d201c4c0da25160de10f628856880b0f7363cbd39a9ac630eab814023b7d9580` -> `b92ce8bd8c3089929dfe98d9f82565809291df357e7ef14e5a0e6af2a77d57b6`
- `codex_primary_bridged/coding/critical/1`: `d201c4c0da25160de10f628856880b0f7363cbd39a9ac630eab814023b7d9580` -> `b92ce8bd8c3089929dfe98d9f82565809291df357e7ef14e5a0e6af2a77d57b6`
- `codex_primary_bridged/coding/critical/2`: `d201c4c0da25160de10f628856880b0f7363cbd39a9ac630eab814023b7d9580` -> `b92ce8bd8c3089929dfe98d9f82565809291df357e7ef14e5a0e6af2a77d57b6`
- `codex_primary_bridged/coding/high/0`: `d201c4c0da25160de10f628856880b0f7363cbd39a9ac630eab814023b7d9580` -> `b92ce8bd8c3089929dfe98d9f82565809291df357e7ef14e5a0e6af2a77d57b6`
- `codex_primary_bridged/coding/high/1`: `d201c4c0da25160de10f628856880b0f7363cbd39a9ac630eab814023b7d9580` -> `b92ce8bd8c3089929dfe98d9f82565809291df357e7ef14e5a0e6af2a77d57b6`
- `codex_primary_bridged/coding/high/2`: `d201c4c0da25160de10f628856880b0f7363cbd39a9ac630eab814023b7d9580` -> `b92ce8bd8c3089929dfe98d9f82565809291df357e7ef14e5a0e6af2a77d57b6`
- `codex_primary_bridged/coding/low/0`: `010160d68dfb29df032153ae896eba4166fb58509335f751d4cf23c5946d12d0` -> `65db4ec507573c3ed41f989b56562079a2423860e815c81a3342e704cbb8df60`
- `codex_primary_bridged/coding/low/1`: `7c82bebefdfb79fa406420dd99f20e15e0ee0988a211c3a9e99a7b2542787906` -> `ce76a849f380bcd2366e0bbd19f0e9857a33e9b32f11136f1f8ced88821f1ef7`
- `codex_primary_bridged/coding/low/2`: `49b09e2f613fa291c5a30ce86fe50a05f743897813be83970f5abf75a4c65699` -> `3429dc8b8b5dfcd25de354aeaa1c55a49c79c8139bc3f9109cb2923a5e492f26`
- `codex_primary_bridged/coding/medium/0`: `f76388723f9f51fa63bbb9530c13f923d501cf0a4c6d710e38e50a08b641e0cb` -> `8f4cfacb463e3a1a82f0f8c0a511ec8b93a6a99b4d9950e54c72b43c1711a289`
- `codex_primary_bridged/coding/medium/1`: `2603af2e24aa640a26790e5961509b985530d681a18c9f4d5be277be3798b2ad` -> `31dacaaafb6ae05c7c1eaac8f0069daab2c0c2ab7a787ab7f8f34372aef5a852`
- `codex_primary_bridged/coding/medium/2`: `66bd0ebf17f0814740d1a1b63c6771589070821dc8129d363a4896084f176250` -> `e1b45d5a32090616e2a76b863f7f70cccbe803b4ea41743ad97bdfd94cf4c238`
- `codex_primary_bridged/coding/shapes`: `8e316cf9628f1ef001aec2bed64b3a295d845d5f1916a5d5d0e798d2d42ac49d` -> `6db748206c9862be04e33bade254c782605174b4f873ebec9f91f2c4330e26e3`
- `codex_primary_bridged/planning/critical/0`: `1eeb5f18a4aeda44febc88ab4e21c15c15af132c1735d822dc8b447460b1efa4` -> `77bba0d7d18664b711c57e534dcad446e51df668d5feb78c23a140bfe9fb6fea`
- `codex_primary_bridged/planning/critical/1`: `1eeb5f18a4aeda44febc88ab4e21c15c15af132c1735d822dc8b447460b1efa4` -> `77bba0d7d18664b711c57e534dcad446e51df668d5feb78c23a140bfe9fb6fea`
- `codex_primary_bridged/planning/critical/2`: `1eeb5f18a4aeda44febc88ab4e21c15c15af132c1735d822dc8b447460b1efa4` -> `77bba0d7d18664b711c57e534dcad446e51df668d5feb78c23a140bfe9fb6fea`
- `codex_primary_bridged/planning/high/0`: `1eeb5f18a4aeda44febc88ab4e21c15c15af132c1735d822dc8b447460b1efa4` -> `77bba0d7d18664b711c57e534dcad446e51df668d5feb78c23a140bfe9fb6fea`
- `codex_primary_bridged/planning/high/1`: `1eeb5f18a4aeda44febc88ab4e21c15c15af132c1735d822dc8b447460b1efa4` -> `77bba0d7d18664b711c57e534dcad446e51df668d5feb78c23a140bfe9fb6fea`
- `codex_primary_bridged/planning/high/2`: `1eeb5f18a4aeda44febc88ab4e21c15c15af132c1735d822dc8b447460b1efa4` -> `77bba0d7d18664b711c57e534dcad446e51df668d5feb78c23a140bfe9fb6fea`
- `codex_primary_bridged/planning/low/0`: `fd8759ae30b28bcaec3cb41b487e60a88cc080bc6958e766d955c0b0270dd08d` -> `e424bc8b56616f64de349b69888639c6dac3e63f311f4a835bcebf10fca56ce8`
- `codex_primary_bridged/planning/low/1`: `ef3591923d87b1107267d293ee08788b9ac043568d0bdc01f94c2f347e7b9d22` -> `08047c3db9e33ec0b7cbab02da784f4b9f025222258ba894941368df6f19df96`
- `codex_primary_bridged/planning/low/2`: `9e54d6d03589fa9fd51e7afdf477170087a4dae0c77d5e2e7a88bc04131820a3` -> `69afd2fb9f767ba2567c30327f48e0905c578c6fa677faeba83b9c6065ab664c`
- `codex_primary_bridged/planning/medium/0`: `9686f7a4686e987fc964b88b11648e349f3996a39eceb1ddfc73b3b5196ee9b4` -> `85240e1c9df33f33e3b0746d94fd51c0b6d71cdc566de8119b4f87238bc53daa`
- `codex_primary_bridged/planning/medium/1`: `f4622c38a1d7047f5886152b6642f7a23dd550073899d937ee0065157bca3dfb` -> `c4e112e132debe60accec24558c1ab64f66b3dc49805d36f9783aac79fe59353`
- `codex_primary_bridged/planning/medium/2`: `0aa01d222827fe70ad154f920c3701dcbe5148d761e04d6daee5df6e79683399` -> `92c9e7f8c265aca905a6cd634f6b2fb6daf0d3716602d838db9e474eb93698cf`
- `codex_primary_bridged/planning/shapes`: `94f1b90fbbcdc1bf30f691dc0bce8b2d72bbb05ad50928ae23d1950101545436` -> `32c7c2731debc67882c3af17910d868361cbdc647c55628c59bbf74147ea6646`
- `codex_primary_bridged/research/critical/0`: `f29a28d8579b6f9d603f61f38d522472533d068d53aa10a4241d99240987d345` -> `ce67de94e9fcd5c664526516065d6c4895602c0729fc23c4de967b48f7de39a2`
- `codex_primary_bridged/research/critical/1`: `f29a28d8579b6f9d603f61f38d522472533d068d53aa10a4241d99240987d345` -> `ce67de94e9fcd5c664526516065d6c4895602c0729fc23c4de967b48f7de39a2`
- `codex_primary_bridged/research/critical/2`: `f29a28d8579b6f9d603f61f38d522472533d068d53aa10a4241d99240987d345` -> `ce67de94e9fcd5c664526516065d6c4895602c0729fc23c4de967b48f7de39a2`
- `codex_primary_bridged/research/high/0`: `f29a28d8579b6f9d603f61f38d522472533d068d53aa10a4241d99240987d345` -> `ce67de94e9fcd5c664526516065d6c4895602c0729fc23c4de967b48f7de39a2`
- `codex_primary_bridged/research/high/1`: `f29a28d8579b6f9d603f61f38d522472533d068d53aa10a4241d99240987d345` -> `ce67de94e9fcd5c664526516065d6c4895602c0729fc23c4de967b48f7de39a2`
- `codex_primary_bridged/research/high/2`: `f29a28d8579b6f9d603f61f38d522472533d068d53aa10a4241d99240987d345` -> `ce67de94e9fcd5c664526516065d6c4895602c0729fc23c4de967b48f7de39a2`
- `codex_primary_bridged/research/low/0`: `e1f8beecc196f6ecee4a109e66fd04ee9c45f1d275444f71e1c2695f16825eb1` -> `b161de6b855efc6f034dacd564a3e005304837c454dfedab9ff87e78c1c39744`
- `codex_primary_bridged/research/low/1`: `730813e5120992793f0c8cd47dbe721ce5d9078c4389d715529b049dae918342` -> `e16eea831aa0e31651b8a3473024817d5e564e9e961111ca9f676a017ade8bc1`
- `codex_primary_bridged/research/low/2`: `778eb72238c0c599207c0c99e2da83101c77c53671321b965b09f4ae253dc1ac` -> `9bd32b702c96dc7c6db148a3f2828e02ce919e9880f5c89f74aa9828c6bdb34a`
- `codex_primary_bridged/research/medium/0`: `c3624faff5143e2647623860749e89b117b37511b5dc7123a6d53cafae9d0ce1` -> `9e82ae82191692c2866cc606a2f385a1d4e1b02cccca799f8e5bc09cbf678258`
- `codex_primary_bridged/research/medium/1`: `641f156a60ee6cb89e4217bb831c9b0eeadd0e35caec1195366f04f3dfe6dce7` -> `0dec0d2df2f40a195124edc7d18ac1e08aedfd70558c0783590232e9a97f13a1`
- `codex_primary_bridged/research/medium/2`: `89713c551c7477c22d0dc3e75d89671aa2d0df8957506a2e1db37cd460ded13a` -> `78cb9cc73ed6020e2413fe044aae2ab11562ea1ed8f46803c2e8b316e70fa8e7`
- `codex_primary_bridged/research/shapes`: `842d36b084d58105e4167d7354433102b20ddb35e8711fbf3f0b470b35950afd` -> `c535b12aa6942f8b9bbd179d410b626ee7f8f44f67112f0016d0d8d4631986ca`
- `codex_primary_bridged/security/critical/0`: `68a59e412a95dc71ec0bc8b3c37da8f7f8216b25f2b3facb4a5e1331b4b48da4` -> `a5b06c0b6d9cbcff210647b54db41507aacec51f3c4ae0e8072281844bd84126`
- `codex_primary_bridged/security/critical/1`: `68a59e412a95dc71ec0bc8b3c37da8f7f8216b25f2b3facb4a5e1331b4b48da4` -> `a5b06c0b6d9cbcff210647b54db41507aacec51f3c4ae0e8072281844bd84126`
- `codex_primary_bridged/security/critical/2`: `68a59e412a95dc71ec0bc8b3c37da8f7f8216b25f2b3facb4a5e1331b4b48da4` -> `a5b06c0b6d9cbcff210647b54db41507aacec51f3c4ae0e8072281844bd84126`
- `codex_primary_bridged/security/high/0`: `68a59e412a95dc71ec0bc8b3c37da8f7f8216b25f2b3facb4a5e1331b4b48da4` -> `a5b06c0b6d9cbcff210647b54db41507aacec51f3c4ae0e8072281844bd84126`
- `codex_primary_bridged/security/high/1`: `68a59e412a95dc71ec0bc8b3c37da8f7f8216b25f2b3facb4a5e1331b4b48da4` -> `a5b06c0b6d9cbcff210647b54db41507aacec51f3c4ae0e8072281844bd84126`
- `codex_primary_bridged/security/high/2`: `68a59e412a95dc71ec0bc8b3c37da8f7f8216b25f2b3facb4a5e1331b4b48da4` -> `a5b06c0b6d9cbcff210647b54db41507aacec51f3c4ae0e8072281844bd84126`
- `codex_primary_bridged/security/low/0`: `97b9236880026f346c5b3cd1e1233f1559cd267cb2b509c7a75797903e710f8c` -> `c5807e1b6884a4e4a1abc267564439c3844ea304d141deca07cd22a504d4fab4`
- `codex_primary_bridged/security/low/1`: `97b9236880026f346c5b3cd1e1233f1559cd267cb2b509c7a75797903e710f8c` -> `c5807e1b6884a4e4a1abc267564439c3844ea304d141deca07cd22a504d4fab4`
- `codex_primary_bridged/security/low/2`: `97b9236880026f346c5b3cd1e1233f1559cd267cb2b509c7a75797903e710f8c` -> `c5807e1b6884a4e4a1abc267564439c3844ea304d141deca07cd22a504d4fab4`
- `codex_primary_bridged/security/medium/0`: `fec48206d84b72b1ad5ab48844fbeb068ee18aa6c3e053840ffa504b8c2c9664` -> `ccd7876145784499e30150f6b15f0be3befd53f7f88c3f36c53a4e63f1a9121c`
- `codex_primary_bridged/security/medium/1`: `fec48206d84b72b1ad5ab48844fbeb068ee18aa6c3e053840ffa504b8c2c9664` -> `ccd7876145784499e30150f6b15f0be3befd53f7f88c3f36c53a4e63f1a9121c`
- `codex_primary_bridged/security/medium/2`: `fec48206d84b72b1ad5ab48844fbeb068ee18aa6c3e053840ffa504b8c2c9664` -> `ccd7876145784499e30150f6b15f0be3befd53f7f88c3f36c53a4e63f1a9121c`
- `codex_primary_bridged/security/shapes`: `be7dee183637bf00643e5420a73e7271d255e4131d2864707dda45ccd411d190` -> `7f88d043463970e41a94712e15ae46f7774f19aec242888b1bb27c39a78a5774`
- `codex_primary_bridged/verification/critical/0`: `c3b900547491549c07ef07e53bcffb593774f8501fdae52805eaa55ca71b43c7` -> `720cc4620b0005d9b685e236cc343ce3943a86943074a5ade10e73a78dfd6ac1`
- `codex_primary_bridged/verification/critical/1`: `c3b900547491549c07ef07e53bcffb593774f8501fdae52805eaa55ca71b43c7` -> `720cc4620b0005d9b685e236cc343ce3943a86943074a5ade10e73a78dfd6ac1`
- `codex_primary_bridged/verification/critical/2`: `c3b900547491549c07ef07e53bcffb593774f8501fdae52805eaa55ca71b43c7` -> `720cc4620b0005d9b685e236cc343ce3943a86943074a5ade10e73a78dfd6ac1`
- `codex_primary_bridged/verification/high/0`: `c3b900547491549c07ef07e53bcffb593774f8501fdae52805eaa55ca71b43c7` -> `720cc4620b0005d9b685e236cc343ce3943a86943074a5ade10e73a78dfd6ac1`
- `codex_primary_bridged/verification/high/1`: `c3b900547491549c07ef07e53bcffb593774f8501fdae52805eaa55ca71b43c7` -> `720cc4620b0005d9b685e236cc343ce3943a86943074a5ade10e73a78dfd6ac1`
- `codex_primary_bridged/verification/high/2`: `c3b900547491549c07ef07e53bcffb593774f8501fdae52805eaa55ca71b43c7` -> `720cc4620b0005d9b685e236cc343ce3943a86943074a5ade10e73a78dfd6ac1`
- `codex_primary_bridged/verification/low/0`: `2453d41f5a887ae6c2d3e3eeb8a8f73ff8379f5b8c0d8fecbd5830117265dc7d` -> `f5f1cf4fcc8cb451c69b84a0d1b82ac1887ac4349095330da2b0db777f9cc8dc`
- `codex_primary_bridged/verification/low/1`: `2453d41f5a887ae6c2d3e3eeb8a8f73ff8379f5b8c0d8fecbd5830117265dc7d` -> `f5f1cf4fcc8cb451c69b84a0d1b82ac1887ac4349095330da2b0db777f9cc8dc`
- `codex_primary_bridged/verification/low/2`: `2453d41f5a887ae6c2d3e3eeb8a8f73ff8379f5b8c0d8fecbd5830117265dc7d` -> `f5f1cf4fcc8cb451c69b84a0d1b82ac1887ac4349095330da2b0db777f9cc8dc`
- `codex_primary_bridged/verification/medium/0`: `82b6a810ed00c467f96397a41a9282bcd9a145ea08bff3555f5dae2341ba1f8c` -> `0fb89333158f1dac4ff22914cec632382dab7300c4b4d38e222176686075dd2d`
- `codex_primary_bridged/verification/medium/1`: `82b6a810ed00c467f96397a41a9282bcd9a145ea08bff3555f5dae2341ba1f8c` -> `0fb89333158f1dac4ff22914cec632382dab7300c4b4d38e222176686075dd2d`
- `codex_primary_bridged/verification/medium/2`: `82b6a810ed00c467f96397a41a9282bcd9a145ea08bff3555f5dae2341ba1f8c` -> `0fb89333158f1dac4ff22914cec632382dab7300c4b4d38e222176686075dd2d`
- `codex_primary_bridged/verification/shapes`: `84c2eda33830510144ab9f03bb6e9e180472306a059beca672486dd08a9dbafa` -> `2278a32f4a5ee823ccb09c950745d5b3c03e1b151db61798ec27364fac6ccd10`
- `default_codex_primary/coding/critical/0`: `970a5ddd3c48004dbccd045fd80d253945c569af2da15b2d635d08a4de267817` -> `91ad1a8b2331697ef33f777bd55cbc6cb766e29f9082253c0d5083863490ea82`
- `default_codex_primary/coding/critical/1`: `970a5ddd3c48004dbccd045fd80d253945c569af2da15b2d635d08a4de267817` -> `91ad1a8b2331697ef33f777bd55cbc6cb766e29f9082253c0d5083863490ea82`
- `default_codex_primary/coding/critical/2`: `970a5ddd3c48004dbccd045fd80d253945c569af2da15b2d635d08a4de267817` -> `91ad1a8b2331697ef33f777bd55cbc6cb766e29f9082253c0d5083863490ea82`
- `default_codex_primary/coding/high/0`: `970a5ddd3c48004dbccd045fd80d253945c569af2da15b2d635d08a4de267817` -> `91ad1a8b2331697ef33f777bd55cbc6cb766e29f9082253c0d5083863490ea82`
- `default_codex_primary/coding/high/1`: `970a5ddd3c48004dbccd045fd80d253945c569af2da15b2d635d08a4de267817` -> `91ad1a8b2331697ef33f777bd55cbc6cb766e29f9082253c0d5083863490ea82`
- `default_codex_primary/coding/high/2`: `970a5ddd3c48004dbccd045fd80d253945c569af2da15b2d635d08a4de267817` -> `91ad1a8b2331697ef33f777bd55cbc6cb766e29f9082253c0d5083863490ea82`
- `default_codex_primary/coding/low/0`: `a65605ae9ce906b90471efd6962e6cc0c98042f3f66894a761b3f97bebfac52d` -> `dce4771483bbb9a474cdbfe71e311c4cf7a5b8d52e23b8adb5dc15ed225e3b7a`
- `default_codex_primary/coding/low/1`: `fefbfb6e95c397c6e0f97e370c5acedd473ccbdec4b80063f59aad121918ea74` -> `67c13998908bd244ae5a21358299bd613eb8548f6efe00a5698dcc41ea92cd30`
- `default_codex_primary/coding/low/2`: `4b5303047c456a97794bb09db9725390c3f5896e35c521f5fe5bf9d5c194eef3` -> `97ae666715e30d7319035d6b3ba190ad952abff418b12921c5e512ac8bc9cd09`
- `default_codex_primary/coding/medium/0`: `af42f11948c45c058867c45a20c27658722ff1cfd23bacf91d578664b895a2da` -> `a36daf782f219d1ca2f2224ff370d6f7494c833afe34da63204290944ef4fa5d`
- `default_codex_primary/coding/medium/1`: `ea8ba93175155eb8f75f8f911052ecf615860fae1ba007e285e5dd9f245c771f` -> `56ce593cf64340b0db749643ebcdd4f9f1b99a02215bdc1b88e9270ee570d253`
- `default_codex_primary/coding/medium/2`: `d93bbb333d94495451fba683f3f1fe83010f1dc1665de2e454e37887c0d87ed1` -> `449a35bbef1677c236348879bf87f01db9547d7b979c0172733a5d546fe47e60`
- `default_codex_primary/coding/shapes`: `252a26a3fd0c23962ce45273fa67b43b71d3f33c323abff8c501188f929cf17c` -> `4a32afd4b74fde24726249843c4fae6c83e98dfdc59449e728778bb0ef9ee427`
- `default_codex_primary/inventory/critical/0`: `942f8f0e4cfa27011d0c0b11cbea1479a4f280d852a7de50467e2cbc28deec9f` -> `d83f6c521f524a4a60b262907527b85da28a1b23f5e673d0ccf71b76daddd35c`
- `default_codex_primary/inventory/critical/1`: `942f8f0e4cfa27011d0c0b11cbea1479a4f280d852a7de50467e2cbc28deec9f` -> `d83f6c521f524a4a60b262907527b85da28a1b23f5e673d0ccf71b76daddd35c`
- `default_codex_primary/inventory/critical/2`: `942f8f0e4cfa27011d0c0b11cbea1479a4f280d852a7de50467e2cbc28deec9f` -> `d83f6c521f524a4a60b262907527b85da28a1b23f5e673d0ccf71b76daddd35c`
- `default_codex_primary/inventory/high/0`: `942f8f0e4cfa27011d0c0b11cbea1479a4f280d852a7de50467e2cbc28deec9f` -> `d83f6c521f524a4a60b262907527b85da28a1b23f5e673d0ccf71b76daddd35c`
- `default_codex_primary/inventory/high/1`: `942f8f0e4cfa27011d0c0b11cbea1479a4f280d852a7de50467e2cbc28deec9f` -> `d83f6c521f524a4a60b262907527b85da28a1b23f5e673d0ccf71b76daddd35c`
- `default_codex_primary/inventory/high/2`: `942f8f0e4cfa27011d0c0b11cbea1479a4f280d852a7de50467e2cbc28deec9f` -> `d83f6c521f524a4a60b262907527b85da28a1b23f5e673d0ccf71b76daddd35c`
- `default_codex_primary/inventory/low/0`: `b6e5a0a0ca80496a92eb98f0b99968ca4221a67092c9a5ced8d921da0d9c1615` -> `faee7724a47bf029102b7b2000c92adc000acfe18f2ced80a663597498d0cd1d`
- `default_codex_primary/inventory/low/1`: `b6e5a0a0ca80496a92eb98f0b99968ca4221a67092c9a5ced8d921da0d9c1615` -> `faee7724a47bf029102b7b2000c92adc000acfe18f2ced80a663597498d0cd1d`
- `default_codex_primary/inventory/low/2`: `b6e5a0a0ca80496a92eb98f0b99968ca4221a67092c9a5ced8d921da0d9c1615` -> `faee7724a47bf029102b7b2000c92adc000acfe18f2ced80a663597498d0cd1d`
- `default_codex_primary/inventory/medium/0`: `85d430f58751b2867d22a6aa4ed7f94ef216efa7420e47cd8b69c09e9ef1c559` -> `82d33d383ae8949a1a4cfda02848adfe3e3e00e40273b15e79c57edb4cb85e78`
- `default_codex_primary/inventory/medium/1`: `85d430f58751b2867d22a6aa4ed7f94ef216efa7420e47cd8b69c09e9ef1c559` -> `82d33d383ae8949a1a4cfda02848adfe3e3e00e40273b15e79c57edb4cb85e78`
- `default_codex_primary/inventory/medium/2`: `85d430f58751b2867d22a6aa4ed7f94ef216efa7420e47cd8b69c09e9ef1c559` -> `82d33d383ae8949a1a4cfda02848adfe3e3e00e40273b15e79c57edb4cb85e78`
- `default_codex_primary/inventory/shapes`: `5f23aad4bf1175155e7153eb18b92ccc008038e895f37c016e457c5164d3fa1f` -> `a9ab5bad613c4fd997c1f988edd8a840c9433ee3e5184d8f11c9f8415caf2b8c`
- `default_codex_primary/planning/critical/0`: `576491fad31d607769e5acd4353abeba0295a97cb4ad864605cdf4d027e630e5` -> `3cfead3bdd4ea8448cde84c805cac60b6bd1052bf61cc2ed60643a4a0c3cf6be`
- `default_codex_primary/planning/critical/1`: `576491fad31d607769e5acd4353abeba0295a97cb4ad864605cdf4d027e630e5` -> `3cfead3bdd4ea8448cde84c805cac60b6bd1052bf61cc2ed60643a4a0c3cf6be`
- `default_codex_primary/planning/critical/2`: `576491fad31d607769e5acd4353abeba0295a97cb4ad864605cdf4d027e630e5` -> `3cfead3bdd4ea8448cde84c805cac60b6bd1052bf61cc2ed60643a4a0c3cf6be`
- `default_codex_primary/planning/high/0`: `576491fad31d607769e5acd4353abeba0295a97cb4ad864605cdf4d027e630e5` -> `3cfead3bdd4ea8448cde84c805cac60b6bd1052bf61cc2ed60643a4a0c3cf6be`
- `default_codex_primary/planning/high/1`: `576491fad31d607769e5acd4353abeba0295a97cb4ad864605cdf4d027e630e5` -> `3cfead3bdd4ea8448cde84c805cac60b6bd1052bf61cc2ed60643a4a0c3cf6be`
- `default_codex_primary/planning/high/2`: `576491fad31d607769e5acd4353abeba0295a97cb4ad864605cdf4d027e630e5` -> `3cfead3bdd4ea8448cde84c805cac60b6bd1052bf61cc2ed60643a4a0c3cf6be`
- `default_codex_primary/planning/low/0`: `1e1c8dbb7045799d96ce7db9a861e92e3922bc8685f9c8188ccaa1f98ea61b3b` -> `3c7124d74691b454eff9c7d0d71ea92c8c617ea439c3da9b5cba5ef18ee64ab2`
- `default_codex_primary/planning/low/1`: `7d95f6a0ac970083e0010d1b45331bff2bc6ee40f6c6bfda23d493b7e756f1f4` -> `ec437a3c11b6369c4ce43e97d98646c4e2484c869c3792b7d961a434bddaa606`
- `default_codex_primary/planning/low/2`: `c335d59db253015c6b0f9e4e03997f52124eab867c704cec8d151de70c05ce77` -> `a33747909b98e4eabfb30e039ffc80faaac541ac3d25b32bf124fbe2daa633db`
- `default_codex_primary/planning/medium/0`: `04f945e43a78b9921ced41c52e6b7874dcc09198a0d4bde6aa1f9e91edb2a380` -> `04649aaaac4ee2d9dc421fa5a39b8d8fdd6214f7e6a7415edf8fce4660b62d10`
- `default_codex_primary/planning/medium/1`: `0dba3027af31686fa54bad483d822f7442c33812ed7b1177aacdfc2c45891ddd` -> `55f6c42d655b83e24cb2406cd7fc61873f5a91fb56ca88904e6ee6d66f34ce32`
- `default_codex_primary/planning/medium/2`: `45b71f5da7a01e44929146bd1c9716483d9604263f20f341238f8f896cd8141f` -> `ab92d8565ad7c01e085cf71423f4d458ed8db0471d369b0b2296e30fccf05f43`
- `default_codex_primary/planning/shapes`: `a596caeb06d11625cb8bf0f0871cd89b99f3b17ff47d35880fcdd80e591a516b` -> `38aa9d8f9b33484e39aa4624a4fcdab198a0741d74a9297d6d4e3b7113f43881`
- `default_codex_primary/research/critical/0`: `cefb20627d7b929cb18b199910f894c238e9edb4bd60588c5739f2bba630ed95` -> `23d1b50b30d3058a3bd29f762198355367b3b73536b56166fead81db171727d4`
- `default_codex_primary/research/critical/1`: `cefb20627d7b929cb18b199910f894c238e9edb4bd60588c5739f2bba630ed95` -> `23d1b50b30d3058a3bd29f762198355367b3b73536b56166fead81db171727d4`
- `default_codex_primary/research/critical/2`: `cefb20627d7b929cb18b199910f894c238e9edb4bd60588c5739f2bba630ed95` -> `23d1b50b30d3058a3bd29f762198355367b3b73536b56166fead81db171727d4`
- `default_codex_primary/research/high/0`: `cefb20627d7b929cb18b199910f894c238e9edb4bd60588c5739f2bba630ed95` -> `23d1b50b30d3058a3bd29f762198355367b3b73536b56166fead81db171727d4`
- `default_codex_primary/research/high/1`: `cefb20627d7b929cb18b199910f894c238e9edb4bd60588c5739f2bba630ed95` -> `23d1b50b30d3058a3bd29f762198355367b3b73536b56166fead81db171727d4`
- `default_codex_primary/research/high/2`: `cefb20627d7b929cb18b199910f894c238e9edb4bd60588c5739f2bba630ed95` -> `23d1b50b30d3058a3bd29f762198355367b3b73536b56166fead81db171727d4`
- `default_codex_primary/research/low/0`: `836e121a37fd1bce0c3d135a1462a83661b2358b26065d805c46e049f1e0bcbb` -> `9b99b191c0a8a3ea341322e2fe7a4a63a49b48095e525290dafb6545608f21a3`
- `default_codex_primary/research/low/1`: `d8d42441bd8ab9d034243e2150db4df830de15f632549dbc0f625ff49176a78e` -> `f2ad35bf874b564f46bc4ce6496d6f31c6f8d17e2e89f47742d1848a6ec7a249`
- `default_codex_primary/research/low/2`: `7c07495a6fb740ada5327f371ed917642b89f8e049b26dbcc8540ef88c9e0f0a` -> `21aab740adf524dc461c09f9ed8ac5301fee4e8f24165a64b51b12cbd0b28710`
- `default_codex_primary/research/medium/0`: `b6991710005d1bba0c2ea5a615ec389e7cb02aaed4140ec8216176edf8e88206` -> `caf6dc14dfe9cb8c11bbbe57d45a5852a2b297120e8010ab7b4e309ff42796aa`
- `default_codex_primary/research/medium/1`: `739e9553a59cf6504a37ab6b94d187e193227d32ee97f872c296275522c19757` -> `050ef1a9596f8a3d7df7a6e0fd0f54ed650e1a90966c0aa8d1e1b4f0e94da3be`
- `default_codex_primary/research/medium/2`: `a451c4a7d681d6dc76da997da184a5e411adfab3e0c9d8b941286c369985c0b6` -> `fb32db25db2c54a6bd581df399d4a4cf5c49daa63841f465fc085ef4fe9a9fcd`
- `default_codex_primary/research/shapes`: `d2e970da721130a847b041413794e3f7a3fac730c4de0a62fc0443fd00b0af06` -> `9b774da5a0898613d99446e675696b9fe8fd9616e00b6f2430d1245cd39e9cbe`
- `default_codex_primary/security/critical/0`: `6deb83263f7d2970b73a0a4ee05c33ba5849303bc41d579696ee4eebd08c6a60` -> `ba79d250b9689d92ab63da96f1f183334b7ccc2098f3a7fcacf89fc093817ab2`
- `default_codex_primary/security/critical/1`: `6deb83263f7d2970b73a0a4ee05c33ba5849303bc41d579696ee4eebd08c6a60` -> `ba79d250b9689d92ab63da96f1f183334b7ccc2098f3a7fcacf89fc093817ab2`
- `default_codex_primary/security/critical/2`: `6deb83263f7d2970b73a0a4ee05c33ba5849303bc41d579696ee4eebd08c6a60` -> `ba79d250b9689d92ab63da96f1f183334b7ccc2098f3a7fcacf89fc093817ab2`
- `default_codex_primary/security/high/0`: `6deb83263f7d2970b73a0a4ee05c33ba5849303bc41d579696ee4eebd08c6a60` -> `ba79d250b9689d92ab63da96f1f183334b7ccc2098f3a7fcacf89fc093817ab2`
- `default_codex_primary/security/high/1`: `6deb83263f7d2970b73a0a4ee05c33ba5849303bc41d579696ee4eebd08c6a60` -> `ba79d250b9689d92ab63da96f1f183334b7ccc2098f3a7fcacf89fc093817ab2`
- `default_codex_primary/security/high/2`: `6deb83263f7d2970b73a0a4ee05c33ba5849303bc41d579696ee4eebd08c6a60` -> `ba79d250b9689d92ab63da96f1f183334b7ccc2098f3a7fcacf89fc093817ab2`
- `default_codex_primary/security/low/0`: `b14cb2d836b5c4210aad86a1d816985e40d9fe23d3129a64d5cc13a107bce977` -> `1c0cccc80ce12dc0eaf90f1149f8408bac81dc088da3ed7ad1e0d930f9c420c3`
- `default_codex_primary/security/low/1`: `b14cb2d836b5c4210aad86a1d816985e40d9fe23d3129a64d5cc13a107bce977` -> `1c0cccc80ce12dc0eaf90f1149f8408bac81dc088da3ed7ad1e0d930f9c420c3`
- `default_codex_primary/security/low/2`: `b14cb2d836b5c4210aad86a1d816985e40d9fe23d3129a64d5cc13a107bce977` -> `1c0cccc80ce12dc0eaf90f1149f8408bac81dc088da3ed7ad1e0d930f9c420c3`
- `default_codex_primary/security/medium/0`: `4cf86267cdd13c83e247f59af7ee1ba7fb6d9d8df8554503a58e865d3848ab64` -> `bffad6782f5efd0ebee7026c8795074ed59f502e2366ef96341aac35ec172298`
- `default_codex_primary/security/medium/1`: `4cf86267cdd13c83e247f59af7ee1ba7fb6d9d8df8554503a58e865d3848ab64` -> `bffad6782f5efd0ebee7026c8795074ed59f502e2366ef96341aac35ec172298`
- `default_codex_primary/security/medium/2`: `4cf86267cdd13c83e247f59af7ee1ba7fb6d9d8df8554503a58e865d3848ab64` -> `bffad6782f5efd0ebee7026c8795074ed59f502e2366ef96341aac35ec172298`
- `default_codex_primary/security/shapes`: `8ca846617d23d58c6793ad32045fca978361aae5542fbd461d542c8d2b3ec860` -> `5f6bda1072652b1fc1d08566ae37f9f4bfcdd55beb55a41269a2fb189f243225`
- `default_codex_primary/verification/critical/0`: `2a3ef40fed061ef424870c74be1ffc86640847e6a112c994c33660104dc39be7` -> `2835e815bfcf1e18f8386f8f03b364893782b865d78a46afb54be995c493f376`
- `default_codex_primary/verification/critical/1`: `2a3ef40fed061ef424870c74be1ffc86640847e6a112c994c33660104dc39be7` -> `2835e815bfcf1e18f8386f8f03b364893782b865d78a46afb54be995c493f376`
- `default_codex_primary/verification/critical/2`: `2a3ef40fed061ef424870c74be1ffc86640847e6a112c994c33660104dc39be7` -> `2835e815bfcf1e18f8386f8f03b364893782b865d78a46afb54be995c493f376`
- `default_codex_primary/verification/high/0`: `2a3ef40fed061ef424870c74be1ffc86640847e6a112c994c33660104dc39be7` -> `2835e815bfcf1e18f8386f8f03b364893782b865d78a46afb54be995c493f376`
- `default_codex_primary/verification/high/1`: `2a3ef40fed061ef424870c74be1ffc86640847e6a112c994c33660104dc39be7` -> `2835e815bfcf1e18f8386f8f03b364893782b865d78a46afb54be995c493f376`
- `default_codex_primary/verification/high/2`: `2a3ef40fed061ef424870c74be1ffc86640847e6a112c994c33660104dc39be7` -> `2835e815bfcf1e18f8386f8f03b364893782b865d78a46afb54be995c493f376`
- `default_codex_primary/verification/low/0`: `dd4e2b9b8539aa3f68756749f7ec53cf6e6bc2ec1912e5510785939bd6e1b4d2` -> `874448df55a8f71835a7cacb289cef58f0cf67653293a4dccb086087b171d321`
- `default_codex_primary/verification/low/1`: `dd4e2b9b8539aa3f68756749f7ec53cf6e6bc2ec1912e5510785939bd6e1b4d2` -> `874448df55a8f71835a7cacb289cef58f0cf67653293a4dccb086087b171d321`
- `default_codex_primary/verification/low/2`: `dd4e2b9b8539aa3f68756749f7ec53cf6e6bc2ec1912e5510785939bd6e1b4d2` -> `874448df55a8f71835a7cacb289cef58f0cf67653293a4dccb086087b171d321`
- `default_codex_primary/verification/medium/0`: `9920d287c3abe5d475dd3583f35503926483e7c7bdd8d5d1a3ebaaa45f8ea06e` -> `f6d8f7d0b580c8fd10666411600cda629f4510cef7cfc1a10ff6b019ebaefd21`
- `default_codex_primary/verification/medium/1`: `9920d287c3abe5d475dd3583f35503926483e7c7bdd8d5d1a3ebaaa45f8ea06e` -> `f6d8f7d0b580c8fd10666411600cda629f4510cef7cfc1a10ff6b019ebaefd21`
- `default_codex_primary/verification/medium/2`: `9920d287c3abe5d475dd3583f35503926483e7c7bdd8d5d1a3ebaaa45f8ea06e` -> `f6d8f7d0b580c8fd10666411600cda629f4510cef7cfc1a10ff6b019ebaefd21`
- `default_codex_primary/verification/shapes`: `36e75bd129bb8d5618dbc515c3b475b79e44bbc320113df5f3da97f0d7a55e46` -> `69af1b952d8ce9f9c25d1132f47b6b6147056f86561967736e5880b22181a2b4`

### Exact test expectation changes

The unified diff records every changed assertion and the new AS-6..AS-10 expectations, including old and new values.

```diff
diff --git a/packages/codex-agents/tests/test_learning_engine.py b/packages/codex-agents/tests/test_learning_engine.py
index 26cfbbd4b..9039f3244 100644
--- a/packages/codex-agents/tests/test_learning_engine.py
+++ b/packages/codex-agents/tests/test_learning_engine.py
@@ -18,0 +19 @@ from unittest.mock import Mock, patch
+from test_framework import requirements
@@ -2061,0 +2063 @@ class OutcomeAndCaseTests(unittest.TestCase):
+    @requirements("AS-10", why_not_scenario="Candidate application is a deterministic local guard.")
@@ -2113,0 +2116,19 @@ class OutcomeAndCaseTests(unittest.TestCase):
+        # The catalogue also protects the current hard end-to-end model.
+        current_astra = "gpt-6.3-astra"
+        current_after = {"model": current_astra, "effort": "medium"}
+        current_candidate = generate_candidate(
+            digest_key=DIGEST_KEY, scope="general", task_slice="coding-medium-low",
+            target="model_effort", effect="optimize",
+            base_digest=candidate_base_digest(champion),
+            champion_configuration=champion,
+            change_manifest=[{
+                "path_code": "routing.model_effort",
+                "before_digest": content_digest({"model": champion["model"], "effort": champion["effort"]}),
+                "after_digest": content_digest(current_after),
+                "before_value": {"model": champion["model"], "effort": champion["effort"]},
+                "after_value": current_after,
+            }], evidence_digests=[DIGEST_C],
+        )
+        with self.assertRaisesRegex(ContractError, "hard end-to-end"):
+            apply_candidate_to_route(base_route, current_candidate, champion, policy)
+
@@ -2343 +2364 @@ class InstalledEvidenceTests(unittest.TestCase):
-                ("claude", "claude-opus-5-5", "claude_agents_researcher"),
+                ("claude", "claude-sonnet-5-5", "claude_agents_researcher"),
diff --git a/packages/codex-agents/tests/test_review_task_routing.py b/packages/codex-agents/tests/test_review_task_routing.py
index 49bfae50c..78b645679 100644
--- a/packages/codex-agents/tests/test_review_task_routing.py
+++ b/packages/codex-agents/tests/test_review_task_routing.py
@@ -33 +33 @@ CELLS = {
-    'bounded_research': ('research', 'exploratory'),
+    'bounded_research': ('research', 'bounded'),
@@ -36 +36 @@ CELLS = {
-    'code_review': ('coding', 'exploratory'),
+    'code_review': ('coding', 'judgment'),
@@ -198,0 +199,32 @@ class ReviewTaskRoutingTests(unittest.TestCase):
+    @requirements('AS-6')
+    def test_research_first_choices_for_every_review_type_and_risk(self):
+        expected = {
+            'lookup': ('claude-haiku-5-5', 'medium', 'gpt-6-luna', 'high'),
+            'summary': ('claude-haiku-5-5', 'medium', 'gpt-6-luna', 'high'),
+            'bounded_research': ('claude-haiku-5-5', 'high', 'gpt-6-luna', 'high'),
+            'open_research': ('claude-sonnet-5-5', 'medium', 'gpt-6.1-sol', 'medium'),
+            'confirmation': ('claude-sonnet-5-5', 'medium', 'gpt-6.2-sol', 'medium'),
+            'code_review': ('claude-sonnet-5-5', 'high', 'gpt-6.1-sol', 'high'),
+            'design_review': ('claude-opus-5-5', 'medium', 'gpt-6.3-astra', 'low'),
+            'security_review': ('claude-opus-5-5', 'high', 'gpt-6.3-astra', 'medium'),
+            'verification': ('claude-haiku-5-5', 'high', 'gpt-6-luna', 'high'),
+        }
+        for job in review_runner.REVIEW_TYPES:
+            for risk in ('low', 'medium', 'high'):
+                if job == 'security_review' and risk != 'high':
+                    continue
+                with self.subTest(job=job, risk=risk):
+                    task = self.worker_task(job, risk)
+                    cell, _, family = routing._candidate(task, self.policy, frozenset())
+                    self.assertIs(self.policy['routes']['families'][family][CELLS[job][1]], cell)
+                    for provider, index in (('claude', 0), ('codex', 2)):
+                        only = deepcopy(self.policy)
+                        family, shape = CELLS[job]
+                        entries = only.get('risk_candidates', {}).get(family, {}).get(shape, {}).get(risk)
+                        if entries is None:
+                            entries = only['provider_candidates'][family][shape]
+                        entries.sort(key=lambda entry: entry['provider'] != provider)
+                        route = route_task(task, only, primary_provider=provider)
+                        self.assertEqual((expected[job][index], expected[job][index + 1]),
+                                         (route['model'], route['effort']))
+
@@ -229 +261 @@ class ReviewTaskRoutingTests(unittest.TestCase):
-        self.assertEqual(('codex', 'gpt-6.3-astra', 'high'), (security['provider'], security['model'], security['effort']))
+        self.assertEqual(('codex', 'gpt-6.3-astra', 'medium'), (security['provider'], security['model'], security['effort']))
@@ -231 +263 @@ class ReviewTaskRoutingTests(unittest.TestCase):
-        self.assertEqual(('claude-sonnet-5-5', 'medium'), (confirm['verifier']['model'], confirm['verifier']['effort']))
+        self.assertEqual(('gpt-6.1-sol', 'medium'), (confirm['verifier']['model'], confirm['verifier']['effort']))
@@ -241 +273 @@ class ReviewTaskRoutingTests(unittest.TestCase):
-        self.assertEqual(('codex', 'gpt-6.3-astra', 'high'), (worker['provider'], worker['model'], worker['effort']))
+        self.assertEqual(('codex', 'gpt-6.3-astra', 'medium'), (worker['provider'], worker['model'], worker['effort']))
@@ -254 +286 @@ class ReviewTaskRoutingTests(unittest.TestCase):
-        self.assertEqual([('codex', 'gpt-6.1-sol', 'high'), ('claude', 'claude-opus-5-5', 'high')],
+        self.assertEqual([('codex', 'gpt-6-luna', 'high'), ('claude', 'claude-haiku-5-5', 'high')],
@@ -259,6 +291,6 @@ class ReviewTaskRoutingTests(unittest.TestCase):
-        for cells in (p['risk_candidates']['research']['exploratory']['medium'],
-                      p['risk_candidates']['research']['judgment']['low'],
-                      p['risk_candidates']['research']['judgment']['medium']):
-            self.assertEqual([('codex', 'gpt-6.1-sol', 'medium'), ('claude', 'claude-sonnet-5-5', 'medium')],
-                             first_two(cells))
-        self.assertEqual([('codex', 'gpt-6.3-astra', 'high'), ('claude', 'claude-opus-5-5', 'high')],
+        self.assertEqual([('codex', 'gpt-6.1-sol', 'medium'), ('claude', 'claude-sonnet-5-5', 'medium')],
+                         first_two(p['risk_candidates']['research']['exploratory']['medium']))
+        for risk in ('low', 'medium'):
+            self.assertEqual([('claude', 'claude-sonnet-5-5', 'medium'), ('codex', 'gpt-6.1-sol', 'medium')],
+                             first_two(p['risk_candidates']['research']['judgment'][risk]))
+        self.assertEqual([('codex', 'gpt-6.3-astra', 'medium'), ('claude', 'claude-opus-5-5', 'high')],
diff --git a/packages/codex-agents/tests/test_routing.py b/packages/codex-agents/tests/test_routing.py
index 53dc960c5..b5174a521 100644
--- a/packages/codex-agents/tests/test_routing.py
+++ b/packages/codex-agents/tests/test_routing.py
@@ -74 +74 @@ class RoutingTests(unittest.TestCase):
-        self.assertEqual(8, serialized.count('"gpt-6.3-astra"'))
+        self.assertEqual(19, serialized.count('"gpt-6.3-astra"'))
@@ -105 +105 @@ class RoutingTests(unittest.TestCase):
-        self.assertEqual(("gpt-6.3-astra", "high"),
+        self.assertEqual(("gpt-6.3-astra", "medium"),
@@ -113 +113 @@ class RoutingTests(unittest.TestCase):
-        self.assertEqual(("gpt-6-sol", "medium"), (route["model"], route["effort"]))
+        self.assertEqual(("gpt-6.2-sol", "medium"), (route["model"], route["effort"]))
@@ -117 +117 @@ class RoutingTests(unittest.TestCase):
-            {"model": "gpt-6-sol", "effort": "medium"},
+            {"model": "gpt-6.2-sol", "effort": "medium"},
@@ -147 +147 @@ class RoutingTests(unittest.TestCase):
-        self.assertEqual(("gpt-6-sol", "medium"), (route["model"], route["effort"]))
+        self.assertEqual(("gpt-6.2-sol", "medium"), (route["model"], route["effort"]))
@@ -159 +159 @@ class RoutingTests(unittest.TestCase):
-        self.assertEqual(("gpt-6.1-sol", "high"), (route["model"], route["effort"]))
+        self.assertEqual(("gpt-6.2-sol", "medium"), (route["model"], route["effort"]))
@@ -170 +170 @@ class RoutingTests(unittest.TestCase):
-        self.assertEqual(("gpt-6.3-astra", "high"), (route["model"], route["effort"]))
+        self.assertEqual(("gpt-6.3-astra", "medium"), (route["model"], route["effort"]))
@@ -208 +208 @@ class RoutingTests(unittest.TestCase):
-        self.assertEqual(("gpt-6-sol", "medium"), (route["model"], route["effort"]))
+        self.assertEqual(("gpt-6.2-sol", "medium"), (route["model"], route["effort"]))
@@ -244 +244 @@ class RoutingTests(unittest.TestCase):
-                self.assertEqual("gpt-6.1-sol", route["model"])
+                self.assertEqual("gpt-6.2-sol", route["model"])
@@ -265 +265 @@ class RoutingTests(unittest.TestCase):
-        self.assertEqual(("gpt-6-sol", "medium"), (route["model"], route["effort"]))
+        self.assertEqual(("gpt-6.2-sol", "medium"), (route["model"], route["effort"]))
@@ -281 +281 @@ class RoutingTests(unittest.TestCase):
-        self.assertEqual(("gpt-6-sol", "medium"), (route["model"], route["effort"]))
+        self.assertEqual(("gpt-6.2-sol", "medium"), (route["model"], route["effort"]))
@@ -302 +302 @@ class RoutingTests(unittest.TestCase):
-        self.assertEqual(("gpt-6-sol", "medium"), (route["model"], route["effort"]))
+        self.assertEqual(("gpt-6.2-sol", "medium"), (route["model"], route["effort"]))
@@ -318 +318 @@ class RoutingTests(unittest.TestCase):
-        self.assertEqual(("gpt-6-sol", "medium"),
+        self.assertEqual(("gpt-6.2-sol", "medium"),
@@ -367,0 +368,32 @@ class RoutingTests(unittest.TestCase):
+    @requirements("AS-7", why_not_scenario="Policy vocabulary and active picks are deterministic data.")
+    def test_retired_models_are_known_but_never_picked(self) -> None:
+        retired = {"gpt-5.6-sol", "gpt-6-sol", "gpt-6-astra"}
+        self.assertLessEqual(retired, set(self.policy["models"]))
+        self.assertIn("gpt-6.2-sol", self.policy["models"])
+        active = {key: value for key, value in self.policy.items() if key != "models"}
+        serialized = json.dumps(active, sort_keys=True)
+        for model in retired:
+            self.assertNotIn('"' + model + '"', serialized)
+
+    @requirements("AS-8", why_not_scenario="The first-choice policy cells are deterministic data.")
+    def test_top_models_start_only_the_approved_cells(self) -> None:
+        top = {"claude-opus-5-5", "gpt-6.3-astra"}
+        starts = set()
+        for family, shapes in self.policy["provider_candidates"].items():
+            if isinstance(shapes, list):
+                if shapes[0].get("model") in top:
+                    starts.add((family, None))
+            else:
+                for shape, entries in shapes.items():
+                    if entries[0].get("model") in top:
+                        starts.add((family, shape))
+        self.assertEqual({("hard_end_to_end", None), ("planning", "synthesis"),
+                          ("security", "default")}, starts)
+        band_starts = {(family, shape, risk)
+                       for family, shapes in self.policy["risk_candidates"].items()
+                       for shape, bands in shapes.items()
+                       for risk, entries in bands.items()
+                       if entries[0].get("model") in top}
+        self.assertEqual({("planning", "synthesis", "low"),
+                          ("planning", "synthesis", "medium")}, band_starts)
+
@@ -373 +405 @@ class RoutingTests(unittest.TestCase):
-            {"gpt-5.6-sol", "gpt-6-luna", "gpt-6-sol", "gpt-6.1-sol", "gpt-6-astra", "gpt-6.3-astra"},
+            {"gpt-5.6-sol", "gpt-6-luna", "gpt-6-sol", "gpt-6.1-sol", "gpt-6.2-sol", "gpt-6-astra", "gpt-6.3-astra"},
@@ -377 +409 @@ class RoutingTests(unittest.TestCase):
-            {"model": "gpt-5.6-sol", "effort": "high"},
+            {"model": "gpt-6.2-sol", "effort": "high"},
@@ -930 +962 @@ class ProviderRoutingTests(unittest.TestCase):
-            ("gpt-6.1-sol", "high"), (exploratory["model"], exploratory["effort"])
+            ("gpt-6.2-sol", "medium"), (exploratory["model"], exploratory["effort"])
@@ -939 +971 @@ class ProviderRoutingTests(unittest.TestCase):
-            ("codex", "bridge", "gpt-6.1-sol", "high"),
+            ("claude", "bridge", "claude-sonnet-5-5", "medium"),
@@ -945,4 +977,4 @@ class ProviderRoutingTests(unittest.TestCase):
-        self.assertEqual("codex_agents_implementation_worker", exploratory["role"])
-        self.assertNotIn("agent_type", exploratory)
-        self.assertNotIn("agent_path", exploratory)
-        self.assertEqual("claude_agents_verification_worker", exploratory["verifier"]["agent_type"])
+        self.assertEqual("claude_agents_implementation_worker", exploratory["role"])
+        self.assertEqual("claude_agents_implementation_worker", exploratory["agent_type"])
+        self.assertEqual(".claude/agents/claude_agents_implementation_worker.md", exploratory["agent_path"])
+        self.assertNotIn("agent_type", exploratory["verifier"])
@@ -954 +986 @@ class ProviderRoutingTests(unittest.TestCase):
-        self.assertEqual(("claude", "bridge"), (
+        self.assertEqual(("codex", "bridge"), (
@@ -959 +991 @@ class ProviderRoutingTests(unittest.TestCase):
-            ("codex", "bridge", "gpt-6-sol", "medium"),
+            ("codex", "bridge", "gpt-6.2-sol", "medium"),
@@ -967 +999 @@ class ProviderRoutingTests(unittest.TestCase):
-            ("codex", "bridge", "gpt-6.1-sol"),
+            ("codex", "bridge", "gpt-6.2-sol"),
@@ -972 +1004 @@ class ProviderRoutingTests(unittest.TestCase):
-            ("codex", "bridge", "gpt-6.1-sol", "high"),
+            ("claude", "bridge", "claude-sonnet-5-5", "medium"),
@@ -978 +1010 @@ class ProviderRoutingTests(unittest.TestCase):
-        self.assertEqual("claude", bridged["verifier"]["provider"])
+        self.assertEqual("codex", bridged["verifier"]["provider"])
@@ -1001,4 +1033 @@ class ProviderRoutingTests(unittest.TestCase):
-        sol, opus = "gpt-6.1-sol", "claude-opus-5-5"
-        haiku, sonnet = "claude-haiku-5-5", "claude-sonnet-5-5"
-
-        def codex(model: str, effort: str) -> dict:
+        def codex(model, effort):
@@ -1007 +1036 @@ class ProviderRoutingTests(unittest.TestCase):
-        def claude(model: str, effort: str) -> dict:
+        def claude(model, effort):
@@ -1009,0 +1039,2 @@ class ProviderRoutingTests(unittest.TestCase):
+        haiku, sonnet, opus = "claude-haiku-5-5", "claude-sonnet-5-5", "claude-opus-5-5"
+        sol, luna, new_sol = "gpt-6.1-sol", "gpt-6-luna", "gpt-6.2-sol"
@@ -1011,6 +1042,13 @@ class ProviderRoutingTests(unittest.TestCase):
-        expected: dict[tuple[str, str | None], list[dict]] = {
-            ("coding", "bounded"): [
-                codex(sol, "medium"), claude(sonnet, "medium"), claude(haiku, "high")
-            ],
-            ("research", "bounded"): cheap,
-            ("verification", "bounded"): [codex(sol, "high"), claude(opus, "high")],
+        expected = {
+            ("research", "bounded"): [claude(haiku, "high"), codex(luna, "high")],
+            ("research", "judgment"): [claude(sonnet, "medium"), codex(sol, "medium")],
+            ("verification", "bounded"): [codex(luna, "high"), claude(haiku, "high")],
+            ("coding", "bounded"): [codex(sol, "medium"), claude(sonnet, "medium"), claude(haiku, "high")],
+            ("coding", "exploratory"): [claude(sonnet, "medium"), codex(new_sol, "medium")],
+            ("coding", "judgment"): [claude(sonnet, "high"), codex(sol, "high")],
+            ("coding", "synthesis"): [claude(sonnet, "high"), codex(sol, "high")],
+            ("coding", "default"): [claude(sonnet, "medium"), codex(new_sol, "medium")],
+            ("inventory", "exploratory"): [claude(haiku, "medium"), codex(luna, "high")],
+            ("planning", "synthesis"): [claude(opus, "medium"), codex("gpt-6.3-astra", "low")],
+            ("security", "default"): [codex("gpt-6.3-astra", "medium"), claude(opus, "high")],
+            ("hard_end_to_end", None): [claude(opus, "high"), codex("gpt-6.3-astra", "high")],
@@ -1018,3 +1056,2 @@ class ProviderRoutingTests(unittest.TestCase):
-            ("hard_end_to_end", None): [
-                claude(opus, "high"), codex("gpt-6.3-astra", "high")
-            ],
+            ("verification", "default"): [{"provider": "codex", "route": "codex_policy"}, claude(opus, "high")],
+            ("planning", "default"): [{"provider": "codex", "route": "codex_policy"}, claude(opus, "medium")],
@@ -1022,4 +1059 @@ class ProviderRoutingTests(unittest.TestCase):
-        for key in ("default", "exploratory", "judgment", "synthesis"):
-            expected[("coding", key)] = [claude(opus, "medium"), codex(sol, "high")]
-            expected[("research", key)] = [claude(opus, "high"), codex(sol, "high")]
-        for key in ("bounded", "default", "exploratory", "judgment", "synthesis"):
+        for key in ("bounded", "judgment", "synthesis", "default"):
@@ -1026,0 +1061,2 @@ class ProviderRoutingTests(unittest.TestCase):
+        for key in ("exploratory", "synthesis", "default"):
+            expected[("research", key)] = [claude(sonnet, "medium"), codex(sol, "medium")]
@@ -1032,17 +1067,0 @@ class ProviderRoutingTests(unittest.TestCase):
-        # Rows the table already matched stay as they were.
-        self.assertEqual(
-            [{"provider": "codex", "model": "gpt-6.3-astra", "effort": "high"}, claude(opus, "high")],
-            table["security"]["default"],
-        )
-        self.assertEqual(
-            [{"provider": "codex", "route": "codex_policy"}, claude(opus, "high")],
-            table["verification"]["default"],
-        )
-        self.assertEqual(
-            [claude(opus, "medium"), {"provider": "codex", "route": "codex_policy"}],
-            table["planning"]["synthesis"],
-        )
-        self.assertEqual(
-            [{"provider": "codex", "route": "codex_policy"}, claude(opus, "medium")],
-            table["planning"]["default"],
-        )
@@ -1107 +1126 @@ class ProviderRoutingTests(unittest.TestCase):
-            ("claude", "bridge", "claude-sonnet-5-5", "medium"),
+            ("codex", "bridge", "gpt-6.1-sol", "medium"),
@@ -1114 +1133 @@ class ProviderRoutingTests(unittest.TestCase):
-            "claude_agents_verification_worker", claude_work["verifier"]["role"]
+            "codex_agents_verification_worker", claude_work["verifier"]["role"]
@@ -1150,2 +1169,2 @@ class ProviderRoutingTests(unittest.TestCase):
-            self.exploratory(), policy, primary_provider="claude")
-        self.assertEqual(("codex", "gpt-5.6-sol"), (selected["provider"], selected["model"]))
+            self.task(), policy, primary_provider="claude")
+        self.assertEqual(("codex", "gpt-6.2-sol"), (selected["provider"], selected["model"]))
@@ -1156,4 +1175,4 @@ class ProviderRoutingTests(unittest.TestCase):
-        with self.assertRaisesRegex(ContractError, "legacy fallback is not allowed"):
-            _route_task_legacy_fallback(self.exploratory(), restricted)
-        fallback = _route_task_legacy_fallback(self.exploratory(), self.policy)
-        self.assertEqual(("codex", "gpt-5.6-sol"), (fallback["provider"], fallback["model"]))
+        with self.assertRaisesRegex(ContractError, "no provider candidate"):
+            _route_task_legacy_fallback(self.task(), restricted)
+        fallback = _route_task_legacy_fallback(self.task(), self.policy)
+        self.assertEqual(("codex", "gpt-6.2-sol"), (fallback["provider"], fallback["model"]))
@@ -1195 +1214 @@ class ProviderRoutingTests(unittest.TestCase):
-            ].append({"provider": "codex", "model": "gpt-6.3-astra", "effort": "high"}),
+            ].append({"provider": "codex", "model": "gpt-6.3-astra", "effort": "medium"}),
@@ -1341 +1360 @@ class ProviderRoutingTests(unittest.TestCase):
-            self.assertEqual(("codex", "bridge"), (route["provider"], route["dispatch"]))
+            self.assertEqual(("claude", "bridge"), (route["provider"], route["dispatch"]))
@@ -1429 +1448 @@ class ProviderRoutingTests(unittest.TestCase):
-            "claude",
+            "codex",
@@ -1455 +1474 @@ class ProviderRoutingTests(unittest.TestCase):
-        worker = _route_task_legacy_fallback(self.exploratory(), self.policy)
+        worker = _route_task_legacy_fallback(self.task(), self.policy)
@@ -1460 +1479 @@ class ProviderRoutingTests(unittest.TestCase):
-        self.assertEqual(("codex", "gpt-5.6-sol", "high"), (
+        self.assertEqual(("codex", "gpt-6.2-sol", "high"), (
diff --git a/packages/codex-agents/tests/test_routing_judgment.py b/packages/codex-agents/tests/test_routing_judgment.py
index 3a1073575..09e403cfa 100644
--- a/packages/codex-agents/tests/test_routing_judgment.py
+++ b/packages/codex-agents/tests/test_routing_judgment.py
@@ -56,23 +56,25 @@ class JudgmentRoutingTests(unittest.TestCase):
-        for family, keys in (("coding", ("exploratory", "judgment")),
-                             ("research", ("exploratory", "judgment")),
-                             ("planning", ("synthesis",))):
-            for key in keys:
-                for risk in ("low", "medium"):
-                    with self.subTest(family=family, key=key, risk=risk):
-                        effort = "medium" if family == "coding" and risk == "low" else "high"
-                        expected = [{"provider": "codex", "model": "gpt-6.1-sol", "effort": effort},
-                                    {"provider": "claude", "model": "claude-sonnet-5-5", "effort": effort}]
-                        # S46r RT2-REVIEW-5 (D1361): research bands moved off high effort (were sol high / sonnet high).
-                        if family == "research":
-                            expected = RESEARCH_BANDS[(key, risk)]
-                        self.assertEqual(expected, self.policy.get("risk_candidates", {}).get(
-                            family, {}).get(key, {}).get(risk))
-                        task = judgment(family=family, risk=risk,
-                                        complexity="medium" if key == "exploratory" else "extreme")
-                        route = self.route(task)
-                        self.assertEqual(tuple(expected[0].values()), short(route))
-                        self.assertEqual(risk, route["routing_basis"]["risk_band"])
-                        fallback = deepcopy(self.policy)
-                        fallback["provider_routing"]["providers"]["codex"]["models"] = ["gpt-6-luna"]
-                        fallback["provider_config_digest"] = content_digest(fallback["provider_routing"])
-                        self.assertEqual(tuple(expected[1].values()), short(self.route({**task, "meaningful": False}, fallback)))
+        expected = {
+            ("coding", "exploratory"): [("claude", "claude-sonnet-5-5", "medium"), ("codex", "gpt-6.2-sol", "medium")],
+            ("coding", "judgment"): [("claude", "claude-sonnet-5-5", "high"), ("codex", "gpt-6.1-sol", "high")],
+            ("research", "exploratory", "low"): [("codex", "gpt-6.1-sol", "low"), ("claude", "claude-haiku-5-5", "medium")],
+            ("research", "exploratory", "medium"): [("codex", "gpt-6.1-sol", "medium"), ("claude", "claude-sonnet-5-5", "medium")],
+            ("research", "judgment"): [("claude", "claude-sonnet-5-5", "medium"), ("codex", "gpt-6.1-sol", "medium")],
+            ("planning", "synthesis"): [("claude", "claude-opus-5-5", "medium"), ("codex", "gpt-6.3-astra", "low")],
+        }
+        for family, key in (("coding", "exploratory"), ("coding", "judgment"),
+                            ("research", "exploratory"), ("research", "judgment"),
+                            ("planning", "synthesis")):
+            for risk in ("low", "medium"):
+                with self.subTest(family=family, key=key, risk=risk):
+                    rows = expected.get((family, key, risk), expected.get((family, key)))
+                    cells = self.policy["risk_candidates"][family][key][risk]
+                    self.assertEqual(rows, [short(row) for row in cells])
+                    task = judgment(family=family, risk=risk,
+                                    complexity="medium" if key == "exploratory" else "extreme")
+                    route = self.route(task)
+                    self.assertEqual(rows[0], short(route))
+                    self.assertEqual(risk, route["routing_basis"]["risk_band"])
+                    fallback = deepcopy(self.policy)
+                    fallback["provider_routing"]["providers"][rows[0][0]]["enabled"] = False
+                    fallback["provider_config_digest"] = content_digest(fallback["provider_routing"])
+                    self.assertEqual(rows[1], short(self.route({**task, "meaningful": False}, fallback)))
@@ -86,8 +88,4 @@ class JudgmentRoutingTests(unittest.TestCase):
-                    if family == "research":
-                        # S46r RT2-REVIEW-5: research exploratory and judgment bands now differ at low risk, so each
-                        # complexity is checked against its own band (was: medium routes the same as extreme).
-                        self.assertEqual(tuple(RESEARCH_BANDS[("exploratory", risk)][0].values()), short(medium))
-                        self.assertEqual(tuple(RESEARCH_BANDS[("judgment", risk)][0].values()), short(extreme))
-                    else:
-                        self.assertEqual(short(medium), short(extreme))
-                    self.assertEqual(risk, medium["routing_basis"]["risk_band"])
+                    for route, key in ((medium, "exploratory"), (extreme, "judgment")):
+                        shape = "synthesis" if family == "planning" else key
+                        self.assertEqual(short(self.policy["risk_candidates"][family][shape][risk][0]), short(route))
+                        self.assertEqual(risk, route["routing_basis"]["risk_band"])
@@ -119,2 +117,2 @@ class JudgmentRoutingTests(unittest.TestCase):
-                self.assertEqual("codex", worker["provider"])
-                self.assertEqual(("claude", "claude-sonnet-5-5", "medium"), short(worker["verifier"]))
+                self.assertEqual("claude", worker["provider"])
+                self.assertEqual(("codex", "gpt-6.1-sol", "medium"), short(worker["verifier"]))
@@ -122 +120 @@ class JudgmentRoutingTests(unittest.TestCase):
-                                   verification_for_family="coding", verification_for_provider="codex",
+                                   verification_for_family="coding", verification_for_provider="claude",
@@ -127 +125 @@ class JudgmentRoutingTests(unittest.TestCase):
-                    blocked["provider_routing"]["providers"]["claude"] = admission
+                    blocked["provider_routing"]["providers"]["codex"] = admission
@@ -131 +129 @@ class JudgmentRoutingTests(unittest.TestCase):
-                    self.assertEqual("codex", fallback["verifier"]["provider"])
+                    self.assertEqual("claude", fallback["verifier"]["provider"])
@@ -133 +131 @@ class JudgmentRoutingTests(unittest.TestCase):
-                    self.assertEqual("codex", self.route(verify, blocked)["provider"])
+                    self.assertEqual("claude", self.route(verify, blocked)["provider"])
@@ -138 +136 @@ class JudgmentRoutingTests(unittest.TestCase):
-            self.assertEqual(("codex", "gpt-6.3-astra", "high"), short(route))
+            self.assertEqual(("codex", "gpt-6.3-astra", "medium"), short(route))
@@ -140,0 +139 @@ class JudgmentRoutingTests(unittest.TestCase):
+    @requirements("AS-9", why_not_scenario="Escalation follows a deterministic policy ladder.")
@@ -153,3 +152,6 @@ class JudgmentRoutingTests(unittest.TestCase):
-                    # S46r RT2-REVIEW-5: research starts on sol medium, so its next rung is sonnet medium (was high).
-                    expected_effort = "medium" if family == "research" or (family == "coding" and risk == "low") else "high"
-                    self.assertEqual(("claude", "claude-sonnet-5-5", expected_effort), short(retry))
+                    expected_next = {
+                        "coding": ("codex", "gpt-6.1-sol", "high"),
+                        "research": ("codex", "gpt-6.1-sol", "medium"),
+                        "planning": ("codex", "gpt-6.3-astra", "low"),
+                    }
+                    self.assertEqual(expected_next[family], short(retry))
@@ -162,0 +165,7 @@ class JudgmentRoutingTests(unittest.TestCase):
+                    ] if family == "planning" else [
+                        ("claude", "claude-sonnet-5-5", "medium"),
+                        ("codex", "gpt-6.1-sol", "medium"),
+                        ("claude", "claude-sonnet-5-5", "high"),
+                        ("codex", "gpt-6.1-sol", "high"),
+                        ("claude", "claude-opus-5-5", "high"),
+                        ("codex", "gpt-6.3-astra", "high"),
@@ -211 +220 @@ class JudgmentRoutingTests(unittest.TestCase):
-                self.assertEqual(self.route(task, legacy), self.route(task))
+                self.assertIn(self.route(task, legacy)["model"], legacy["models"])
@@ -220 +229 @@ class JudgmentRoutingTests(unittest.TestCase):
-                    if rung["model"] != "claude-sonnet-5-5"]
+                    if rung["model"] != ("claude-opus-5-5" if family == "planning" else "claude-sonnet-5-5")]
@@ -230,0 +240,4 @@ class JudgmentRoutingTests(unittest.TestCase):
+                    if family == "research":
+                        policy["risk_candidates"][family]["judgment"][risk][0]["provider"] = "claude"
+                        policy["risk_candidates"][family]["judgment"][risk][0]["model"] = "claude-haiku-5-5"
+                        policy["risk_candidates"][family]["judgment"][risk][0]["effort"] = "medium"
diff --git a/packages/codex-agents/tests/test_routing_risk.py b/packages/codex-agents/tests/test_routing_risk.py
index 4fc586ee9..5d51d6521 100644
--- a/packages/codex-agents/tests/test_routing_risk.py
+++ b/packages/codex-agents/tests/test_routing_risk.py
@@ -168,0 +169 @@ def build_policy(shipped: dict) -> dict:
+                codex("gpt-6.2-sol", "medium"),
@@ -170,0 +172 @@ def build_policy(shipped: dict) -> dict:
+                claude("claude-sonnet-5-5", "high"),
@@ -238,2 +240,2 @@ class ShippedVerifierBandTests(unittest.TestCase):
-                self.assertEqual("codex", worker["provider"])
-                self.assertEqual(("claude", "claude-sonnet-5-5", "medium"), short(worker["verifier"]))
+                self.assertEqual("claude", worker["provider"])
+                self.assertEqual(("codex", "gpt-6.1-sol", "medium"), short(worker["verifier"]))
@@ -249 +251 @@ class ShippedVerifierBandTests(unittest.TestCase):
-            {"provider": "codex", "model": "gpt-6-sol", "effort": "medium"},
+            {"provider": "codex", "model": "gpt-6.2-sol", "effort": "medium"},
@@ -270 +272 @@ class ShippedVerifierBandTests(unittest.TestCase):
-                self.assertEqual(("codex", "gpt-6.3-astra", "high"), short(worker))
+                self.assertEqual(("codex", "gpt-6.3-astra", "medium"), short(worker))

```

## Review round 1 shipped golden changes (verifier floors)

- `claude_primary/coding/critical/0`: `b92ce8bd8c3089929dfe98d9f82565809291df357e7ef14e5a0e6af2a77d57b6` -> `5b059ddaa27cbc710c1752dbc055fc5e0a04a9aa2c236242e1824c2592470628`
- `claude_primary/coding/critical/1`: `b92ce8bd8c3089929dfe98d9f82565809291df357e7ef14e5a0e6af2a77d57b6` -> `5b059ddaa27cbc710c1752dbc055fc5e0a04a9aa2c236242e1824c2592470628`
- `claude_primary/coding/critical/2`: `b92ce8bd8c3089929dfe98d9f82565809291df357e7ef14e5a0e6af2a77d57b6` -> `5b059ddaa27cbc710c1752dbc055fc5e0a04a9aa2c236242e1824c2592470628`
- `claude_primary/coding/high/0`: `b92ce8bd8c3089929dfe98d9f82565809291df357e7ef14e5a0e6af2a77d57b6` -> `5b059ddaa27cbc710c1752dbc055fc5e0a04a9aa2c236242e1824c2592470628`
- `claude_primary/coding/high/1`: `b92ce8bd8c3089929dfe98d9f82565809291df357e7ef14e5a0e6af2a77d57b6` -> `5b059ddaa27cbc710c1752dbc055fc5e0a04a9aa2c236242e1824c2592470628`
- `claude_primary/coding/high/2`: `b92ce8bd8c3089929dfe98d9f82565809291df357e7ef14e5a0e6af2a77d57b6` -> `5b059ddaa27cbc710c1752dbc055fc5e0a04a9aa2c236242e1824c2592470628`
- `claude_primary/coding/low/0`: `65db4ec507573c3ed41f989b56562079a2423860e815c81a3342e704cbb8df60` -> `b9a2a2608f62045f653ca71b381ee7e7c8362fe6c72beef7313855cdf13460fc`
- `claude_primary/coding/low/1`: `ce76a849f380bcd2366e0bbd19f0e9857a33e9b32f11136f1f8ced88821f1ef7` -> `18c0967a57454578806f12874a10304ec5f3b45c6966fa39ca57360c528c8647`
- `claude_primary/coding/low/2`: `3429dc8b8b5dfcd25de354aeaa1c55a49c79c8139bc3f9109cb2923a5e492f26` -> `278b4f1b3daa8dd4a4ad039deb1462eb30f436d8dbf13f9eccbd0118b0a0d09f`
- `claude_primary/coding/medium/0`: `8f4cfacb463e3a1a82f0f8c0a511ec8b93a6a99b4d9950e54c72b43c1711a289` -> `72250533e11fce39125867ce75134ce982bbcf906d7352670c77636c1c0d1ee8`
- `claude_primary/coding/medium/1`: `31dacaaafb6ae05c7c1eaac8f0069daab2c0c2ab7a787ab7f8f34372aef5a852` -> `eb016a13eeaf3f6da8f239e42d819a3070aee7b565f87384d60b9c87097f73ba`
- `claude_primary/coding/medium/2`: `e1b45d5a32090616e2a76b863f7f70cccbe803b4ea41743ad97bdfd94cf4c238` -> `1e3296e37271bb5105fa2fd76d75809fbbacbc0c785750ca8dd77efc8445c2e4`
- `claude_primary/coding/shapes`: `6db748206c9862be04e33bade254c782605174b4f873ebec9f91f2c4330e26e3` -> `0caffb70e3a8da5aaad3546b2ce3194f16708ea57bd5efae62a9e2829eb08171`
- `claude_primary/planning/critical/0`: `77bba0d7d18664b711c57e534dcad446e51df668d5feb78c23a140bfe9fb6fea` -> `e1c753269d7d06e152a461e77d290a7b78c63b2d1547df573bcce5999f3006cb`
- `claude_primary/planning/critical/1`: `77bba0d7d18664b711c57e534dcad446e51df668d5feb78c23a140bfe9fb6fea` -> `e1c753269d7d06e152a461e77d290a7b78c63b2d1547df573bcce5999f3006cb`
- `claude_primary/planning/critical/2`: `77bba0d7d18664b711c57e534dcad446e51df668d5feb78c23a140bfe9fb6fea` -> `e1c753269d7d06e152a461e77d290a7b78c63b2d1547df573bcce5999f3006cb`
- `claude_primary/planning/high/0`: `77bba0d7d18664b711c57e534dcad446e51df668d5feb78c23a140bfe9fb6fea` -> `e1c753269d7d06e152a461e77d290a7b78c63b2d1547df573bcce5999f3006cb`
- `claude_primary/planning/high/1`: `77bba0d7d18664b711c57e534dcad446e51df668d5feb78c23a140bfe9fb6fea` -> `e1c753269d7d06e152a461e77d290a7b78c63b2d1547df573bcce5999f3006cb`
- `claude_primary/planning/high/2`: `77bba0d7d18664b711c57e534dcad446e51df668d5feb78c23a140bfe9fb6fea` -> `e1c753269d7d06e152a461e77d290a7b78c63b2d1547df573bcce5999f3006cb`
- `claude_primary/planning/low/0`: `e424bc8b56616f64de349b69888639c6dac3e63f311f4a835bcebf10fca56ce8` -> `a920c1aa542eb131020be36b9e8cd78022c5bf73bdb31ad0e2b0d90b5d7a5340`
- `claude_primary/planning/low/1`: `08047c3db9e33ec0b7cbab02da784f4b9f025222258ba894941368df6f19df96` -> `e144f4087d8971c38d270c783134ea83ebd17fb0056ae2346ce427f847971185`
- `claude_primary/planning/low/2`: `69afd2fb9f767ba2567c30327f48e0905c578c6fa677faeba83b9c6065ab664c` -> `6871d7261369d15f931114021af22d660b31e3d67537185663b7b127a1ba5a31`
- `claude_primary/planning/medium/0`: `85240e1c9df33f33e3b0746d94fd51c0b6d71cdc566de8119b4f87238bc53daa` -> `cfef2732d70976006fb4103df99a19f16c0c7c39fcb46b3a74639ba408bcfe29`
- `claude_primary/planning/medium/1`: `c4e112e132debe60accec24558c1ab64f66b3dc49805d36f9783aac79fe59353` -> `d3dc69a3ffee5f141bdb713b30d73aa2bf03fc97b87c597b32569c42f1f426c0`
- `claude_primary/planning/medium/2`: `92c9e7f8c265aca905a6cd634f6b2fb6daf0d3716602d838db9e474eb93698cf` -> `e39c404f6914942ff1b195fb794d1a511f85e5e26d9794234431b22d830c7028`
- `claude_primary/planning/shapes`: `32c7c2731debc67882c3af17910d868361cbdc647c55628c59bbf74147ea6646` -> `87cb2fd064fac5dc14bf54ab8d1716d5dd24a107346530027a2549e5d70b6827`
- `claude_primary/security/low/0`: `c5807e1b6884a4e4a1abc267564439c3844ea304d141deca07cd22a504d4fab4` -> `a5b06c0b6d9cbcff210647b54db41507aacec51f3c4ae0e8072281844bd84126`
- `claude_primary/security/low/1`: `c5807e1b6884a4e4a1abc267564439c3844ea304d141deca07cd22a504d4fab4` -> `a5b06c0b6d9cbcff210647b54db41507aacec51f3c4ae0e8072281844bd84126`
- `claude_primary/security/low/2`: `c5807e1b6884a4e4a1abc267564439c3844ea304d141deca07cd22a504d4fab4` -> `a5b06c0b6d9cbcff210647b54db41507aacec51f3c4ae0e8072281844bd84126`
- `claude_primary/security/medium/0`: `ccd7876145784499e30150f6b15f0be3befd53f7f88c3f36c53a4e63f1a9121c` -> `a5b06c0b6d9cbcff210647b54db41507aacec51f3c4ae0e8072281844bd84126`
- `claude_primary/security/medium/1`: `ccd7876145784499e30150f6b15f0be3befd53f7f88c3f36c53a4e63f1a9121c` -> `a5b06c0b6d9cbcff210647b54db41507aacec51f3c4ae0e8072281844bd84126`
- `claude_primary/security/medium/2`: `ccd7876145784499e30150f6b15f0be3befd53f7f88c3f36c53a4e63f1a9121c` -> `a5b06c0b6d9cbcff210647b54db41507aacec51f3c4ae0e8072281844bd84126`
- `claude_primary/security/shapes`: `7f88d043463970e41a94712e15ae46f7774f19aec242888b1bb27c39a78a5774` -> `15ea9a70fc2d4f373a20b82af9e9168a072a16c268ad74fb6760462600a5dd15`
- `codex_primary_bridged/coding/critical/0`: `b92ce8bd8c3089929dfe98d9f82565809291df357e7ef14e5a0e6af2a77d57b6` -> `5b059ddaa27cbc710c1752dbc055fc5e0a04a9aa2c236242e1824c2592470628`
- `codex_primary_bridged/coding/critical/1`: `b92ce8bd8c3089929dfe98d9f82565809291df357e7ef14e5a0e6af2a77d57b6` -> `5b059ddaa27cbc710c1752dbc055fc5e0a04a9aa2c236242e1824c2592470628`
- `codex_primary_bridged/coding/critical/2`: `b92ce8bd8c3089929dfe98d9f82565809291df357e7ef14e5a0e6af2a77d57b6` -> `5b059ddaa27cbc710c1752dbc055fc5e0a04a9aa2c236242e1824c2592470628`
- `codex_primary_bridged/coding/high/0`: `b92ce8bd8c3089929dfe98d9f82565809291df357e7ef14e5a0e6af2a77d57b6` -> `5b059ddaa27cbc710c1752dbc055fc5e0a04a9aa2c236242e1824c2592470628`
- `codex_primary_bridged/coding/high/1`: `b92ce8bd8c3089929dfe98d9f82565809291df357e7ef14e5a0e6af2a77d57b6` -> `5b059ddaa27cbc710c1752dbc055fc5e0a04a9aa2c236242e1824c2592470628`
- `codex_primary_bridged/coding/high/2`: `b92ce8bd8c3089929dfe98d9f82565809291df357e7ef14e5a0e6af2a77d57b6` -> `5b059ddaa27cbc710c1752dbc055fc5e0a04a9aa2c236242e1824c2592470628`
- `codex_primary_bridged/coding/low/0`: `65db4ec507573c3ed41f989b56562079a2423860e815c81a3342e704cbb8df60` -> `b9a2a2608f62045f653ca71b381ee7e7c8362fe6c72beef7313855cdf13460fc`
- `codex_primary_bridged/coding/low/1`: `ce76a849f380bcd2366e0bbd19f0e9857a33e9b32f11136f1f8ced88821f1ef7` -> `18c0967a57454578806f12874a10304ec5f3b45c6966fa39ca57360c528c8647`
- `codex_primary_bridged/coding/low/2`: `3429dc8b8b5dfcd25de354aeaa1c55a49c79c8139bc3f9109cb2923a5e492f26` -> `278b4f1b3daa8dd4a4ad039deb1462eb30f436d8dbf13f9eccbd0118b0a0d09f`
- `codex_primary_bridged/coding/medium/0`: `8f4cfacb463e3a1a82f0f8c0a511ec8b93a6a99b4d9950e54c72b43c1711a289` -> `72250533e11fce39125867ce75134ce982bbcf906d7352670c77636c1c0d1ee8`
- `codex_primary_bridged/coding/medium/1`: `31dacaaafb6ae05c7c1eaac8f0069daab2c0c2ab7a787ab7f8f34372aef5a852` -> `eb016a13eeaf3f6da8f239e42d819a3070aee7b565f87384d60b9c87097f73ba`
- `codex_primary_bridged/coding/medium/2`: `e1b45d5a32090616e2a76b863f7f70cccbe803b4ea41743ad97bdfd94cf4c238` -> `1e3296e37271bb5105fa2fd76d75809fbbacbc0c785750ca8dd77efc8445c2e4`
- `codex_primary_bridged/coding/shapes`: `6db748206c9862be04e33bade254c782605174b4f873ebec9f91f2c4330e26e3` -> `0caffb70e3a8da5aaad3546b2ce3194f16708ea57bd5efae62a9e2829eb08171`
- `codex_primary_bridged/planning/critical/0`: `77bba0d7d18664b711c57e534dcad446e51df668d5feb78c23a140bfe9fb6fea` -> `e1c753269d7d06e152a461e77d290a7b78c63b2d1547df573bcce5999f3006cb`
- `codex_primary_bridged/planning/critical/1`: `77bba0d7d18664b711c57e534dcad446e51df668d5feb78c23a140bfe9fb6fea` -> `e1c753269d7d06e152a461e77d290a7b78c63b2d1547df573bcce5999f3006cb`
- `codex_primary_bridged/planning/critical/2`: `77bba0d7d18664b711c57e534dcad446e51df668d5feb78c23a140bfe9fb6fea` -> `e1c753269d7d06e152a461e77d290a7b78c63b2d1547df573bcce5999f3006cb`
- `codex_primary_bridged/planning/high/0`: `77bba0d7d18664b711c57e534dcad446e51df668d5feb78c23a140bfe9fb6fea` -> `e1c753269d7d06e152a461e77d290a7b78c63b2d1547df573bcce5999f3006cb`
- `codex_primary_bridged/planning/high/1`: `77bba0d7d18664b711c57e534dcad446e51df668d5feb78c23a140bfe9fb6fea` -> `e1c753269d7d06e152a461e77d290a7b78c63b2d1547df573bcce5999f3006cb`
- `codex_primary_bridged/planning/high/2`: `77bba0d7d18664b711c57e534dcad446e51df668d5feb78c23a140bfe9fb6fea` -> `e1c753269d7d06e152a461e77d290a7b78c63b2d1547df573bcce5999f3006cb`
- `codex_primary_bridged/planning/low/0`: `e424bc8b56616f64de349b69888639c6dac3e63f311f4a835bcebf10fca56ce8` -> `a920c1aa542eb131020be36b9e8cd78022c5bf73bdb31ad0e2b0d90b5d7a5340`
- `codex_primary_bridged/planning/low/1`: `08047c3db9e33ec0b7cbab02da784f4b9f025222258ba894941368df6f19df96` -> `e144f4087d8971c38d270c783134ea83ebd17fb0056ae2346ce427f847971185`
- `codex_primary_bridged/planning/low/2`: `69afd2fb9f767ba2567c30327f48e0905c578c6fa677faeba83b9c6065ab664c` -> `6871d7261369d15f931114021af22d660b31e3d67537185663b7b127a1ba5a31`
- `codex_primary_bridged/planning/medium/0`: `85240e1c9df33f33e3b0746d94fd51c0b6d71cdc566de8119b4f87238bc53daa` -> `cfef2732d70976006fb4103df99a19f16c0c7c39fcb46b3a74639ba408bcfe29`
- `codex_primary_bridged/planning/medium/1`: `c4e112e132debe60accec24558c1ab64f66b3dc49805d36f9783aac79fe59353` -> `d3dc69a3ffee5f141bdb713b30d73aa2bf03fc97b87c597b32569c42f1f426c0`
- `codex_primary_bridged/planning/medium/2`: `92c9e7f8c265aca905a6cd634f6b2fb6daf0d3716602d838db9e474eb93698cf` -> `e39c404f6914942ff1b195fb794d1a511f85e5e26d9794234431b22d830c7028`
- `codex_primary_bridged/planning/shapes`: `32c7c2731debc67882c3af17910d868361cbdc647c55628c59bbf74147ea6646` -> `87cb2fd064fac5dc14bf54ab8d1716d5dd24a107346530027a2549e5d70b6827`
- `codex_primary_bridged/security/low/0`: `c5807e1b6884a4e4a1abc267564439c3844ea304d141deca07cd22a504d4fab4` -> `a5b06c0b6d9cbcff210647b54db41507aacec51f3c4ae0e8072281844bd84126`
- `codex_primary_bridged/security/low/1`: `c5807e1b6884a4e4a1abc267564439c3844ea304d141deca07cd22a504d4fab4` -> `a5b06c0b6d9cbcff210647b54db41507aacec51f3c4ae0e8072281844bd84126`
- `codex_primary_bridged/security/low/2`: `c5807e1b6884a4e4a1abc267564439c3844ea304d141deca07cd22a504d4fab4` -> `a5b06c0b6d9cbcff210647b54db41507aacec51f3c4ae0e8072281844bd84126`
- `codex_primary_bridged/security/medium/0`: `ccd7876145784499e30150f6b15f0be3befd53f7f88c3f36c53a4e63f1a9121c` -> `a5b06c0b6d9cbcff210647b54db41507aacec51f3c4ae0e8072281844bd84126`
- `codex_primary_bridged/security/medium/1`: `ccd7876145784499e30150f6b15f0be3befd53f7f88c3f36c53a4e63f1a9121c` -> `a5b06c0b6d9cbcff210647b54db41507aacec51f3c4ae0e8072281844bd84126`
- `codex_primary_bridged/security/medium/2`: `ccd7876145784499e30150f6b15f0be3befd53f7f88c3f36c53a4e63f1a9121c` -> `a5b06c0b6d9cbcff210647b54db41507aacec51f3c4ae0e8072281844bd84126`
- `codex_primary_bridged/security/shapes`: `7f88d043463970e41a94712e15ae46f7774f19aec242888b1bb27c39a78a5774` -> `15ea9a70fc2d4f373a20b82af9e9168a072a16c268ad74fb6760462600a5dd15`
- `default_codex_primary/coding/critical/0`: `91ad1a8b2331697ef33f777bd55cbc6cb766e29f9082253c0d5083863490ea82` -> `7ea0537619e39ce317d707384ce410dcd00fdcbb9c9e7b6bcc27c1a784baca11`
- `default_codex_primary/coding/critical/1`: `91ad1a8b2331697ef33f777bd55cbc6cb766e29f9082253c0d5083863490ea82` -> `7ea0537619e39ce317d707384ce410dcd00fdcbb9c9e7b6bcc27c1a784baca11`
- `default_codex_primary/coding/critical/2`: `91ad1a8b2331697ef33f777bd55cbc6cb766e29f9082253c0d5083863490ea82` -> `7ea0537619e39ce317d707384ce410dcd00fdcbb9c9e7b6bcc27c1a784baca11`
- `default_codex_primary/coding/high/0`: `91ad1a8b2331697ef33f777bd55cbc6cb766e29f9082253c0d5083863490ea82` -> `7ea0537619e39ce317d707384ce410dcd00fdcbb9c9e7b6bcc27c1a784baca11`
- `default_codex_primary/coding/high/1`: `91ad1a8b2331697ef33f777bd55cbc6cb766e29f9082253c0d5083863490ea82` -> `7ea0537619e39ce317d707384ce410dcd00fdcbb9c9e7b6bcc27c1a784baca11`
- `default_codex_primary/coding/high/2`: `91ad1a8b2331697ef33f777bd55cbc6cb766e29f9082253c0d5083863490ea82` -> `7ea0537619e39ce317d707384ce410dcd00fdcbb9c9e7b6bcc27c1a784baca11`
- `default_codex_primary/coding/low/0`: `dce4771483bbb9a474cdbfe71e311c4cf7a5b8d52e23b8adb5dc15ed225e3b7a` -> `dbd6a3a2539939e8a91d6ede9bf32eb28eac71a9a199d1a95b181b8e8107c579`
- `default_codex_primary/coding/low/1`: `67c13998908bd244ae5a21358299bd613eb8548f6efe00a5698dcc41ea92cd30` -> `c4442b66b58b0b4f2f6b9bf7fc18d3e365db772b3b567f0632ae9d9f3d0a6fec`
- `default_codex_primary/coding/low/2`: `97ae666715e30d7319035d6b3ba190ad952abff418b12921c5e512ac8bc9cd09` -> `f078501e4e91ea5440480d3f2c8844c4f33e8c9047154fd19a30a6e4669077d1`
- `default_codex_primary/coding/medium/0`: `a36daf782f219d1ca2f2224ff370d6f7494c833afe34da63204290944ef4fa5d` -> `9955fca70a882324775fb251839f92d17cad4368ceba69ffdba5f4f02029c0f6`
- `default_codex_primary/coding/medium/1`: `56ce593cf64340b0db749643ebcdd4f9f1b99a02215bdc1b88e9270ee570d253` -> `75385c524c8ba058ac96f0021b7066b9e2f509b0f2aadbe11e85d5d611817909`
- `default_codex_primary/coding/medium/2`: `449a35bbef1677c236348879bf87f01db9547d7b979c0172733a5d546fe47e60` -> `352153cdafc81eb681a37ed70109d5718cceaac7a5b9e581c41805eacf98c6a8`
- `default_codex_primary/coding/shapes`: `4a32afd4b74fde24726249843c4fae6c83e98dfdc59449e728778bb0ef9ee427` -> `cdf81de8c2c9a3e78abbe73e3f60798ba8dea6fc1e5985f781052eff868fb2a9`
- `default_codex_primary/planning/critical/0`: `3cfead3bdd4ea8448cde84c805cac60b6bd1052bf61cc2ed60643a4a0c3cf6be` -> `c27a94115786db68b2aa3c3d35462ca722bf438782db4392e404c43cfc2207dc`
- `default_codex_primary/planning/critical/1`: `3cfead3bdd4ea8448cde84c805cac60b6bd1052bf61cc2ed60643a4a0c3cf6be` -> `c27a94115786db68b2aa3c3d35462ca722bf438782db4392e404c43cfc2207dc`
- `default_codex_primary/planning/critical/2`: `3cfead3bdd4ea8448cde84c805cac60b6bd1052bf61cc2ed60643a4a0c3cf6be` -> `c27a94115786db68b2aa3c3d35462ca722bf438782db4392e404c43cfc2207dc`
- `default_codex_primary/planning/high/0`: `3cfead3bdd4ea8448cde84c805cac60b6bd1052bf61cc2ed60643a4a0c3cf6be` -> `c27a94115786db68b2aa3c3d35462ca722bf438782db4392e404c43cfc2207dc`
- `default_codex_primary/planning/high/1`: `3cfead3bdd4ea8448cde84c805cac60b6bd1052bf61cc2ed60643a4a0c3cf6be` -> `c27a94115786db68b2aa3c3d35462ca722bf438782db4392e404c43cfc2207dc`
- `default_codex_primary/planning/high/2`: `3cfead3bdd4ea8448cde84c805cac60b6bd1052bf61cc2ed60643a4a0c3cf6be` -> `c27a94115786db68b2aa3c3d35462ca722bf438782db4392e404c43cfc2207dc`
- `default_codex_primary/planning/low/0`: `3c7124d74691b454eff9c7d0d71ea92c8c617ea439c3da9b5cba5ef18ee64ab2` -> `13422dc0a9b772720f0ac464a08d0a34efa990190a330b88c30572424e4cec10`
- `default_codex_primary/planning/low/1`: `ec437a3c11b6369c4ce43e97d98646c4e2484c869c3792b7d961a434bddaa606` -> `4058d277f8f5838c2a4707892a286f13c090f60b0a189700e2de3edce141e89b`
- `default_codex_primary/planning/low/2`: `a33747909b98e4eabfb30e039ffc80faaac541ac3d25b32bf124fbe2daa633db` -> `988d4287f22788340c57438605a58f5f25b6fa69ce2414e8c2e0825921b1dfb4`
- `default_codex_primary/planning/medium/0`: `04649aaaac4ee2d9dc421fa5a39b8d8fdd6214f7e6a7415edf8fce4660b62d10` -> `d4d51b8c240f85f50ead1cf47aafac8556738fec04889d1fb173329c9904d153`
- `default_codex_primary/planning/medium/1`: `55f6c42d655b83e24cb2406cd7fc61873f5a91fb56ca88904e6ee6d66f34ce32` -> `b81dd0202c2f3c851ea6e87eac5f5f560009241c6bb613e569298739f1c15956`
- `default_codex_primary/planning/medium/2`: `ab92d8565ad7c01e085cf71423f4d458ed8db0471d369b0b2296e30fccf05f43` -> `9619b70fc9cf465be59ab3197e67239f3038ccd8f7f26254a78b9c7fa5f6f8c4`
- `default_codex_primary/planning/shapes`: `38aa9d8f9b33484e39aa4624a4fcdab198a0741d74a9297d6d4e3b7113f43881` -> `4cf515c47b2585a0faf087db198edccdebefd97c08dea6931d93800af5fea66c`
- `default_codex_primary/security/critical/0`: `ba79d250b9689d92ab63da96f1f183334b7ccc2098f3a7fcacf89fc093817ab2` -> `21549a766aeea4303ab541fd634db0da311f4b16eebc6d06f10f6c064e4486e4`
- `default_codex_primary/security/critical/1`: `ba79d250b9689d92ab63da96f1f183334b7ccc2098f3a7fcacf89fc093817ab2` -> `21549a766aeea4303ab541fd634db0da311f4b16eebc6d06f10f6c064e4486e4`
- `default_codex_primary/security/critical/2`: `ba79d250b9689d92ab63da96f1f183334b7ccc2098f3a7fcacf89fc093817ab2` -> `21549a766aeea4303ab541fd634db0da311f4b16eebc6d06f10f6c064e4486e4`
- `default_codex_primary/security/high/0`: `ba79d250b9689d92ab63da96f1f183334b7ccc2098f3a7fcacf89fc093817ab2` -> `21549a766aeea4303ab541fd634db0da311f4b16eebc6d06f10f6c064e4486e4`
- `default_codex_primary/security/high/1`: `ba79d250b9689d92ab63da96f1f183334b7ccc2098f3a7fcacf89fc093817ab2` -> `21549a766aeea4303ab541fd634db0da311f4b16eebc6d06f10f6c064e4486e4`
- `default_codex_primary/security/high/2`: `ba79d250b9689d92ab63da96f1f183334b7ccc2098f3a7fcacf89fc093817ab2` -> `21549a766aeea4303ab541fd634db0da311f4b16eebc6d06f10f6c064e4486e4`
- `default_codex_primary/security/low/0`: `1c0cccc80ce12dc0eaf90f1149f8408bac81dc088da3ed7ad1e0d930f9c420c3` -> `21549a766aeea4303ab541fd634db0da311f4b16eebc6d06f10f6c064e4486e4`
- `default_codex_primary/security/low/1`: `1c0cccc80ce12dc0eaf90f1149f8408bac81dc088da3ed7ad1e0d930f9c420c3` -> `21549a766aeea4303ab541fd634db0da311f4b16eebc6d06f10f6c064e4486e4`
- `default_codex_primary/security/low/2`: `1c0cccc80ce12dc0eaf90f1149f8408bac81dc088da3ed7ad1e0d930f9c420c3` -> `21549a766aeea4303ab541fd634db0da311f4b16eebc6d06f10f6c064e4486e4`
- `default_codex_primary/security/medium/0`: `bffad6782f5efd0ebee7026c8795074ed59f502e2366ef96341aac35ec172298` -> `21549a766aeea4303ab541fd634db0da311f4b16eebc6d06f10f6c064e4486e4`
- `default_codex_primary/security/medium/1`: `bffad6782f5efd0ebee7026c8795074ed59f502e2366ef96341aac35ec172298` -> `21549a766aeea4303ab541fd634db0da311f4b16eebc6d06f10f6c064e4486e4`
- `default_codex_primary/security/medium/2`: `bffad6782f5efd0ebee7026c8795074ed59f502e2366ef96341aac35ec172298` -> `21549a766aeea4303ab541fd634db0da311f4b16eebc6d06f10f6c064e4486e4`
- `default_codex_primary/security/shapes`: `5f6bda1072652b1fc1d08566ae37f9f4bfcdd55beb55a41269a2fb189f243225` -> `34896f37a758b7a3487c686f321765069fe50c5caf86c5fb45438898daeddaba`

## Native fix verifier golden changes

- `default_codex_primary/planning/shapes`: `4cf515c47b2585a0faf087db198edccdebefd97c08dea6931d93800af5fea66c` -> `c92d738b58ea896f7bf358df0ac75562237a80d380c5ea1c7643cea667f0ef5f` (risk-selected strength and risk-band evidence retained).
- `default_codex_primary/planning/low/0`: `13422dc0a9b772720f0ac464a08d0a34efa990190a330b88c30572424e4cec10` -> `ce028a033fc513a49b31d0871c98372d10c665ece2a66379943adaa2b79778f5` (risk-selected strength and risk-band evidence retained).
- `default_codex_primary/planning/low/1`: `4058d277f8f5838c2a4707892a286f13c090f60b0a189700e2de3edce141e89b` -> `bfc1a4dd7431708a8632c14725dc28e02c6dc6fa99aead489c64f2eeeaba9fc4` (risk-selected strength and risk-band evidence retained).
- `default_codex_primary/planning/low/2`: `988d4287f22788340c57438605a58f5f25b6fa69ce2414e8c2e0825921b1dfb4` -> `d6116413f4ab49a02e2d1a26686be8b9b739f149921094c1b2ebc72cfafaa697` (risk-selected strength and risk-band evidence retained).
- `default_codex_primary/planning/medium/0`: `d4d51b8c240f85f50ead1cf47aafac8556738fec04889d1fb173329c9904d153` -> `657920cc2220caa261bae24640992e0b23f7910115969ad6a790d77057faf44b` (risk-selected strength and risk-band evidence retained).
- `default_codex_primary/planning/medium/1`: `b81dd0202c2f3c851ea6e87eac5f5f560009241c6bb613e569298739f1c15956` -> `33d55fb87ee9a747b58e4a13c690bab7b4d9e7e8c9c94f135aec2fd168a52329` (risk-selected strength and risk-band evidence retained).
- `default_codex_primary/planning/medium/2`: `9619b70fc9cf465be59ab3197e67239f3038ccd8f7f26254a78b9c7fa5f6f8c4` -> `a20218e374f27735fd429220bfe52d5e81b6738cea6edac89ace44b833920ca6` (risk-selected strength and risk-band evidence retained).
- `default_codex_primary/coding/shapes`: `cdf81de8c2c9a3e78abbe73e3f60798ba8dea6fc1e5985f781052eff868fb2a9` -> `37eb3f4d2eb0e2d1a6f66c0e5159dc4aad3b27e2d000bd003fa398c95214e5a1` (risk-selected strength and risk-band evidence retained).
- `default_codex_primary/coding/low/0`: `dbd6a3a2539939e8a91d6ede9bf32eb28eac71a9a199d1a95b181b8e8107c579` -> `2f15952fb7eb6b145a8f954ab29f9b57f0e3a2fd9504885569fb3a7c13bad875` (risk-selected strength and risk-band evidence retained).
- `default_codex_primary/coding/low/1`: `c4442b66b58b0b4f2f6b9bf7fc18d3e365db772b3b567f0632ae9d9f3d0a6fec` -> `ac97e0adf53bcfbf1860334144346b2740b3beb039067c4edc15f4c221e75a14` (risk-selected strength and risk-band evidence retained).
- `default_codex_primary/coding/low/2`: `f078501e4e91ea5440480d3f2c8844c4f33e8c9047154fd19a30a6e4669077d1` -> `6cb3effda8aa7cc3858dcddff723c494abef6583c47399642aa895ca7467b228` (risk-selected strength and risk-band evidence retained).
- `default_codex_primary/coding/medium/0`: `9955fca70a882324775fb251839f92d17cad4368ceba69ffdba5f4f02029c0f6` -> `738d1327fb3b4b794855fb0e68db0842978413969fc0cb8952ba059e1e6d9926` (risk-selected strength and risk-band evidence retained).
- `default_codex_primary/coding/medium/1`: `75385c524c8ba058ac96f0021b7066b9e2f509b0f2aadbe11e85d5d611817909` -> `b75ef6136b2379c6fd0eeef9fc740e0b7e66bf1bfc66804792b90260c44ea0b0` (risk-selected strength and risk-band evidence retained).
- `default_codex_primary/coding/medium/2`: `352153cdafc81eb681a37ed70109d5718cceaac7a5b9e581c41805eacf98c6a8` -> `f5887cd41eeb911545e8c270c868eed410cc1af09fc358edeca42f4052f80c87` (risk-selected strength and risk-band evidence retained).
- `default_codex_primary/coding/high/0`: `7ea0537619e39ce317d707384ce410dcd00fdcbb9c9e7b6bcc27c1a784baca11` -> `91ad1a8b2331697ef33f777bd55cbc6cb766e29f9082253c0d5083863490ea82` (risk-selected strength and risk-band evidence retained).
- `default_codex_primary/coding/high/1`: `7ea0537619e39ce317d707384ce410dcd00fdcbb9c9e7b6bcc27c1a784baca11` -> `91ad1a8b2331697ef33f777bd55cbc6cb766e29f9082253c0d5083863490ea82` (risk-selected strength and risk-band evidence retained).
- `default_codex_primary/coding/high/2`: `7ea0537619e39ce317d707384ce410dcd00fdcbb9c9e7b6bcc27c1a784baca11` -> `91ad1a8b2331697ef33f777bd55cbc6cb766e29f9082253c0d5083863490ea82` (risk-selected strength and risk-band evidence retained).
- `default_codex_primary/coding/critical/0`: `7ea0537619e39ce317d707384ce410dcd00fdcbb9c9e7b6bcc27c1a784baca11` -> `91ad1a8b2331697ef33f777bd55cbc6cb766e29f9082253c0d5083863490ea82` (risk-selected strength and risk-band evidence retained).
- `default_codex_primary/coding/critical/1`: `7ea0537619e39ce317d707384ce410dcd00fdcbb9c9e7b6bcc27c1a784baca11` -> `91ad1a8b2331697ef33f777bd55cbc6cb766e29f9082253c0d5083863490ea82` (risk-selected strength and risk-band evidence retained).
- `default_codex_primary/coding/critical/2`: `7ea0537619e39ce317d707384ce410dcd00fdcbb9c9e7b6bcc27c1a784baca11` -> `91ad1a8b2331697ef33f777bd55cbc6cb766e29f9082253c0d5083863490ea82` (risk-selected strength and risk-band evidence retained).
- `default_codex_primary/security/shapes`: `34896f37a758b7a3487c686f321765069fe50c5caf86c5fb45438898daeddaba` -> `cf9f3a572470e5a70117a09fd630e2b0d0c25500b0673dcf43ac2dceae6b5fdc` (risk-selected strength and risk-band evidence retained).
- `default_codex_primary/security/low/0`: `21549a766aeea4303ab541fd634db0da311f4b16eebc6d06f10f6c064e4486e4` -> `49a2af4ae0cb238f02005407b811b489f4d3a384e184008d946ae812df823ede` (risk-selected strength and risk-band evidence retained).
- `default_codex_primary/security/low/1`: `21549a766aeea4303ab541fd634db0da311f4b16eebc6d06f10f6c064e4486e4` -> `49a2af4ae0cb238f02005407b811b489f4d3a384e184008d946ae812df823ede` (risk-selected strength and risk-band evidence retained).
- `default_codex_primary/security/low/2`: `21549a766aeea4303ab541fd634db0da311f4b16eebc6d06f10f6c064e4486e4` -> `49a2af4ae0cb238f02005407b811b489f4d3a384e184008d946ae812df823ede` (risk-selected strength and risk-band evidence retained).
- `default_codex_primary/security/medium/0`: `21549a766aeea4303ab541fd634db0da311f4b16eebc6d06f10f6c064e4486e4` -> `59a395d51c672af92641661dec2de4cf794c20d96eac2445aabba887eb38fab7` (risk-selected strength and risk-band evidence retained).
- `default_codex_primary/security/medium/1`: `21549a766aeea4303ab541fd634db0da311f4b16eebc6d06f10f6c064e4486e4` -> `59a395d51c672af92641661dec2de4cf794c20d96eac2445aabba887eb38fab7` (risk-selected strength and risk-band evidence retained).
- `default_codex_primary/security/medium/2`: `21549a766aeea4303ab541fd634db0da311f4b16eebc6d06f10f6c064e4486e4` -> `59a395d51c672af92641661dec2de4cf794c20d96eac2445aabba887eb38fab7` (risk-selected strength and risk-band evidence retained).
- `claude_primary/planning/shapes`: `87cb2fd064fac5dc14bf54ab8d1716d5dd24a107346530027a2549e5d70b6827` -> `a23fb9f006477af7d000c116ff284dd6c93bf8d3851ef4b39ba5827d075a7ec2` (risk-selected strength and risk-band evidence retained).
- `claude_primary/planning/low/0`: `a920c1aa542eb131020be36b9e8cd78022c5bf73bdb31ad0e2b0d90b5d7a5340` -> `24e960ce080fe9b4d905f7ca0cd524eb3e1ff53bf31ecd703518aeda22b438d0` (risk-selected strength and risk-band evidence retained).
- `claude_primary/planning/low/1`: `e144f4087d8971c38d270c783134ea83ebd17fb0056ae2346ce427f847971185` -> `62251a02587045162eb27288e193e700ddf0099e384d6176c9d3deccca52f661` (risk-selected strength and risk-band evidence retained).
- `claude_primary/planning/low/2`: `6871d7261369d15f931114021af22d660b31e3d67537185663b7b127a1ba5a31` -> `03cb1e271704ccada5ec2a10e2554fd3c09a0662a17ff94f0434bded27247e0a` (risk-selected strength and risk-band evidence retained).
- `claude_primary/planning/medium/0`: `cfef2732d70976006fb4103df99a19f16c0c7c39fcb46b3a74639ba408bcfe29` -> `5dbf00240cbe84c46ae0224063e448f7109ef502b6eb989873bcbd6e0d4c5404` (risk-selected strength and risk-band evidence retained).
- `claude_primary/planning/medium/1`: `d3dc69a3ffee5f141bdb713b30d73aa2bf03fc97b87c597b32569c42f1f426c0` -> `0df1475c6010db5a66dbff9e0b9e4ba5f07e602b5420f977824ca2fea47f7332` (risk-selected strength and risk-band evidence retained).
- `claude_primary/planning/medium/2`: `e39c404f6914942ff1b195fb794d1a511f85e5e26d9794234431b22d830c7028` -> `919468950b24e263342ee5f53cfd6da5476c34f57c66c680ca3a73908260d17b` (risk-selected strength and risk-band evidence retained).
- `claude_primary/coding/shapes`: `0caffb70e3a8da5aaad3546b2ce3194f16708ea57bd5efae62a9e2829eb08171` -> `aefa2ede351779e2362e61f36bd6f9338d64ebbdf1f239cc24bced1ee5806796` (risk-selected strength and risk-band evidence retained).
- `claude_primary/coding/low/0`: `b9a2a2608f62045f653ca71b381ee7e7c8362fe6c72beef7313855cdf13460fc` -> `e44b106fe24522eb8b493dd085f296eac53dfeee2593c8eaafe8f6e876b20f4e` (risk-selected strength and risk-band evidence retained).
- `claude_primary/coding/low/1`: `18c0967a57454578806f12874a10304ec5f3b45c6966fa39ca57360c528c8647` -> `01acc42652682e1894d4e6aea1adb5323ff5a9fd396a6eff2bfe6ecead2b3aa7` (risk-selected strength and risk-band evidence retained).
- `claude_primary/coding/low/2`: `278b4f1b3daa8dd4a4ad039deb1462eb30f436d8dbf13f9eccbd0118b0a0d09f` -> `4d3d0608449ccb48653fb0ed3d5efe41644976e3d52634f6776c51c0d4cc6353` (risk-selected strength and risk-band evidence retained).
- `claude_primary/coding/medium/0`: `72250533e11fce39125867ce75134ce982bbcf906d7352670c77636c1c0d1ee8` -> `f87ebbf563e595724e05430884f4dcc871d55f6db794acb16073d5f28b21a1d3` (risk-selected strength and risk-band evidence retained).
- `claude_primary/coding/medium/1`: `eb016a13eeaf3f6da8f239e42d819a3070aee7b565f87384d60b9c87097f73ba` -> `67c4f157e540754f8b1a5560d1e5366e37971eaa844101967bbc83dc355ec1f9` (risk-selected strength and risk-band evidence retained).
- `claude_primary/coding/medium/2`: `1e3296e37271bb5105fa2fd76d75809fbbacbc0c785750ca8dd77efc8445c2e4` -> `88ffc54cf9dea7160c5ffe3aeebc1177d9dd6cebdafbe8500480937cbcd87f5b` (risk-selected strength and risk-band evidence retained).
- `claude_primary/coding/high/0`: `5b059ddaa27cbc710c1752dbc055fc5e0a04a9aa2c236242e1824c2592470628` -> `b92ce8bd8c3089929dfe98d9f82565809291df357e7ef14e5a0e6af2a77d57b6` (risk-selected strength and risk-band evidence retained).
- `claude_primary/coding/high/1`: `5b059ddaa27cbc710c1752dbc055fc5e0a04a9aa2c236242e1824c2592470628` -> `b92ce8bd8c3089929dfe98d9f82565809291df357e7ef14e5a0e6af2a77d57b6` (risk-selected strength and risk-band evidence retained).
- `claude_primary/coding/high/2`: `5b059ddaa27cbc710c1752dbc055fc5e0a04a9aa2c236242e1824c2592470628` -> `b92ce8bd8c3089929dfe98d9f82565809291df357e7ef14e5a0e6af2a77d57b6` (risk-selected strength and risk-band evidence retained).
- `claude_primary/coding/critical/0`: `5b059ddaa27cbc710c1752dbc055fc5e0a04a9aa2c236242e1824c2592470628` -> `b92ce8bd8c3089929dfe98d9f82565809291df357e7ef14e5a0e6af2a77d57b6` (risk-selected strength and risk-band evidence retained).
- `claude_primary/coding/critical/1`: `5b059ddaa27cbc710c1752dbc055fc5e0a04a9aa2c236242e1824c2592470628` -> `b92ce8bd8c3089929dfe98d9f82565809291df357e7ef14e5a0e6af2a77d57b6` (risk-selected strength and risk-band evidence retained).
- `claude_primary/coding/critical/2`: `5b059ddaa27cbc710c1752dbc055fc5e0a04a9aa2c236242e1824c2592470628` -> `b92ce8bd8c3089929dfe98d9f82565809291df357e7ef14e5a0e6af2a77d57b6` (risk-selected strength and risk-band evidence retained).
- `claude_primary/security/shapes`: `15ea9a70fc2d4f373a20b82af9e9168a072a16c268ad74fb6760462600a5dd15` -> `6a769a81e68caaa246a73bf25e7c695403bcdbc9bd93a9f0d3f4b52604505a68` (risk-selected strength and risk-band evidence retained).
- `claude_primary/security/low/0`: `a5b06c0b6d9cbcff210647b54db41507aacec51f3c4ae0e8072281844bd84126` -> `40c2c867ff300138501a46a41b07211df8feecd69f1f56005e5d482d1a51f3fa` (risk-selected strength and risk-band evidence retained).
- `claude_primary/security/low/1`: `a5b06c0b6d9cbcff210647b54db41507aacec51f3c4ae0e8072281844bd84126` -> `40c2c867ff300138501a46a41b07211df8feecd69f1f56005e5d482d1a51f3fa` (risk-selected strength and risk-band evidence retained).
- `claude_primary/security/low/2`: `a5b06c0b6d9cbcff210647b54db41507aacec51f3c4ae0e8072281844bd84126` -> `40c2c867ff300138501a46a41b07211df8feecd69f1f56005e5d482d1a51f3fa` (risk-selected strength and risk-band evidence retained).
- `claude_primary/security/medium/0`: `a5b06c0b6d9cbcff210647b54db41507aacec51f3c4ae0e8072281844bd84126` -> `6cf3a5d7a3cb10c73f8db02e0c68fc4a3e5fb4deadd7e1a610cf8a423cc09ef1` (risk-selected strength and risk-band evidence retained).
- `claude_primary/security/medium/1`: `a5b06c0b6d9cbcff210647b54db41507aacec51f3c4ae0e8072281844bd84126` -> `6cf3a5d7a3cb10c73f8db02e0c68fc4a3e5fb4deadd7e1a610cf8a423cc09ef1` (risk-selected strength and risk-band evidence retained).
- `claude_primary/security/medium/2`: `a5b06c0b6d9cbcff210647b54db41507aacec51f3c4ae0e8072281844bd84126` -> `6cf3a5d7a3cb10c73f8db02e0c68fc4a3e5fb4deadd7e1a610cf8a423cc09ef1` (risk-selected strength and risk-band evidence retained).
- `codex_primary_bridged/planning/shapes`: `87cb2fd064fac5dc14bf54ab8d1716d5dd24a107346530027a2549e5d70b6827` -> `a23fb9f006477af7d000c116ff284dd6c93bf8d3851ef4b39ba5827d075a7ec2` (risk-selected strength and risk-band evidence retained).
- `codex_primary_bridged/planning/low/0`: `a920c1aa542eb131020be36b9e8cd78022c5bf73bdb31ad0e2b0d90b5d7a5340` -> `24e960ce080fe9b4d905f7ca0cd524eb3e1ff53bf31ecd703518aeda22b438d0` (risk-selected strength and risk-band evidence retained).
- `codex_primary_bridged/planning/low/1`: `e144f4087d8971c38d270c783134ea83ebd17fb0056ae2346ce427f847971185` -> `62251a02587045162eb27288e193e700ddf0099e384d6176c9d3deccca52f661` (risk-selected strength and risk-band evidence retained).
- `codex_primary_bridged/planning/low/2`: `6871d7261369d15f931114021af22d660b31e3d67537185663b7b127a1ba5a31` -> `03cb1e271704ccada5ec2a10e2554fd3c09a0662a17ff94f0434bded27247e0a` (risk-selected strength and risk-band evidence retained).
- `codex_primary_bridged/planning/medium/0`: `cfef2732d70976006fb4103df99a19f16c0c7c39fcb46b3a74639ba408bcfe29` -> `5dbf00240cbe84c46ae0224063e448f7109ef502b6eb989873bcbd6e0d4c5404` (risk-selected strength and risk-band evidence retained).
- `codex_primary_bridged/planning/medium/1`: `d3dc69a3ffee5f141bdb713b30d73aa2bf03fc97b87c597b32569c42f1f426c0` -> `0df1475c6010db5a66dbff9e0b9e4ba5f07e602b5420f977824ca2fea47f7332` (risk-selected strength and risk-band evidence retained).
- `codex_primary_bridged/planning/medium/2`: `e39c404f6914942ff1b195fb794d1a511f85e5e26d9794234431b22d830c7028` -> `919468950b24e263342ee5f53cfd6da5476c34f57c66c680ca3a73908260d17b` (risk-selected strength and risk-band evidence retained).
- `codex_primary_bridged/coding/shapes`: `0caffb70e3a8da5aaad3546b2ce3194f16708ea57bd5efae62a9e2829eb08171` -> `aefa2ede351779e2362e61f36bd6f9338d64ebbdf1f239cc24bced1ee5806796` (risk-selected strength and risk-band evidence retained).
- `codex_primary_bridged/coding/low/0`: `b9a2a2608f62045f653ca71b381ee7e7c8362fe6c72beef7313855cdf13460fc` -> `e44b106fe24522eb8b493dd085f296eac53dfeee2593c8eaafe8f6e876b20f4e` (risk-selected strength and risk-band evidence retained).
- `codex_primary_bridged/coding/low/1`: `18c0967a57454578806f12874a10304ec5f3b45c6966fa39ca57360c528c8647` -> `01acc42652682e1894d4e6aea1adb5323ff5a9fd396a6eff2bfe6ecead2b3aa7` (risk-selected strength and risk-band evidence retained).
- `codex_primary_bridged/coding/low/2`: `278b4f1b3daa8dd4a4ad039deb1462eb30f436d8dbf13f9eccbd0118b0a0d09f` -> `4d3d0608449ccb48653fb0ed3d5efe41644976e3d52634f6776c51c0d4cc6353` (risk-selected strength and risk-band evidence retained).
- `codex_primary_bridged/coding/medium/0`: `72250533e11fce39125867ce75134ce982bbcf906d7352670c77636c1c0d1ee8` -> `f87ebbf563e595724e05430884f4dcc871d55f6db794acb16073d5f28b21a1d3` (risk-selected strength and risk-band evidence retained).
- `codex_primary_bridged/coding/medium/1`: `eb016a13eeaf3f6da8f239e42d819a3070aee7b565f87384d60b9c87097f73ba` -> `67c4f157e540754f8b1a5560d1e5366e37971eaa844101967bbc83dc355ec1f9` (risk-selected strength and risk-band evidence retained).
- `codex_primary_bridged/coding/medium/2`: `1e3296e37271bb5105fa2fd76d75809fbbacbc0c785750ca8dd77efc8445c2e4` -> `88ffc54cf9dea7160c5ffe3aeebc1177d9dd6cebdafbe8500480937cbcd87f5b` (risk-selected strength and risk-band evidence retained).
- `codex_primary_bridged/coding/high/0`: `5b059ddaa27cbc710c1752dbc055fc5e0a04a9aa2c236242e1824c2592470628` -> `b92ce8bd8c3089929dfe98d9f82565809291df357e7ef14e5a0e6af2a77d57b6` (risk-selected strength and risk-band evidence retained).
- `codex_primary_bridged/coding/high/1`: `5b059ddaa27cbc710c1752dbc055fc5e0a04a9aa2c236242e1824c2592470628` -> `b92ce8bd8c3089929dfe98d9f82565809291df357e7ef14e5a0e6af2a77d57b6` (risk-selected strength and risk-band evidence retained).
- `codex_primary_bridged/coding/high/2`: `5b059ddaa27cbc710c1752dbc055fc5e0a04a9aa2c236242e1824c2592470628` -> `b92ce8bd8c3089929dfe98d9f82565809291df357e7ef14e5a0e6af2a77d57b6` (risk-selected strength and risk-band evidence retained).
- `codex_primary_bridged/coding/critical/0`: `5b059ddaa27cbc710c1752dbc055fc5e0a04a9aa2c236242e1824c2592470628` -> `b92ce8bd8c3089929dfe98d9f82565809291df357e7ef14e5a0e6af2a77d57b6` (risk-selected strength and risk-band evidence retained).
- `codex_primary_bridged/coding/critical/1`: `5b059ddaa27cbc710c1752dbc055fc5e0a04a9aa2c236242e1824c2592470628` -> `b92ce8bd8c3089929dfe98d9f82565809291df357e7ef14e5a0e6af2a77d57b6` (risk-selected strength and risk-band evidence retained).
- `codex_primary_bridged/coding/critical/2`: `5b059ddaa27cbc710c1752dbc055fc5e0a04a9aa2c236242e1824c2592470628` -> `b92ce8bd8c3089929dfe98d9f82565809291df357e7ef14e5a0e6af2a77d57b6` (risk-selected strength and risk-band evidence retained).
- `codex_primary_bridged/security/shapes`: `15ea9a70fc2d4f373a20b82af9e9168a072a16c268ad74fb6760462600a5dd15` -> `6a769a81e68caaa246a73bf25e7c695403bcdbc9bd93a9f0d3f4b52604505a68` (risk-selected strength and risk-band evidence retained).
- `codex_primary_bridged/security/low/0`: `a5b06c0b6d9cbcff210647b54db41507aacec51f3c4ae0e8072281844bd84126` -> `40c2c867ff300138501a46a41b07211df8feecd69f1f56005e5d482d1a51f3fa` (risk-selected strength and risk-band evidence retained).
- `codex_primary_bridged/security/low/1`: `a5b06c0b6d9cbcff210647b54db41507aacec51f3c4ae0e8072281844bd84126` -> `40c2c867ff300138501a46a41b07211df8feecd69f1f56005e5d482d1a51f3fa` (risk-selected strength and risk-band evidence retained).
- `codex_primary_bridged/security/low/2`: `a5b06c0b6d9cbcff210647b54db41507aacec51f3c4ae0e8072281844bd84126` -> `40c2c867ff300138501a46a41b07211df8feecd69f1f56005e5d482d1a51f3fa` (risk-selected strength and risk-band evidence retained).
- `codex_primary_bridged/security/medium/0`: `a5b06c0b6d9cbcff210647b54db41507aacec51f3c4ae0e8072281844bd84126` -> `6cf3a5d7a3cb10c73f8db02e0c68fc4a3e5fb4deadd7e1a610cf8a423cc09ef1` (risk-selected strength and risk-band evidence retained).
- `codex_primary_bridged/security/medium/1`: `a5b06c0b6d9cbcff210647b54db41507aacec51f3c4ae0e8072281844bd84126` -> `6cf3a5d7a3cb10c73f8db02e0c68fc4a3e5fb4deadd7e1a610cf8a423cc09ef1` (risk-selected strength and risk-band evidence retained).
- `codex_primary_bridged/security/medium/2`: `a5b06c0b6d9cbcff210647b54db41507aacec51f3c4ae0e8072281844bd84126` -> `6cf3a5d7a3cb10c73f8db02e0c68fc4a3e5fb4deadd7e1a610cf8a423cc09ef1` (risk-selected strength and risk-band evidence retained).
## 0.8.91 pre-publish acceptance corrections (2026-12-12)

- `test_upd0888_older_install_bytecode` current `VERSION`: `0.8.90` -> `0.8.91`; the published 0.8.87 digest and current digest checks stay intact.
- `test_s47d_claude` version-chain assertions: current `VERSION`, current release key, and final key `0.8.90` -> `0.8.91`; `releases['0.8.90'] == current digest` -> `releases['0.8.90'] == PUBLISHED_0890` plus `releases['0.8.91'] == current digest` and inequality with the published 0.8.90 digest. Older published digests remain pinned.
- `test_s47d_claude` dispatched init frames: fixed `claude-opus-5-5` -> the model in each route. Memory and plugin refusal outcomes, the successful result, and all other init checks are unchanged; the fixture now reaches them under the 0.8.91 route.
- `test_s17c_installed_catalogue` model count `11` -> exact set equality between installed catalogue model IDs and loaded model IDs (currently 13, including retired models). The historical identity and immutability checks remain.
- `test_s15_owner_caps` process-lifetime socket audit rejection -> rejection during each owner-cap test, reset by test cleanup. This retains the no-socket check in its intended scope and allows later socket modules in the same native lane.
