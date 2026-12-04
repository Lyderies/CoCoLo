# P-7 status (builder, worktree ~/Code/temp/cocolo-p7, branch fix/p7-runner-child, base 9e3c1693)

State: DONE, committed; not pushed, not installed, runtime digest NOT refreshed (the primary does it at merge).

## Change
- `codex_agents/child_launch.py`: `CLAUDE_DISABLED_PLUGINS` (moved here from bridge.py, one list) and
  `CLAUDE_RUNNER_SETTINGS` (`{"enabledPlugins":{<each>:false}}`); the Claude `runner` path adds
  `--settings <that JSON>` and refuses a runner argv carrying any other `--settings` (P7-1). Idempotent.
- `codex_agents/bridge.py`: imports `CLAUDE_DISABLED_PLUGINS` from child_launch (definition removed).
- `docs/troubleshooting.md`: new section "Runner says custody unknown / custody.json unreadable" (P7-5).
- Requirement IDs P7-1..P7-5 in tests/requirements/p7.json; catalogue regenerated twice, byte-identical.

## Tests (red on 9e3c1693 -> green)
- codex:tests.test_s1_child_launch.RunnerPluginTests: red 4 failures + 1 error (P7-1 x2, P7-2; P7-3/4 pinned the
  existing decided behaviour and were green) -> 4 OK.
- codex:tests.test_a4t_custody.CustodyTroubleshooting: red on the base document (section absent) -> OK.
- Affected modules natively (tools/run-tests.sh): test_s1_child_launch, test_claude_init_plugins,
  test_s1_launch_inventory, test_a2a3_followups, test_s18_security_corrections, test_audit_a4r_runner,
  test_s32_runner, test_s53g_health_enforce (139 OK, 31 s); test_s32_runner_lifetime, test_s32_round2/3/4,
  test_a4t_custody, test_s32_runner_socket, test_s36e_goal_runner, test_billing_probe_worker, test_s20_logins
  (152 OK, 43 s); test_bridge (173 OK, 200 s); root test_generate_test_metadata, test_s1_launch_metadata (OK, 20 s);
  parallel_tests --module for both changed modules: metadata_errors []. ruff clean.

## Fix round 2 (primary decisions, 2026-12-05)
- P7-6: `child_launch` container path adds the same `--settings` table to the fixed in-image Claude command (a
  contained bridge argv keeps the bridge's settings file); `hook_config.render_gate_hooks` renders `enabledPlugins`
  from the same list (`child_launch.CLAUDE_PLUGINS_OFF`). `CLAUDE_RUNNER_SETTINGS` was renamed
  `CLAUDE_PLUGINS_OFF_SETTINGS` (shared by runner and container).
- P7-7: the S-1 Phase B property checks the plugin-off settings on every Claude model path, with negative controls
  (assertions.md A1-A3).
- Red: test_s1_child_launch 5 failures (container and gate rows in test_phase_b_contracts_every_path x2 contracts,
  test_P7_6) -> green (18 OK).
- Affected natively: test_s1_child_launch, test_claude_gate_transport, test_hook_config, test_gate_server,
  test_prompt_stdin, test_s18_security_corrections, test_s20_logins, test_s20_security, test_s20_image,
  test_s26_container_dispatch, test_s1_launch_inventory, test_claude_init_plugins, test_container_launch_journal,
  test_a2a3_followups, test_s17c_provider_adapters (237 OK, 3 skipped, 18 s); test_s32_runner, test_audit_a4r_runner,
  test_s32_round4 (OK).

## Follow-ups (primary: NOT built in this unit)
1. Runner init-frame plugin check: the bridge and probes stop a child whose init frame lists a plugin other than
   cc-plugin-privacy; the runner does not read the init frame, so an unknown future built-in would still load.
2. Runner `--tools` allowlist: the runner gets every built-in tool except the S-1 denials; no named list.
3. Live re-record of the runner child (init frame lists only cc-plugin-privacy; `--settings` as a JSON string accepted
   by the real client): Phase B / S47c.
