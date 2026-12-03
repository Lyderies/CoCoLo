# ml-powerloss: STATUS

Branch fix/ml-powerloss, base f44e3f1c (version/0.4.0, 0.8.80). Worktree ~/Code/temp/cocolo-ml-powerloss.

## Problem
tests.test_merge_library_machine (Hypothesis stateful model, random under plain unittest) failed intermittently with
`AssertionError: 'new' != 'owner' : a.txt` (seen on fcd60e5d and S28e). Random hunting after each fix found four more
falsifiers. Each was replayed deterministically and checked against f44e3f1c before any fix.

## Findings (cause proven by replay and trace, then fixed)
1. PRODUCT, ML-11/ML-14. Falsifier: one `land(checks=True, power_loss)` at the validation full flush of the project
   folder, before the staging folder flush and commit B. The documented disk model (a cross-folder rename is durable
   only when both parents are flushed) leaves the exchange torn: a.txt and staging e00000 are one inode with
   nlink 2 (both hold the new bytes). Recovery's `s.read` refuses nlink != 1 (unsafe_path), so the applying landing
   was never put back (row stays applying, needs_owner(io) every time). The report also called the lander's own bytes
   'owner' (oracle: 'new'). No owner edit was involved and no owner bytes were lost (the base is in the history).
   Fix: `_drop_torn_link` in `_reverse` removes only the staging name when it is the same inode as the target, with
   2 links and bytes+bits equal to the event's base or new (no content is deleted; it stays at the target), then
   the normal put-back runs. Recovery now ends `reverted` with the start tree.
2. ORACLE, ML-13. Falsifier: land(checks off) / land / undo (EIO -> undo reverted, landing 2 stays landed) / land /
   undo. The oracle expected a landed undo to restore the fixture's first tree; ML-13 means the tree that landing
   started from. Fix: the machine records each forward landing's start tree; `Fixture.operation_target` uses it for
   undo when set (default unchanged). See assertions.md.
3. PRODUCT, ML-5/ML-6/ML-12. Falsifier: land / undo (EIO, reverted) / land(EIO right after the staging mkdir). An
   I/O failure before commit A wrote an applying row with the raw batch events and put it back, which exchanged the
   batch base over a.txt. a.txt held landing 1's bytes, and landing 1 is still durably landed. Fix: such a row is
   written with `tree_untouched`, and `_reverse` does nothing for it, so its put-back record and the ML-12 pending
   behaviour stay.
4. PRODUCT, ML-19/ML-11. Falsifier: land(EIO at validation) / retry(EIO before the reverse exchange) / retry(EIO
   right after the exchange) / retry / land(power loss). The last retry found a.txt already at base and committed
   `reverted` without flushing the put-back that the previous retry had left volatile. A power loss then brought the
   new bytes back under a durable `reverted` row. Fix: `_reverse` marks every covered parent (target and staging)
   dirty, so the terminal commit flushes them.
5. PRODUCT, ML-14. If a pre-commit-A failure's own record write also fails, the report said needs_owner "record
   pending" although nothing was durable or blocking. It is now refused(io) and unrecorded.
6. PRODUCT, ML-4/ML-12. EIO right after the probe's no-replace rename left `history-probe-c`, and every later
   landing failed with io for good. `_probe` now removes c first, but only when it holds the probe's own bytes.

## Reproducibility
`TestMergeMachine.settings = settings(settings(), stateful_step_count=8, derandomize=True, database=None)`.
Example count is unchanged: max_examples still comes from the active profile (100 under default/ci; parallel_tests
already used the derandomized ci profile). All six findings are pinned as TestMergeMachineReplays tests, red on
f44e3f1c and green now.

## Evidence
See the commit message and the final report (test runs, seconds). The exploratory random hunt used
scratch-only `run_state_machine_as_test(MergeMachine, settings(derandomize=False, max_examples=100))` runs.

## Open for primary
- Findings 3-6 are outside the original brief (they surfaced while proving 1) and touch merge_library put-back/probe
  paths. Each has a red->green replay, but it deserves review.
