# 0886-small status
Done, committed (see git log). R0886-S2: scripts/check_identifiers.py email local part must start at a letter or digit
(red: 7 failures in EmailDiffMarkerTests -> green). R0886-P1-HOST: host_paths.redact_home/home_spellings, applied in
bridge.prepare_dispatch_result to result and report before validation/digest (red: 4 errors + 1 failure in
test_result_diagnostics.HomeRedactionTests -> green). R0886-P1-RUNNER: review_runner `call` saves every reply redacted
(red: test_review_runner.HomeRedactionRunnerTests -> green).
Environment note: tools/run-tests.sh sets TMPDIR under /tmp (a symlink on macOS), so CollectorPaths refuses the test state
("state path contains a symlink component") and 36 existing tests in test_review_runner + test_review_runner_provenance
error/fail with review_state_unavailable; the identical failure set occurs on the base 7ef0adf5 (not caused here).
HomeRedactionRunnerTests resolves its temp folders, so it (and the 4 inherited ReviewRunnerTests cases) run green.
Follow-up (not in scope): the macOS per-user temp form (/var/folders/...) of the dispatch workspace is not rewritten.
