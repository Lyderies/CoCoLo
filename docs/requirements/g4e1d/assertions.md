# E1d assertion changes

No existing assertion was weakened, removed or given a different expectation.
Assertion-bearing schedule callbacks now capture AssertionError and rethrow it;
the test thread checks the captured errors after transport/thread cleanup. This
adds an independent failure channel to the existing verify/record/wait assertions
(H-G4E1-4), which production exception handlers previously could swallow.
New tests assert persistence custody and partial-start cleanup per REQUIREMENTS.md.
