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
