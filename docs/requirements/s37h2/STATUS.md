# S37h2 STATUS (pool proof gaps, N2)

Worktree `~/Code/temp/cocolo-s37h2`, branch `feat/s37h2-pool-proof`, base `8a0d213b`. Not merged, not installed.

| Requirement | Evidence | Result |
| --- | --- | --- |
| S37-POOL-1a | `test_S37_POOL_1a_a_cancel_ends_that_runs_group_and_no_other`: victim's group is read from the launch journal (child pid recorded per run handle), must equal the group the fake child reported; right after the cancel both other groups are alive | green guard on the unchanged product (the gap was only in the old test) |
| S37-POOL-1b | `test_S37_POOL_1b_{four,five,six}_submissions_three_complete`: children held by a gate file, then released; three dispatches exit 0 with outcome `result`, the rest `preparation_full`, no `dispatch_invalid_response` | green guard |
| S37-POOL-1c | `StubbornChildTests`: a child ignoring SIGTERM and SIGHUP, with one member in its group and one that left it (own session); an acknowledged cancel leaves none of them and the group is gone. Second test: the owned stop signal is made to fail (`PermissionError`), the executor's own kill still ends the group | green guard, see below |
| S37-N2-1 | `tests/test_s37h2_plain_input_errors.py` (4 tests) | red (no `reason`) -> green after the product change |

## S37-POOL-1c finding (no product fix needed)
owned_execution sends SIGKILL (not TERM) to the group, so a child ignoring TERM cannot survive it; the failure is caught
(owned_execution.py `_signal_owned_group`) but bridge.py `_kill_child` kills the tracked tree and the group again before the
reap, so a failed owned signal is followed by the executor's kill (tested). A member that leaves the group before the
service's tracking (0.25 s poll) has seen it is NOT killed: documented process_tree limit; the run's cleanup is then
unconfirmed and capacity stays `retained` (never released). First run of the test without the 2 s tracking wait showed it.

## N2
`ContractError(..., reason=, next_step=)`; cli.py prints them beside the unchanged `error`, `field`. Sites: unavailable input
(`_json_input`, `_bounded_json_input`), future retention time (`learning-expire`), invalid max age (`learning-run-cycle`
and the service-path copy). docs/troubleshooting.md updated. The test for the service-path max-age site (cli.py ~970) is not
reachable from a plain command line here; it uses the same constants.

## Rerun
`cd packages/codex-agents && TMPDIR=/tmp/claude-501/s37h2 COCOLO_SKIP_REAL_PODMAN=1 PYTHONPATH=../../scripts ~/Code/temp/cocolo-tfvenv/bin/python -B -m unittest tests.test_s37h2_pool_proof tests.test_s37h2_plain_input_errors`
