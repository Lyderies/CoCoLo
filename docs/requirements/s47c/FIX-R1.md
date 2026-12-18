# S47c fix round 1 (fresh fixer). Source: reviews/040-s47c-build-review-run-20261206-134002 (Codex + Claude: READY WITH CORRECTIONS, no HIGH).
M1 Bind gate evidence to the REQUIRED candidate: a gate record whose version, sha256 or launch digest does not match the candidate being
   admitted must be refused (today matching-but-wrong values are accepted: test_s47c_clients :35-42, :80-87). Red-first tests for each
   mismatch (version, sha256, launch digest, stale record).
M2 Record the resolved executable path per G1 in the gate record and check it.
L1 Raw outputs: keep only scrubbed summaries in docs (G3); delete raw outputs. The private CLI installs may stay in the ignored build
   folder ONLY until the live checks run (they are needed then); say so in STATUS.md.
L2 Release notes: add the baseline / earlier checked builds with sha256 (0.164.0 live, 0.169.0 compared, 2.1.323 init frame).
L3 Demonstrate (test) the note that a missing additional_directories is still accepted, or drop the note.
L4 The launch digest covers one representative launch from an empty base environment: state exactly what it covers in EVIDENCE.md and show
   the binding test going red when the launch changes.
L5 Release notes: state the Codex publication condition (0.169.0 live check passed, else both pins <0.164.1) and that the pre-release live
   recheck is pending the owner's sign-in step (not presented as running).
Rules: BUILDER-RULES; only ~/Code/temp/cocolo-s47c (feat/s47c-clients, head 633f40e5); no version bump; no assertion weakened; register
tests; ruff; commit; STATUS.md; report <10 lines.
