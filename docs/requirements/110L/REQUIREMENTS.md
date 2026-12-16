# 110L: review step limits (CoCoLo 0.4.0, 0.8.110)

Requirement IDs are L110-1..4 (the brief calls them 110L-1..4; the catalogue only accepts IDs that start with a letter).

Background: ANALYSIS-0.4.0-live-install-defects.md section 3a (control project), reviews/040-110-analysis/A1-limits.md and
R1-review.md. Every review step run by `review_runner.project_cli` had one 15 s time limit and a 1 MiB reply cap, so a
real dispatch (up to 600 s prepare + child time), a billing probe, or operational checks were cut and shown as
`review_step_unreadable` (D1819).

- L110-1 Each review step run by `review_runner.project_cli` has its own time limit from one table. Every limit is at least
  the job's real budget, derived from the real constants: dispatch = PREPARE_WAIT_SECONDS + child wait (seconds + 60, from
  `effective_dispatch_limits`) + DISPATCH_STOP_WAIT_SECONDS + margin; `provider-observe --billing-probe` >=
  PROBE_DEADLINE_SECONDS + margin; `learning-run-operational-checks` >= the sum of the manifest's check timeouts + margin
  (bounded); open, record and close steps about 60 s. The Claude path and the Codex (protected copy) path use the same table.
  A command that is not a review step keeps the old 15 s and 1 MiB.
- L110-2 Reply caps: the dispatch cap is at least MAX_RESULT_BODY_BYTES plus wrapper headroom (3 MiB); every other step's cap
  has headroom over its largest legitimate reply (2 MiB).
- L110-3 A unit test enumerates every step `project_cli` runs and asserts limit >= derived budget and cap >= max reply. It
  also lists the socket client timeouts on the review path and asserts each is at least its job;
  deliberately short ones are documented in the test (the billing probe's socket wait is at the transport maximum, 60 s).
- L110-4 An end-to-end test of the real review path (real `project_cli`, real CLI processes, nothing patched) with a fake
  `claude` and `codex` that take longer than the old 15 s: (a) Claude-shaped primary through dispatch, first billing probe,
  operational checks and finish; (b) a result of about 1 MiB; (c) slow prepare; (d) Codex primary with a real recorded
  Codex session made by the harness's own session-recording path. Whole test <= 15 min, catalogue stage e2e.
