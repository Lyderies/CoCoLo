# S53g ENFORCE: existing assertions

No existing assertion was changed or removed. Where an existing assertion pinned behaviour this unit would otherwise have
changed, the design was moved instead, and the stricter option is left here as a proposal for the owner.

## Kept as they are (the design moved around them)
| Existing assertion | What it pins | What S53g did instead |
|---|---|---|
| tests/test_install_d.py:128 `settings() == {"permissions": {"deny": deny_rules()}}` | the committed `.claude/settings.json` holds only deny rules | the guard hooks go in `.claude/settings.local.json` (they name machine paths and must not be committed anyway) |
| tests/test_install_d.py:89 `installed["codex"]["local_files"] == sorted(installer.LOCAL_ONLY)` | `LOCAL_ONLY` = the Codex package's local files | `LOCAL_ONLY` unchanged; `_local_only()` also treats `.claude/settings.local.json` as local |
| tests/test_install_d.py:134 the installer's owner folder holds exactly one record | no other file in `<state>/installer` | the guard-hooks record lives in `<state>/enforce/hooks-<digest>.json` |
| tests/test_install_b.py:160-165 verify warns about hooks in `.claude/settings.json` | warning text and trigger | unchanged (the guard hooks are not in that file) |
| packages/codex-agents/tests/test_hook_config.py:64-68 one handler per event in `.codex/hooks.json` | the learning hooks file | unchanged; Codex gets the guard through the managed requirement only |
| packages/codex-agents/tests/test_container_machine_wiring.py:305 and test_health_containers.py:461 exact collector check list | `['self_check','containers','workspaces','resources','vm']` | the `enforcement` check registers only when `<state>/enforce` exists (setup made it); those tests' state roots have none |

## Proposals (owner decision; each would change an existing assertion)
1. **Always register the enforcement health check** (health_enforce.register instead of register_if_installed), so a
   machine whose guard folder was deleted reports `enforcement_not_installed`.
   old: `['self_check', 'containers', 'workspaces', 'resources', 'vm']` -> new: `[..., 'vm', 'enforcement']` in
   test_container_machine_wiring.py:305 and test_health_containers.py:461.
2. **A trust-dependent Codex guard in the project's `.codex/hooks.json` as well**, so Codex is guarded in trusted
   workspaces before the owner installs the managed requirement. old (test_hook_config.py:64-68): every event has exactly
   the one learning handler -> new: PreToolUse also has the synchronous guard handler (no `async`), SubagentStart and
   SessionStart the record handlers. Today Codex is `not_enforced` until the managed requirement is installed.
3. **Verify readiness.** New behaviour, no existing assertion changed: `install.py verify` is ready only when the Claude
   guard is on (`project` or `managed`). Codex `not_enforced` does not block readiness (it needs the owner's admin step).

## EN-10 (decision 1040)
No existing assertion changed or removed. `guard.KINDS` gained `git-gate` (the exception-add kinds check reads it; the default
kinds are unchanged, so existing exceptions and their tests are unaffected).
