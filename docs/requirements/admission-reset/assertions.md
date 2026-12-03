# admission-reset assertions
No existing test assertion changed or removed.
Registry change (not an assertion): packages/codex-agents/tests/lifetime_caps.json entry `admission_metadata.py::reset_early`
(a time cap, USAGE_RECHECK_FAR_RESET_MS) removed: the far-reset rule is now applied by bisect bounds, not a comparison inside a
function of that name, so the guard found 0 limit checks. The rule is still covered by test_a_proven_early_reset_stays_cleared_as_the_old_reset_nears
and the far-boundary edge cases in test_admission_reset_index.
