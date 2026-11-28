# Assertion audit

No assertion, fixture expectation or test source from the baseline changed.
One newly authored assertion was retargeted during API design:
schema.methods[capacity.get].scope == read -> schema.methods[health.get].scope == read.
Reason: expose the missing read through health.get {include_capacity:true}, preserving the baseline's exact
method-set assertion. New test invocations use that extension; every other new assertion/expected value is intact.
The initial red records the absent project binding. No primary permission exception is required.

Round 3: all 11 existing S33c test/helper method bodies match f5320fce by AST comparison.
Only imports and three regression tests were added to that module. The 41 existing core API assertions
run unchanged through check_inprocess.py; no existing assertion, fixture expectation or snapshot changed.

## Primary correction (decision 596)

- test_waiter_with_short_deadline_gets_previous_capacity (round 3's own new test): OLD `assertLess(time.monotonic(), deadline)` NEW
  `assertLess(time.monotonic(), deadline + .5)`. The waiter is designed to wait until its deadline and then return the previous value, so it returns AT the
  deadline; the old check raced by microseconds under the parallel runner (failed by 23 us). The requirement is "a waiter is never held for the refresh" (the fake
  refresh holds 2 s), which the new bound still proves.
