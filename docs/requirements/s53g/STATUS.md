# S53g ENFORCE: status

Branch feat/s53g-enforce, base 7ef0adf5 (installed 0.8.85). Builder: Claude Opus (code-writing exception, owner decision 1019).
Requirements: REQUIREMENTS.md (EN-1..EN-8 built, EN-9 planned). Assertions: assertions.md (none changed; 3 proposals).

## What was built
- `codex_agents/enforce_guard.py`: the guard (stdlib only, self-contained; copied by setup to `<state>/enforce/guard-<digest>.py`).
  Structural shell reader + launch analysis, tool-name rules, owner-exception grants, fail-closed hook `main`, log/uses
  records, hook/managed-policy rendering.
- `scripts/enforce.py`: guard files install (guard by digest, install record, empty policy, managed fragments), host
  status (managed / project / not_enforced), owner exceptions (`exception-add` needs a terminal; `exception-revoke`;
  `status`).
- `scripts/install.py`: `plan_enforcement` / `apply_enforcement` / `restore_enforcement` / `verify_enforcement`; the guard
  step runs before the deny-rules step on install and before it on remove; its rollback restores bytes (never removes the
  guard on a failed update); `.claude/settings.local.json` is local-only for setup's commits; deny rule
  `Bash(*enforce.py*exception-add*)`; verify `ready` needs the Claude guard on.
- `codex_agents/health_enforce.py`: the `enforcement` health check (bypass alarms, attempts, degraded states), registered
  by the collector when `<state>/enforce` exists.
- Docs: docs/security-model.md "The orchestration guard"; docs/configuration.md (never commit settings.local.json).

## Evidence
- Red (scrubbed summary; the raw red.log was removed in the 0.8.86 batch, decision 1017 / PG-19: no raw evidence in the
  product repo): with the base files stashed and only the tests present, both new modules failed to import:
  root:test_s53g_enforce stopped at `installer.enforce` (AttributeError: the umbrella installer had no `enforce`) and
  codex:tests.test_s53g_health_enforce at `from codex_agents import enforce_guard` (ImportError); 1 test run, 1 error each.
- Green (tools/run-tests.sh, native): root test_s53g_enforce + test_install, _b, _c, _d, test_install_journal,
  test_install_report_validation, test_entrypoint_inventory = 96 tests 248 s; root test_install_c,
  test_entrypoint_inventory, test_generate_test_metadata = 24 tests 37 s (after the RUNTIME_FILES fix); codex
  test_s53g_health_enforce, test_health_containers, test_container_machine_wiring, test_hook_config,
  test_verified_bytecode, test_host_commands, test_bytecode_update = 180 tests 64 s. Catalogue regenerated twice,
  byte-identical; `ruff check .` clean. Not run: `parallel_tests.py --affected` (primary, before merge).
- New runtime modules are listed in runtime_files.RUNTIME_FILES, so the runtime digest changes: the batch bumps it.

## Bugs the new tests found during the build (fixed)
- Record-first write forgot the old guard commands on an interrupted update (two PreToolUse guards after a retry).
- Running the guard step after the deny-rules step meant a guard failure during an update rolled back (stripped) the
  deny rules; fixed by ordering and a byte-exact restore.
- New runtime modules must be in the Git index for the Codex installer to bundle them (`git add -N` until committed).

## Needs the owner
- Install the managed policy files with admin rights (paths printed by `scripts/enforce.py status`):
  Claude `managed-settings.json`, Codex `requirements.toml`. The Codex requirement's key names are an ASSUMPTION TO VERIFY
  with a live probe on the installed Codex before claiming Codex enforcement (no live provider was run in this unit).
- Decide proposals 1-3 in assertions.md.
- Residual risks (documented, not solved): Codex host timeout kill is fail-open; effects inside allowed programs; inline
  work with no child (EN-9). (Round 1: `.claude/settings.local.json` now goes in `.git/info/exclude`.)
- Retire the control project's temporary tools/hooks/block-cocolo-bypass.py only after this is installed and verified.

## EN-10 (decision 1040, branch feat/s53g-enforce)
- Built: `git_gate_bypass` + `_git_gate_assignments` in enforce_guard.py, new launch kind `git-gate` (KINDS; reason
  `git_gate`); red first (45 refused syntaxes, 31 allowed; the earlier "47/30" was a miscount, corrected in round 1) +
  real hook + grant test, green after. Tests: PublicationGateBypassTests.
- Needs the owner: nothing new; a git-gate exception must be requested explicitly (`--kinds git-gate`).
- Residual: script files and variables set in an earlier shell call are not seen (as EN-2).

## Fix round 1 (branch fix/s53g-r1, base 308a1a25; review reviews/040-s53g-owner-steps-run-20261204-233642)
Builder: Claude Opus (code-writing exception). Brief: control project reviews/040-s53g-fix-r1/brief.md. Principle: fail
closed; a general refusal of what the guard cannot read instead of chasing spellings.

### What changed
- Guard (`enforce_guard.py`): words carry what is known only at run time (`Word`); same-call variables are followed;
  any unparseable text refuses; new kind `unreadable` (never grantable) for run-time program names, options, git
  configuration, code feeds, unknown wrapper options, unreadable/oversized scripts, unresolvable write targets and
  unreadable execution tools; `./file` and shebang scripts are read; env/sudo/timeout/nice/xargs/... options parsed
  from specs; find -exec, ssh, tmux/screen, at/batch, script, su, parallel, trap, alias, editor/pager variables and
  git program options are read; all launches are collected (not found[0]); grants need one plain launch
  (`Decision.grant_problem`), folder from the resolved working directory (payload cwd + Codex `workdir`); state and
  git-hook protection resolve every target (quotes, ~, $HOME, relative, cd chains, env -C, symlinks, patterns,
  ancestors); git config allowlist; hook-skipping plumbing and config-source variables refused; owner tool refused in
  any spelling (and enforce-rollback.sh); `.claude/settings*.json` writes are protected; refusal text never repeats a
  prompt; log records carry `parent`; `log.seq` counts lines per log file.
- `scripts/enforce.py`: `stable_interpreter` (Cellar -> opt alias, else refuse); `managed_level` parses JSON/TOML
  structurally (`guard.blocking_handler_present`); Codex `managed-unprobed` until a recorded probe
  (`<state>/enforce/codex-probe.json`, fields PROBE_FIELDS, result `refused-before-run`, matching guard and file
  digests); exception-add and the CLI revoke refuse inside an agent session (environment or ancestry).
- `scripts/install.py`: hooks name the stable interpreter; `.git/info/exclude` gets `/.claude/settings.local.json` once,
  with a warning when the file is tracked; verify checks the synchronous `*` handler structurally and user-level
  `disableAllHooks`.
- `health_enforce.py`: `enforcement_guard_missing/_changed`, `enforcement_hooks_missing/_disabled`,
  `enforcement_log_truncated`; exception uses excuse one start, matched by session+kind (sub-agent) or parent+kind
  (nested).
- `scripts/enforce-rollback.sh` + docs/troubleshooting.md: owner rollback with no Python. Admin managed install unchanged.

### Evidence
- Red (base code, new tests): root 39 tests, failures=101 errors=32 across every new class (Round1Bypass, GitHooks,
  GrantShape, StateProtectionRound1, CodexPayloadShape, ReadinessRound1, LockoutSafety, plus the changed existing
  assertions); codex test_s53g_health_enforce 15 tests, failures=5 errors=2. The rollback test was green on base only
  because the new script already existed in the tree.
- Green (tools/run-tests.sh): root test_s53g_enforce 56 OK (~80 s); codex test_s53g_health_enforce 15 OK; codex
  test_lifetime_cap_guard, test_s1_child_launch, test_health_ledger_fix, test_hook_config OK; root test_install_b,
  test_install_d, test_entrypoint_inventory 23 OK (51 s); root test_install, test_install_c, test_install_journal,
  test_install_report_validation 44 OK (134 s); test_generate_test_metadata OK; catalogue regenerated twice,
  byte-identical; parallel_tests --module metadata_errors []; `ruff check .` clean.
- Not run: `parallel_tests.py --affected` (primary). Runtime digest NOT refreshed (the batch does it): runtime digest
  modules (test_runtime_release, test_verified_bytecode) are expected to need the batch refresh.

### Follow-ups (LOW, not fixed here)
- write_stdin chunks are read one at a time (a launch split across chunks is not joined); a per-session buffer is open.
- TEXT_LAUNCH may backtrack super-linearly on `claude` followed by long whitespace (deadline refuses; Codex host timeout
  is fail-open).
- SPAWN_NAME refuses unrelated tools named like `*collaboration*`; `codex sandbox ...` counts as a launch.
- `open -a Terminal x.command`, `launchctl submit`, `crontab`, `osascript` scripts by path and container exec are not read.
- Git aliases already in a repository or global configuration (set before the guard) are not expanded.
- Interpreter scripts run as `python3 file.py` are not read (residual: effects inside allowed programs).
- The Codex probe record has no writer yet: the owner's live probe step must write `codex-probe.json`.
- The user-level `~/.claude/settings.json` disableAllHooks check reads the collector's HOME.

### Needs the owner / primary
- Codex stays `managed-unprobed` until the live probe (out of scope: Codex host-timeout fail-open stays a documented
  residual). Admin managed install remains an owner step.
- Usability changes (fail closed) the owner should know: `eval "$(ssh-agent -s)"`, `find ... | xargs rm`,
  `rm -rf "$tmp"` with `tmp=$(mktemp -d)`, `git push origin "$branch"` and a granted `codex exec "$(cat brief)"` are
  now refused; write them literally (or `find ... -delete`, `codex exec - < brief`).

## Budget split (batch 0.8.86, after the full run)
root:test_s53g_enforce took 81.8 s against its 60 s scenario budget. Split along its test classes, no assertion changed
(56 tests and every assertion line identical before and after): test_s53g_enforce (guard decisions, 5.8 s),
test_s53g_enforce_install (InstalledGuardTests, ReadinessRound1Tests, LockoutSafetyTests; 2 fragments ~22 s / ~20 s) and
test_s53g_enforce_lifecycle (LifecycleTests; 2 fragments ~20 s / ~19 s), all scenario / e2e. Registered in test-layers,
test-stages and test-timings; the moved check names replaced in the catalogue (regenerated twice, byte-identical).
`parallel_tests.py --module ... --enforce-budgets`: budget_failures [], metadata_errors [], failed_units [];
root test_s1_launch_metadata + test_generate_test_metadata 9 OK; ruff clean.

## Fix round 2 (branch fix/s53g-r2, base 1263498a; the last round, decision 1037)
Requirements R2-REQUIREMENTS.md, evidence and decisions R2-STATUS.md, changed assertions assertions.md ("Fix round 2").
- Guard: paths resolved in the kernel's order (symlinks before `..`), unresolvable targets and `..` after a new folder
  refused; ancestors of protected files (project `.claude`, `.git`, state, recorded projects, install marker); same-call
  links to protected folders; every git configuration source and include protected and parsed as git does (uncertain
  configuration refuses writing calls); `git config` forms by a real option parser (`--global edit`, `rename-section`
  targets, `--fixed-value` a flag); `--no-verify`/`-n` by git's option grammar; configured aliases expanded; scripts
  read with the call's arguments (`"$@"`, `shift`) and never granted; write_stdin limited to answers; owner-tool check
  structural (status/help, reading and committing pass); find -delete predicates, dot-file globs, `git rm --cached`;
  native executables by header; accurate settings refusal reason; hook launcher checks the guard digest before running
  it; log.seq with a hash chain, rebuilt-record marking; managed Claude rendering merges an existing file.
- enforce.py: probe bound to the installed codex (path + version now), version-manager interpreters refused, way out
  for unreadable parents, install writes log.seq and the `enforce.installed` marker.
- install.py: wrong-event/async/disabled/other-matcher guard handlers repaired; verify passes the install digest and
  reads Codex's project level from `.codex/hooks.json`; the rollback backup pattern is git-excluded.
- enforce-rollback.sh: excludes the backup before writing it.
- health_enforce.py: always registered by the collector (`register_always`), lost folder, project inventory, log
  record and chain, legacy uses, managed policies.
Round-1 follow-ups now closed: write_stdin chunks (refused unless answers), the find -delete false refusal. Still open
(LOW): TEXT_LAUNCH backtracking, broad SPAWN_NAME, `open -a`/`launchctl`/`crontab`/`osascript` by path, `python3 file.py`
content, no Codex probe writer.
