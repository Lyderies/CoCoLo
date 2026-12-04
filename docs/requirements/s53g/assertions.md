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

## Fix round 1 (fix/s53g-r1): existing assertions changed (each required by the round-1 brief; none weakened)
| Where | Old | New | Why |
|---|---|---|---|
| tests/test_s53g_enforce.py LaunchDetectionTests.test_unreadable_shell_text_naming_an_agent_is_refused_and_other_text_passes | `tool_launch('echo "unterminated')` is None (other unparseable text passes) | raises Unparseable (refused) | brief item 1: bash runs the lines before a syntax error (`cod''ex exec x` + unterminated quote) |
| same module, test_the_primary_policy_keeps_interpreters_and_shells_usable | `eval "$(ssh-agent -s)"` allowed | refused, kind `unreadable` (the other six stay allowed) | brief item 3: code produced by a program at run time cannot be read |
| same module, InstalledGuardTests.test_a_managed_policy_holding_the_guard_is_reported_managed | ('managed', 'managed') for (claude, codex) | ('managed', 'managed-unprobed') | brief item 6 / verifier: Codex is not claimed managed before a recorded live probe |
| same module, FailClosedTests.test_the_guard_deadline_and_signals_refuse_before_the_host_timeout | `communicate()` (closed stdin, so the guard exited on empty JSON), exit 2 within 5 s | stdin held open; exit 2, `deadline` in stderr, elapsed >= 0.25 s and < 5 s | brief item 9: the old form never reached the deadline |
| packages/codex-agents/tests/test_s53g_health_enforce.py test_a_nested_session_is_an_alarm_unless_an_exception_was_used_just_before | an unrelated exception use (session 'p', no kind/parent) excuses nested session n2: findings [n1] | findings [n1, n2] | brief item 6: uses are correlated by parent and kind |
| same module, test_the_guard_log_past_its_size_limit_rotates_and_keeps_recording | folder holds exactly {install, log, log.1} | {install, log, log.1, log.seq, the guard file} | log.seq is the truncation record (item 6); the fixture now writes the guard file |
| same module, BypassAlarmTests.install fixture | install.json names a guard file that does not exist, sha256 '0'*64 | the guard file exists and matches its sha256 | brief item 6: a missing guard file is now an alarm; every assertion over the fixture is unchanged |
