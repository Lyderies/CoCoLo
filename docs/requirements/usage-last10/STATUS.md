# Remaining subscription allowance — bounded source preparation
Owner decision1356 renews use of the last10%; latest steering asks for maximum useful preparation and durable handoff. Existing independent CoCoLo design accepted the minimal two-value source change: shared exhaustion cutoff100; allow explicit spiral stop100 while retaining default90. Adaptive reserve design remains0.5.0. No installed settings, runtime, run count, spend, attestation or publication gate changes.

Acceptance: both providers below100 reach ordinary admission and launch when otherwise eligible;100 and real provider refusals still stop. Existing caps, billing/spend and unknown/sealed usage protections remain. Explicit stop100 loads with other settings preserved; defaults and older explicit stops remain. Regression fixtures move actual-exhaustion examples to100 without removing refusal/no-spawn assertions. Complete old/new list: assertions.md.

Primary code-writing exception logged in control NATIVE-LAUNCHES. New tests committed red before production change:3 methods,17 intended failing subcases. Earlier development run also exposed an invalid legacy fixture; corrected to the real note_usage path before the committed red witness. No production edit for that fixture correction.

Native results through required run-tests wrapper:179 focused tests PASS24.694s;80 routing/open/launch/catalogue/audit tests PASS12.302s;72 root metadata/framework/workflow checks PASS8.941s. Together331 executed tests across these named runs, not a full-suite claim. Whole-tree ruff and diff check pass. Catalogue generated twice byte-identically. Raw native logs remain in private control evidence, not this product branch.

Affected run completed:849 units,10593 reported tests,1502.6s,exit1,metadata_errors empty. Seven units failed:three old exhaustion fixtures (bridge probes,pure usage recheck,service usage recheck),three immutable version/digest checks pending normal package versioning,and one temporary-root assertion. Corrected only the three exhaustion fixtures;44 tests PASS51.314s across the full relevant bridge class and both recheck modules. Regenerated catalogue twice identically;8 metadata tests pass within a20-test run whose only failure is the temporary-root assertion. The same exact assertion also fails on the unchanged isolated base (12 tests,1failure1.449s versus candidate20tests,1failure9.342s including metadata). No assertions or source changed for that baseline failure.

The heavy runner also reported and stopped one session-core leftover process; all19 tests in that unit passed, but cleanup is not accepted as clean. Explicit PID checks after termination found neither the wrapper/runner nor the reported process alive; heavy hold released. This cleanup finding still needs independent disposition/reproduction [2026-12-12: SUPERSEDED by the review round 1 and 2 dispositions below and the comparison in the control decision packet]. The full run remains FAILED [2026-12-12: superseded by the package 0.8.90 affected run, 851 units 0 failed]; later named passes are not a substitute whole-run result. CI-only and real-Podman omissions remain. Local timing budgets are report-only.

Independent implementation review pending; packet includes terminal evidence and these limitations. Normal immutable version/digest packaging, unresolved cleanup disposition and exact packaged-candidate testing remain gates [2026-12-12: packaging done in package 0.8.90 (not installed anywhere); packaged-candidate affected run green; cleanup disposition below]. No acceptance, merge, publish or install. After compatible protected installation, the owner must explicitly configure usage_stop_percent100; current default90 remains. Do not edit installed files or manually update integrity checks. Next sources: control reviews/040-usage-last10-build (prepared after native evidence); complete existing design in reviews/040-usage-reserve-design-run-20261209-102838.

Review round 1 (2026-12-12): Codex worker and Claude verifier both ready-with-corrections; the two-value source change
is accepted by both. Corrections: (1) RT-RX-2 / RT-RX-8 statements updated to the 100% boundary (assertions.md);
(2) session-core cleanup finding: the heavy runner's "TEST PROCESS LEAK unit=464 (root:test_session_core); stopped"
also appears in the S45e-only affected run (fix/s45e-goal-links, which does not touch usage code) and in the package
0.8.90 run, so it is not caused by this change; its 19 tests pass and the runner stops the process. It is a
pre-existing test-cleanup item, recorded for the test clean-up phase, not a 0.8.90 blocker.

Review round 2 (2026-12-12, control reviews/040-usage-last10-r2-run-*): worker and verifier ready-with-corrections, nothing
HIGH or MEDIUM. Both fix rounds used; acceptance corrections: RT-RX-2 says "at or above 100%" and its Keeps/changes clause
names the threshold change (admission_metadata.py:34, 90 -> 100, decision 1356); the older gate lines above are marked
superseded. The cleanup comparison evidence (S45e-only branch run, no usage files changed, same leak) goes to the
independent decision packet.

Independent decision (control reviews/040-usage-last10-decision-run-20261212-021435): Codex ACCEPT; Claude ready-with-corrections,
one LOW (the RT-RX-2 Keeps/changes clause read as a broken sentence with stale line numbers): rewritten by symbol name
(CODEX_CONSTRAINED_PERCENT kept at 75, CODEX_EXHAUSTED_PERCENT 90 -> 100). ACCEPTED for package 0.8.90.
