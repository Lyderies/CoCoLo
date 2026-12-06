# S47d: Claude children never load project instructions; support Claude 2.1.333+ (primary, 2026-12-06; D1136-D1138)
Background: docs/requirements/s47c/ (REQUIREMENTS, EVIDENCE, STATUS). Claude 2.1.332 live probe d FAILED: a CLAUDE.md in the child's
working folder is loaded because the launch passes `--setting-sources project`. Claude 2.1.333+ load a new default built-in plugin
`cc-plugin-verbs` and emit a `system/ui_invalidate` frame before init; CoCoLo stops every such child. Pins today: Claude >=2.1.0,<2.1.333.
- S47D-1 Launch: no project-scoped instruction or settings source from the working folder is loaded by a Claude child (CLAUDE.md,
  AGENTS.md, .claude/settings*.json, .mcp.json), while every control CoCoLo needs (permission mode, plugin list, tool restrictions,
  MCP off) is still applied by flags/inline settings. Find why `--setting-sources project` is used and replace it (e.g. an empty or
  user-free source set plus inline settings); prove with the s47c probe d (planted project CLAUDE.md not loaded) live on 2.1.332, and
  re-run probes a-e there (all must pass, G1 one identity).
- S47D-2 cc-plugin-verbs: determine exactly what it adds (tools, instructions, hooks, network, commands) from the build's own files and
  its init frame (no model call needed for that); disable it for children the same way the other built-in plugins are disabled, keeping
  the strict plugin allow-list (an unknown plugin still stops the child). If it cannot be disabled, the builds stay refused.
- S47D-3 ui_invalidate: accept (ignore) a `system/ui_invalidate` frame before init without weakening any init-frame check (init must
  still arrive, with permissionMode and plugin list, before anything else is trusted). Tests red first.
- S47D-4 Then the S47c rules for the newest build to admit (2.1.336 or the newest released, sha256 recorded): comparison vs 2.1.332 and
  live probes a-e; widen both Claude pins only if all pass on one identity; otherwise record and keep <2.1.333.
Credentials: reuse the owner's throwaway sign-in ~/Code/temp/cocolo-s47c/build/s47c/live-homes/claude/oauth-token READ-ONLY, only as
CLAUDE_CODE_OAUTH_TOKEN for processes under test; never print, copy, log or commit it (same rules as s47c LIVE-CHECKS.md). Private CLI
installs in this worktree's ignored build/ folder, deleted afterwards. BUILDER-RULES apply; no version bump (0.8.88 is the batch's).
