# 108d assertion changes

## LL-7 / D1782 (primary, under owner decision 670: when a requirement changes, the test follows it)

- Test: `tests/test_linux_limits_check.py`
  `LL6CapOnTheContainersChildTests.test_LL_6_cap_on_both_or_a_lower_competing_limit_is_not_attributed`.
- Old: `both = {"C memory.max": llc.MEMORY_CAP_BYTES}` with the comment "the same cap on both: which one fired is not
  known", then `self.assert_fails("memory", leaf_memory_outcome(before=both, after=both))`: the same memory cap on C and K
  was `unknown` (LL-6).
- New: the line is moved out of this negative test (a comment points to the LL-7 tests). LL-7 changed the requirement:
  the same memory cap on C and its only child K is attributed when C holds no process of its own.
- Where it is covered: `LL7EqualCapOnTheContainerAndItsChildTests.test_LL_7_equal_memory_caps_on_the_container_and_its_only_child_are_attributed`
  (first assertion, `equal_memory_outcome()`). It uses the same layout as the old fixture (C and K at the cap, C with no
  process and only K as its child, K's own oom and oom_kill +1, usage on K at the cap) plus C's oom_kill counter, which
  LL-7 requires, and expects `enforced`. The equal-caps negatives (C with its own process or the init, a second child,
  no kill, unreadable counters) are in the same LL-7 class.
- Unchanged: every other line of the test, including the pids equal-caps line (`same = {"C pids.max": PIDS_CAP}` ->
  `unknown`; equal pids caps are not part of LL-7).
