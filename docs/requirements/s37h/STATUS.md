# S37h STATUS (per-project pool, S37-POOL-1)

Worktree `~/Code/temp/cocolo-s37h`, branch `feat/s37h-pool`, base `9451a734` (0.8.77). Not merged. No VERSION bump, no digest change.

## Result: ALREADY FIXED on 0.8.77 (item DONE, no product code changed)
- New real-process test `tests/test_s37h_project_pool.py` (4, 5 and 6 runs of one project dispatched together, fake provider,
  each dispatch its own process, each child its own process group) is GREEN on the unchanged base code, three runs in a row
  (about 21 s per module run): exactly 3 children launch, every other dispatch ends `preparation_full` (never
  `dispatch_invalid_response`), a cancel stops that child's process group only, every cancelled dispatch ends `cancelled`,
  no child process is left, cancelling a refused run answers `control_attempt_not_found`.
- The existing C8 test (`test_project_driver ... test_C8_three_children_of_one_project...`, 3 + a refused 4th, cancel each)
  was already green.
- Nothing red to fix: the 0.3.3 failure (cancel accepted, child kept running, empty reply at 4+) does not reproduce.

## Observation (NOT S37-POOL-1; no change made; for the primary/owner)
A cancelled run keeps its preparation slot for up to PUBLISHED_VIEW_SECONDS (120 s): project_driver.py `releasing` state
returns while `not run.result_admitted and clock - released_at < 120`. A cancelled run is never reported "recorded", so for
2 minutes after a cancel the project has one place fewer; a new dispatch in that window is refused plainly
(`preparation_full`, "dispatch a new run"). Measured: 1 cancel then 4 new runs -> 2 launch, 2 refused within 30 s.
A refused run is over and cannot be re-dispatched; a new run is needed. Plain and recoverable, not a hang or data loss.
Whether a cancelled run should free its place at once is a design decision (it would shorten the dispatching command's
view of the cancelled result).

## Registration
- Requirement `S37-POOL-1`: `docs/requirements/s37h.md`, `tests/requirements/s37h.json`, `scripts/test-requirements.json`
  regenerated twice, byte-identical.
- Module `codex:tests.test_s37h_project_pool` in scripts/test-layers.json (scenario), test-stages.json (integration),
  test-timings.json (21.03).
- `parallel_tests.py --module codex:tests.test_s37h_project_pool`: `"metadata_errors": []`, `"failed_units": []`. ruff: clean.
- Assertions changed: none.

## Rerun
`cd packages/codex-agents && TMPDIR=/tmp/claude-501/s37h COCOLO_SKIP_REAL_PODMAN=1 ~/Code/temp/cocolo-tfvenv/bin/python -B -m unittest tests.test_s37h_project_pool`

## Modules run natively on the unchanged base code (COCOLO_SKIP_REAL_PODMAN=1, short TMPDIR), 2026-11-29
- tests.test_s37h_project_pool: 3 tests OK, 21 s (three runs).
- tests.test_project_driver: 109 tests OK, 325 s (ran beside the next run, so slower than alone).
- tests.test_host_slots, test_host_slots_2, test_control_loop, test_bridge_liveness, test_dispatch_client_runtime,
  test_dispatch_delivery_cli, test_dispatch_preflight, test_dispatch_wait, test_cli_open_client_runtime,
  test_prepared_dispatch: 113 tests OK, 89 s (needs PYTHONPATH=<worktree>/scripts for `test_framework` when run with
  plain `-m unittest` of several modules; parallel_tests.py sets it).
