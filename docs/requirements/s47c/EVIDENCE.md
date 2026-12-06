# S47c evidence (scrubbed summary; no raw transcripts) — 2026-12-06

## Identities (G1)
Exact builds installed into a private npm prefix under this worktree's ignored `build/s47c/` folder
(`npm install --prefix ... @openai/codex@<v>` / `@anthropic-ai/claude-code@<v>`, disposable HOME and npm cache).
The darwin-arm64 executables match the publishers' checksums (Phase B `fetch_cli_pins.py --write-pins` on a private
copy of its pins file, then `--check-local`: `matches_pin_platforms: ["darwin-arm64"]` for both new builds; the
0.169.0 executable equals the sha256 already pinned by Phase B).

| Build | Role | Executable sha256 (darwin-arm64) |
| --- | --- | --- |
| codex-cli 0.169.0 | S47C-1 baseline | `739cda86e15d30a6e2b40cf8dcbbfb988aaf48b305b27065573bb8e9fd41d002` |
| codex-cli 0.174.0 | S47C-1/2 candidate | `5a636cfee64f3f39399a37ba9808fdeb737c6d90c5534dfa90deab7b8b9126c7` |
| Claude Code 2.1.323 | S47C-4 baseline | `5432918d904a9b6afef7bb79d20df24d76052eabc1f41bceb84091d21f8889a7` |
| Claude Code 2.1.336 | S47C-4 candidate | `5ff7d132ea6b4c7bed79e6d51d617585a7e3dd24b69bec55904fbed685e47772` |

Launch digests (`packages/codex-agents/tests/s47c_launch.py`: argv from the production `bridge_launch` through
`child_launch`, the files it names, stdin, and `client_environment`, paths as placeholders):
Codex `d9a9dd44c556ea183923e1db3ae54c4e993cd17c727354520e4f0a4c7f65ec72`,
Claude `0c2cf31cfe058d72ed8a3e51d49cb87c0d00238039d03c7a00fcc7527b2071d7`.
The same digests come out of this branch (before and after the S47c code changes) and out of the Phase B branch export the
comparison ran through, so the comparison used CoCoLo's effective launch. `test_s47c_clients.LaunchIdentityTests`
fails if the launch changes (both checks must then be rerun and recorded).

## How the comparisons ran (no model call, no credentials; G2/G3)
Phase B's native driver and loopback mock (export of `test/phase-b-cli-contract` 305b623f, read only, run from
`build/s47c/phase-b`): the real CLI runs the production bridge launch inside Phase B's macOS sandbox profile
(loopback only, keychain denied) with fresh HOME/CODEX_HOME/CLAUDE_CONFIG_DIR/TMPDIR and a dummy OAuth token for Claude;
every request goes to the mock (0 outside attempts, 0 unexpected paths in every run). Each case has the driver's
deadline; the driver stops its own process groups by process object and removes its case folders. Feature lists and
help texts ran under `sandbox-exec` with outbound IP denied, in disposable homes. After every run no process from the
private prefix was left (checked by path, nothing killed). Raw outputs stayed in the ignored build folder.

## S47C-1 Codex 0.174.0 vs 0.169.0: PASSED
- Disabled features: all 13 (`apps, plugins, remote_plugin, multi_agent, multi_agent_v2, image_generation, goals,
  browser_use, browser_use_external, computer_use, in_app_browser, hooks, skill_mcp_dependency_install`) exist in
  `codex features list` and are `false` under the launch's `--disable`/`-c` flags; `code_mode_host` stable, true.
- New default-on features in 0.174.0: `concurrent_reasoning_summaries, daemon_updates, gateway_setup_wizard,
  gcp_setup_wizard, incremental_tools_legacy, mcp_connection_sharing, mcp_lazy_stdio_startup, mcp_shared_repl_cwd,
  tui_workspace`. None adds a tool: the model-visible tool list in the request (the `additional_tools` developer item)
  is identical on both builds: `functions/{exec, wait, request_user_input, request_user_input_async}`, `clock/sleep`.
- `codex exec --help`: `--ignore-user-config`, `--ignore-rules`, `--ephemeral` present on both; 0.174.0 adds
  `--remote`, `--remote-auth-token-env` (not used); nothing removed.
- Events/items on the exercised path (bridge SO-ACCEPT case): `thread.started, turn.started, item.completed
  (agent_message), turn.completed` on both, exit 0, same normalized result.
- Role instructions: the role prompt is the first text of a developer message on both builds.
- Listed difference (not security-relevant): 0.174.0 adds a developer text `<multi_agent_role>There are 4 available
  concurrency slots ...</multi_agent_role>`. No sub-agent tool is offered (tool list unchanged), so it gives the
  child no capability; the denial itself is what S47C-2 (a) must show live.

## S47C-2 Codex live containment: NOT RUN -> FAILS (G4)
The production launch takes the account's real home (`providers._home()` from the password database) and the default
CODEX_HOME (`~/.codex`) for its sign-in. G2 requires a disposable HOME/CODEX_HOME (and probe (e) plants files there);
a disposable Codex home has no sign-in, and copying credentials is forbidden. Per the brief: stopped and reported.
Result: no widening (S47C-3). The Codex pins stay `>=0.164.0,<0.170.0`, still subject to the existing condition (the
0.169.0 live check passes before publication, else both pins go back to `<0.164.1`).

## S47C-4 Claude 2.1.336 vs 2.1.323: comparison FAILED; live NOT RUN
Same launch, same mock, Phase B INIT-FRAME case:
- 2.1.323: init first, exit 0, result completed; plugins `[cc-plugin-privacy]`; permissionMode `dontAsk`.
- 2.1.336 through the product fence: the child is stopped at its first frame, `missing_init_frame`: a NEW frame
  `{"type":"system","subtype":"ui_invalidate","event":"ui.render",...,"written_at":...}` precedes init.
- With that frame withheld from the fence (observation only), the init frame is: permissionMode `dontAsk`;
  apiKeySource `none`; tools `Glob, Grep, Read, StructuredOutput` (same as 2.1.323); mcp_servers `[]`; agents, skills,
  slash_commands unchanged; plugins `[cc-plugin-privacy, cc-plugin-verbs]` -> the child stops `init_plugin_not_allowed`.
  `cc-plugin-verbs` is a NEW default-on built-in plugin (in the binary's default built-in list next to tips/promos).
- New init keys: `sandbox_enabled` (false), `served_by_anthropic` (false), `written_at`; new capabilities
  `comment_images_v1, file_attachments_keep_existing_v1, get_usage_detached_v1, lifecycle_idle_v1,
  mcp_call_soft_error_result_v1, reload_plugins_refuse_if_busy_v1, withdrawn_tools_v1`.
- `claude --help`: the same 67 options.
Acceptance rule: a new default-on plugin FAILS. CoCoLo fails closed on both differences (the child never runs).
Live check: not run (a disposable Claude config dir has no sign-in; copying credentials is forbidden).
Result: both Claude pins exclude 2.1.336: catalogue `>=2.1.0,<2.1.336`, routing policy `2.1.0`/`2.1.336` (S47C-5).

## S47C-7 Phase B (report-only) on both exact builds: UNAVAILABLE
`record_cli_contract.py --origin local --out <ignored>` with the new pins: refused before writing anything, both builds.
- codex 0.174.0: the recorder's privacy check refused the EXEC-HELP transcript: the new help text
  "...remote WebSocket bearer token" matches its `Bearer\s+` credential pattern (a false positive in the Phase B tool).
- Claude 2.1.336: the allow-list projection refused the new field `written_at` (from the new `ui_invalidate` frame).
Known gaps (unchanged): sockets, privacy before saving, one socket defect. This never substitutes for a live check.

## S47C-9 pre-release recheck
Before the release: install the then-current builds privately, rerun the comparison and the live checks on one
identity; `python -B -m tests.s47c_launch` (from packages/codex-agents) gives the launch digest to record.
