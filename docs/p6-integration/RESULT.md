# P6 run-ahead integration: result

Worktree ~/Code/temp/cocolo-p6int, branch int/p6-runahead, started at feat/s36e-goal-runner f5b61c5c.
NOT a release and NOT merged into version/0.4.0 (the phase gate stays closed). No push, no install, no VERSION bump,
no digest refresh. feat/s35-health-spiral is NOT merged (waiting on the owner).

Status 2026-11-29: ALL 12 MERGES DONE (S33e last, by decision 664). FULL RUN NOT STARTED: on hold until the
primary says nothing else is running (owner rule: a full run never overlaps another test unit; S38 was running).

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

## Full run (PENDING, waiting for the primary's go)

Command, in ~/Code/temp/cocolo-p6int:

    mkdir -p /private/tmp/p6int && TMPDIR=/private/tmp/p6int ~/Code/temp/cocolo-tfvenv/bin/python -B \
      scripts/parallel_tests.py --base 9451a734 --save-timings /private/tmp/p6int/timings.json

Expected known failure: root/runtime release test (test_runtime_release): the runtime file set changed without a
VERSION bump (batch step), not to be fixed here.
