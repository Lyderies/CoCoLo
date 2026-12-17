# E1d assertion changes

No existing assertion was weakened, removed or given a different expectation.
Assertion-bearing schedule callbacks now capture AssertionError and rethrow it;
the test thread checks the captured errors after transport/thread cleanup. This
adds an independent failure channel to the existing verify/record/wait assertions
(H-G4E1-4), which production exception handlers previously could swallow.
New tests assert persistence custody and partial-start cleanup per REQUIREMENTS.md.

## Fix round 1

No expectation was weakened or removed; no runtime inventory pin required a
change. Five transport fixture constructors without a recorder -> the same
constructors with an explicit fake recorder, required by H-G4E1-2's callable
recorder invariant. A separate test now asserts missing/noncallable construction
refuses before side effects.

Double-failure schedules: timed join only -> timed join plus worker/helper
termination assertions. Stop retry: stop=False only -> explicit retry-entry and
retry-exit events, joined termination, and exactly three attempts before recorder
restoration (review finding 4). Existing row, custody and cleanup assertions stay.
Five new checks reuse U21C2-R3; the catalogue adds their five links.
