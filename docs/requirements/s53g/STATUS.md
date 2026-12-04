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
  work with no child (EN-9); `.claude/settings.local.json` is not added to the project's .gitignore by setup.
- Retire the control project's temporary tools/hooks/block-cocolo-bypass.py only after this is installed and verified.

## EN-10 (decision 1040, branch feat/s53g-enforce)
- Built: `git_gate_bypass` + `_git_gate_assignments` in enforce_guard.py, new launch kind `git-gate` (KINDS; reason
  `git_gate`); red first (47 refused syntaxes + real hook + grant test), green after. Tests: PublicationGateBypassTests.
- Needs the owner: nothing new; a git-gate exception must be requested explicitly (`--kinds git-gate`).
- Residual: script files and variables set in an earlier shell call are not seen (as EN-2).
