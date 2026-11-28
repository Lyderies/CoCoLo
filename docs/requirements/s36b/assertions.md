# Assertions

No existing assertion was changed, removed or questioned. The three G0 tests
assigned to S36b retain their bodies; only their expectedFailure decorators were
replaced with GL requirement decorators. Their three pending registry rows were
removed after the unwrapped tests passed. G0 assertion fingerprints were also
checked against the base independently before handoff.

The new record-only module supplies direct G1 import/export and cap/archive tests
without changing the engine-dependent G0 tests assigned to later parts.

`test_runtime_release.test_current_runtime_is_recorded_for_the_current_version`
is the known pre-existing S32/S34 batch digest failure. No assertion or runtime
release pin is changed to bypass it; see records.md for the primary gate action.
