# S53g fix round 2 (the last round): requirements

Source: the confirm review of round 1 (control project `reviews/040-s53g-r1-confirm-run-20261205-090746`, worker
result.json and independent verifier vresult.json, whose corrections and additions are requirements), the EN-10 HIGH of
the 0.8.86 whole-batch review (`reviews/040-batch0886-review-run-20261205-090725`, criterion security-interactions, with
its verifier's widening) and the round-2 brief (`reviews/040-s53g-fix-r2/brief.md`).

Principle: STRUCTURAL FAIL-CLOSED. Where the guard cannot model a call with certainty and the call could launch an agent,
touch the publication gate, git configuration, the guard's own state or the project hook settings, it refuses with a
plain reason. One general refusal is preferred over another special case. Normal work keeps working (R2-F).

Each requirement maps onto the registered S53g requirement IDs (EN-1..EN-10) for the test registry; its tests are in
tests/test_s53g_enforce_r2.py (root) and packages/codex-agents/tests/test_s53g_health_enforce.py (codex). Every HIGH has
at least one test through the real hook process (`/bin/sh -c <hook command>` on a JSON payload).

## R2-H1 Paths are resolved before they are compared (EN-5, EN-10)
A target is resolved component by component, following each symlink before a later `..` is applied (the kernel's order),
and compared in its lexical, link-itself and fully resolved forms. `link/../enforce/policy.json` through a link into the
state root is protected. A target that cannot be resolved (a symlink loop, a folder that cannot be searched, `..` after a
folder that does not exist yet) in a writing call is refused (kind `unreadable`). A link made in the same call to a
protected path or to a folder above one (`ln -s <state base> x; rm -rf x/enforce`), or a symlink moved into place that
points there, is refused. File tools (Write/Edit) and shell are both tested.

## R2-H2 Ancestors of protected files (EN-5, EN-10)
Deleting, moving or replacing any ancestor directory of a protected file is refused like the file itself: the project's
`.claude/` (its settings files; for the call's project and every project the installer recorded in the guard's folder),
`.git/` (hooks and configuration), the configured hooks folders, the owner state folder and the guard's folder, and the
install marker beside it.

## R2-H3 A grant authorises one direct, fully parsed launch (EN-5)
A launch reached through a script (run by path, by a shell, by `source`, fed from a file; readable or not) never consumes
or satisfies a grant: it is refused before the policy is read, with zero uses spent (real-hook regression).

## R2-H4 Git configuration and the publication gate (EN-10)
- Every configuration source git reads for `core.hooksPath` is protected against writes, deletes and moves: the
  repository config, the worktree config, global (`~/.gitconfig`, `GIT_CONFIG_GLOBAL`), XDG (`$XDG_CONFIG_HOME/git/config`),
  system (`/etc/gitconfig`, `GIT_CONFIG_SYSTEM`, the Homebrew and Command Line Tools system files) and every
  `include.path` / `includeIf.*.path` target, followed recursively.
- Values are parsed as git parses them (inline `#`/`;` comments, double quotes, the escapes `\\ \" \n \t \b`, line
  continuation, whitespace runs). A line or escape the parser does not know, an unreadable source, include depth over 10,
  or a hooks path it cannot resolve (`~user`) makes the gate's dependencies uncertain: a writing call is refused then.
  A relative `core.hooksPath` from any source is resolved against the repository's top folder.
- Every `git config` form that sets, unsets, renames, removes or edits configuration outside the allowlist is refused:
  the old options (`--unset`, `--unset-all`, `--replace-all`, `--add`, `--rename-section`, `--remove-section`, `--edit`)
  and the modern subcommands (`set`, `unset`, `replace-all`, `rename-section`, `remove-section`, `edit`), with
  `--global/--system/--local/--worktree/--file/-f/--blob`; `--remove-section core` (no hooksPath word) included.
- Aliases (verifier widening): an `alias.*` definition through `-c`, `--config-env`, `GIT_CONFIG_*` or `git config` is
  refused. Running a configured alias is read: its definition is expanded (a `!` alias as shell text, any other as git
  arguments) and decided again; an alias whose definition cannot be resolved (uncertain configuration) is refused.
  Builtin subcommands are never aliases (git's own rule).
- Non-git writes (Write/Edit, `sed -i`, `tee`, `>`, `mv`, `cp`, `ln`) to any configuration source are refused like a
  `git config` write.
- `--no-verify` / `-n` is found by git's option grammar for commit, push, merge, am, rebase, cherry-pick and revert:
  options with a required value (separate or attached), optional values (attached only: `-S<key>`, `--gpg-sign[=k]`,
  `-u<mode>`), combined short flags, unique long-option prefixes of `--no-verify`, `--` ending options. `-n` is
  no-verify only for commit and am. Options after positional words are still options. A word known only at run time
  is refused.

## R2-H5 The guard's integrity is checked before it runs (EN-4)
The hook command runs a small launcher that reads the guard file, compares its sha256 with the digest recorded at
install, and only then runs exactly those bytes. A missing or changed guard refuses (fail closed) with a plain message
naming the owner's way back (run setup again, or `scripts/enforce-rollback.sh` from a plain terminal). The health
check's digest comparison stays as monitoring.

## R2-H6 Readiness is honest (EN-3)
- Codex becomes `managed` only with a probe record bound to the host as it is now: the probe's `codex_path` equals the
  `codex` executable found now (resolved) and its `codex_version` equals what that executable reports now
  (`codex --version`), the version is a non-empty text, `probed_at_ms` a positive integer, plus the existing result,
  guard and requirements digests. Absent, mismatched or unreadable evidence keeps `managed-unprobed` with the reason. A
  host upgrade after the probe demotes to `managed-unprobed`.
- Installer side: an existing guard handler under the wrong event, with the wrong matcher, `async` or `disabled`, is
  repaired at install (the guard's own handlers are taken out and the right groups added), not only reported by verify.

## R2-H7 Project hooks cannot be removed (EN-3, EN-5)
Covered by R2-H2 (`.claude` and its ancestors) plus refusals of writes/renames of `.claude/settings*.json` (where
`disableAllHooks` lives). A write to a committed `.claude/settings.json` is refused with an accurate reason (it is where
hooks live), not as "enforcement state".

## R2-H8 Scripts that forward their arguments (EN-2, verifier HIGH)
A script read by the guard sees the call's own arguments as its positional parameters (`$1`..`$9`, `$@`, `$*`, `shift`):
`./run.sh codex exec x` with `exec "$@"` is found as a launch, and `./wrap.sh --no-verify` with `git commit "$@"` as a
gate skip. Positional parameters the guard cannot know (arguments known only at run time) in a script's command
position refuse. A script is read strictly (anything unreadable refuses) when the call's own arguments name a client or
read as a launch. Real-hook regressions.

## R2-M1 Text typed into a running session (EN-8)
`write_stdin` is not bound to a session: each chunk arrives in its own hook call and the guard keeps no trusted
per-session buffer, so a launch split across chunks cannot be joined. Decision: executable stdin is refused. Allowed:
an empty poll, control keys only (Enter, Ctrl-C, Ctrl-D, Escape, Tab, Backspace), and the answers y, n, yes, no, q
(either case, optionally followed by Enter), from whose letters no client name can be spelled.

## R2-M2 Health (EN-7)
- The collector always registers the check. A machine where setup installed the guard (marker `enforce.installed` in
  the state root) whose guard folder is gone reports `enforcement_not_installed`; a machine never set up reports
  nothing.
- A malformed project hooks record is degraded (`enforcement_hooks_unreadable`); an empty inventory (no project record)
  is degraded (`enforcement_hooks_none`).
- `log.seq` is written at install. A missing or unreadable `log.seq`, a count higher than the log's lines, or a log
  whose lines do not match the hash chain recorded in `log.seq` (each line chained: sha256(previous head + line)) is
  degraded (`enforcement_log_truncated`). Limit stated plainly: a process outside the guard's view that can rewrite
  both files consistently is not detected (no secret key).
- A sub-agent start is excused only by a use with the agent-tool or MCP kind and the same host; a legacy use with no
  kind or host is reported (`enforcement_legacy_use`), never matched.
- The managed Claude settings and Codex requirements are inspected: present but not holding the guard -> degraded
  (`enforcement_managed_missing`).

## R2-M3 Managed rendering and Codex project level (EN-3)
`render_claude_managed` merges structurally with an existing managed settings file (its keys and hooks kept, an earlier
guard handler replaced), so turning on managed-only hooks does not silently drop managed hooks already there; the
status text says that managed-only also turns off project and user hooks. verify computes Codex's project level from the
project's `.codex/hooks.json` (the guard as the blocking PreToolUse handler for every tool), never a constant.

## R2-F False refusals (normal work passes)
- `find <repo> ... -delete` with name/path predicates is allowed when no protected path (or a file in a protected
  folder) can match them; without a modelled predicate it stays refused.
- Glob patterns follow the shell's dot-file rule: `rm -rf *` at a repository root does not match `.git` or `.claude`.
- `git rm -r --cached .` passes; `git rm`/`git mv` never touch `.git`.
- Native executables are recognised by their header before the script size limit.
- `enforce.py status` / `--help` pass (only mutating operations refused); reading, linting, grepping or committing the
  owner tool's source passes, also with a commit message that names both words. The owner check is structural: running
  enforce.py with a mutating subcommand, running enforce-rollback.sh, copying either, or passing `exception-add` /
  `exception-revoke` as an argument word to a program that is not a reader or git.
- Rollback backups (`settings.local.json.cocolo-off-*`) are git-excluded before they are written (install adds the
  exclude line; the rollback script adds it before moving).

## R2-I Interpreter paths and the owner's way out (EN-6)
`stable_interpreter` refuses pyenv, uv, asdf, mise and rye versioned interpreter paths with a plain message (an upgrade
removes them). The owner rollback is exercised with the guard file missing and a managed policy present: the hook
refuses with the rollback instruction, the script moves the hooks aside, keeps them out of commits and prints the admin
step. `exception-add` with unreadable parent processes keeps refusing, with the plain way out.

## R2-C Honest claims
docs/security-model.md, docs/requirements/s53g/STATUS.md and the health text state the residuals plainly: effects inside
allowed programs, a determined same-user process outside an agent session (it can rewrite the state, the log and its
hash chain together), the Codex host timeout (fail-open), write_stdin limited to answers, Codex strict-requirements and
child-hooks behaviour unprobed, and the admin managed install itself. Nothing claims more than the tests prove.
