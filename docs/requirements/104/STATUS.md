# Local package 0.8.104 (GL-STORE-12, H-N22): recorded CLI helper digest

Problem: `HELPER_DIGESTS['cli.py']` in installed_helpers.py still held the 0.8.96 digest (`1343ef5a...`, set in 4836c3c5d), so
`test_every_legacy_helper_digest_matches_its_file` failed against the current cli.py (`b95843c2...`). `checked_helper()` has no
production caller (production uses `checked_runtime_helper` through the verified manifest).

## Step 1: cli.py history since 4836c3c5d (verified)

`git log 4836c3c5d..a97a1cc27 -- packages/codex-agents/native-package/.codex/orchestration/cli.py` is exactly four commits;
the file at 4836c3c5d hashes to the recorded `1343ef5a...`. Every hunk matches its message:

- f36b4b6f6 (0.8.100): `_run_update_takeover` compares `attempt_state` of fresh vs planned intent, refuses `takeover_unfinished`.
- 434330e8f (0.8.101): wizard-update scope (`_wizard_update`) checkpoints in `_takeover_check_report` / `_run_update_takeover`;
  account takeover report deferred until phase is account_done/installed/complete.
- 8669ad00e (0.8.102): `learning-serve --startup-lock-fd`; `collector_startup` held through exec of collector_host.
- a97a1cc27 (0.8.103): `_print(..., dispatch=True)` keeps the dispatch `result` unqualified, qualifies surrounding advice.

No unexplained hunk.

## Requirement and evidence

- R1: the recorded digest of every helper matches its file (existing `test_every_legacy_helper_digest_matches_its_file`; red before, green after).
- R2: the earlier 0.8.96 cli.py digest stays on record in `HELPER_DIGEST_HISTORY` and is never the current digest
  (new `test_helper_digest_history_keeps_the_recorded_0896_cli_digest`; red with AttributeError before, green after).
- Disabled local package 0.8.104: runtime digest `ea6968e378bae5e5bf62e66e120588ab914ef8e732ef64a7034bde61360d72b5`
  (`COLLECTOR_RUNTIME_DIGEST` computed with `python3 -I -B` from the runtime file list); every earlier release record kept.
  Spawn inventory hash of installed_helpers.py: `4aeb41bc...` -> `c23baeed...`. project_host.py and process_tree.py unchanged.

## Known failures NOT caused by this unit (left open, need decision)

- tests.test_golive_git_inventory (2 tests): golive_spawn_inventory.json is stale for 8 other runtime modules besides
  installed_helpers.py (cli.py, collector_runtime.py, host_commands.py, learning_store.py, takeover_owner.py, update_takeover.py,
  collector_host.py); includes changed spawn sites (cli.py os.execv and collector_runtime Popen gained `--startup-lock-fd`).
  Regenerating would accept unreviewed spawn-argument changes, so only installed_helpers.py was updated here.
- tests.test_b4t_native_p69 (2 tests): update phase is `authorized`, not `account_done` (since 434330e8f deferral); fails before
  the floor assertions.

## D1619 (2026-12-13)

The two failing test_b4t_native_p69 tests (B4t-0871 idle takeover, after-adoption reopen) are skipped under D1619 (earlier-version
takeover deferred to 0.5.0). See assertions.md. Earlier "Known failures" entry for tests.test_b4t_native_p69 is now resolved by skip.

## Spawn inventory regenerated (D1650)

CoCoLo runs 040-104-spawn-sites-run-20261213-175943 and -180357 found no HIGH or MED. Both changed sites (cli.py execv, collector_runtime Popen) differ only by `--startup-lock-fd` and `pass_fds`. Regenerated golive_spawn_inventory.json: two calls and seven module hashes. Inventory, spawn guard and helper modules 29/29 OK in 24.9 s.
