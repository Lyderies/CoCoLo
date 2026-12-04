# Assertion changes (audit A4-R)

No existing assertion was weakened or removed. Two existing tests were strengthened as A4R-9 requires (old -> new):

1. tests/test_s32_round2.py `test_compact_keeps_audit_bytes_inode_and_id_history` (E1)
   - old: read one audit row, patched `runner_intake.READ_MAX = 1` (which never sets `full`), called `ledger.compact()`
     without checking its result; asserted bytes, inode and `_scan_max_id('C') == 77`.
   - new: two requested commands (ids cmd-a, cmd-b, so the `C-` scan stays 77) are performed through real intake with
     `IDS_MAX = 2` (`ledger.full` asserted True),
     acknowledgements published (`pending = []`), then `assertTrue(ledger.compact())`, generation + 1, and both ids still
     `seen` (replay history). The three old assertions are kept unchanged.
   - reason: the old arrangement passed whether or not compaction ran (audit A4a E1).
2. tests/test_s32_runner_git.py `test_a_filter_defined_after_every_check_still_never_runs` (git race)
   - old: patched `runner_proc._drivers_off` with `create=True` (that function does not exist, so the race never fired)
     and wrote the late definition once before reading; asserted `[] == self.ran()`.
   - new: patches `runner_proc.run` (exists; every runner git call goes through it) to write the late definition right
     before each git call; asserts the injection fired (`injected` non-empty) and keeps `[] == self.ran()`.
   - reason: the old test repeated the include-file test (audit A4a verifier, LOW).

Test support (not an assertion): tests/support.py registers the marker module `cocolo_test_seams` with
`RUNNER_CHILD_ENV_PREFIXES = ("FAKE_",)`. Runner provider children now get an allowlisted environment (A4R-1); the
scripted fakes in fixtures/s32 read FAKE_* variables, which reach them only through this seam (the product accepts no
other prefix from it; test_the_test_seam_adds_only_fake_variables proves COCOLO_/SSH_ are still refused).

E2 (retry cap): the existing `test_false_handoff_backoff_is_bounded_and_evaluates_every_retry` is unchanged (its
wrapper-made `cap_checks` assertion stays); the real cap is proved by the new
`test_audit_a4r_runner.HandoffRetryCap.test_a_retried_handoff_never_launches_past_a_real_hourly_cap`.

## Fix round 1 (review a4rr1-a1 + verifier, branch fix/a4r-r1)

No existing assertion was weakened or removed. Changed or added in existing tests (old -> new):

3. tests/test_s32_round2.py `test_report_projection_takes_shared_state_lock`
   - old: `lock.assert_called_once_with(r.core.dir)` (the unanchored lock call the review found: MED, publish_reports).
   - new: `lock.assert_called_once_with(r.core.dir, r.project)`: the same records lock, once, now reached from the
     project without following a link. Intent (the shared state lock is taken) unchanged; it now also pins the anchor.
4. tests/test_audit_a4r_runner.py `HandoffRetryCap.test_a_retried_handoff_never_launches_past_a_real_hourly_cap` (E2)
   - added `assertEqual('hourly_limit', r.block_reason)` (verifier LOW: another gate could have held the launch).
     All earlier assertions unchanged.
5. Traceability only (no assertion change): `@requirements('A4R-9')` added to test_s32_round2
   `test_compact_keeps_audit_bytes_inode_and_id_history` (E1) and test_s32_runner_git
   `test_a_filter_defined_after_every_check_still_never_runs` (git race), as the verifier asked.
