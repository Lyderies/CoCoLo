# S53g ENFORCE: CoCoLo itself enforces orchestration (owner decision 1019)

**Switched off in 0.8.86 (D1067, after the independent refusal, decision 1037).** Setup installs nothing of S53g, the owner tool refuses `install` and `exception-add`, the health check only says it is not offered (docs/requirements/b0886r2/). The requirements below describe the dormant design; the redesign starts from R3-INPUT.md.

Source: the CoCoLo gap review `reviews/040-s53g-design` (control project), worker result F1-F8 with EN-1..EN-8, as corrected by
the independent verifier (vresult.json: all eight real; corrections a-f below are folded in and marked "(V)").
Each requirement has an observable criterion and at least one red test committed before the code
(tests/test_s53g_enforce.py, packages/codex-agents/tests/test_s53g_health_enforce.py).

Fix round 2 (the last round): R2-REQUIREMENTS.md refines EN-2..EN-10 (paths resolved before comparison, ancestors,
script-mediated grants, git configuration sources and option grammar, guard integrity before it runs, honest readiness,
scripts forwarding arguments, write_stdin, health, normal-work false refusals); evidence in R2-STATUS.md.

Scope of this unit: the PRIMARY session on the owner's host (the session an owner works in). CoCoLo's own children already
run without spawn tools (Claude `--tools Read,Glob,Grep` and hooks off; Codex multi-agent tools disabled), which EN-2 pins.

## EN-1 Blocking guard before any agent launch
Before a tool call that would start agent work runs in a primary session (Claude Code or Codex), CoCoLo's installed guard
decides. An unauthorised launch is refused: the guard exits 2 with one plain reason that names the CoCoLo way
(`learning-review` / dispatch), and nothing is started. Every other tool call passes untouched (no allow answer is given,
so the host's own permission rules still apply).
Observable: the guard process run on a Claude and a Codex PreToolUse payload for an Agent / spawn_agent / `codex exec` /
`claude -p` call exits 2 with the reason on stderr; for Read, Grep, `ls`, an ordinary Bash command it exits 0 with no output.

## EN-2 Structural launch detection, every syntax; separate primary policy (V)
The guard decides from the structure of the call, not from text search:
- native spawn tools: Claude `Agent` and `Task`; Codex `spawn_agent`, `resume_agent`, `send_input` and the
  multi-agent/collaboration names; agent-launching MCP tools (`mcp__codex__codex`, `mcp__codex__codex-reply`, a server
  tool named Agent/Task/spawn_agent). Tool-name drift (V): any tool name that reads as spawn/fork agent is a launch.
- shell launches, parsed into every simple command of every pipeline, list, subshell, `$(...)`, backticks, `<(...)`,
  `sh|bash|zsh -c`, `eval`, heredoc or piped text fed to a shell, and a shell script file run by path: `codex exec|e`,
  `codex` with global options before the subcommand (`-m x`, `-c k=v`, `--profile`), `codex` with a prompt (interactive),
  `codex mcp-server|app-server|proto`, `claude -p|--print` anywhere in its options (also combined short flags),
  `claude` with a prompt, `claude mcp serve`; with the executable quoted, by absolute or relative path, behind
  `env`/`VAR=x`, `command`, `exec`, `nohup`, `time`, `timeout`, `nice`, `stdbuf`, `caffeinate`, `sudo`, `xargs`, `npx`/
  `bunx`/`pnpm dlx` (`@openai/codex`, `@anthropic-ai/claude-code`), `node .../claude-code/cli.js`; inline interpreter
  code (`python -c`, `node -e`, ...) that names a launch.
- False positives are not blocked: `grep "codex exec"`, `echo`, `git commit -m "claude -p"`, docs, `codex --version`,
  `claude --version`, `codex login`, `claude mcp list`, and CoCoLo's own CLI (`cli.py learning-review ...`).
- Unparseable shell text is refused (fail closed; round 1: also when it names no agent, because bash runs the lines
  before a syntax error).
- (V) The primary policy is separate from the child-container command policy: interpreters, shells and scripts stay
  usable in a primary; effects inside an arbitrary program are a documented residual (owner decision: keep provider
  credentials away from primary shells), not blocked by refusing interpreters.
- (V) Nested spawns: CoCoLo's read-only children are started without spawn tools (Claude tool list without Agent/Task/Bash;
  Codex multi-agent tools disabled).
- (Round 1, fail closed) Anything the guard cannot read with certainty in a call that could launch an agent, skip the
  publication gate or change the enforcement state is refused with a plain reason (kind `unreadable`, never grantable):
  a program name, its options, git configuration or code known only at run time (unresolved variables, substitutions,
  aliases, brace/glob patterns, `eval` of program output, text piped into a shell or interpreter from anything but a
  literal `echo`/`printf`/`cat file`), an option a wrapper does not know, wrapper-depth exhaustion, a script run
  directly (`./file`) or by a shell that cannot be read fully (unreadable, over MAX_SCRIPT_BYTES, not UTF-8; a missing
  one when the same call could have made it), and an execution tool (MCP or not) whose command it cannot read.
  Variables assigned in the same call are followed (conditional assignments widen, never narrow); HOME, TMPDIR, TMP,
  TEMP, USER, LOGNAME and SHELL come from the hook's environment. Also read: `env -S/--split-string`, `env -C/--chdir`,
  `find -exec/-execdir/-ok`, `ssh host cmd`, `tmux`/`screen` commands and keys, `at`/`batch`, `script`, `su -c`,
  `parallel`, `trap`, `alias`, editor/pager/ssh variables (`GIT_SSH_COMMAND`, `EDITOR`, `PAGER`, ...), git options that
  run programs (`--receive-pack`, `--upload-pack`, `rebase -x`, `submodule foreach`, `bisect run`).
Observable: tables in tests/test_s53g_enforce.py, all decided as listed: LAUNCHES 55, BENIGN 26, ROUND1_REFUSED 53,
ROUND1_ALLOWED 15 (Round1BypassTests), plus direct-script, execution-tool and payload-shape cases.

## EN-3 Installed for every supported host, trust-independent where the host allows it
Setup (install / update) installs the guard outside every project, in the owner's state folder
(`<state>/enforce/guard-<digest>.py`, read-only), and:
- Claude: merges synchronous hooks into the project's local Claude settings `.claude/settings.local.json` (PreToolUse
  matcher `*` = the guard; SubagentStart and SessionStart = records). The hooks name this machine's interpreter and state
  folder, so like the Codex learning hooks they are never committed (a local-only path for setup's commits); a Claude
  primary may not edit `.claude/settings*.json` (existing deny rules). The committed `.claude/settings.json` keeps only
  the deny rules. Setup also renders a
  managed-settings fragment (all three hooks plus `allowManagedHooksOnly`) for the owner to install with admin rights, so
  project overrides (`disableAllHooks`, a Codex session editing the project file) cannot turn it off.
- Codex: setup renders a managed `requirements.toml` fragment declaring the guard as a managed PreToolUse hook
  (plus SubagentStart / SessionStart records) with `allow_managed_hooks_only`, so workspace trust cannot skip it. Writing
  the system file needs admin rights: the owner installs it; setup never writes outside the owner's own folders.
- Verify reports per host one of `managed` (enforced, trust-independent), `project` (enforced while project settings
  load), `not_enforced` with the reason, and for Codex `managed-unprobed` (the managed requirement names the guard but no
  recorded live probe, `<state>/enforce/codex-probe.json` matching this guard and that file, shows Codex runs it and
  refuses before the call; never "cannot turn it off"). It never claims enforcement it cannot see. (Round 1) Levels are
  read structurally: the exact guard command as a synchronous (`async` not set) command handler under PreToolUse with
  matcher `*`, managed-only hooks on, hooks not turned off (`disableAllHooks` in project, local or user settings);
  comments, notes, other events or matchers do not count.
- (Round 1) Setup adds `/.claude/settings.local.json` to the repository's own `.git/info/exclude` once (local, nothing
  committed), so a plain `git add .` leaves it out, and warns when the file is already tracked. (V) Claude below 2.1.295 counts as
  not enforced for timeouts (documented; the guard's own deadline covers it).
Observable: after install the local settings hold the guard hooks (the committed settings none) and the fragments exist with absolute paths outside
the project; verify's `enforcement` names the levels; the guard decides the same in an untrusted, unregistered, nested and
linked-worktree folder (it reads nothing from the project).

## EN-4 Deny on any error (fail closed)
Missing or malformed input, an unknown payload shape (list-shaped tool_input, missing tool name), input over 1 MiB, an
unreadable policy, an exception, a signal (TERM/INT/HUP/QUIT) and the guard's own deadline (4 s, below the hook timeout
of 10 s) all refuse with a reason, exit 2, never "ask". The hook command ends in `|| exit 2`, so a missing interpreter, a
missing or broken guard file, or an interpreter start failure also refuses. Record hooks (SubagentStart, SessionStart)
never block.
Residual (owner-visible, not claimed as solved): the host killing a hook at the host's own timeout is fail-open on Codex;
the guard's deadline is set well below it.
Observable: the real hook command run through /bin/sh refuses (exit 2) for each injected failure.

## EN-5 Owner-configured exceptions that cannot be forged
Exceptions live in the owner's state (`<state>/enforce/policy.json`), written only by the owner tool
`scripts/enforce.py exception-add` (refused by the guard itself when an agent tries to run it, and by deny rules).
Each has an id, the launch kinds it covers, a reason, the owner, created/expiry times, an end condition and a use limit
(default 1). The tool prints a grant `COCOLO-GRANT:<id>.<secret>` once; only its digest is stored. A launch is allowed as
an exception only when it carries a grant whose id and secret match an unexpired, unrevoked exception for that kind (and
folder, when one is set) with uses left; each use is recorded (digests only) before the launch is allowed.
(Round 1) A call carrying a grant must be exactly one plain launch: no other command, pipe, loop, substitution, repeating
wrapper (xargs, find, watch, parallel), directory change (`cd`, `env -C`, `codex -C/--cd/--add-dir`, `claude --add-dir`)
or run-time value; otherwise it is refused and nothing is spent. The folder scope is checked against the resolved working
directory (the payload cwd joined with a Codex `workdir`). Changes to the enforcement state are found after resolving
every file target (quotes, `~`, `$HOME`, relative paths, `cd` chains, symlinks, patterns; deleting, moving or changing the
mode of an ancestor counts); a change whose target cannot be resolved is refused. `exception-add` and `exception-revoke`
(and `scripts/enforce-rollback.sh`) are refused whenever an agent session issues them, in any spelling; the owner tool
itself also refuses inside an agent session (agent environment variables or a Claude/Codex ancestor), not only without
a terminal.
Observable: the old marker text alone, a made-up grant, an expired, revoked or used-up grant, a grant for another kind or
folder, and a replay are refused; a valid use is allowed once and shows in `enforce.py status` and the log.
GrantShapeTests, StateProtectionRound1Tests.

## EN-6 Install, update and remove are part of setup, never a silent unguarded interval
- Install writes the guard file first, then the hooks; a re-run changes nothing.
- Update from 0.8.85 (deny rules and their owner record, no hooks): adds the hooks, keeps the deny rules, keeps user
  hooks and settings, keeps existing owner exceptions; the old guard file stays until the settings point at the new one.
- An interrupted update leaves the previous guard referenced and present (enforcement stays on).
- Remove takes out only the hook entries setup recorded (its own owner-state record), keeps user hooks, keeps the policy
  and the audit log; a project whose settings file setup created is left as before install.
- (V) The interpreter: the hooks name the trusted interpreter setup ran under; if it disappears (a `brew upgrade`) the
  hook fails closed and the health check reports `enforcement_interpreter_missing` (run setup again).
- (Round 1) The path is stable: a versioned Homebrew `Cellar` path becomes its `opt` alias (same file); with no alias
  setup refuses rather than name a path an upgrade removes. The owner rollback from a plain terminal with no Python is
  `sh scripts/enforce-rollback.sh <project>` (docs/troubleshooting.md); the admin managed install is unchanged (owner step).
Observable: install / re-run / upgrade-from-0.8.85 / interrupted update / remove tests on the settings and state files.

## EN-7 Bypass alarm in the health monitor
The guard appends one record per refused launch, exception use, SubagentStart and nested SessionStart to
`<state>/enforce/log.jsonl` (digests only: no prompt, command, path or grant). A collector health check (`enforcement`)
raises:
- `bypass_subagent_start` / `bypass_nested_session` (actual bypass): a sub-agent start, or a session started inside another
  agent session (a shell-launched `claude -p` / `codex exec`), with no exception use for that session within 120 s;
- `bypass_attempt_refused`: refused launches in the last 24 h (one finding, with the count);
- degraded, never "no bypass": `enforcement_not_installed`, `enforcement_interpreter_missing`,
  `enforcement_log_unreadable` (bad lines or an unreadable file); (round 1) `enforcement_guard_missing`,
  `enforcement_guard_changed` (digest differs from install.json), `enforcement_hooks_missing` (a project setup recorded no
  longer holds the blocking hook), `enforcement_hooks_disabled` (disableAllHooks in project or user settings) and
  `enforcement_log_truncated` (fewer lines than `log.seq` says the guard wrote).
- (Round 1) Excusing is correlated: a sub-agent start needs a use in the same session for an agent tool; a nested session
  needs a use by the same parent agent process (`parent`: a digest of its pid, recorded on the use and the nested
  session) for a launch kind of that host. Each use excuses one start.
Records are deduplicated per session and kept across restarts (the file is the store). (V) Claude telemetry is now
installed (SubagentStart/SessionStart hooks), not assumed; shell-launched children are seen through SessionStart ancestry.
Observable: health-check tests on written logs.

## EN-8 Test matrix
Both providers' payloads; untrusted / unregistered / nested / worktree folders; hook crash, signal and deadline (fail
closed) through the real hook command; upgrade from 0.8.85; forged-marker, replayed, expired and alternate-syntax bypass
attempts; false positives; nested-child tool lists. New stored record (log.jsonl, policy.json): readers accept the current
and LEGACY_* codes and count anything else as unreadable (shrinking-vocabulary rule).

## EN-10 Publication-gate bypass is refused in an agent session (decision 1040)
The guard also refuses, with a plain reason ("it would skip or replace the publication gate"), a git command that skips or
replaces the gate, decided from the parsed command (any quoting, global options before the subcommand, env prefixes,
`env`/`sudo`/`timeout`/`xargs`/`eval`/`sh -c` wrappers, exported variables): `--no-verify` (and unambiguous prefixes such as
`--no-ver`) on push/commit/merge/cherry-pick/revert/rebase/am, and `-n` on `commit` only (on `push` it means dry run);
`core.hooksPath` set through `git -c`, `--config-env`, `GIT_CONFIG_PARAMETERS` / `GIT_CONFIG_KEY_n`, or `git config` (writes
and unsets; reads such as `--get` and `--list` pass); and a different git directory or work tree (`--git-dir`,
`--work-tree`, `GIT_DIR`, `GIT_WORK_TREE`) for push/commit and the other history writers. Ordinary `git push` / `status` /
`commit -m "..."`, and text that only mentions the flags (`grep`, `echo`, commit messages, docs), are not refused.
The launch kind is `git-gate`. An owner exception still applies and is recorded as for any kind, but it is NOT in the default
kinds: the owner asks for it with `exception-add --kinds git-gate`.
Residual (documented): an agent that writes a script file and runs it later, or sets the variable in a separate earlier
shell call, is not seen (same limit as EN-2); the guard is accident and agent protection, not a guarantee against the owner.
(Round 1) Also refused: git configuration other than an allowlist of harmless keys through `-c`, `--config-env`,
`GIT_CONFIG_*` or `git config` writes (aliases, includes, pagers, editors, helpers, filters, ssh/transport commands, hooks);
`git config --edit` and section removal/renaming outside harmless sections; hook-skipping plumbing (`send-pack`,
`commit-tree`, `update-ref`, `fast-import`, `filter-branch`, `http-push`); `GIT_CONFIG_GLOBAL`, `GIT_CONFIG_SYSTEM`,
`GIT_CONFIG_NOSYSTEM`, `HOME`, `XDG_CONFIG_HOME`, `GIT_EXEC_PATH`, `GIT_TEMPLATE_DIR` set for git; `--exec-path=`;
run-time words in a protected git command's options; and any write, delete, move or mode change of a repository's
`.git/hooks`, `.git/config` (and worktree config) or the configured `core.hooksPath` folders (global and repository).
Observable: tests/test_s53g_enforce.py PublicationGateBypassTests (GATE_BYPASS 45 refused syntaxes, GATE_BENIGN 31
allowed, real hook process, grant use), Round1BypassTests, GitHooksProtectionTests.

## EN-9 (planned, not built here) Inline read-only work with no child
(V) A primary can do a review inline with no child; no spawn hook sees it. Proposed: review/QA/close records come only from
a CoCoLo run, and status flags review artifacts with no CoCoLo run behind them. Needs its own step.
