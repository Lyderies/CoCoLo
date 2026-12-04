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

## Fix round 2 (fix/s53g-r2): existing assertions and fixtures changed (each required by the round-2 brief; none weakened)
| Where | Old | New | Why |
|---|---|---|---|
| tests/test_s53g_enforce_install.py ReadinessRound1Tests.test_managed_policies_are_read_structurally (fixture) | probe record `codex_version: '0.0.0-test'`, no executable; `('managed')` asserted | the probe names a fake `codex` on PATH (`codex_path` = its resolved path, `codex_version` = what it prints); the same `'managed'` and `'managed-unprobed'` assertions | R2-H6 / verifier: a probe must be bound to the installed host; the old record promoted with any version |
| packages/codex-agents/tests/test_s53g_health_enforce.py BypassAlarmTests setUp/install/write (fixture) | no managed-path patch; install wrote guard + install.json; write() appended lines | managed policy paths patched to absent files; install also writes the initial `log.seq` and one project record whose settings hold the guard (`hooks-fixture.json`); write() re-records `log.seq` (counts + hash chain) as the guard would | R2-M2: a missing log.seq, an empty project inventory and a log not matching its chain are now degraded; the fixture is a complete install, every assertion over it unchanged |
| same, test_an_exception_use_in_the_same_session_excuses_a_sub_agent_start | use record with no kind | use record `kind='agent-tool'` (same assertions) | R2-M2: a use with no kind is a legacy record, reported, never matched |
| same, test_a_nested_session_is_an_alarm_unless_an_exception_was_used_just_before | unrelated use with no kind | unrelated use with `kind='git-gate'` (still no parent; same assertions) | as above: an unrelated use stays unrelated without becoming a legacy record |
| same, test_the_guard_log_past_its_size_limit_rotates_and_keeps_recording | folder holds exactly {install, log, log.1, log.seq, guard} | the same set plus `hooks-fixture.json` | the fixture's project record (above); the set equality stays exact |
| packages/codex-agents/tests/test_health_containers.py:461 and :470 | check list `[self_check, containers, workspaces, resources, vm]`; states without `enforcement` | list ends with `enforcement`; states include `'enforcement': 'ok'` (no finding) | R2-M2 (round-1 proposal 1): the check is always registered; quiet where setup never installed the guard |
| packages/codex-agents/tests/test_container_machine_wiring.py:305 | `[self_check, containers, workspaces, resources, vm]` | `[..., vm, enforcement]` | as above |
| packages/codex-agents/tests/test_health_monitor.py SweepTests.test_HM_0_5_a_collector_with_only_its_own_checks_is_healthy (seam round fix/b0886-seams) | `['self_check', 'containers', 'workspaces', 'resources', 'vm']` | `[..., 'vm', 'enforcement']`; `findings == []` kept | D1064: the collector always registers the enforcement check; it is quiet (no finding) where setup never installed the guard, so the healthy, finding-free assertion holds |

No other existing assertion changed. Behaviour every existing test sees through `guard.hook_command`: the hook command now
runs the digest-checking launcher (R2-H5); the default digest is the guard file's own, so every existing hook-process
assertion holds unchanged (the missing/broken guard cases still exit 2).
