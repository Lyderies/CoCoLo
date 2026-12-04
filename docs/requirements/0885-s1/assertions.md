# Existing assertions

Proposed and applied strengthening for S1-1, without dropping any original argv
element or changing equality to a subset comparison:

* `test_codex_gate_transport.CodexGateTests.test_owned_launch_untrusted_no_network_and_bounded_kill`:
  old exact argv = `['/trusted/codex', 'app-server', '--listen', 'stdio://']`;
  new exact argv = the same executable, subcommand and stdio options, plus explicit
  disables for all 13 bridge features and the native-collaboration/web-search
  configuration overrides, written literally in the expected list. The unchanged
  old equality went red after the product fix (91-test run). The added arguments
  are the required security behavior; no prior expectation is relaxed.

## Fix round 1: merged CI job inventory (integration, decision 670)

Authorized merge-seam alignment in
`test_linux_limits_check.WorkflowTests.test_S29a_8_existing_job_names_are_unchanged_and_the_new_job_is_not_required_yet`:

* Old expected job set: `checks`, `unit`, `integration`, `full`, `release-replay`,
  `integration-budget`, `pr-e2e`, `lifecycle-e2e`, `requirements`, `assertion-diff`,
  `release-evidence`, `terminal-build`, plus `linux-limits`.
* New expected job set: exactly that set plus `publish-hygiene`.
* Reason: the publish gate was merged into this head; its job must be inventoried.
  Exact equality and every dependency/matrix assertion remain unchanged. The
  original failure was the unexpected `publish-hygiene` item; all 61 module tests
  pass after alignment (0.248 s).

No other existing assertion was changed in fix round 1. The new S1 universal-path
assertion remains unchanged and has 16 failing subcases: it requires additional
argv items on paths whose existing launch contracts must be preserved byte for
byte under the fix-round instruction. The unchanged round-one bridge transcript
comparisons now pass for both providers. Resolving that conflict needs an explicit
instruction about the S1 assertion; it has not been weakened or skipped.

No version/digest pin is updated.
