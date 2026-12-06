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
    proven). Since the merge review corrections (C3, BATCH-0888-2) the restart's own stop is then withdrawn, never
    begun, and its command reports `service_stopped_for_update`, not `stopped` (see below).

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

## Corrections after the merge review (040-batch0888-merge-review-run-20261206-150124: READY WITH CORRECTIONS)
- C1 (MEDIUM), BATCH-0888-1: new module codex:tests.test_batch0888_stop_kinds_journal (`RealJournalStopKindsTests`, 7
  tests; layer component, stage integration, with a layer reason: its bounded thread joins are prohibited in the unit
  layer; the 8 tests of test_batch0888_stop_kinds unchanged, that module untouched). REAL `LaunchJournal` (its `_gate`, launch gate, commit window; the journal's monotonic
  clock moved by the test), the real `RunDriver` delegation and `busy`, the host's real `serve_once`, `work_held` and
  `service_stop_due`; only the frontend and the runtime's pool are stand-ins (held work = a job in the runtime's table).
  - (a) restart pending, then an idle-only update grant given and committed (no work): exactly one stop, the update's:
    nothing admitted, the restart withdrawn, the gate stays closed while the service leaves, and after the window a
    spawn goes ahead (the restart was never committed); the command's record says superseded.
  - (b) a spawn on another thread arriving while the serve loop holds the journal `_gate` in `commit_restart_stop`:
    expired window -> nothing committed, the spawn goes ahead; inside the window -> committed, the spawn is refused,
    and still refused past the window (closed for good).
  - (c) the serve pass's held-work recheck next to a pending restart: held work cancels the idle-only grant, leaves
    the restart pending and its gate closed, and the restart then begins in its window; an idle pass keeps both and
    the update wins.
  - RED: on the merge before the corrections (3d68f236 code) 2 failures + 4 errors (the superseded restart not
    withdrawn: `True is not false`; the command said `stopped`; no superseded record functions). On a deliberately
    broken act point that acts on the restart BEFORE the update decision: 3 failures (C1a and C1c-idle
    `'idle' != 'if_idle'`: the restart was committed, so a spawn stayed refused past the window; C3 `stopped`). On a
    journal whose commit ignores its window: 1 failure (C1b expired: `a restart stop was begun past its window`).
    GREEN on the corrected merge: 7/7 + the 8 unit tests.
- Tests: named-module run (parallel_tests --jobs 3, COCOLO_SKIP_REAL_PODMAN=1, short TMPDIR, clean env; 98 s, 20
  units, 224 tests): codex test_unfreeze_restart, _refusals, _live, _trust, test_upd0888_handover_stop,
  test_dupd1_idle_handover, test_dupd1_service_launch, test_runtime_release, test_refusal_steps,
  test_b2_service_outcome_paths, test_health_holds; root test_generate_test_metadata,
  test_e2e_dupd1_upgrade_journey (42 s), _busy (53 s): all passed; the only failure was the C1 tests while they
  were still in the unit module (`prohibited block on thread join`), hence the new module. Rerun after the move
  (9 s): both batch0888 modules, root test_generate_test_metadata, test_test_framework_integration: failed_units [],
  metadata_errors [], requirement_failures []; BATCH-0888-1 and -2 demonstrated. ruff check . clean.
- C2 (LOW): CHANGELOG now says the restart's stop is acted on only if no update stop is due (the update wins).
- C3 (LOW), BATCH-0888-2:
  - `stopping_for_update` docstring: no longer "a read only"; it ACTS on the restart's stop (commit or withdraw) and
    must be called only from `service_stop_due`, after the update decision.
  - When the update's stop wins, `service_stop_due` withdraws the accepted restart (never begun) and, before the host
    lock is released, the service writes `restart-superseded.json` (owner-only, atomic, the request's proof digest and
    deadline) in its runtime folder beside `host.lock` (`service_restart.note_superseded`). The command reads it when
    it sees the lock released (or at its wait deadline: the update's new service may hold the lock again), only for
    exactly its own request, removes it, and reports refused `service_stopped_for_update` (new reason, its own
    refusal step, troubleshooting text). Its own committed stop is still `stopped`, whatever earlier record is left.
  - The inherited flag race (verifier LOW, from UNFREEZE): `_restart_stop_requested` was set on the writer thread
    without `_stop_gate` and cleared on the owner thread, so a new request's flag could be cleared by the pass
    withdrawing an expired one (fails safe: `service_stop_incomplete`). The flag (and now the request it is for) is
    set under `_stop_gate`; the owner thread checks, commits/withdraws and clears it under the same gate, so the
    sequence can no longer drop a new request. Not separately tested (a thread interleaving); noted here.
- Runtime: service_host.py, service_restart.py, refusal_steps.py changed -> 0.8.88 digest 72abe157... -> 80dbf92c...
  (never installed). Requirement BATCH-0888-2 added; scripts/test-requirements.json regenerated twice, byte-identical.
- No existing assertion changed or removed.

## Affected-run failures on d772b44b (848 units, 2 failed) - fixed
- F1 test_lifetime_cap_guard (guard unchanged; registry tests/lifetime_caps.json only), each site checked in code:
  - launch_journal.py::_write -> ::_write_locked: the MAX_ENTRY_BYTES check moved with the body into `_write_locked`
    (`_write` only takes `_gate`); same entry and test (test_launch_journal_file_marker_and_rotation_cross_byte_limits
    calls `journal._write`, which reaches the check).
  - launch_journal.py::_restart_snapshot (new, count, 1): proof digest refuses > MAX_ENTRIES entry files;
    test_UNF_2c_more_entries_than_the_bound_are_never_read_and_never_proven (existing).
  - takeover_journal.py::validate 7 -> 8: UPD-0888-11 `lost_consent` in 1..MAX_INTEGER; new
    test_reaudited_takeover_validator_bounds_the_owner_loss_consent_to_its_integer_width (the entry keeps its test).
  - service_restart.py::_held_runs (new, count, 2: SQL LIMIT MAX_HELD_RUNS+1 and the refusal), ::_read_record (new,
    count, 2: MAX_RECORD_BYTES, MAX_RECORDED_USES), ::_superseded (new, bytes, 1: MAX_SUPERSEDED_BYTES): new past-limit
    tests in test_s15_owner_caps (held runs refuse past the cap read-only and a release admits again; record refused
    past bytes/uses and a trusted use starts a new record; superseded file ignored past its bytes, not consumed).
    Each new test shown red on a broken variant (cap line disabled) and green on the code.
  - service_restart.py::_checked_use, ::_checked_refusals (validation: shape bounds; the refusal tally saturates via
    min(), never refuses), takeover_owner.py::_stop_service (precondition: version >= FIRST_IDLE_ONLY_STOP_VERSION,
    not a count).
- F2 test_admission_capture_bytes U2_1: provider variant pinned exactly (assertions.md).
- scripts/test-requirements.json regenerated twice, byte-identical (3 new S15-O0C-BINDINGS checks).
