# S36g round 2 accepted requirements (2026-11-29)

Source: user round 2 request and full reviews/040-s36g-build/RESULT-review.md;
DESIGN-0.4.0-goal-loop.md sections 1, 5, 9 and owner choices.

- GL-25.MED-1: draft has a keyboard selectable Approve (recommended) / Change /
  Cancel list. Cancel sends goal.stop for that draft, with unchanged core confirmation;
  dismissing confirmation keeps the draft. Requested is not completed.
- TERM-17.MED-2: bulk goal.get + goal.steps, one goal.step only for the opened step,
  at most two bounded log pages there (2 Goal RPCs / 5 Step RPCs). Evidence in bulk
  checks/steps is preserved. Any failed read or core-marked incomplete reply leaves the previous complete goal/step
  intact, with a plain last-data reason; no partial poll demotes DONE.
- GL-25.LOW-1: goal.get failure shows its plain reason, without a new-goal prompt;
  retain last good goal on read errors.
- GL-25.LOW-2: preserve integer recommended index, including index zero and duplicate
  option labels, in both inbox and answer modal; retain legacy string recommendations.
- GL-25.LOW-3: stop input, typing and paste, uses the core's 2000-byte UTF-8-safe cap.
- GL-25.LOW-4: trim evidence fields; separate nonempty rows with comma-space;
  an empty evidence row cannot produce a checkmark.
- GL-25.LOW-5: selected step has a marker on its row, following navigation.
- GL-25.LOW-6: clean replaces line breaks with spaces, keeping words separate.
- GL-25.LOW-7: a successful empty decisions read clears stale open questions while
  retaining session answers; a failed decisions read retains previous questions.
- TERM-17.LOW-8: an incomplete or over-cap step list cannot submit partial reordering.

Each maps to new tests in s36g_round2_test.go and requirements.json. Existing test
assertions and snapshot fixtures remain unchanged. Run only through check_go.py,
with local Go caches, host-tool shims, no sockets and no provider/network commands.
