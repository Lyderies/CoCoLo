# RSV-P2, RSV-P5 and RSV-P7 assertion changes

D1916 adds a read-only history operation. The previous-release reply catalogue remains frozen under RS-B-B4m-2.

| Pin or assertion | Before | After |
| --- | --- | --- |
| `test_b2_service_outcome.OPERATIONS` | Existing history operations through `history.holds_report` and other registered operations | Same set plus `history.capacity_diagnostics` |
| `test_holds_report.service_for` fixture authorization | `history.holds_report`, `history.capacity_report` | Same set plus `history.capacity_diagnostics` |
| `test_holds_report_socket` CLI request order | holds, usage, takeover | holds, capacity diagnostics, usage, takeover |
| `test_holds_report_socket` CLI recovery status | `reasons`, `stale` | `reasons`, `stale`, `runs: []` for the fixture. The existing holds wire reply retains its exact field assertion. |
| `reply_shapes.REPLY_FIELDS` | No capacity diagnostics row | New required fields `admission_room`, `recovery_runs`, `result_blockers` |
| `history_api.LARGE_REPLY_OPERATIONS` | No capacity diagnostics entry | Adds capacity diagnostics so one bounded reply can carry every entry in a full observed journal pass |
| `service_host` owner and primary read operations | No capacity diagnostics entry | Both accept capacity diagnostics under the same enrollment rules as holds |
| `test_reply_shape_live.DRIVERS` and `test_reply_shape_lanes` | Group sizes `[23, 13, 6]` and recorder hash `e41221c0f47138c42f80d2c18f9f7a60f44fa7487a59c4cf5e6dd1648f8bff8d` | Adds `test_rsv_p2_capacity_reasons` to account/history, sizes `[24, 13, 6]`, hash `afa4d8a509ca23d03b4fa0e2b2a18e8c6ca942d54e792000a63e24cede418406`. Removing that single driver yields the old hash. |
| Review step refusal parser | Closed existing refusal envelope | Accepts the validated pair `admission_room` and `result_blockers` exclusively on `result_capacity_busy`, and preserves the projected review refusal fields |
| S14g query fixture | No capacity diagnostics hold lookup | New charge-holder query pins the full `(project_id, kind, identity)` lookup. The existing recovery query also serves the restart count. |
| Lifetime-cap inventory | No diagnostic or restart snapshot entries | One wire list bound, one read-only blocker query bound and two restart snapshot counts |
| RSV-P5 holder buckets for a retiring row without a body | `live=0, retiring=1` | `live=1, retiring=0`. Rows with a body remain in the retiring bucket. |
| RSV-P2/P5 red fixtures | Stubbed status/report transport and expected full handles | Simulated frame exchange with the real request codec, project service, response codec, terminal client and CLI. Expected `hrn_` plus 12 hex digits. Tests also exercise the older-service refusal shape and the eight-digit request digest prefix. |

The correction after the primary's native R9 failure keeps the RSV-P5 requirement wording and its expected diagnostic values.

| Assertion | Before | After |
| --- | --- | --- |
| `test_busy_refusal_and_learning_status_name_releasing_run` | `learning-status.project_capacity.{admission_room,result_blockers}` | `learning-status.capacity_diagnostics.{admission_room,result_blockers}`. The older-service fixture also asserts that the sibling key is absent. |
| `test_kept_result_bytes_reduce_admission_room` | `learning-status.project_capacity.admission_room` | `learning-status.capacity_diagnostics.admission_room`. The live count remains under `project_capacity.results_in_flight.live`. |
| `test_learning_status_project_capacity_contains_only_limit_entries` | No check of every entry's shape | Each value is a dictionary with exactly `limit` and `live`, matching the R9 capacity map. |
| Spawn inventory `cli.py` digest | `e576fdb0fa1712998fb0429024f7c0dd2b99317115695881ee1e9b7fb54dd016` | `778c0d9f100a63fead2e478762458cf38e14826fb5c03dda7da0f2d9614aa493`. The process boundary inventory and arguments are unchanged. |

The runtime package inventory adds the contracts and report modules. The reviewed AST inventory pins the module changes below. All process-boundary sites and arguments match the prior inventory.

| Module | Before | After |
| --- | --- | --- |
| `cli.py` | `3be4715c20cdb2053cf94d139967527fbc83970891bd47f83bf3fca5886e6d19` | `778c0d9f100a63fead2e478762458cf38e14826fb5c03dda7da0f2d9614aa493` |
| `codex_agents/capacity_diagnostics_contracts.py` | `absent` | `57aee9321e72f6985c9062fa5f0704c25ae762710ee6d72a14da4fe85f79d840` |
| `codex_agents/client_runtime.py` | `606251362a390f40f54cfbda5295b35a5ea88a2527a9eb3f14cd4daaf39beb78` | `9e7f6ac6ca21479952152d95ae87d88459bd9a45d6fef4adfc2017e075a2cfe9` |
| `codex_agents/container_recovery.py` | `cdf3f8fd6492ba90d72067bf48737787fc42f93e5e856ba714b8367c6ec46060` | `29e87e43c5e4981293d7b126eaedd214fb447bc36dc64085f86ff3de953eb722` |
| `codex_agents/history_api.py` | `5e2240653a55fd03df19555fb473b3d4f4f84405f3171afb4c32e22ec8a4d52e` | `e9ced6d3b8e96f95119eba797c803b065359d73663ccbed21ea1a1e38a514468` |
| `codex_agents/history_service.py` | `6d51aeceb2c7ca79542392ba1435306ab0770777bd4b57bc6492edbfaa512823` | `e568ba9287831bf760f1e48b75b80a927c3aee7a4b697e5417488a6005a9d540` |
| `codex_agents/project_capacity_diagnostics.py` | `absent` | `83675af3058a4905f4270b36dfeffc94c071867613aa32bcf8e22f7cf4496284` |
| `codex_agents/project_capacity_report.py` | `4634799fb0023875b89d514699ae578f142bf6d15a1509217726322753cc0759` | `09421d2094241f2e20cf53728df6b010501cae8d1e86cbed3e8d73bd2554449a` |
| `codex_agents/project_driver.py` | `637b514afbf7b524c5ff1f345013315c24686ada3a3e7a49facce69880010387` | `da921c531b58ce71c78a904bae0e256b9d9420c694eed584173261ef98784f1b` |
| `codex_agents/project_history.py` | `28b7c2bbc6fc529a6636061b406e27539078f3d8888c7a5fe9aa7e76a8d52659` | `5b860d290efc9a65c17b63007aeaa2119dcc754ac4482cbeb065b51b7c87b271` |
| `codex_agents/recovery_report.py` | `748577ffb34409cb0c45a46b419d13fedc2fb028ab27d1b36084b46090722486` | `69941d187fab2ef64220694e73034d83394de83f091393602b42f78a48212df5` |
| `codex_agents/reply_shapes.py` | `a9c99acd00881f995395264d632a8cd043a641f8301389a8e238355762bf700d` | `c1a863f22c0ce9d2e051e4d2a5700cef6db7fd9d65833cb089ea3abf4a675428` |
| `codex_agents/review_runner.py` | `9b790b56a50f9d8602b67d9f42e30cc990442ca1eff5278eb01757d2ad07fc3f` | `4ee8bbbf49d460daf62f858553913d135af7e739479c8a9c2b31cdd7951ff141` |
| `codex_agents/runtime_files.py` | `c17d3f6b2fc15fb4adeb56bdfe1a51a1a296bd42f31674c97d82020db855670f` | `f9b2d3f022dfbb97dfd249f7bee78fd2d8a2a41fd5dda1f70a64f3e38f5a8d0d` |
| `codex_agents/service_host.py` | `4381074730454a17e19f9bf937f1725716b71fa03a1b68aa2d5a6badf5681eef` | `74bb178e1ec1552d51368ce857f9e852c3b426dcd8c1f7893d0cbc32b524b2e9` |
| `codex_agents/service_restart.py` | `4cdf98f4bcfbe81a554aad2bd2d77c200b69b2bbf830540cfef76cec7e2e5880` | `b13e739686c9ba68b0dd6cb9d3442de7f622debcb5072464f195f28559b019f8` |

## Restart reply and message audit for D1849

The before column uses `843e08f0c`, the base before D1911 reporting. The after column includes review 1.

| RSV-P7 shape | Before | After |
| --- | --- | --- |
| CLI `stopped` reply | `ready`, `outcome`, `reason_code`, `held_slots`, `released_at_stop`, `recorded`, `message` | Adds `needs_settlement` and `results_in_flight`. Both are integers from the same snapshot or both are null when the snapshot fails. |
| Stopped with no held slots | “The next CoCoLo request starts a fresh one.” | “The next CoCoLo request starts a fresh service.” Adds the charge sentence when the snapshot shows remaining custody. |
| Stopped with held slots and zero or unknown releases | “The next CoCoLo request starts a fresh service, which releases them.” | “The next CoCoLo request starts a fresh service. Any remaining reservation stays charged until the fresh service completes settlement.” |
| Stopped with a positive release count | “N of them was/were released as it stopped; the next CoCoLo request starts a fresh service, which releases the rest.” | “N of them was/were released as it stopped. The next CoCoLo request starts a fresh service.” Adds the charge sentence if the snapshot shows remaining custody or if fewer slots were released than held. |

`test_unfreeze_restart` pins the stopped outcome, held and released counts, and the `stopped` and `not running` message fragments. `test_unfreeze_live` pins the stopped outcome with zero held slots. Refusal message fragments are covered by `test_unfreeze_refusals` and `test_unfreeze_trust`. The not-running CLI envelope has the seven original fields. The refused envelope adds `error`. The frozen reply catalogue covers `service.stop_for_restart` with exactly `stopping`, and restart-use records pin `at_ms`, `outcome`, `reason_code`, `held_slots`, and `released_at_stop`. The checkout contains no pin for the full old stopped CLI envelope or the replaced message suffixes. The RSV tests exercise the zero-release, positive-release and unavailable-count replies.

## Review 1 pins

| Pin | At `dd055539e` | After |
| --- | --- | --- |
| RSV-P5 S14g blocker query | Lease SQL labels selected as charged | Verified charged lease identities supplied by admission's count. The full `(project_id, kind, identity)` hold join remains pinned. |
| RSV-P7 lifetime-cap inventory | Two restart-only SQL counts | Restart uses `project_history.py::_result_counts`, already pinned for its bounded lease checks. |
| Spawn inventory `project_capacity_diagnostics.py` | `83675af3058a4905f4270b36dfeffc94c071867613aa32bcf8e22f7cf4496284` | `9f27ac59374435dc8310dfb6780f43db788b5c04a518009d1ce74460fdb8ac62` |
| Spawn inventory `project_driver.py` | `da921c531b58ce71c78a904bae0e256b9d9420c694eed584173261ef98784f1b` | `ab7c04707848d8957bf9a768c82c816fc60598280bfc59a4dfdc5a4962bbba08` |
| Spawn inventory `project_history.py` | `5b860d290efc9a65c17b63007aeaa2119dcc754ac4482cbeb065b51b7c87b271` | `6f63df2b8458fcceb51dbb69c6319070cd22812fbb885e2209226c6337b69e97` |
| Spawn inventory `recovery_report.py` | `69941d187fab2ef64220694e73034d83394de83f091393602b42f78a48212df5` | `3717ea212ede3b27a0f3dcae7edee921d1c9c0a7d8ae34e52c546a6c9fe0059a` |
| Spawn inventory `service_restart.py` | `b13e739686c9ba68b0dd6cb9d3442de7f622debcb5072464f195f28559b019f8` | `c22d9efec470a317f8e273c103f7e7192157f16ebf142c56215488e633be1815` |

## Review 3 correction for RSV-P2

| Assertion or pin | At `5e3971b90` | After |
| --- | --- | --- |
| `test_learning_status_lists_pending_lost_run_without_known_reason` | A stopped instance's pending run awaiting process evidence was absent from `recovery_pending.runs` | The list contains its abbreviated handle with `reason_unknown`. The existing test still requires a confirmed settlement to disappear from the list after an incomplete sweep. |
| Recovery diagnostics wire reason codes | The closed set had no code for an unknown reason | The closed set includes `reason_unknown`, with the same 256-row limit. |
| Spawn inventory `capacity_diagnostics_contracts.py` | `57aee9321e72f6985c9062fa5f0704c25ae762710ee6d72a14da4fe85f79d840` | `bb33dc67ac9b3b355f2d75416aa0331c323a9792a9560c39ae5558d617f5ec49` |
| Spawn inventory `project_capacity_diagnostics.py` | `9f27ac59374435dc8310dfb6780f43db788b5c04a518009d1ce74460fdb8ac62` | `3bc54df179dde79c501d307bb2dd1efdbded55825bf0f5dc62332513dff5a1e1` |
| Spawn inventory `project_driver.py` | `ab7c04707848d8957bf9a768c82c816fc60598280bfc59a4dfdc5a4962bbba08` | `8ce6a6da99ea9db63df55de0fd37e0c60598ad020677e55e8f2350b558cc0584` |
| Spawn inventory `recovery_report.py` | `3717ea212ede3b27a0f3dcae7edee921d1c9c0a7d8ae34e52c546a6c9fe0059a` | `03c95689241da59bd47d6b81cedb2d43248750f843c92b0a7787dc1c031413db` |

The spawn inventory changes are limited to module digests. The process boundaries and arguments match the previous inventory.

## 0.8.114 batch review correction for RSV-P5

| Assertion | Before | After |
| --- | --- | --- |
| `test_review_step_recognizes_the_enriched_busy_refusal` | The classifier returned the busy reason and rejected malformed diagnostic fields. | The real learning-review command returns the validated `admission_room` and `result_blockers` values in its JSON refusal and saves them in the dispatch step reply. The test also asserts the exact legacy JSON refusal and the rejection of malformed enriched replies. |
