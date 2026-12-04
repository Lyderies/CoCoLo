# S-1 status

Build implemented and unit-verified on `fix/0885-result-fields`, unchanged HEAD
`9ce13781`. No commit, VERSION change, install, provider call, or real-CLI recording.
This is the named code-writing builder exception, logged in `NATIVE-LAUNCHES.md`.
Acceptance still needs the primary's native process/affected checks and independent
security review (path C). All evidence here is a scrubbed summary, not raw logs.

## Red -> green

| ID | Red evidence before product change | Green evidence |
| --- | --- | --- |
| S1-1 | Missing `codex_agents.child_launch`; 19 initially enumerated builders bypassed a common profile | `test_single_profile_and_environment`; structural inventory now covers 22 profiled builders; both provider argv/environment profiles are idempotent |
| S1-2 | Missing common-profile calls; additional red controls for imported/assigned Popen aliases and embedded Python | `test_package_launch_inventory`, `test_new_launch_and_bypass_controls`: 41 process sinks pinned, new/bypassed launches detected, including raw argv after a decorative profile call |
| S1-3 | Actual runner process argv lacked all 13 bridge disables and the native collaboration table | `test_runner_process_argv` captures initial/resumed `ProcGroup` launches with plugins, both multi-agent flags, and native collaboration off |
| S1-4 | 22 failing contract subcases after repairing a test-fixture filename collision (0.031 s) | `test_phase_b_contracts_every_path`: 20 built argv vectors / 40 Phase B shaped configuration contracts; real-CLI recordings explicitly pending |
| S1-5 | Missing design note | `test_deny_by_default_note`; installed 0.169.0 help citations and configuration-only diagnostics in `DENY-BY-DEFAULT.md` / `CODEX-0.169-HELP.md` |

The first six-test run was red (3 failures, 3 errors, 4.894 s), including the
runner's missing restrictions. Its fixture collision was corrected before the
separate meaningful S1-4 red run and before implementation. Additional red controls
showed three accepted alternate override spellings, a scalar feature override
that could replace the native-collaboration table, and embedded/aliased launches;
all are green in the final focused run.

## Files and behavior

`codex_agents/child_launch.py` is the shared final argv/config/environment builder.
Adapters, runner transports, billing preparation, diagnostics, observation, gated
sessions and container plans all use it. The module is in `runtime_files.py`.
The bridge re-exports the shared constants for existing consumers. Fixed
diagnostic/login purposes validate the exact command and cannot launch a model
turn. Claude model launches also deny agent/web tools and isolate MCP/slash
commands; diagnostic environment assertions remain unchanged.

Launch inventory, delegation and contract scope: [LAUNCH-PATHS.md](LAUNCH-PATHS.md).
One existing exact-argv assertion was strengthened, preserving all original
elements; no assertion was weakened. Full old -> new proposal and reason:
[assertions.md](assertions.md). No other original test assertion changed.

## Successful verification

Every test command used only
`~/Code/temp/orchestrator-child-liveness/tools/run-tests.sh` with this worktree,
the expected branch, and named modules/cases. Real Podman was skipped by the
wrapper. The final larger run suppressed only existing ResourceWarnings.

* 204 tests, **46.153 s**, all passed: `tests.test_s1_child_launch`,
  `tests.test_s32_runner`, `tests.test_s32_runner_usage`,
  `tests.test_codex_gate_transport`, `tests.test_claude_gate_transport`,
  `tests.test_s20_logins`, `tests.test_s17c_provider_adapters`,
  `tests.test_prompt_stdin`, `tests.test_providers`,
  `tests.test_s17c_installed_catalogue.SecurityCorrectionTests.test_med1_literal_inventory_matches_adapters`,
  `tests.test_host_commands.AllowlistTests`, `tests.test_project_host_start_cost`.
* After the final scalar-override fix: **57 tests, 19.722 s**, all passed:
  `tests.test_s1_child_launch`, `tests.test_codex_gate_transport`,
  `tests.test_claude_gate_transport`, `tests.test_s32_runner`,
  `tests.test_prompt_stdin`. This includes every S1 test and all structural
  controls, including embedded Python.
* Root metadata/generator: **9 tests, 19.336 s**, all passed:
  `test_s1_launch_metadata test_generate_test_metadata`.
  The wrapper-driven metadata preflight prints `"metadata_errors": []` for the
  registered modules and requirements. No direct parallel test runner was used,
  because the task permits test execution only through the named-module wrapper.
* Catalogue generated twice byte-identically, also equal to the checked-in file:
  SHA-256 `60ecb53407871821d0126d67d9d2aab478a4488ae695d1e70ede1723e1e461de`.
* Repository-wide pinned ruff, `git diff --check`, and a changed-file scan for the
  home path pass. Stored paths use `~`. VERSION and HEAD remain unchanged.

## Native checks still required

A broader named run attempted the provider/preparation/worker journeys:
**196 tests / 50.089 s, 38 failures and 91 errors**. This sandbox denies `ps`:
fixture cleanup raises `PermissionError: Operation not permitted: 'ps'`, and the
production process-tracking gate refuses launches, leaving downstream probe and
worker assertions without frames. An independent `ps` attempt was also denied;
no workaround or permission escalation was attempted. That run also caught a
diagnostic-environment regression; the implementation was corrected, leaving the
original assertion intact, and all 106 provider tests pass in the 204-test run.
The remaining native worker/preparation failures are **not claimed green**.

Primary rerun on a native host, through the same checked wrapper:

```sh
~/Code/temp/orchestrator-child-liveness/tools/run-tests.sh \
  ~/Code/temp/cocolo-0885 fix/0885-result-fields codex \
  tests.test_providers tests.test_codex_preparation \
  tests.test_codex_verifier_preparation tests.test_codex_worker \
  tests.test_billing_probe_worker
```

Then complete path C's affected/lifecycle and independent security-review gates.
The builder did not run a full suite or an affected run outside the authorized
wrapper, and did not launch a review child. The real-CLI recording cases remain
later work as requested.

S1-5 conclusion: 0.169 supports an owned CODEX_HOME, explicit named feature
disables, and strict config parsing where supported. It has no documented
blanket deny-by-default feature switch; `features={}` retains built-in defaults,
and wildcard disable is rejected. Future feature safety requires rejecting an
unreviewed CLI/feature inventory, plus tool/network boundary checks. No such home
or upgrade-policy design was built.
