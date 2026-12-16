# 110T: stronger review-limit tests (test-only, CoCoLo 0.4.0, after 0.8.110)

Source: R3 disposition MED-2, MED-3, MED-5 (control project reviews/040-110-batch-review-run-20261216-170414/DISPOSITION.md).
IDs are T110-1..3 (the catalogue needs IDs that start with a letter). No product code changes.

- T110-1 A review step that exceeds its table limit is stopped by the real process runner (nothing mocked on runner_proc):
  a real slow child that has started a grandchild is ended with its whole process group (no survivor), and `project_cli`
  reports `review_step_unreadable`. The small limit comes through the real table (`step_limits`), on both the Claude and
  the Codex path.
- T110-2 The operational-check limit is derived from the manifest at `<project>/.codex/orchestration/operational-checks.json`
  (the path the product reads), exactly sum(timeout + per-check start seconds) + margin, including a manifest above the 120 s
  fallback; a manifest at any other path is not read (the fallback applies); `project_cli` hands that derived value on.
- T110-3 In the e2e case (c) slow prepare, the prepare delay is proven spent: the wrapper records, after sleeping, each delayed
  launch check with the seconds it really slept; the worker stage shows at least one, each slept at least the delay less one
  clock second, and the stage takes longer than the slow client plus the prepare delay. The verify stage is not asserted (H-T110-1).
