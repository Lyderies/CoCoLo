# S34 assertions changed

None. No existing assertion was changed or removed. Only additions: `tests.test_s34_priority_drift` (26 tests), three entries in
`packages/codex-agents/tests/lifetime_caps.json` for the new module, registrations in scripts/test-layers.json, test-stages.json,
test-timings.json, the regenerated scripts/test-requirements.json (S34-1..S34-8) and `health_spiral_drift.py` in `RUNTIME_FILES`.

Pre-existing, not caused by S34: `tests.test_runtime_release.test_current_runtime_is_recorded_for_the_current_version` already fails
at the base a74238da (the S32 runner modules changed the collector runtime digest without a VERSION bump; S32 left VERSION and the
digest unchanged). Adding the S34 file to the list changes the digest again; the primary bumps VERSION and records the digest at the batch.

## Round 2 (Codex review reviews/040-s34-build/RESULT-codex-review.md)

Two existing assertions in `tests.test_s34_priority_drift.DriftWiringTests.test_it_is_a_registered_health_check_with_closed_findings`
changed, because the LOW fix makes the check name per project (a project-scoped check is `priority_drift_<32 hex>`):
- `assertEqual('priority_drift', check.name)` -> `assertEqual('priority_drift_' + '0' * 32, check.name)`
- `assertEqual('priority_drift', finding.check)` -> `assertEqual('priority_drift_' + '0' * 32, finding.check)`
- `drift.register(monitor, self.dir)` expecting ValueError (registered once) -> `drift.register(monitor, self.dir, project_id=PROJECT)`
  (the same project twice).
Reason: one monitor must hold one registration per project. Nothing else changed; no assertion was removed. The row-cap entry in
lifetime_caps.json now cites `test_a_valid_row_over_the_row_cap_is_refused_and_one_at_the_cap_is_read`.
