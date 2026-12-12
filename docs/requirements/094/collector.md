# Collector fixture cleanup in 0.8.94

`CollectorStaleReportTests` calls `LearningStoreTests.setUp()` directly on a
nested case. In 0.8.94 that setup calls `pin_helper_processes()`, which registers
restoration of the account location, environment, installed helper paths and
process-launch hooks on the nested case's `unittest` cleanup stack. The outer
case only called the nested `tearDown()`, which closes the ledger and removes
its temporary directory. The helper pins then leaked into subsequent tests in
the same interpreter. Runner checks could resolve owner state or launch their
CLI under the collector fixture's account, which lacked the expected owner
registry for those checks.

The outer case now registers the nested `doCleanups()` before calling its
`setUp()`, so the pins are restored even if setup fails. On successful setup,
cleanup stops any collector started by the test, closes the ledger and removes
its temporary directory, then unwinds the helper pins. The collector tests
retain their original assertions and the runner guards retain their checks.
