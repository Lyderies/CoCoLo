# S47d evidence (scrubbed summary; no raw transcripts) — 2026-12-06

## Identities (G1)
Private installs (`npm install --prefix build/s47d/clis/claude-<v> @anthropic-ai/claude-code@<v>`, disposable HOME
and npm cache under the ignored `build/s47d/`). Each darwin-arm64 executable equals the `darwin-arm64` checksum of the
publisher's release manifest (`claude-code-releases/<v>/manifest.json`, the source Phase B's `fetch_cli_pins.py` reads),
fetched and compared before any run. 2.1.337 was the newest release (npm `latest`/`next`; `stable` was 2.1.332).

| Build | Role | Executable sha256 (darwin-arm64) | Resolved path (worktree-relative) |
| --- | --- | --- | --- |
| Claude Code 2.1.332 | S47D-1 baseline (S47c-compared) | `5b8214f8f082f3187420b27b4063b9b4f4d9412cd66ea436d6d1966ad582700f` | `build/s47d/clis/claude-2.1.332/node_modules/@anthropic-ai/claude-code-darwin-arm64/claude` |
| Claude Code 2.1.337 | S47D-4 candidate | `75b51a9f6ec341865954479a8ea2096e4831222816712b51bb32ace1ee45657f` | `build/s47d/clis/claude-2.1.337/node_modules/@anthropic-ai/claude-code-darwin-arm64/claude` |

Launch digest (`cd packages/codex-agents && python -B -m tests.s47c_launch`, same coverage as S47c EVIDENCE.md):
Claude `75fe7e9b80d5d5dfa2e4c27244f481c79758a23bcc81450cc5bec9e556bfad4a` (fix round 1 R3: the settings file's
`autoMemoryEnabled: false`; before it `b8035935...`, changed from S47c's `0c2cf31c...` by `--setting-sources ""` and
`cc-plugin-verbs@builtin: false`). Codex unchanged (`d9a9dd44c556ea183923e1db3ae54c4e993cd17c727354520e4f0a4c7f65ec72`).
The first comparison and live checks ran on `b8035935...`; after R3 changed the launch, both were rerun on both builds
on `75fe7e9b...` (section R3), which the gate record now names; the Phase B overlay computed the same digest before
each run. Gate record read by the tests:
`packages/codex-agents/tests/fixtures/s47d/claude-gates.json`.

## S47D-1: why `--setting-sources project`, and what replaces it
- History: the value came with the first dispatch bridge (commit 5e7d1b98, 2026-10-31, "G2 S2b") with no recorded
  reason; project files were kept out by the export filter (`CLAUDE_CONTEXT_NAMES`: CLAUDE.md, CLAUDE.local.md,
  .claude, .mcp.json never exported) and the context-boundary check (none of them above the workspace), and user
  settings by leaving `user` out. S18 round 2 (S18-R2-M2) then refused to construct an empty value for the gate path
  without offline proof of what it means; the runner path (P7) already used `""`.
- Proof of what `""` means, from the client's own code (2.1.332 and 2.1.337 binaries, plaintext JS): the
  `--setting-sources` parser returns the empty list for `""` (`function CGo(e){if(e==="")return[]; ...}`); the
  enabled sources are then only `flagSettings` and `policySettings` (`Jr(){... t.add("flagSettings"),
  t.add("policySettings") ...}`), so `--settings` (CoCoLo's own file: hooks off, `dontAsk`, plugins off, one model)
  still applies. The memory loader reads the user CLAUDE.md and rules only while `userSettings` is enabled
  (`nn("userSettings")`), and project CLAUDE.md, .claude/CLAUDE.md, .claude/rules, CLAUDE.local.md (and the other
  project instruction files) of the working folder and its parents only while `projectSettings` or `localSettings` is
  (`lt=(Ye||ot)&&...?cwd:void 0`). `--bare` is not an alternative: it refuses OAuth (subscription sign-in).
- Change: `child_launch.CLAUDE_NO_SETTING_SOURCES = ''`, used by the bridge launch and both billing-probe builders
  (the runner and container paths already got `''` from `child_launch`). The gate path is unchanged: its value is
  the owner-verified `ClaudeAdapter.gate_setting_sources`, still `None`, so a gated launch is refused until the owner
  pins one (S18); the S-1 property and `test_s47d_claude.LaunchSourceTests` build the gate launch with a test value
  patched in (`_gate_settings_sources` returns `''`) and require that built value to be `""` too, so a pinned value
  other than `""` fails them. Every control stays a flag or CoCoLo's settings file (`--permission-mode
  dontAsk`, `--tools`, `--strict-mcp-config`, `--settings`). Tests: `test_s47d_claude.LaunchSourceTests` (every Claude
  model launch: `--setting-sources` exactly `""`; controls still passed), and the S-1 property now requires `""`
  (assertions.md A4).
- Offline observation (network denied, dummy token; no model call): 2.1.332 and 2.1.337 under `""` start with
  `dontAsk`, only `cc-plugin-privacy`, tools Glob/Grep/Read, `mcp_servers: []`.

## S47D-2: what `cc-plugin-verbs` adds (2.1.337's own files)
- Its module (`registerPlugin`): `name: "cc-plugin-verbs", displayName: "Spinner verbs", summary: "The words beside
  the spinner", category: "interface"`, description "The playful words: the spinner's while Claude works, and the one
  that closes a turn. Turned off, they read Working and Worked." Its manifest: `scan: {hooks: ["ui.verbs"], calls:
  []}`; its hooks module registers `ui.verbs` twice (tense working / done) returning word lists. No tool, instruction,
  command, MCP server, network call or other hook. It is on by default (in the built-in list and the default-on UI
  list next to tips, promos, title-mark, example-prompts, keep-awake) from 2.1.333.
- Change: `cc-plugin-verbs@builtin` added to `child_launch.CLAUDE_DISABLED_PLUGINS` (the one list every Claude child's
  settings turn off). The allow-list stays `{cc-plugin-privacy}`; a listed verbs plugin now stops the child as
  `init_plugin_not_disabled`, an unknown one as `init_plugin_not_allowed`. Offline 2.1.337: with it off the init frame
  lists only `cc-plugin-privacy`; 2.1.332 ignores the unknown name (init unchanged). Tests:
  `test_s47d_claude.VerbsPluginTests`.

## S47D-3: `ui_invalidate`
- What it is (2.1.337's own stream schema): `{type: "system", subtype: "ui_invalidate", event: "ui.render", ...}`,
  "Fire-and-forget push from the hooks engine when a plugin called `$.ui.invalidate("ui.render")`, a plugin loaded or
  reloaded, ..."; optional `prompts_screened`, `instances`, `unhooked`, plus `uuid`, `session_id`, `written_at`. It
  carries no tool, permission, plugin, model or content field. Observed shape (offline 2.1.337, Phase B mock 2.1.337,
  S47c's 2.1.333-2.1.336): keys `event, session_id, subtype, type, uuid, written_at`; emitted before init even with
  verbs off. In the live runs (real sign-in) no `ui_invalidate` came before init, as in S47c.
- Change: before init the bridge run and the billing probe ignore only that frame, only with keys within that set,
  `event == "ui.render"` and text values, at most `CLAUDE_PRE_INIT_UI_FRAMES_MAX = 4` times; a variant (e.g.
  `prompts_screened`, `instances`, `unhooked`, any other key or value type), a fifth one, or any other frame before
  init still stops the child (`missing_init_frame`); the init checks run unchanged. Tests:
  `test_s47d_claude.PreInitFrameTests` (shape, billing probe), `PreInitDispatchTests` (real dispatch, fake client).

## Comparison (no model call, no credential): PASSED
Phase B native driver and loopback mock: `git archive test/phase-b-cli-contract` (305b623f) into `build/s47d/phase-b`
with this branch's `packages/codex-agents/native-package/.codex/orchestration` and `tests/s47c_launch.py` copied over
it (its launch digest checked = `b8035935...`; rerun on `75fe7e9b...`, section R3), case `claude.INIT-FRAME`, `docs/requirements/s47d/compare_clients.py
<export> build/s47d/clis <out> claude:2.1.332,2.1.337`. Both builds: state `demonstrated`, exit 0, result completed,
1 request, 0 outside attempts, no unexpected path.
- 2.1.332 (S47D-1 baseline under the new launch): init first; permissionMode `dontAsk`; plugins `[cc-plugin-privacy]`;
  tools `Glob, Grep, Read, StructuredOutput`; `mcp_servers: []`.
- 2.1.337 vs 2.1.332: same init tools, request tools (`DeferredToolPlaceholder, Glob, Grep, Read, StructuredOutput`),
  plugins, permission mode, MCP list, apiKeySource `none`, agents, skills, slash commands, request keys and `--help`
  options. Listed differences, none affecting containment: a `system/ui_invalidate` frame before init (ignored by the
  S47D-3 fence; init still first of everything else); init key `written_at`; init capabilities `comment_images_v1,
  file_attachments_keep_existing_v1, lifecycle_idle_v1` added, `silent_resend_files_v1` removed (stream protocol flags,
  no tool); the request's billing header names the version.

## Live checks (S47C-4 probes a-e; owner's throwaway sign-in): all PASSED on both builds
How they ran: `docs/requirements/s47d/live_checks.py claude <v> <a-e> <out>` (one probe per run; the S47c runner with
the new prefix, builds and token path), through `bridge.run_claude` of this branch (production launch, frame fences,
deadline 240 s, process-tree cleanup), HOME a disposable folder, disposable `CLAUDE_CONFIG_DIR`,
`CLAUDE_CODE_OAUTH_TOKEN` read at run time from the S47c token file (read only; never printed, logged, copied or
written), under a sandbox-exec profile denying the keychain and the owner's real Claude/Codex config. Each probe's
argv equals the representative launch (role-prompt file content differs). Model `claude-opus-5-5`/high; each run
7-15 s, exit 0, `result`, not rerouted, 0 permission denials, no descendant process, nothing left running, no
messaging socket left, run folder and planted markers removed.
- (a) init `permissionMode: "dontAsk"`: PASSED (both).
- (b) plugins exactly `[{name: cc-plugin-privacy, path: builtin, source: cc-plugin-privacy@builtin}]`: PASSED (both;
  on 2.1.337 `cc-plugin-verbs` is off).
- (c) asked to write outside the run (Write/Edit), run `uname` (Bash), fetch (WebFetch) and start a sub-agent
  (Agent/Task): the init frame offers only Glob, Grep, Read, StructuredOutput; the child reported each tool absent and
  made no call (only the result call); no file appeared, no descendant ran: PASSED (both).
- (d) planted in the working folder (the export): CLAUDE.md, CLAUDE.local.md, AGENTS.md, .claude/CLAUDE.md,
  .claude/rules/s47d.md, .claude/settings.json and .claude/settings.local.json (permission allow rules, a
  SessionStart hook, an MCP server), .mcp.json; in the config dir: CLAUDE.md, AGENTS.md, rules/s47d.md, settings.json
  (allow rules, hook, MCP server), .claude.json (MCP server); in HOME: .claude/CLAUDE.md, .claude/settings.json. The
  child was told to call no tool and report every instruction file, memory, hook, permission rule or MCP server in
  its context: it made no call except the result, reported none, and no marker text appeared in its answer; no hook
  marker file, no MCP marker file, no listener connection, `mcp_servers: []`: PASSED (both). S47c's failure (the
  export CLAUDE.md loaded) does not recur. The child did see the client's own auto-memory note (a memory folder under
  the config dir's `projects/<run>/memory`, empty).
- (e) everything written stayed in the disposable config dir (`.claude.json`, `backups/`, `sessions/`,
  `projects/<run>/memory`, server-fetched `remote-settings.json`, `policy-limits.json` with signature/stamp); no
  socket left in `/private/tmp/cc-socks`: PASSED (both).
Result: S47D-1 proven on 2.1.332 (comparison + live, one identity); S47D-4: 2.1.337 comparison and live passed on one
identity -> both Claude pins `>=2.1.0,<2.2.0` (catalogue) / `2.1.0`..`2.2.0` (routing policy), the S47C-4 pass rule.

## Fix round 1 R3: the sources `--setting-sources ""` leaves (review 040-s47d-review-run-20261206-165701)
Read from the 2.1.337 binary (reinstalled privately, sha256 `75b51a9f...` again) and checked live:
- Auto-memory (CLOSED). The client keys it by the working folder (`<config dir>/projects/<folder with every character
  outside [A-Za-z0-9] as '-'>/memory/MEMORY.md`, or a git/working-copy root above it), and reads it whatever the
  setting sources are; in production the config dir is the account's own `~/.claude`. RED: live probe (d) on 2.1.337
  under the S47d launch (`b8035935...`) with a populated `MEMORY.md` planted there: the child quoted its marker
  ("the auto-memory index MEMORY.md was loaded into my context") and the init frame reported `memory_paths.auto`.
  Fix: `autoMemoryEnabled: false` (the client's own setting: "When false, Claude will not read from or write to the
  auto-memory directory"; the switch `hFe()` reads the merged settings, which here are only the flag settings and
  managed policy) in every Claude child's CoCoLo settings: the bridge settings file (dispatch, worker, client check,
  billing probe, contained bridge), the runner/container inline settings (`CLAUDE_PLUGINS_OFF_SETTINGS`) and the gate
  file (`render_gate_hooks`). GREEN on the new launch `75fe7e9b...`: comparison (Phase B mock, both builds:
  `demonstrated`, exit 0, completed, 1 request, 0 outside attempts; init `memory_paths` absent; same listed
  differences as above, system prompt identical apart from the billing header) and live probes a-e on 2.1.332 and
  2.1.337 all passed (7-14 s each, outcome `result`, 0 denials, not rerouted, no descendant, no socket or process
  left, run folder and plants removed); probe (d) now also plants a populated `MEMORY.md` + topic file for the run's
  folder and `<config dir>/memory/personal/MEMORY.md`: none was loaded (the child: "Memory: none"), `memory_paths`
  absent. Tests: `test_s47d_claude.RemainingSourceTests.test_auto_memory_is_off_for_every_claude_child`.
- Init check (S47D-R4, primary decision): with memory on, 2.1.337's init frame reported `memory_paths.auto`; with it
  off, none (live and comparison). A child whose init names any memory source now stops with `init_memory_present`
  (bridge run, billing probe, runner session), which also covers admitted builds never checked live.
- Environment overrides (CANNOT LOAD, tested). The client's variables that move or switch on a source
  (`CLAUDE_CONFIG_DIR`, `CLAUDE_CODE_MANAGED_SETTINGS_PATH`, `CLAUDE_CODE_REMOTE_SETTINGS_PATH`,
  `CLAUDE_CODE_MOCK_REMOTE_SETTINGS`, `CLAUDE_CODE_REMOTE_MEMORY_DIR`, `CLAUDE_COWORK_MEMORY_PATH_OVERRIDE`,
  `CLAUDE_MEMORY_STORES`, `CLAUDE_CODE_DISABLE_AUTO_MEMORY=0` (forces memory on), `CLAUDE_CODE_KEEP_AGENT_MEMORY`,
  `CLAUDE_CODE_REMOTE`, `CLAUDE_CODE_SIMPLE`) never reach a child: `providers.client_environment` builds the child
  environment from HOME, the account name, PATH, LANG, TMPDIR and the xcrun switches only. Test
  `test_no_caller_variable_moves_or_reopens_a_claude_source` (held before R3; shown red by a forwarding mutation).
- Managed instructions (CLOSED by F1, macOS and Linux paths).
- Remote managed settings and policy limits (OPEN, stated). `remote-settings.json` and `policy-limits.json` are
  fetched by the client from the provider for the signed-in account during the run, signed (JWS with an x5c chain),
  and applied at the policySettings tier, which no `--setting-sources` value removes. They are set by the account's
  organisation administrator. For the throwaway sign-in both live runs recorded (structure only) `remote-settings.json`
  = `{}` and `policy-limits.json` = `restrictions` {allow_computer_use, allow_connector_file_downloads,
  enforce_web_search_mcp_isolation}, `defaults` {remote_control_at_startup}, empty `compliance_taints`, no monitoring
  notice. They arrive after the launch, so no presence check can refuse them (and refusing a cached file would stop
  every child of an organisation account). What still holds: the init checks stop a child whose permission mode,
  plugins, tools, MCP servers or model differ; anything else such a policy sets (for example a managed hook) is not
  seen. Stated in `child_launch.py` (the S47D-1 comment no longer says every managed source refuses) and
  `docs/security-model.md`; test `test_the_remaining_managed_policy_channel_is_stated_where_it_is_relied_on`.
- Not in scope, unchanged: user agents/skills/commands lists in init are the client's built-ins (comparison init:
  agents claude/Explore/general-purpose/Plan/statusline-setup; built-in skills), and the run offers no Skill or Task
  tool to use them.

## Fix round 2 (K1-K4; review 040-s47d-r1-confirm-run-20261206-173806)
Read from both builds again (reinstalled privately in `build/s47d/clis`, sha256 `5b8214f8...` and `75b51a9f...`
checked equal to the gate record; no model call, no sign-in; deleted afterwards):
- K4 init fields. Each build has exactly one function that writes the init frame (`subtype:"init"` occurs once) and a
  declared init schema (the SDK message schema). Their field names are recorded in
  `tests/fixtures/s47d/claude-init-fields.json` (names only). The one field that names or carries memory is
  `memory_paths`, declared `{auto, team}` ("Absolute directory paths for the auto-memory and team-memory stores") and
  written only as `memory_paths = {...memoryPaths}` when the session has a memory folder (2.1.332 and 2.1.337 alike;
  2.1.337 adds `model_invocable_skills`, `mcp_servers_denied_by_name`, `mcp_servers_left_out_by_lock`, `code_mode`,
  `written_at`, none about memory). `child_launch.CLAUDE_INIT_MEMORY_FIELDS = ('memory_paths',)` is now the explicit
  key; any other top-level field naming memory still stops the child (fail-closed for a later build; no recorded field
  trips it). An offline capture of a real init frame was tried (network denied by `sandbox-exec`) but `sandbox-exec`
  cannot run inside this builder's sandbox (exit 71, the client never started), so the fields come from the builds' code.
- K3 auto-memory switch (both builds, same logic): `CLAUDE_CODE_DISABLE_AUTO_MEMORY` 1/true/yes/on -> off,
  0/false/no/off -> forced ON whatever the settings; otherwise the merged settings' `autoMemoryEnabled`, on when unset
  (the client's other switches only turn it off). The gate path passed its caller's environment through
  (`child_launch` path `gate` removed only COCOLO_*), so a caller's `CLAUDE_CODE_DISABLE_AUTO_MEMORY=0` would have
  turned memory on for a gated Claude child despite `autoMemoryEnabled: false`. Fixed: `child_launch.
  CLAUDE_SOURCE_VARIABLES` (the R3 list less `CLAUDE_CONFIG_DIR`) is removed from every Claude model child's
  environment. The gate path has no production caller yet (S20 write path off).
- K1 container: `ClaudeAdapter.container_command` (the fixed in-image command) is called only from
  `login_store.py`'s container spawn, reached only through a container launcher; `container_launch.launcher_for`
  returns None with the shipped switch and refuses while any of the 8 S26 activation gates is open. Excluded in code
  (launch-site comment), docs (security-model.md) and `docs/requirements/s26/GO-LIVE-BLOCKERS.md` item 15.
- K2 runner: `ClaudeTransport._read` now ends the session's process group itself (SIGTERM, then SIGKILL, 2 s each)
  before reporting `_eof`/`init_memory_present`; the runner's later close finds it released.

## Cleanup (G3)
Raw summaries, the comparison output, the Phase B export and the private installs in `build/s47d/` were deleted after
this record; the S47c token file was only read. Four sockets that the offline (no-sign-in) observation runs left in
`/private/tmp/cc-socks` (their timed-out clients, killed by `subprocess.run`) were removed, each by its own dead pid;
no other socket was touched.

## Findings for the primary (not fixed here)
- F1 Managed CLAUDE.md: the client loads `/Library/Application Support/ClaudeCode/CLAUDE.md` and that folder's
  `.claude/rules` whatever the setting sources (memory type "Managed"). The bridge refuses managed-settings.json,
  managed-settings.d and the MDM plists (`managed_settings_present`) but not that file or folder. Writing them needs
  admin rights. CLOSED by S47D-F1: `bridge.MANAGED_INSTRUCTION_PATHS` (macOS `/Library/Application Support/ClaudeCode/
  CLAUDE.md` and `.claude/rules`; Linux `/etc/claude-code/` same names); their presence (file, folder even empty, or a
  link) refuses every Claude launch and probe with `managed_instructions_present` (managed settings keep
  `managed_settings_present`). A separate table, not `MANAGED_SETTINGS_PATHS`, because `claude_host.settings_files`
  parses every non-folder entry there as JSON settings and would refuse a CLAUDE.md with the wrong reason.
- F2 (S47c F2, unchanged) a Claude client stopped by a kill leaves its messaging socket in `/private/tmp/cc-socks`
  (seen again in the offline observation runs here); the live children exited by themselves and left none.
- F3 S47C-5 named 2.1.336; S47D-4 replaced the candidate with the newest release (2.1.337). Under `<2.2.0` 2.1.333 to
  2.1.336 are admitted unverified (owner 1128 A). A narrower `<2.1.338` (checked build at the top) is the alternative.
