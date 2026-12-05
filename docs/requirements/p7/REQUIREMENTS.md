# P-7: the S32 runner's Claude child (permission mode, tools, plugins)

Code-writing builder exception (control project brief reviews/040-p7-fix/brief.md). Worktree cocolo-p7, branch
fix/p7-runner-child, base 9e3c1693 (batch 0.8.87). Lifecycle path C (launch path). Source finding: control project
AUDIT-0.4.0-since-1124.md "New finding P-7" (decision 1053): the Claude runner child reported permission mode auto,
Bash/Write/Edit tools and extra plugins (Claude 2.1.332 recording, made before S-1 and A4-R were merged).

No new policy is made here. Each rule below quotes the requirement it comes from; points the requirements do not
settle are open questions for the primary (bottom), and their behaviour is unchanged.

## What the 0.8.87 source builds (after S-1, A4R-1, A2M1-1; before this unit)

Built with the default policy (`runner_policy.DEFAULT_POLICY`), model claude-sonnet-5-5 / effort medium:

Claude runner (`ClaudeTransport.argv_for` -> `child_launch(path='runner')`):
`claude -p --input-format stream-json --output-format stream-json --verbose --model M --effort E
--permission-mode auto --autocompact 320000 --max-budget-usd 25.0 --strict-mcp-config --disable-slash-commands
--mcp-config {"mcpServers":{}} --setting-sources "" --disallowed-tools Agent,SendMessage,Task,TeamCreate,TeamDelete,ToolSearch,WebFetch,WebSearch`
Environment: only the A4R-1 allowlist (PATH, LANG/LC_*, TERM, TZ, TMPDIR, USER, LOGNAME, SHELL, SSL_CERT_FILE, the
custody markers, HOME, CLAUDE_CONFIG_DIR, NODE_EXTRA_CA_CERTS) minus CLAUDE_CODE_EFFORT_LEVEL and
CLAUDE_CODE_EXPERIMENTAL_AGENT_TEAMS, plus DISABLE_AUTOUPDATER=1, DISABLE_NON_ESSENTIAL_MODEL_CALLS=1,
CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC=1. No COCOLO_* other than the custody markers.

Codex runner, for comparison (`CodexTransport.argv_for` -> `child_launch(path='runner')`), initial turn:
`codex exec --ignore-user-config --ignore-rules --disable apps --disable plugins --disable remote_plugin
--disable multi_agent --disable multi_agent_v2 --disable image_generation --disable goals --disable browser_use
--disable browser_use_external --disable computer_use --disable in_app_browser --disable hooks
--disable skill_mcp_dependency_install -c features.multi_agent_v2={enabled=false,disable_native_tools=true}
-c web_search="disabled" --json -m M -c model_reasoning_effort=E -c sandbox_mode="workspace-write"
-c approval_policy="never" -` (resume: `exec resume ...` with the thread id before `-`).
Environment: the allowlist with HOME and CODEX_HOME.

Mismatch found: the Codex runner turns plugins off (`--disable plugins`, `--disable remote_plugin`); the Claude
runner does not. `--setting-sources ""` stops user/project/local settings (and so user-enabled plugins), but Claude's
built-in plugins are on by default and are only turned off by settings (`enabledPlugins` false), which the bridge
and billing probe pass (`claude_settings`) and the runner did not. So the runner child loaded the four built-ins
CoCoLo disables everywhere else (agents-md injects AGENTS.md/CLAUDE.md as context, telemetry fetches,
plugin-authoring can register a tool and a hook, easel).

## Requirements

| ID | Rule | Comes from |
|---|---|---|
| P7-1 | Every Claude runner child launch (`child_launch` path `runner`, so `ClaudeTransport.argv_for` and `start`) carries flag settings (`--settings`, a JSON string) that set `enabledPlugins` false for every built-in plugin in `CLAUDE_DISABLED_PLUGINS`, the same list the bridge and billing probe disable. The list is defined once (child_launch) and the bridge uses it. A runner argv that already carries its own `--settings` (for example from the policy's `command`) is refused (ValueError): CoCoLo could no longer show that plugins are off. Reapplying the profile is idempotent. | Decision 1021 (owner): "one child launch profile for every path ... plugins and multi-agent off everywhere". Decision 1020: S-1 "the same --disable plugins and multi-agent off as the bridge" (the Codex runner got it in 0.8.86). bridge.py CI-4: the four built-ins "act when loaded"; "one that is listed means the settings did not apply". Brief: "S-1 requires plugins off for every child". |
| P7-2 | The only built-in plugin a runner child may still list is `cc-plugin-privacy` (not disabled). | bridge.py CI-4 `CLAUDE_ALLOWED_BUILTIN_PLUGINS = {"cc-plugin-privacy"}`; decision 1053 PB-2 ("allows exactly one built-in Claude plugin, cc-plugin-privacy, as the product's existing CI-4 list does"). |
| P7-3 (unchanged, pinned) | The runner child's permission mode is the policy's `permission_mode`, default `auto`; `validate_policy` allows only auto, default, acceptEdits, plan; no permission bypass. | DESIGN-0.4.0-orchestrator-runner.md "D2 DECIDED: `--permission-mode auto`, as the interactive orchestrator runs now"; runner.py `validate_policy`; S-1 Phase B property ("permission bypass"). |
| P7-4 (unchanged, pinned) | Bash, Write and Edit stay available to the runner child; agent, network and Skill tools stay unreachable. | The runner session IS the orchestrator ("You are the orchestrator, continuing from a hand-off", runner_policy preamble); D2 "as the interactive orchestrator runs now"; S32 sessions are coding sessions (AUDIT P-7). S-1 decision 1029: the runner's agent, web and Skill tools were removed (CLAUDE_DENIED_TOOLS, --disable-slash-commands). |
| P7-6 (fix round 2, primary decision) | The dormant Claude in-image container command and the Claude gated transport turn the same built-ins off from the one list: the fixed container command gets `--settings` with the `enabledPlugins` table (a contained bridge argv keeps the bridge's own settings file, built by `claude_settings` from the same list); the gate settings file `hook_config.render_gate_hooks` renders carries the same `enabledPlugins` table, and `check_gate_settings` accepts only exactly that rendering. | Primary decision on open question 3 ("the same S-1 defect class (plugins off for every child)"); decision 1021. |
| P7-7 (fix round 2, primary decision) | The S-1 Phase B property (`phase_b_violations`, run over every built launch in `launches()`) requires for every Claude model child exactly one `--settings` value (inline JSON or a settings file) whose `enabledPlugins` sets every `CLAUDE_DISABLED_PLUGINS` entry false, not only `--setting-sources`. The sweep names every Claude model path (bridge, runner, container, gate, billing worker, billing direct). Negative controls: no settings, a plugin left on, a plugin missing, a settings file without the table, an unreadable file, two settings. | Primary decision ("must assert the plugin-off settings on every Claude path ... with a negative control"). |
| P7-8 (fix round 3, review 040-batch0887-part-c, verifier followed) | The S-1 property reads Claude options at their real option slots before `--` (`claude_options`: a value option takes the next token or its `=` part; an unknown option, a dangling option or a positional before `--` is a violation). A plugin-off table after `--`, inside another option's value, duplicated, or behind an unknown option does not satisfy the check. On the container path `child_launch` refuses any `--settings` other than the plugin-off table or the contained bridge's mapped `claude_settings` file (`CONTAINED_BRIDGE_SETTINGS`, `/workspace/control/settings.json`), and more than one. | Review MEDIUM (settings reader scans the whole argv, incl. after `--`); verifier correction ("validate or refuse foreign --settings on the container path"). |
| P7-5 | docs/troubleshooting.md has a plain owner section "Runner says custody unknown / custody.json unreadable": what unknown custody means, why no new session starts, how `orch release-custody` proves processes are gone (it never signals), and for an unreadable or cut custody.json owner steps that check the processes listed in the runner log are gone before the file is moved aside (never deleted). | Brief Part 2; A4T-4 ("replaces 'delete custody.json by hand'"); A4T-3 (unknown blocks, plain reason); A4T-5/6 (cut records); a4t-custody residuals ("a deleted file looks like 'nothing recorded'"). |

Tests: `codex:tests.test_s1_child_launch` `RunnerPluginTests` (P7-1..4, P7-6, P7-7) and
`ChildLaunchTests.test_phase_b_contracts_every_path` (P7-6, P7-7) and `codex:tests.test_a4t_custody`
`CustodyTroubleshooting` (P7-5) (no live provider; assert on built argv and the
settings JSON).

## Open questions -> primary decisions (2026-12-05)
1. Runner init-frame plugin check: NOT built here (primary); follow-up in STATUS.md.
2. Runner `--tools` allowlist: NOT built here (primary); follow-up in STATUS.md.
3. Container and gate plugin gap, and the S-1 property checking only `--setting-sources`: fixed in this unit (P7-6, P7-7).
4. Live re-record of the runner child (and `--settings` as a JSON string on the real client): Phase B / S47c.
5. (Verifier, part C) Claude children that run no model turn (`--version`, `auth status --json`, `auth login`) are
   outside P7-1..P7-8. DECIDED by the primary (2026-12-05): they stay on the existing fixed exemption for exactly those
   commands; with no model turn, plugins never load. No code change (see STATUS.md).
