# ml-powerloss: changed assertions (old -> new, with reason)

No existing assertion was removed or weakened. One oracle expectation was corrected; two replay tests were added.

## 1. Undo target in the shared oracle (tests/merge_library_support.py, Fixture.operation_target)

- Old: for `kind == 'undoing'` the expected end tree of a landed undo was always `f.before` (the fixture's first tree).
- New: it is the tree the undone forward landing started from (`f.undo_target`, recorded independently by the
  state machine before each `land` rule, never read from rows or reports); `f.before` when no target is set, so every
  non-machine test keeps the exact old expectation.
- Reason (ML-13, section 11.2: "undo restores bytes, mode, absence ... in order"; 10.1 point 15: undo holds X's
  events reversed): an undo restores the state before ITS landing. Proven by the falsifier
  land(checks=False) / land / undo(EIO at staging mkdir -> undo 3 reverted, landing 2 stays landed) / land / undo:
  landing 4 starts with a.txt already = new (three-way merge gives effective base = new), so undo 4 must leave a.txt
  = new. The old oracle demanded the base bytes, i.e. it would have required undo 4 to also undo landing 2, which is
  still durably `landed` (an owner-visible change made by a different landing). Fails on f44e3f1c with the old
  oracle; product unchanged for this case.

## 2. Added (no change to existing assertions)

All six regression tests are pinned in tests.test_merge_library_machine.TestMergeMachineReplays and each failed on f44e3f1c.

- tests.test_merge_library_machine.TestMergeMachineReplays.test_power_loss_between_the_two_parent_flushes_before_commit_b_is_put_back
  (ML-11, ML-14): exact replay of the Hypothesis falsifier; additionally asserts row 1 ends `reverted`, the tree
  equals the fixture start, and a.txt has one link.
- tests.test_merge_library_machine.TestMergeMachineReplays.test_undo_of_a_landing_made_on_a_changed_tree_restores_that_landings_start
  (ML-13): exact replay of the second falsifier.

- ...test_failure_before_commit_a_never_changes_the_tree (ML-5, ML-6, ML-12): third falsifier (product defect).
- ...test_put_back_done_by_an_earlier_failed_retry_is_flushed_before_reverted_is_committed (ML-19, ML-11): fourth
  falsifier (product defect).

- ...test_failed_record_for_an_untouched_tree_is_refused_not_pending (ML-12, ML-14, ML-17): fifth finding, direct reduction.
- ...test_probe_leftover_from_a_failed_probe_does_not_block_later_landings (ML-4, ML-12): sixth finding.
- Review round 1 (no existing assertion changed or removed; two added):
  ...test_failure_before_commit_a_after_stage_does_not_put_back_over_an_owner_edit (ML-6, ML-12): stage() then land()
  with EIO before commit A and a.txt already holding the new bytes; red on 22166ee0 (needs_owner, was expected reverted).
  ...test_untouched_record_committed_but_save_raised_is_resolved_as_a_noop (ML-6, ML-12, ML-14): recovery resolves a
  tree_untouched 'applying' row as a no-op.
- Docs only: `_drop_torn_link` docstring now says a deliberate owner hard link at the exact staging name with base or
  new bytes has that name removed (old: "an owner hard link stays refused").

## 3. Settings

- Old: `settings(settings(), stateful_step_count=8)` (random under plain unittest; derandomized only when the
  runner's `ci` profile was active).
- New: `settings(settings(), stateful_step_count=8, derandomize=True, database=None)`; max_examples still comes from
  the active profile (100 for default/ci, 20 dev, 1000 soak), so the example count is unchanged.
