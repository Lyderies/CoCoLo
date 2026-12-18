# API-3 fix round 1 (fresh fixer). Source: CoCoLo review reviews/040-api3-test-review-run-20261206-120535 (Codex worker + Claude verifier,
# both READY WITH CORRECTIONS). Keep the refusal assertions, the second-user control and the mutation evidence: they were judged sound.

R1 (MEDIUM, required) CI proof must not disappear into skips. Today every failed prerequisite (missing CI flag, missing account tools, sudo
failing or timing out) becomes skipTest, and API-3's entry in the requirements registry stays deferred with no checks, so nothing fails
when the Linux tests skip. Make the Linux integration job FAIL when either TwoUsersTests test is skipped or missing (inside that job,
unavailable prerequisites are failures), while macOS and local runs may still skip with a reason. Prefer the existing mechanism: give
API-3's requirement entry a real check that rejects only_skipped from the Linux job (and drop 'deferred'), or the CI stage/requirement gate
the repo already uses for Linux-only proofs; do not rely on the same env flag that enables the tests. Avoid functools.cache turning one
transient `sudo -n true` failure into a skip of both tests in the required job.
R2 (MEDIUM, required, small) Register the throwaway-user removal (addCleanup) BEFORE useradd; treat "user does not exist" (userdel exit 6)
as success; handle a useradd that timed out or partly ran; verify the user is gone. Disposable runner: keep it small.
Tests: show R1 red (a run where the Linux proof is skipped passes today) and green; show R2 with a partial-creation case. LOW (do not fix,
recorded): 'same user' docstring at the control test, the local kernel-read test only checks the runner's own socketpair.
Follow ~/Code/temp/orchestrator-child-liveness/BUILDER-RULES-0.4.0.md. Work only in ~/Code/temp/cocolo-api3 (test/api3-peer-uid). No assertion
weakened (list changes in docs/requirements/api3/assertions.md). Register any new requirement/test; metadata_errors []. ruff. Commit. Report <10 lines.
