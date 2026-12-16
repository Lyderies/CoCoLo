# 110T status

Branch test/110-t, worktree q14, base af4adf031 (0.8.110). Test-only: no product code, no digest change. Brief: control project
reviews/040-110-analysis/brief-110t.md.

## Plan
- T110-1: new module packages/codex-agents/tests/test_review_step_stop_process.py (scenario/integration; starts processes)
- T110-2: new test in packages/codex-agents/tests/test_review_step_limits.py
- T110-3: tests/test_e2e_review_limits.py case (c) (wrapper delay marker)

## Done
(see below, updated as work proceeds)

- T110-1: test_review_step_stop_process (real child + grandchild, limit via OPEN_STEP_SECONDS through step_limits, Claude and Codex path). Fails when project_cli's timeout is raised (+20 s) and when group/descendant kill is disabled in runner_proc (mutations reverted).
- T110-2: test_operational_checks_limit_is_derived_from_the_manifest_path_the_product_reads. Fails when the manifest file name in review_runner is changed (mutation reverted).
- T110-3: e2e case (c) wrapper writes claude-delay-hits; worker stage must show >= 1 delayed check and take > 25+9 s. First run failed for verify (0 delayed checks), so verify keeps only the old bound.
- Runs: codex review_step_limits + stop_process + verdict_required + lifetime_cap_guard + golive_activation 47 ok (18 s); root test_generate_test_metadata + test_s1_launch_metadata 9 ok; e2e cases a and c ok (182 s); parallel_tests --module for the 3 modules: metadata_errors []; ruff clean. Catalogue regenerated twice, identical.
- Fix round 1: T110-3 reworded to the worker stage; the wrapper now logs seconds actually slept after the sleep and the test requires each >= delay-1 (mutation hit-logged-but-sleep-skipped: old assertion passed, new fails with [0, 0]); T110-1 waits (5 s poll) for the pid marker, and a cleanup kills only the recorded pids if they survive. H-T110-1 stays open.

## Outgoing hand-offs
- H-T110-1 (primary, review): in e2e case (c) the verify stage's preparation makes no delayed launch check (claude --version or auth), only the worker stage does; cause not investigated (probably a cached launch check).

## Acceptance correction (primary, after confirmation review reviews/040-110t-confirm-run)
T110-1 cleanup moved from addCleanup (ran after the temporary folder was removed, so it never saw the marker) to try/finally inside the folder scope. Proven: with runner_proc group and tracked kills disabled (temporary edit, reverted) the test fails on both paths ("the slow child is still alive") and no sleeper survives. Green: test_review_step_stop_process + test_review_step_limits.
