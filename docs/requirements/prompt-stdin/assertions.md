# Existing assertion changes — owner 927

Every change below is required by owner 927: task text moves from argv to stdin.
No result, schema, settings, role-instruction, admission, cleanup, or usage assertion
was removed. New tests are in `tests.test_prompt_stdin`.

| Existing check | Old → new | Reason |
| --- | --- | --- |
| `test_bridge.ClaudeBridgeTests.test_run_is_contained_and_a_late_rejection_stops_it_and_blocks_until_reset` | Contract guidance, the one-evidence-entry rule, severity order, and every criterion description in `argv[-1]` → identical assertions on decoded `invocation['stdin'].message.content` | owner 927 |
| Same Claude check | `argv[-2] == '--'` → `--input-format stream-json` and objective absent from all argv | owner 927: stdin cannot be interpreted as CLI options |
| `test_bridge.CodexBridgeTests.test_happy_path_observes_before_and_after` | Evidence rule, contract guidance, and every criterion description in `argv[-1]` → identical assertions on `invocation['stdin']` | owner 927 |
| Same Codex check | `argv[-2] == '--'` → final argv element `'-'` and objective absent from all argv | owner 927 |
| Same Codex check | Scan config overrides in `argv[:-2]` → `argv[:-1]` | owner 927: the stdin sentinel replaces the two-element argv prompt tail; verified developer instructions still match installed role text |
| `test_bridge.CodexBridgeTests.test_launch_arguments_pin_the_disabled_features` | Sub-agent setting before `argv.index('--')` → before final stdin sentinel | owner 927 |
| Same feature check | Forbidden-sub-agent/MCP instructions in `argv[-1]` → same assertions on logged stdin | owner 927 |
| `test_s17c_installed_catalogue.ReadOnlyTranscriptTests.test_launch_argv_environment_control_bytes_and_records_match_round_one` and `s17c-read-only-transcripts.json` | Codex `['--', task]` → `['-']` plus exact UTF-8 stdin; Claude `['--', task]` → added `--input-format stream-json` plus exact one-user-message stdin | owner 927: fixture still pins all other argv, environment, control-file bytes, result and report bytes |
| `lifetime_caps.json`, `bridge.py::run_child` | 4 → 5 limit sites; retain the complete-line bound test and add the stdin-bound test | owner 927: the fifth site bounds stdin per launch |
| `lifetime_caps.json`, `container_runtime.py::_spec_problems` | 1 → 2 limit sites | owner 927: validate container stdin before create; original validation remains |

Fixture support now records fake provider stdin through EOF. Container fake support
records stdin separately from argv while its start gate is closed; no existing
container assertion changed. The owned-container test helper accepts optional stdin
without changing its existing defaults or assertions.

New lifetime entries cover `prompt_stdin` and `run_guarded`; their exact/over-bound
tests also show the next call accepts a fresh task. The guard's assertion itself
remains unchanged. It caught these missing entries before they were registered.
