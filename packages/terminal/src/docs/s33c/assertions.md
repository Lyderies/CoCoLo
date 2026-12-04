# Assertion audit

No baseline assertion or snapshot changed or was removed.
round2_test.go only adds five fixture-setup lines for real captured runs/health-capacity replies.
FakeCore gained report inputs and shallow reply copies, so seq_at encoding cannot mutate the oracle.
The initial newly authored core schema expectation used capacity.get; the final new expectation names health.get
under the same read scope. This preserves every original exact method-set assertion. See the package audit.
