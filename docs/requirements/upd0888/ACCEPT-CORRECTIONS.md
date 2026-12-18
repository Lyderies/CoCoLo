# UPD-0888-7 ACCEPTED by the independent decision (reviews/040-upd0888-stop-independent-run-20261206-143829: Codex ACCEPT with corrections,
# Claude ACCEPT with corrections). Apply EXACTLY these wording/reporting corrections (no behaviour change), then commit:
1 Setup warning (setup_wizard flow, see corrections-product.diff:204-207 in the review packet): "The update may end up to N child runs as
  lost, including runs that replace those currently running"; update its exact-string assertion, the CHANGELOG quote and the
  consented_intent docstring.
2 After an unsuccessful undo: replace the guaranteed-retry wording (message + docs/troubleshooting.md) with "Run ./setup.sh --update again
  now to retry restoring the previous state".
3 takeover_owner refusal text "keeps running under its old service" -> "can finish normally after the collector restarts".
4 Rename/narrow the recovery test's completion claim (UPD-0888-16 test name/docstring and statement) to "reaches installed" (complete()
  is not exercised).
5 (safety-relevant wording) child_run_started undone: "until it has started, each of their calls to it is retried for up to 10 minutes,
  after which that run fails"; child_run_started not undone: "those runs wait for it (each call up to 10 minutes, then the run fails)";
  service_still_finishing: "may wait (each call up to 10 minutes) and then fail". Mirror each in docs/troubleshooting.md and CHANGELOG;
  update the matching assertions (stricter text, never weaker; list old -> new in assertions.md).
Run the upd0888 stop module + the two e2e dupd1 journeys + generate_test_metadata; refresh the 0.8.88 digest if runtime files changed
(never installed); ruff; identifier scan; commit; report <6 lines.
