# b0886r1 status (resume from here)

Worktree ~/Code/temp/cocolo-b0886r1, branch fix/b0886-r1, base batch/0886 1263498a. Brief:
reviews/040-batch0886-fix-r1/brief.md in the control project; verifier additions V1-V4 from vresult.json (primary message).

| Item | State | Evidence |
|---|---|---|
| R1 B0886R1-GATE | DROPPED (moved to the S53g round-2 builder) | probe findings in REQUIREMENTS.md |
| R2 B0886R1-HOOK-UPGRADE | done | root:test_publish_gate `test_an_older_installed_forwarding_hook_never_loops_with_the_new_tracked_hook` red (both subtests hung, killed by group at 10 s) -> green |
| R3 B0886R1-SEAL | done | codex:tests.test_audit_a3_records `SealCrashTests` (2 tests; interruption before and after the usage.json publish x restore/remove/unsealed, and the first sealed write) red (10 failing subtests: the restored lower record and removal authorised) -> green; spiral_records: pending record retained in the seal folder first, then usage.json, then the generation committed; a retained pending record is the current one; exact generation match otherwise |
| R4 B0886R1-GROUP | done | codex:tests.test_audit_a2 `LeaderlessGroupTests` (real setsid leader exits, its `sleep` keeps the group) red (claim finished service_ended at once) -> green; project_start `_child_alive`/`_proven`/`_stop_child`: an exited leader (reaped or zombie) with a live group keeps custody and the slot, never signalled, ends child_unverified once the group is gone; one existing assertion mapped (assertions.md). project_start_* modules: one TimeoutSlotTests failure in a loaded 7-module run, then 3/3 module passes alone |
| R5 B0886R1-HOME | done | codex:tests.test_result_diagnostics `AccountHomeAliasTests` red (alias spelling missing, stored summary kept it) -> green; host_paths.home_spellings adds the raw pw_dir |
| R6 B0886R1-UPGRADE | todo | |
| V1 CHANGELOG | todo | |
| V2 skipped legacy receipts | done | codex:tests.test_audit_a3_records `test_an_older_receipt_the_upgrade_cannot_rewrite_is_removed_never_kept_raw` and `test_the_upgrade_marker_is_not_written_while_an_older_receipt_remains_unrewritten` red -> green; test_receipt `_migrate_locked` removes an unloadable older receipt (a failed removal raises, so no marker) |
| V3 reviews.jsonl lockout | todo | |
| V4 seal root | done | codex:tests.test_audit_a3_records `SealRootTests` red (a snapshot with another --state-root sealed first; the runner then answered USAGE LIMIT) -> green; write_project never starts the seal (only the runner, whose `run` requires --state-root); another root after the seal fails verification and writes no usage |

## R2: the owner's current installed copy (0c867d7b), read only
~/.config/codex-claude-agent-orchestration/publish-gate/hooks/pre-commit (installed 0c867d7b) runs the protected copy
`publish_gate_hook.py 0c867d7b... pre-commit` directly and never names `.githooks/pre-commit`. With this checkout: when
core.hooksPath is the installed folder, git runs it and the tracked hook is never involved; when core.hooksPath is
`.githooks`, the tracked hook forwards once (it sets COCOLO_PUBLISH_GATE_FORWARDED) to the installed hook, which runs the
protected scanner and does not come back. No loop, no refusal. Only the design-A format (cc964238 installer; the brief's
"0.8.85 format": 0.8.85 itself, 7ef0adf5, had no installer and its tracked hook ran the scanner directly) is refused.

## Not defects (no code)
- Runtime digest: see the end of this file (checked after the last change).
- Full run on 1263498a passed 812/0 (primary).
