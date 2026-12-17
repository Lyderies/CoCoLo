# F2 assertion accounting

No existing assertions changed or removed (old -> new: unchanged).
Added GL-ID-4 test in `packages/codex-agents/tests/test_golive_identity_markers.py`:
`SkippedMarkerTests.test_settle_gone_note_write_failure_keeps_owner_step_in_status`.
It verifies owner guidance and refusal after ENOSPC on the real settlement-to-login
recovery path. It passes against unchanged production code: no product gap found.
The requirement's failing mutation test remains
`SkippedMarkerTests.test_skipped_marker_shows_owner_reconciliation_step` in the
same file. Exact failure and byte-exact source restoration are in STATUS.md.
No commits were made. The primary can commit the test/catalogue/docs delta;
there is no red implementation delta. The new test uses existing GL-ID-4 and
module registrations; catalogue regeneration adds exactly its new check.
