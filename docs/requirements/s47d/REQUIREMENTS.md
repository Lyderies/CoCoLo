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

## Follow-up before acceptance (primary, 2026-12-06 D1140/D1142)
F1 Managed instructions gap: a managed CLAUDE.md and .claude/rules under /Library/Application Support/ClaudeCode load whatever the setting
   sources are. Treat them like the managed settings paths (MANAGED_SETTINGS_PATHS): their presence refuses the Claude child launch with a
   named reason (or prove they cannot load); tests red first (fake managed root in a temp dir; never touch the real /Library path).
F2 Rebase feat/s47d-claude onto the published batch/0888 (d6049246, raw-evidence-filtered history): `git rebase --onto batch/0888
   d772b44b feat/s47d-claude`; the only expected difference in the base is the two removed api3 raw files and api3/STATUS.md wording;
   resolve nothing else by hand without saying so; regenerate the catalogue twice; refresh the runtime digest record for the next
   version (0.8.89: bump VERSION to 0.8.89 and add its runtime-releases entry; 0.8.88 is installed and must not change).
Run the S47d module, test_s47c_clients, test_bridge, test_routing, test_runtime_release, test_lifetime_cap_guard, generate_test_metadata.
Commit; report <6 lines. No live provider calls needed for F1/F2.

## Fix round 1 (after F1/F2; source: reviews/040-s47d-review-run-20261206-165701, Codex NOT READY / Claude READY WITH CORRECTIONS, no HIGH)
R1 The gate must require exactly passing probes a-e for every LIVE record (omission allowed only for comparison records); tests for a
   missing and an empty probe map (red first).
R2 Mutation sensitivity: inside the mutation loop also assertNotEqual(unmutated CURRENT digest, mutated digest) for Claude (tool list,
   agents-md, CODEX_HOME and the rest), or move every mutation to the current S47d record; correct assertions.md A6b (it claimed "still
   change both digests").
R3 Remaining-source isolation evidence (read the worker's "sources" evidence in the review result.json): close every named gap beyond the
   managed path (F1), or record precisely why it cannot load, with a test.
Then run the S47d module and its neighbours and the affected set for the S47d changes (`$PY -B scripts/parallel_tests.py --affected
<new base>` is the primary's; run named modules). Commit; report <6 lines.

## Fix round 2 (LAST; source: reviews/040-s47d-r1-confirm-run-20261206-173806, Codex + Claude NOT READY, no HIGH)
K1 Standalone in-image container path has no memory init fence: containers are switched OFF in 0.4.0 until the S26 go-live, so EXCLUDE it
   explicitly in code (a comment at the launch site + a test that pins that the path is unreachable while the activation gates are closed)
   and in docs, and add a go-live requirement line (docs/requirements/s26: the contained Claude path must run the same init checks incl.
   init_memory_present before activation). Narrow the admin-tier/"everywhere" wording in child_launch and docs/security-model.md to what
   is enforced (bridge, probe, runner), and fix the "first frame" wording.
K2 Runner: a test that the runner child PROCESS is stopped/retired (not only events suppressed) when init_memory_present trips, red first.
K3 R3 tests: the two R3 tests that do not prove a fix must fail without it (strengthen or replace), red first.
K4 Memory detector: replace the key-name heuristic with the explicit init fields that report memory (document which), or justify it with
   a test listing the fields of the recaptured 2.1.332 and 2.1.337 init frames.
No assertion weakened; refresh the 0.8.89 digest if runtime files change; commit; report <6 lines.

## Acceptance corrections (after the last fix round; source: reviews/040-s47d-r2-confirm-run-20261206-175844, Codex + Claude NOT READY,
## no HIGH). Then an INDEPENDENT decision.
A1 Runner pre-launch: prove (and add if missing) that the runner session refuses to start a Claude child when a managed CLAUDE.md or
   .claude/rules exists (managed_instructions_present) BEFORE any spawn, like the gated dispatch, client check and billing probe; test on a
   fake managed root, red first if it was missing.
A2 Remote managed settings / policy limits (delivered by an organisation admin through the provider account during the run): keep as a
   documented residual; make docs/security-model.md and the CHANGELOG say plainly that this applies only to organisation-managed accounts,
   that personal subscriptions receive none (the test account received {}), and that it is outside CoCoLo's control. No code change.
Commit; report <5 lines.
