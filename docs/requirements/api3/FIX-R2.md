# API-3 fix round 2 (LAST; fresh fixer). Source: reviews/040-api3-r1-confirm-run-20261206-122148 (Codex + Claude: READY WITH CORRECTIONS).
R1 and R2 of round 1 were confirmed; A1-A4 not weakened. Fix exactly these:

M1 (MEDIUM) Platform gate vs soak/profile. validate_metadata allows the ci_proof_platform mark on any layer, but the aggregate gate is
skipped entirely when profile == 'soak' and does not filter checks by layer, unlike the existing missing-outcome gate (which does).
Result: a marked soak check absent from an ordinary CI run fails that run; during the soak profile the platform check is bypassed.
Fix: apply the platform gate to the checks that belong to the current profile (same layer/profile filter as the missing-outcome gate),
including soak; add regression tests for both profiles (red first).
M2 (MEDIUM, verify first) The aggregate gate reads a 'platform' key from run records, but only the hand-built test record sets it. Check
whether the REAL run records written by scripts/parallel_tests.py (and the CI requirements job's inputs) carry that key. If not, every
real CI requirements gate would fail API-3 (false red): make the real writer record the platform and add a test that drives the real
writer -> gate path (not a hand-built record). If it already does, prove it with such a test and say so.
LOW (do not fix; recorded): cleanup order runs remove_user last and as_user kills only the sudo process on timeout (a second-user python can
outlive it); performance checks handled differently by shard and gate; removal attempted and verified, not guaranteed on SIGKILL.
Follow BUILDER-RULES-0.4.0.md. Work only in ~/Code/temp/cocolo-api3 (test/api3-peer-uid). No assertion weakened (list in assertions.md).
metadata_errors []. ruff. Commit. Report <10 lines.
