# P-7 assertion changes

No existing assertion was removed or weakened. New tests: codex:tests.test_s1_child_launch RunnerPluginTests (P7-1..P7-4,
P7-6, P7-7) and codex:tests.test_a4t_custody CustodyTroubleshooting (P7-5).

Strengthened (fix round 2, primary decision on open question 3), all in codex:tests.test_s1_child_launch:
- A1 `phase_b_violations` (the S-1 Phase B property). Old: a Claude model child passed with `--setting-sources` empty or
  `project` ("user/local settings (plugins) not excluded"). New: that check is kept unchanged, and the child must also
  carry exactly one `--settings` whose `enabledPlugins` sets every CLAUDE_DISABLED_PLUGINS entry false ("built-in
  plugins not turned off by settings"). Reason: settings sources cannot turn Claude's built-in plugins off (P7-7).
- A2 `test_phase_b_contracts_every_path`. Old: rows were built in a temporary folder and checked after it was removed.
  New: the same rows and the same per-row assertion run while the folder exists (the property now reads the bridge,
  billing and gate settings files), plus a new assertion naming every Claude model path in the sweep. The row count
  (>= 19) and uniqueness assertions are unchanged.
- A3 `launches()` Claude gate row. Old: `gated_command(..., settings=root/'settings')` with no file there (the settings
  check is mocked with `_gate_settings_sources`). New: the same call, with the product's own rendering
  (`hook_config.render_gate_hooks`) written to that path first, so the property reads the real gate table.

`bridge.CLAUDE_DISABLED_PLUGINS` is now imported from `child_launch` (same four names, same order); the existing
check `codex:tests.test_claude_init_plugins` (set of names) is unchanged and passes. The gate rendering gained one key
(`enabledPlugins`); no existing gate test pins the full JSON (test_claude_gate_transport, test_s18_security_corrections,
test_hook_config pass unchanged).

Fix round 3 (review 040-batch0887-part-c, verifier followed), codex:tests.test_s1_child_launch:
- A4 `phase_b_violations` Claude part. Old: `--tools`, `--disallowed-tools`/`--disallowedTools`, `--setting-sources`,
  `--strict-mcp-config` and `--disable-slash-commands` were found anywhere in argv (`option_values` / `in argv`).
  New: the same checks read the real option slots before `--` (`claude_options`), and an unknown option, a dangling
  option or a positional before `--` is itself a violation. Every check is kept; a token that is another option's value
  or follows `--` no longer satisfies one. The permission-bypass check still scans the whole argv (unchanged).
- A5 `claude_plugin_settings`. Old: `--settings` values from the whole argv, `=` form included after `--`. New: the one
  `--settings` at a real option slot before `--`; None when the argv cannot be parsed or has more or fewer than one.
- A6 `test_P7_7_the_s1_property_refuses_a_claude_child_with_builtin_plugins_on`: its six controls are unchanged; seven
  decoy controls are added (after `--`, both forms; as another option's value, both forms; behind an unknown option; a
  later `=` duplicate; a dangling `--settings`).
