# P6 run-ahead integration: result

Worktree ~/Code/temp/cocolo-p6int, branch int/p6-runahead, started at feat/s36e-goal-runner f5b61c5c.
NOT a release and NOT merged into version/0.4.0 (the phase gate stays closed). No push, no install, no VERSION bump,
no digest refresh. feat/s35-health-spiral is NOT merged (waiting on the owner).

Status 2026-11-29: ALL MERGES DONE (S33e by decision 664; S36f round 4 and S38 by decision 667). FULL RUN DONE on
10bf6749 (results below): 14 failed units, none an integration conflict.

## Merge commits (git merge --no-ff, in brief order)

| # | Branch (tip) | Merge commit | Conflicts and resolution |
|---|---|---|---|
| 1 | feat/s36f-goal-ledger (ab5dbd3c) | ae0b2155 | code: orch_goal.py, orch_goal_engine.py (below); s36a.json; registries |
| 2 | fix/s32-json-depth (b8bf7ec7) | 87073065 | none |
| 3 | feat/s33c-core-reads (415044b2) | 1d2d5b32 | registries only |
| 4 | feat/s33g-check-client (7be3f724) | 28641ae7 | registries only |
| 5 | feat/s33h-settings-read (5782bd80) | b5984e2c | none |
| 6 | feat/s33d-catalogue (7a714c96) | 6e801b14 | registries only |
| 7 | feat/s37bcd-drain (de936ea4) | d9d0cb46 | registries + test-requirements.json |
| 8 | feat/s37e-qa-reasons (6255b796) | fb35c99f | test-requirements.json |
| 9 | feat/s37g-r8b (ce91c9d0) | da72f816 | code: client_runtime.py (below); lifetime_caps.json; registries |
| 10 | feat/s37h-pool (eb832cd3) | 217483fd | registries + test-requirements.json |
| 11 | feat/s25-review-binding (ed6303b1, local branch, from ~/Code/temp/cocolo-s25) | c6eac94e | lifetime_caps.json; registries |
| 12 | feat/s33e-wizard (d8d6f403) | 43526e3c | first attempt aborted (CONFLICTS.md C1); merged by decision 664: code below; registries |
| 13 | feat/s36f-goal-ledger round 4 (d9ee4a3d) | c36a78a7 | none (config/learning-producers.json gains the lifecycle goal types) |
| 14 | feat/s38-usage-recovery (610e205b) | 10bf6749 | code: cli.py, refusal_steps.py (below); registries |

"registries" = scripts/test-layers.json, test-stages.json, test-timings.json. All JSON conflicts were resolved by a
three-way key merge (base/ours/theirs: every addition from both sides kept, a removal by one side kept when the other
side only edited the row); no value conflicts came up. scripts/test-requirements.json was never hand-merged: after every
merge it was regenerated (`scripts/generate_test_metadata.py --catalogue`) twice, byte-identical (cmp).

## Code conflicts (both sides' behaviour kept)

1. S36f into S36e (S36e STATUS.md merge note, decisions 604 (4) and 612):
   - orch_goal.py `create`: S36e's `_create_into` path, which now also writes S36f's running milestone
     (`_copy_goal`) for a non-draft goal, so goal.create through the engine copies too (S36f GL-2/decision 601).
   - orch_goal.py `_approve`: S36e's data-level approve (with its owner check) + S36f's `_copy_goal`.
   - orch_goal.py `answer`: S36e's `apply=` effect + S36f's `_copy_decision` right after the decision row.
     (`finish` merged cleanly with S36f's `_copy_goal`.)
   - orch_goal_engine.py: import union (BLOCKS_MAX plus S36e's caps); S36f's batched `_deliver` (note: take it;
     it drops `rejected` rows the same way); `iterate` keeps S36e's recovery commit -> pre-launch commit -> launch
     commit split, with S36f's `_collector_digests()` after poll and `_stale_collector` feeding `_blocks(data, stale)`
     in the pre-launch commit. (The note's "S36f moves _launch before _done" no longer applies: S36f's final
     iterate keeps _done before _launch.)
   - tests/requirements/s36a.json: of the 18 pending rows each side graduated 9 (S36e: GL-13/14/17/22/23; S36f:
     GL-20/21); both removals kept, so pending_tests is empty and no expectedFailure marker remains.
   - tests/test_orch_16_goal.py: `import unittest` became unused once both sides' markers were gone (ruff F401);
     removed. Lint only, no assertion changed.
2. S37g into S37e (client_runtime.py): S37g's new `read_earlier_runtimes` kept beside HEAD's
   `enroll_clients(..., owner="client", proof_cleanup=None)` signature; the `orchestration_client` reply carries
   both S37e's close-time `qa` field and S37g's `opened_before_update` flag.
   Follow-up recorded as CONFLICTS.md F1 (decision 664: later step, not fixed here): the close-time qa read uses
   the current `scope`, so for an orchestration opened before an update the advisory qa field may be absent.
3. S33e into S33d (decision 664, CONFLICTS.md C1-C3): terminal_release.py takes S33e's supervised launch (child,
   never os.execve, copy removed afterwards) with S33d's `CATALOGUE_PATH` kept as a lazy module attribute
   (`__getattr__`, no import-time I/O; a module-level value wins in read_catalogue()); cocolo-terminal.py keeps
   S33d's top-level terminal_plain import and S33e's return of execute()'s exit code.

4. S38 (decision 667): cli.py keeps S38's provider_exhausted wait path around `_installed_route`, then HEAD's
   package-digest RouteStale check on the route it returns; refusal_steps.py EXACT is the union (HEAD's route_stale +
   S38's waiting_for_usage and usage_exhausted). S38's own three assertion changes (decision 344(b)) came in as committed
   on its branch.

Assertions changed by this merge: ONE, by decision 664: tests/test_s33d_terminal_release.py
`test_exec_uses_private_verified_copy_despite_source_rename` now patches `subprocess.run` (the child start, with
os.execve forbidden) instead of `os.execve`, keeps every old check and adds not-a-symlink + catalogue-digest checks
(old -> new: docs/requirements/s33d/assertions.md). Red before (OSError Exec format error), green after.

## Checks on the merged head c6eac94e (before the full run)

- `ruff check .` (cocolo-lintvenv, 0.16.3): All checks passed.
- test-requirements.json regenerated twice, byte-identical, and equal to the committed file.
- Module run (parallel_tests.py --module, COCOLO_SKIP_REAL_PODMAN=1, TMPDIR=/private/tmp/p6int), 16 units, 40.0 s:
  root:test_generate_test_metadata, codex:tests.test_orch_16_goal, test_goal_ledger, test_s36d_goal_engine,
  test_s36f_goal_ledger, test_s36e_goal_runner, test_project_learning_qa, test_project_operational_qa,
  test_project_qa_commit, test_review_qa, test_s37_r8b_close_after_update, test_s37g_native_close_after_update,
  test_service_host, test_s33c_core_reads -> failed_units [], budget_failures [], requirement_failures [],
  metadata_errors [].

## Checks after the S33e merge (head 43526e3c)

- test-requirements.json regenerated twice byte-identical; ruff clean.
- Module run, 23 units, 45.1 s: root:test_generate_test_metadata, root:test_s33d_terminal_release,
  root:test_s33e_wizard, root:test_setup_wizard_source, root:test_setup_wizard_terminal, root:test_setup_wizard_direct
  and _b.._m -> metadata_errors [], budget_failures [], requirement_failures []; failed_units:
  root:test_setup_wizard_direct_f#1 (test_an_unsupported_codex_home_is_explained_with_its_fix),
  root:test_setup_wizard_direct_j (test_verify_retry_back_and_the_summary_return_to_the_menu),
  root:test_setup_wizard_direct_m (test_verify_reports_the_codex_commands_rule_without_writing_it).
  S33d and S33e modules: all green (33 tests).
- Classification of the three: PRE-EXISTING S36f BRANCH FAILURE, not an integration conflict and not S33e. They
  pass at f5b61c5c (S36e) and at 9451a734, fail from the S36f merge ae0b2155 on, and fail the same way on the S36f
  tip ab5dbd3c alone (temporary detached worktree at ab5dbd3c, the same three modules). Cause (reproduced with
  install.py install + verify from ab5dbd3c): `install.py verify` reports package_errors ["learning producer matrix
  does not match enforced authority"] (validation.py:440, `PRODUCER_AUTHORITY` vs the shipped producer matrix), so
  the wizard's Verify step shows "Verification is not ready yet" instead of the expected screens. S36f's goal record
  producer was added to the enforced authority without the matching matrix file. Not fixed here (S36f follow-up).

## Full run (decision 667) on 10bf6749

    TMPDIR=/private/tmp/p6int ~/Code/temp/cocolo-tfvenv/bin/python -B scripts/parallel_tests.py --base 9451a734 \
      --save-timings /private/tmp/p6int/timings.json

Before it: test-requirements.json regenerated twice byte-identical, ruff clean, root:test_generate_test_metadata green.
Nothing else ran during it. Result: 721 units (codex 8228, root 1380, claude 134 tests), 1325.8 s elapsed
(preflight 9.8 s, discovery 3.2 s), 9612.5 job seconds on 16 jobs; metadata_errors []; 14 failed units;
requirement_failures LEGACY-HOLD-LIFECYCLE, PP-2.1, PP-4.1, PP-5.1, S15-O0C-GUARD, S38-1, S38-5, S9-HM4-4 (these
follow from the failed units below).

How each failure was classified: rerun alone on the integration head, then the same module on every source branch
tip (temporary detached worktree /private/tmp/p6int/wt-b, removed afterwards) and on the base 9451a734.

| Failed unit | Error | Alone on head | Fails on its own branch tip | Class |
|---|---|---|---|---|
| codex:tests.test_runtime_release | runtime digest != recorded for 0.8.77 | - | - | EXPECTED (VERSION/digest batch step) |
| root:test_identifiers_parity | test_an_empty_provisioned_denylist_means_no_private_terms 0 != 1 | fails | fails on base 9451a734 and every branch | PRE-EXISTING ON BASE (this machine has a provisioned private denylist; environment) |
| codex:tests.test_hold_lifecycle | C3 container stop: ValueError unpack (real podman) | passes (real podman, 1 unit) | - | FLAKE under full-run load |
| codex:tests.test_s38_usage_recovery_live#0 | "service did not become ready" (timing) | fails | S38 | S38 BRANCH |
| codex:tests.test_bridge#5 | usage_exhausted axes: 'result' != 'invalid_result' | fails | S38 | S38 BRANCH |
| codex:tests.test_lost_run_settlement#0 | RunDriver has no `_usage_executor` (settle_on_exit) | fails | S38 | S38 BRANCH |
| codex:tests.test_lifetime_cap_guard | project_driver.py::_load_usage etc. not in lifetime_caps.json (3) | fails | S38 | S38 BRANCH |
| codex:tests.test_s17c_installed_catalogue | transcript gains "usage_exhausted" (claude, codex) | fails | S38 | S38 BRANCH |
| codex:tests.test_health_monitor | FileExistsError state/client-runtimes; unit timeout 600 s | (full run) | S36f (600.1 s, same error); S36e passes 10 s | S36F BRANCH |
| codex:tests.test_cli_status_client_boundary | FileExistsError state/client-runtimes (6 tests) | fails | S36f (not S36e) | S36F BRANCH |
| codex:tests.test_account_claim_jobs#1 | "deferred owner used SQL JSON parsing" | fails | S36f (not S36e) | S36F BRANCH |
| codex:tests.test_health_ledger_fix#0 | loaders without RecursionError guard: client_check.py:210, runner.py:862, runner.py:766 | fails | S33c, S33g, S33h, S33d, S33e, S36e, S36f (not fix/s32-json-depth, not base) | S33C-BASE LINEAGE (5c972da6, carried by every S33/S36 branch) |
| codex:tests.test_service_ownership_audit | KeyError 'boundary_conformant' | fails | S32 fix, S33*, S36e, S36f (not base) | S32-RUNNER LINEAGE (a74238da) |
| codex:tests.test_git_plumbing | git subcommands beyond {cat-file, ls-tree, rev-parse, config} | fails | S32 fix, S33*, S36e, S36f (not base) | S32-RUNNER LINEAGE (a74238da) |

No failure is an integration conflict: each one either fails the same way on its own source branch (or the shared
base of that lineage) or passes alone. The earlier wizard Verify failures (setup_wizard_direct_f/_j/_m) are gone
after S36f round 4.

Budget failures (4), each rerun alone on the head:
- codex:tests.test_health_monitor 600.2 s / 60: the S36f hang above (timeout), not a timing issue.
- codex:tests.test_orch_16_goal 76.6 s / 60 (2 fragments): alone 38.1 + 4.7 s, passes the budget -> load.
- codex:tests.test_s36b_goal_records 46.8 s / 30 (component): alone 26.7 + 0.3 s, passes the budget -> load.
- codex:tests.test_collector_exit 63.0 s / 60: alone 18.6 + 14.4 s, passes the budget -> load.
Other over-budget units are all inside their recorded debt ceilings: test_bridge 319.0 (ceiling 368.25),
test_project_driver 512.1 (613.02), test_setup_sh 217.9 (243.09), test_write_merge 178.8 (247.71),
test_trial_run_driver_bugs 91.0 (103.34), test_setup_straight_billing 78.4 (81.5), test_bytecode_takeover_native_active
77.4 (82.13), test_bytecode_takeover_native 67.9 (71.18), test_setup_straight_billing_signature 66.5 (68.2),
test_container_stop 62.9 (73.36). Slowest units: test_health_monitor 600.2, test_setup_straight_billing 78.4,
test_bytecode_takeover_native_active 77.4, test_setup_sh#3 72.9, test_orch_16_goal#0 68.3.
Note: the 1325.8 s elapsed is dominated by the S36f test_health_monitor hang (600 s unit timeout).
Timings saved to /private/tmp/p6int/timings.json (temporary; not committed).

## Fix step (2026-11-29, after the full run)

Fixes of the classified failures: FIXES.md (commits 8e94e9cd group A S38, f8216da3 group B S36f, 1bf0d743 group C
older bases). Two true conflicts left for a decision: CONFLICTS.md C4 (test_bridge#5 vs S38-2/S38-4) and C5
(test_git_plumbing vs the S32 runner's porcelain git). A new full run is the primary's step.

## Full run 2 (decision 669) on 4da82af9: 792.0 s, 5 failed units

test_bridge#5 and test_git_plumbing (decided assertion edits not applied: permission), test_runtime_release
(batch step), test_identifiers_parity (base), test_s37_r8b_close_after_update (load flake, green alone).
Details: FIXES.md "Full run 2".
