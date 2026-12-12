# Local runtime identity

The original 0.8.94 assembly passed 42 focused checks. After integration, two identity checks in the initial 36-case selection rejected a digest mismatch. Require a new version with distinct runtime bytes and an unchanged history. Containers remain off. Acceptance requires the affected checks and independent review.

The test-first selection then recorded four expected version and floor failures in 42 checks. After the bump, all 66 selected cases passed, including the archived takeover and older installation cases. The runtime digest covers 320 files. All previous release entries were preserved.

## Process launch inventory

The separate inventory selection found two stale comparisons in 25 tests. The merge generator changed only module syntax hashes for 13 files and one additional entry in the same bridge module. Both inventories have the same keys and all other fields match. A second generation found no difference. These mechanical changes need independent review before acceptance. They do not prove live isolation.

| Entry | Earlier hash | Local build hash |
|---|---|---|
| `codex_agents/account_observation.py` | `6518b9f2e1fad776f4ca909b9e365dc5a3947de84731fb8f57c508585e1850a0` | `5d99e318e5b6d559df6c1e4ebdd85e038cd6446ffd4b8fa45b202d2437afb2f9` |
| `codex_agents/adapters/codex.py` | `9afeb758a10066ce5b9f967f5ee031490754e6c4d198620200590c96773c8101` | `9e4a456c4e1a2a5f84f1b933bcd173d4774d01b74c0f6f3a8a7d47a4ebb253b4` |
| `codex_agents/adapters/codex_runner.py` | `4dd376a83f602d2484cf94771a3ac07a3553766c74f60c5d6cc1424f6a38ecb5` | `2688b431abc65fb39169f9784d986fdd41b62270f231dad9ddd02cf3638c4658` |
| `codex_agents/bridge.py` | `3269b8bfe55687623e68d9412ae914b614631073cdf756343fa3727a6cc9ed9c` | `f434d4fe7d3c960365f420911b77aa27d0667820f8052dbce30efd69e86af123` |
| `codex_agents/bridge.py:_WatchdogOwner.start:subprocess.Popen:0` | `3269b8bfe55687623e68d9412ae914b614631073cdf756343fa3727a6cc9ed9c` | `f434d4fe7d3c960365f420911b77aa27d0667820f8052dbce30efd69e86af123` |
| `codex_agents/child_launch.py` | `f8337607d9051284ac727d192ca577a8f928db098c40b58896955a5e16a63fbe` | `6ff932e75d0f801bbc1811040acd83088ae3fd36e384bfbf9f92ec30527f3045` |
| `codex_agents/codex_worker.py` | `2ce8ce26e2acce461328e149a99cc85fbc669c524f5bf31abfbe97d20e087b8e` | `2776c7c5342d5589b2b5a722915e69e6f59dbb84b461c55fb5501dd98b967f04` |
| `codex_agents/dispatch_api.py` | `82b4006f920876b24cabef9b6a945d12d374b3d667a4abcb628a534a4fa8a27e` | `b24eadf0e0d66cfe440e2f8b6eee699c49b99082b27ad2d0fc3a10fb5b85f483` |
| `codex_agents/learning_contracts.py` | `b18732cc8981d59884cb65ff7bbdb138080eb3178f6a299a3bed9b7ddbe668c4` | `5e351bb45dffa55bd0e6c9a05f45b46a624f0b698accf1ad78f326a37f8cacc7` |
| `codex_agents/login_store.py` | `4f20791623a8682ef37b0b330e53c6d2418b930e7ddbb6e5b736482beb7a892a` | `282a1aabc0b663bf70c998666b5d5eb0cd4f051c538fdcdce2e1de5080e74f61` |
| `codex_agents/preparation_reasons.py` | `bfb192aada6a14dc6afc55f6898607c3c76c68fd12ae5a9f64283fedf9459170` | `0b651a3fa1d79a1fd90fc5f2f4e62b26729cc5c8bee4b8ef358fc3586ceda66a` |
| `codex_agents/provider_observation_contracts.py` | `7d43cf9f093d4d50284a54a73ef92d92adb311eaabbd70c2469b78adaf6c281b` | `ce109793f240bdff121f79e252be2fbb6eb33ad5d590f3bf17ac09df086ecf3d` |
| `codex_agents/refusal_steps.py` | `a93bf994b780d9f1a0e2f7197b8fc2e10a0a5048bdb9866c67ccf23dc502fd8f` | `8c2afef8901992cf9e79062b4694ff3e6c784204262ca0bd5376d6b1d54e7fe5` |
| `codex_agents/runner.py` | `ec4b823a9888c4c6fb9c23d9deb72045539cd46f560b0d5c0fea0b7feca165be` | `b6bdc08877a86390e0a58f6eb8f1fff128efe6a5286b2c0e156f16710c24e9e9` |

After regeneration, all 234 selected tests passed across 17 modules, including the launch inventory, routing, activation, lifetime, identity, login, takeover and release checks. All eight catalogue checks passed. Two catalogue generations matched and lint passed. The installer and client suites, affected run, source review and independent package decision remain open.

The subsequent six-module simulated probe selection exposed incomplete test fixtures. The corrected selection passed all 179 cases and eight metadata checks. See [the integration evidence](probe-integration.md). No change to the runtime or the activation gates.

The [overlap selection](overlap.md) exercised a real disposable ledger and journal with synthetic containers. All three competing stop and recovery cases passed. Keep the live resource handoff pending.

The monitor-first ordering also passed across all three starting states. Six overlap cases are registered. Independent confirmation and real platform obligations remain pending.

Two more H-N25 cases exercise real last-holder exit on injected engines. See overlap.md. The 29-case selection passed. Final independent source and live evidence remain open.
