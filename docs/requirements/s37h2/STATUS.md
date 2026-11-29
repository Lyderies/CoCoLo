# S37h2 STATUS (pool proof gaps, N2)

Worktree `~/Code/temp/cocolo-s37h2`, branch `feat/s37h2-pool-proof`, base `8a0d213b`. Not merged, not installed.

| Requirement | Evidence | Result |
| --- | --- | --- |
| S37-POOL-1a | `test_S37_POOL_1a_a_cancel_ends_that_runs_group_and_no_other`: victim's group is read from the launch journal (child pid recorded per run handle), must equal the group the fake child reported; right after the cancel both other groups are alive | green guard on the unchanged product (the gap was only in the old test) |
| S37-POOL-1b | `test_S37_POOL_1b_{four,five,six}_submissions_three_complete`: children held by a gate file, then released; three dispatches exit 0 with outcome `result`, the rest `preparation_full`, no `dispatch_invalid_response` | green guard |
| S37-POOL-1c | `StubbornChildTests`: a child ignoring SIGTERM and SIGHUP, with one member in its group and one that left it (own session); an acknowledged cancel leaves none of them and the group is gone. Second test: the owned stop signal is made to fail (`PermissionError`), the executor's own kill still ends the group | green guard, see below |
| S37-POOL-1d | `BusyLaneTests`: `ResultPersistenceLane.memory_hold` raises `history_writer_busy` for the first two `take_preparation` asks of every run; 4 submissions still give 3 running and 1 `preparation_full` (project_driver `_start_preparation` asks again instead of refusing) | red (clients end `dispatch_unavailable`, no 3 children) -> green; flake F6 in docs/p6-integration/FLAKES.md |
| S37-N2-1 | `tests/test_s37h2_plain_input_errors.py` (4 tests) | red (no `reason`) -> green after the product change |

## S37-POOL-1c (round 3, decision 711)
Round 2's freeze_run_tree / kill_frozen (a pid walk with SIGSTOP) was REMOVED: a pid walk on macOS cannot be race-free and could stop an
unrelated process; the kill path is back to 2e1d9543's. Kept: `cleanup_note` on the cancel/status reply ("a process started by this run may
still be running; CoCoLo keeps its slot until it is gone") while the stop is not confirmed, with its 2 unit tests. The immediate-cancel
guard now asserts the SAFE outcome (the run's group is gone, the reply never says cleanup_confirmed and carries the note, no slot is
released while the escaped member runs); the escaped test process is ended by its recorded pid in test cleanup. Full containment: M3
(DESIGN-0.4.0-M3.md F6).

## N2
`ContractError(..., reason=, next_step=)`; cli.py prints them beside the unchanged `error`, `field`. Sites: unavailable input
(`_json_input`, `_bounded_json_input`), future retention time (`learning-expire`), invalid max age (`learning-run-cycle`
and the service-path copy). docs/troubleshooting.md updated. The test for the service-path max-age site (cli.py ~970) is not
reachable from a plain command line here; it uses the same constants.

## Rerun
`cd packages/codex-agents && TMPDIR=/tmp/claude-501/s37h2 COCOLO_SKIP_REAL_PODMAN=1 PYTHONPATH=../../scripts ~/Code/temp/cocolo-tfvenv/bin/python -B -m unittest tests.test_s37h2_pool_proof tests.test_s37h2_plain_input_errors`
