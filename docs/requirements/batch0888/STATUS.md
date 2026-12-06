# Batch 0.8.88 merge: status

Branch batch/0888 (~/Code/temp/cocolo-0888b) = batch/0887 10e556ca + test/api3-peer-uid (D1127) + feat/0889-self-unfreeze
(D1133) + fix/0888-update-bytecode (head 276967be, D1125 + D1135), merged per MERGE-BRIEF.md (code-writing builder,
NATIVE-LAUNCHES.md). feat/s47c-clients is NOT merged (its live checks are still running).

## service_host.py (the one code conflict): how the two stop kinds were combined
- Both sides changed the service's stop path. UNFREEZE made `stopping_for_update()` the serve loop's act point for the
  restart stop (`_restart_stop_requested` -> `driver.commit_restart_stop()` inside the launch gate's window, else
  withdrawn). UPD-0888-13 made `stopping_for_update()` a read only and moved the serve loop (project_service
  `finished`) to `update_stop_due()`, which decides a waiting idle-only grant under `_stop_gate`. Taking either side
  alone breaks the other: with UPD's serve loop the restart's accepted stop is never begun (its gate closes, its window
  runs out, the command reports `service_stop_incomplete`); with UNFREEZE's the idle-only grant is acted on undecided.
- Merged: `stopping_for_update()` = UNFREEZE body (any update state -> True, a read; else the restart window branch)
  with UPD's read meaning documented. `update_stop_due()` unchanged in behaviour (body moved to
  `_update_stop_due_locked()`). New `service_stop_due()` is the serve loop's one act point (project_service `finished`
  calls it): under `_stop_gate` it decides the update stop first (exactly `update_stop_due`), and only when no update
  stop is due does it act on the restart through `stopping_for_update()` (its own window).
- Why the two stop kinds stay safe:
  - Each keeps its own checks: the update's idle-only grant still needs no work seen at grant time, is cancelled by held
    work at the act point, by any admission and by a failed pass; once committed nothing is admitted; lose_running is
    acted on as granted. The restart still needs the journal's digest match and deadline to close its launch gate and
    begins only inside `RESTART_COMMIT_SECONDS`, else it is withdrawn and the gate reopens.
  - Neither request decides the other: a restart request is an owner request that admits no work, so it neither
    cancels nor commits a waiting update grant; an update grant neither opens nor closes the launch gate. A pending
    restart never makes the idle-only grant easier (still refused `history_orchestration_pending` while work was seen).
  - The gate is held across both decisions, so no idle-only grant (which takes the same gate) can arrive between the
    update decision and the restart read and then be acted on undecided. Lock order is always `_stop_gate` -> the
    journal's `_gate` (`commit_restart_stop`); nothing takes them the other way.
  - When both are pending: held work (the stuck runs a restart is for) cancels the update grant and the restart begins
    inside its window; an idle service commits the update stop (the restart's precondition, no child, was already
    proven; the service leaves either way and the restart command sees the host lock released -> `stopped`).

## New test (BATCH-0888-1, tests/requirements/batch0888.json)
codex:tests.test_batch0888_stop_kinds (unit layer/stage, 8 tests, host built without sockets, journal stand-in):
- RED on the UPD-side service_host (fix/0888 alone): 8/8 errors (no `service_stop_due`; restart op unhandled -> None).
- RED on the UNFREEZE-side service_host (HEAD before the merge): 6 errors + 2 failures (`'if_idle' != True`: the
  restart request path never knew the idle-only grant; "HistoryError not raised": no idle-only refusal).
- RED on a naive combination (`update_stop_due() or stopping_for_update()` without holding the gate): 1 failure, the
  gate test (`[(False, False)]`: the restart was acted on with the stop gate open).
- GREEN on the merge: 8/8.

## Registry, version, catalogues
- test-layers/test-stages/test-timings: union of both sides + the new module. test-requirements.json: union, then
  regenerated twice (byte-identical), 1199 requirements.
- VERSION 0.8.88 (from fix/0888). runtime-releases.json "0.8.88": 37d7f38b... -> 72abe157... (the merged runtime:
  service_host.py, project_service.py and UNFREEZE's runtime files; 0.8.88 never installed or published; 0.8.87
  unchanged). Claude previous-releases.json 0.8.87 record from fix/0888 unchanged. CHANGELOG 0.8.88 gains the
  UNFREEZE and merge bullets.
- No existing assertion changed or removed by the merge.

## Tests
Named-module run (scripts/parallel_tests.py --jobs 4, COCOLO_SKIP_REAL_PODMAN=1, short TMPDIR, clean env; 102 s
elapsed, 124 s wall, 25 units, 308 tests): codex test_batch0888_stop_kinds, test_unfreeze_restart, _refusals, _live,
_trust, test_upd0888_handover_stop, test_upd0888_older_install_bytecode, test_b4t_takeover, _owner, _store,
test_dupd1_idle_handover, test_dupd1_service_launch, test_core_api_peer_uid, test_runtime_release; root
test_generate_test_metadata, test_e2e_dupd1_upgrade_journey (47 s), test_e2e_dupd1_upgrade_journey_busy (58 s).
failed_units [], metadata_errors [], requirement_failures []; every UNF-*, UPD-0888-* and BATCH-0888-1 demonstrated.
API-3 only_skipped (test_core_api_peer_uid needs a throwaway second user; skips with its reason off Linux CI, as
accepted in D1127). Report-only budget: test_upd0888_older_install_bytecode 80 s > 60 s (3 fragments; known from
fix/0888). ruff check . clean.
Not run here (for the primary): `parallel_tests.py --affected 10e556ca` (service_host/project_service are imported
almost everywhere: near-full run) and test_reply_shape_live (778 s; no reply shape changed by the merge).
