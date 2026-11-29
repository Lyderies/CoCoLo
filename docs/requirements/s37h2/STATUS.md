# S37h2 STATUS (pool proof gaps, N2)

Worktree `~/Code/temp/cocolo-s37h2`, branch `feat/s37h2-pool-proof`, base `8a0d213b`. Not merged, not installed.

| Requirement | Evidence | Result |
| --- | --- | --- |
| S37-POOL-1a | `test_S37_POOL_1a_a_cancel_ends_that_runs_group_and_no_other`: victim's group is read from the launch journal (child pid recorded per run handle), must equal the group the fake child reported; right after the cancel both other groups are alive | green guard on the unchanged product (the gap was only in the old test) |
| S37-POOL-1b | `test_S37_POOL_1b_{four,five,six}_submissions_three_complete`: children held by a gate file, then released; three dispatches exit 0 with outcome `result`, the rest `preparation_full`, no `dispatch_invalid_response` | green guard |
| S37-POOL-1c | `StubbornChildTests`: a child ignoring SIGTERM and SIGHUP, with one member in its group and one that left it (own session); an acknowledged cancel leaves none of them and the group is gone. Second test: the owned stop signal is made to fail (`PermissionError`), the executor's own kill still ends the group | green guard, see below |
| S37-N2-1 | `tests/test_s37h2_plain_input_errors.py` (4 tests) | red (no `reason`) -> green after the product change |

## S37-POOL-1c (round 2, decision 706; review HIGH)
Round 1 waited 2 s before cancelling and so hid a real gap. New test `..._a_cancel_before_tracking_adopts_a_new_session_member_still_ends_it`
(no wait, tracking slowed with bridge.TRACK_INTERVAL_SECONDS=30) was RED on 2e1d9543 (the new-session member survived) and is green
after the product change: `process_tree.freeze_run_tree` (SIGSTOP the group, then walk descendants by parent pid across sessions,
verified by each record, bounded rounds/3 s) and `kill_frozen` (SIGKILL each frozen pid still the same process, check gone), called from
`owned_execution._signal_owned_group` before and after the existing group SIGKILL. A failed signal still falls to the executor's kill.
Not guaranteed: a process already reparented away before the freeze (double-fork orphan): capacity stays `retained` (tree evidence /
run tag) and the cancel/status reply carries `cleanup_note` = "a process started by this run may still be running; CoCoLo keeps its
slot until it is gone" while the stop is requested and not confirmed (`client_runtime.run_control_client`). Full containment is the
settled M3 design (DESIGN-0.4.0-M3.md F6, tree check: Linux cgroup/PID namespace, macOS sandbox) for write children.

## N2
`ContractError(..., reason=, next_step=)`; cli.py prints them beside the unchanged `error`, `field`. Sites: unavailable input
(`_json_input`, `_bounded_json_input`), future retention time (`learning-expire`), invalid max age (`learning-run-cycle`
and the service-path copy). docs/troubleshooting.md updated. The test for the service-path max-age site (cli.py ~970) is not
reachable from a plain command line here; it uses the same constants.

## Rerun
`cd packages/codex-agents && TMPDIR=/tmp/claude-501/s37h2 COCOLO_SKIP_REAL_PODMAN=1 PYTHONPATH=../../scripts ~/Code/temp/cocolo-tfvenv/bin/python -B -m unittest tests.test_s37h2_pool_proof tests.test_s37h2_plain_input_errors`
