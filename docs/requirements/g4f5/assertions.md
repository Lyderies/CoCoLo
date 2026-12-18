# F5 assertion changes (D1849 / D1902)

Incoming IDs: G4F5-1, BLK-15, S47D-K1, F4 / F4d, D1894, D1902, H-G4F5-CODES, H-G4F5-MONITOR, H-G4F5-TESTFIX. H-G4F5-LIVE and H-G4F5-NATIVE retain their outgoing acceptance obligations. No requirement or exact refusal-code assertion is weakened.

F5c incoming IDs: S47D-R3, S47D-K1, G4F5-1; H-G4F5-NATIVE remains pending primary acceptance. No assertions or pins changed. Statement old → new: unnamed fixed-command monitoring in child_launch.py and obsolete no-init-check claim in security-model.md → explicit in-image container command host checks for prompt-only direct dispatch, failure stops, and OFF until S26 go-live. Existing test_s47d_claude.py is untouched; its RemainingSourceTests regression is the red-test file for this correction.

## Existing fixture: old → new

Only `test_golive_results_accc.BridgeRefusalTests.run_lines` setup changes:
- Input `payload` alone → `json.dumps(init_frame(tools=['Read', 'Glob', 'Grep'])).encode() + b'\n' + payload`; add the fixture import of `init_frame`.
- Observer unconditionally appends/calls back → skip the `system` / `init` control frame, then execute the original append/callback unchanged. This keeps rotation and consumer failures tied to the scrubber stimulus.
- Every one of the existing module's 21 assertion ASTs is identical to HEAD. All eight module tests pass. No result_scrubbing.py edit.

## Additive contracts

- Implicit prompt-only model → explicit `--model claude-opus-5-5`, independently selected by the host, matching the same bridge init policy. Existing plugin/tool/MCP/model/API/permission/directory/memory verdicts and schema-held version policy are unchanged. `init_client_unsupported` is registered and recovery-tested; the prompt-only route has no held schema, exactly like bridge._check_claude_init(..., schema_held=False).
- Twelve previously unregistered init/missing/malformed stop reasons → registered durable reasons, each with status wording. Exact-code assertions remain unchanged; the stop/status/restart/recovery test checks all twelve.
- New-module positive control initially required whole-stream completion and `('gone', 'run_ended')` → a valid-init pipe deliberately stays open and the handle must return as `('started', None)`; the test then explicitly stops its fake container for cleanup. This strengthens the valid-init requirement and preserves runner control responsiveness. It was red (`absolute_deadline`) before the init-only handshake change. Owned bridge valid-result assertions still require `run_ended`.
- The host-only `contained_init_admitted` parser unwind ends the local log follower, never the container, and is neither returned to consumers nor stored as a stop reason. All rejection reasons remain exact and stop before return.
- New tests stay in `test_g4_f5_contained_init.py`; additive module/requirement metadata only. The pre-init UI cap entry is appended at the END of lifetime_caps.json sites and tested at overflow plus fresh-stream recovery; no new limit is introduced by monitoring.

## Source pins: base → final (D1849)

Only these module digests and their existing spawn rows change; no spawn site or call expression is added or removed.

| Module under codex_agents/ | Old AST SHA-256 | New AST SHA-256 |
| --- | --- | --- |
| adapters/claude.py | db19b01f2e3268af49f74e6ce356836e41bd5f004d2e799fec26b33e47aa2a62 | e682c7617f334d1c18d7eeb155b85a5cb6fda996fa51cd626ed9f0d15ef654a4 |
| bridge.py | a04eaec3d0fa5882356aeb7b94e5c79c7b8785ac0ecabe5302776cde57a7017f | 707642bb214ca19db51c92a8bf9f26203c7dd2d615430d0b147a7ab09cddf12f |
| child_launch.py | 6ff932e75d0f801bbc1811040acd83088ae3fd36e384bfbf9f92ec30527f3045 | 0b09409569daf51185967532655ec0e987c522b6922ba3d10148f10bf180aeae |
| launch_journal.py | 2603b973f9d5627cb680fa51c27bc07fba549720423a5ef3731214c97ca2a251 | f9fb294e96ef3e98be25f26670a6c3b8a1419114e1b424feb9559249af69b5d1 |
| container_launch.py | 5fcb9d8366caa2cb044b08df8d65a2ed170bafb515c447df078ed8420779049b | 3f2d4ea1177bde6426714cc1a38dd088f2589e25f5988c4ebf0ed3e112048f33 |
| runner.py | 686d312039526ddaede9faf61a8cc3a03108512e463f1a9951ca94c3fd7d4457 | ddf5e649f189405c866ccb08b1a63a20636b4a3b73b1ec485b3f904a3f34cf8e |

Catalogue regenerated twice byte-identically: `2d5b98f50d2d1d16cc2681c9fc792090168bb012c792c26d6723bdee90b3fee8`. Final root and touched-module runners report `metadata_errors: []`.

## Fix round 1: review corrections (2026-12-18)

Incoming IDs retained: G4F5-1, BLK-15, S47D-K1, S47D-R3, F4/F4d, D1894, D1902, H-G4F5-CODES, H-G4F5-MONITOR, H-G4F5-TESTFIX; D1849 authorizes these pin/assertion updates. Review: 040-g4-f5-review-run-20261218-160418, findings 1–7. H-G4F5-NATIVE and H-G4F5-LIVE remain primary/owner acceptance obligations. Original red commit is **d5300753f**; fix-round red file is packages/codex-agents/tests/test_g4_f5_contained_init.py (uncommitted).

Old → new assertions: overflow prelude followed only by result → overflow prelude followed by valid init AND result; malformed UI followed only by result → malformed UI followed by valid init AND result. These strengthen boundary proof. Synchronous prompt dispatch result → poll pending admission, trusting only its completed successful result. Existing acceptance assertions remain. New regressions require failed-reap refusal, silent-open-pipe control responsiveness/deadline/cancellation, fixed exception alerts, real bridge_argv command policy parity and first stop reason under concurrent cleanup.

Canonical inventory reorder: the reviewed candidate's reorder is retained. golive_spawn_inventory.json is serialized with sort_keys=True (lexical object-key order), including existing rows; ordering alone changes no site or policy. Only the four F5 modules' AST pins and corresponding existing spawn-row digests change. No spawn expression/site is added or removed.

| Module | Old AST SHA-256 | New AST SHA-256 |
| --- | --- | --- |
| codex_agents/adapters/claude.py | e682c7617f334d1c18d7eeb155b85a5cb6fda996fa51cd626ed9f0d15ef654a4 | 45fd0a0839626b908df5d6977eafcef5484c0e1364d8c7300d6a36c58cb57c73 |
| codex_agents/bridge.py | 707642bb214ca19db51c92a8bf9f26203c7dd2d615430d0b147a7ab09cddf12f | 6ccc9ffbd737b0f6b7b019c5e9c37e7dff4e6c92ba383ec3506bf5f062088955 |
| codex_agents/container_launch.py | 3f2d4ea1177bde6426714cc1a38dd088f2589e25f5988c4ebf0ed3e112048f33 | 26d761718529b739deea5d066d552faa2c806b6700e6d0bde4e229313e7cc24a |
| codex_agents/runner.py | ddf5e649f189405c866ccb08b1a63a20636b4a3b73b1ec485b3f904a3f34cf8e | ad20eabce0cf0c5d3a0bad3fe1755d94c444fa2e97cee2ca9bb85721139414e5 |

The fixed-error checks also cover cancellation after admission when queuing cleanup itself fails: cancellation remains a fixed refusal with may_exist=True; no raw exception reaches alerts. The seven new tests became eight after this additional item-3 regression.

Fix-round final catalogue regenerated twice byte-identically: `8ce5f2b26bc9e33498dc52b1fa6e9fc23d3f31a3ee5c73cd965e60306c6f8e46`; final root and F5 module runners report metadata_errors: []. The inventory retains its original one-space indentation; this fix changes only six digest values for the four listed modules, and no site keys or call expressions.

## Fix round 2 of 2 (2026-12-18)

Incoming: confirmation 040-g4-f5-confirm-run-20261218-165925 findings 1–4; G4F5-1, BLK-15, S47D-K1, S47D-R3, F4/F4d, D1894, D1902, D1849, H-G4F5-CODES, H-G4F5-MONITOR, H-G4F5-TESTFIX. Existing code and fixture obligations remain covered. H-G4F5-NATIVE and H-G4F5-LIVE retain their primary/owner acceptance dispositions. No requirement is weakened.

Old → new: two elapsed-time assertions requiring silent dispatch to finish within 1.5 s → event ordering proves that the production reader has registered its silent open pipe, dispatch has returned pending, and controls run while the reader remains blocked on a test event. A selector-driven fake monotonic clock crosses the absolute deadline; completion uses an event rather than sleep/poll loops. Event wait timeouts are deadlock guards, not performance acceptance thresholds. Existing exact refusal, no-trust, write and ledger assertions are preserved. Five added regressions cover production pause, STOP marker, stop request, adapter budget closure, and close after successful admission with no subsequent poll; each requires attempted stop, recorded cancel_requested, and the retained stop future.

Runner AST pin old → new: `ad20eabce0cf0c5d3a0bad3fe1755d94c444fa2e97cee2ca9bb85721139414e5` → `ab9b8532faf5d720b9c8c95e3e01919e0ebbc1eca27d324cdaf78030bdd73d82`. No process expression/site changes, canonical ordering is retained, and no other inventory row changes. child_launch.py changes comments only, so its AST pin is unchanged.

Documentation old → new: unconditional “container is stopped on failure” → stopping is attempted and tracked, and unconfirmed cleanup awaits OS death proof. This states container_launch.monitor_dispatch's existing may_exist behavior; refusal/trust requirements are unchanged.

Final-round catalogue regenerated twice byte-identically: `ea35fa7c1b5dd47af12b1d6930aa2ce07c43d8411fba2812dc0eaed925c70d1e`. Final F5 and root metadata checks report metadata_errors: []. Exactly five new G4F5-1 check entries; module/layer/stage registrations are unchanged.

## 0.8.114 CI inventory

S1-2 and H-G4F5-MONITOR require the exact inventory to include the F5
host-side process sink introduced by `a992fb0af`.
`ContainerLauncher.monitor_dispatch:run_child` goes from absent to present
in the process sink list. The approved container log follower uses the
started container's attach arguments. Provider builder coverage and the
exact inventory comparison stay in force.
