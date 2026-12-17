# Fix round 1 — existing assertion change

Authority: accepted fix brief, item 2: “a newly constructed contained writer skipped
the former post-factory check before successor reservation: re-verify authority
before the reservation.” Builder rule D1849 permits assertion updates following
an accepted requirement, with the exact old -> new recorded here and in the report.

- File: packages/codex-agents/tests/test_golive_routing.py.
- Test: RunnerScrubberIntegrationTests.test_registered_runner_busy_before_capacity_releases_project_lock.
- Old: `owner.assert_called_once()`.
- New: `self.assertEqual([mock.call(), mock.call()], owner.call_args_list)`.
- Reason: require exactly the pre-factory and post-factory/pre-reservation checks,
  even when writer reservation then refuses as busy. This strengthens the expected
  authorization sequence; all busy/capacity/lock-release assertions are unchanged.
- Evidence: the required F6 run failed on “Called 2 times” before this assertion
  correction; final owner/routing run passes all 82 tests. The added F6 writer test
  independently fails red because unauthorized reservation was attempted on
  494f08570, then passes with the restored post-factory check.

No other existing assertion was changed, removed, or weakened. Added assertions
and each baseline failure are enumerated in STATUS.md under Red -> green proof.
