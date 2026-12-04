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

No other existing assertion was changed in fix round 1.

## Fix round 2: new S-1 assertions only (written on this branch, not pre-S-1)

Instruction: assert the S-1 property without requiring one argv order across paths.
No pre-S-1 assertion changed.

* `test_s1_child_launch.test_phase_b_contracts_every_path`:
  old = per-row literal token checks shaped by the bridge (`--disable-slash-commands`
  and `--disallowed-tools` required on every Claude model child; Codex observation
  treated as a model turn). New = `phase_b_violations` must return `[]` for every
  row. Codex model children: all 13 features disabled (was a 3- or 2-feature subset),
  the collaboration table and `web_search="disabled"` present among `-c` values, no
  `--enable`, no conflicting feature/web-search override. Claude model children:
  agent, network and Skill tools unreachable (the `--tools` allowlist excludes them,
  or `--disallowed-tools` denies them), `--strict-mcp-config`, settings sources
  limited to `project` or none (no user plugins), no permission bypass. Codex
  observation: the fixed `app-server --listen stdio://` command and a protocol
  allowlist of exactly `initialize`, `account/rateLimits/read`, `initialized`.
  Diagnostics/login: exactly one fixed tail (was a token blacklist). Rows must be
  unique. Red evidence: with the runner/container restrictions reverted, 10
  subcases (Codex runner, runner-resume, container; Claude runner, container) and
  `test_runner_process_argv` fail.
* Added `test_phase_b_property_rejects_unrestricted_launches`: the pre-S-1 runner
  vectors, an enabled feature, a missing collaboration table, a missing plugin
  disable, an allowlisted `Agent`, user settings sources, a model command posing as
  a diagnostic and extra observation options are each rejected.
* `test_existing_launch_contract_preserves_arguments_and_environment` (fix round 1,
  new on this branch): the Codex `container` row is removed. The fixed in-image
  container command had no existing assertion and lacked the S-1 restrictions
  (S1-1 requires them on Codex model children); it now receives them, like the runner.

No version/digest pin is updated.
