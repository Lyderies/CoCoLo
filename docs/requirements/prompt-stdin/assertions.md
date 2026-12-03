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

## Full-run fix round 2 — owner 927

All six checks below use `HostVerificationTests.verified`. Each retains the exact
worker-result path assertion; only its transport source changes.

| Existing check in `tests.test_project_driver` | Old → new | Reason |
| --- | --- | --- |
| `HostVerificationTests.test_a_verifier_gets_the_recorded_worker_result_through_the_host` | `assertIn('.orchestration-input/worker-result.json', invocation['argv'][-1])` → identical path assertion on `invocation['stdin']` | owner 927 |
| `HostVerificationTests.test_operational_qa_of_a_host_worker_and_verifier_goes_through_the_project` | Same path in `invocation['argv'][-1]` → same path in `invocation['stdin']` | owner 927 |
| `HostVerificationTests.test_accepted_reconnaissance_of_the_same_task_is_trusted_routing_evidence` | Same path in `invocation['argv'][-1]` → same path in `invocation['stdin']` | owner 927 |
| `HostVerificationTests.test_a_complete_orchestration_never_opens_the_ledger_or_pauses_the_collector` | Same path in `invocation['argv'][-1]` → same path in `invocation['stdin']` | owner 927 |
| `HostVerificationTests.test_owner_learning_commands_work_on_a_project_whose_learning_lives_in_its_own_store` | Same path in `invocation['argv'][-1]` → same path in `invocation['stdin']` | owner 927 |
| `ManyRunsTests.test_a_verifier_and_qa_of_an_early_run_work_after_later_runs_pushed_it_past_four` | Same path in `invocation['argv'][-1]` → same path in `invocation['stdin']` | owner 927 |

The placed result's exact content, read-only mode, input file list, recorded
outcome, QA and custody assertions remain unchanged. A new real-pipe check in
`test_prompt_stdin` exercises the real prompt builder and both adapters, proving
the worker-result path reaches provider stdin and is absent from argv.

`test_watchdog_lifetime.WatchdogOwnershipTests.test_unconfirmed_watchdog_fences_success_and_preserves_an_earlier_abort`
changes only its selector fixture: `[(None, None)]` →
`[(SelectorKey(child.stdout, 12, EVENT_READ, None), EVENT_READ)]`. No assertion
changes. The [selectors API](https://docs.python.org/3.14/library/selectors.html#selectors.BaseSelector.select)
requires `(SelectorKey, ready-event mask)` pairs; EOF makes stdout readable.
The [CPython 3.14 implementations](https://github.com/python/cpython/blob/3.14/Lib/selectors.py)
filter missing keys, including after unregister, rather than returning `None`.
`run_child` owns the selector on one thread; it does not unregister stdout during
selection. There is no supported production `None` event to handle. Both original
watchdog/fence outcomes and all cleanup assertions remain unchanged.

`test_health_holds` and `lifetime_caps.json` remain unchanged. The shape-update
fixture now records the exact base → owner-927 entries for `bridge.py::run_child`
(4 → 5 checks) and `container_runtime.py::_spec_problems` (1 → 2 checks), including
their stdin lifetime text and existing test bindings. These were documented above
but missing from `s15-cap-shape-updates.json`; no cap assertion was weakened.
