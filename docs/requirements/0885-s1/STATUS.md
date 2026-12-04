# S-1 status

## Fix round 2 (final): order-independent S-1 property

Starting HEAD `93c5ead1`. The 16 new S-1 subcases assumed one bridge-shaped argv
order. `test_phase_b_contracts_every_path` now asserts the property per path
(`phase_b_violations`, see [assertions.md](assertions.md)); a new negative-control
test rejects unrestricted/weakened vectors. Three paths truly lacked the property
(no pre-S-1 assertion pins them): Claude runner (Agent/Web tools reachable, user
settings/plugins, inherited MCP), Codex in-image container (no feature disables),
Claude in-image container (no strict MCP, default settings sources). They now get
the shared restrictions (`child_launch.py`: `runner`/`container` paths; both
runners keep their original environment rule). Every existing path with a pinned
contract (bridge, gate, billing, observation, diagnostics) is unchanged.

Red: with the runner/container restrictions reverted, 10 Phase B subcases and
`test_runner_process_argv` fail. Green, native via `tools/run-tests.sh`, one module
at a time: test_bridge 173 OK 205.7 s; test_s18_security_corrections 22 OK 3.0 s;
test_s32_runner_lifetime 11 OK 1.8 s; test_s15_contract_caps 26 OK 0.6 s;
test_review_verdict_required 11 OK 13.4 s; test_s1_child_launch 10 OK 17.7 s;
test_s32_runner 13 OK 1.5 s; test_s32_round2 22 OK 4.7 s; test_s20_image 11 OK;
test_s20_logins 8 OK; test_prompt_stdin 18 OK 1.0 s; codex/claude gate transport
13+6 OK; test_s17c_installed_catalogue 31 OK; root test_s1_launch_metadata 1 OK
13.1 s; root test_linux_limits_check 61 OK 0.3 s. Expected only:
test_runtime_release current-version digest pin (pending the version bump).
Catalogue generated twice, identical and equal to the committed file; ruff clean.

## Fix round 1 on the merged head

Worktree branch: `fix/0885-result-fields`, starting HEAD `5c7a365d`. No commit,
version bump, digest-pin refresh, install, or `NATIVE-LAUNCHES.md` creation.
The user authorized the code-writing builder exception and required exact
preservation of existing launch argv/config/environment, with the S-1 runner
security additions. The earlier build summary below is historical.

| Native affected unit | Cause -> fix | Named-module result |
| --- | --- | --- |
| `test_bridge#0` (96) | Codex restrictions moved ahead of effort -> shared bridge profile inserts them immediately after the original `--ignore-rules` position, without rebuilding existing options | Exact Codex launch transcript green in catalogue; full bridge blocked here by OS process/socket restrictions |
| `test_bridge#14` (113) | Claude profile added traffic environment variables -> existing path profiles preserve the checked environment and argv | Exact Claude launch transcript green in catalogue; full bridge blocked here by OS process/socket restrictions |
| `root:test_s1_launch_metadata` (352) | Discovery spawns processes under a unit guard -> integration stage / scenario resource layer | 1 test green, 12.640 s; `metadata_errors: []` |
| `tests.test_s18_security_corrections` (491) | Shared profile changed the checked Claude launch environment -> gated path preserves it | 22 tests green, 2.966 s |
| `tests.test_s32_runner_lifetime` (530) | Fixed diagnostic validation assumed one executable -> validate the configured command prefix and exact diagnostic suffix, with no child flags or environment changes | 11 tests green, 1.871 s; fake CLI unchanged |
| `tests.test_s15_contract_caps` (637) | Prepared probe executor rejected a mocked empty argv before its run boundary -> billing profile retains that existing executor contract; builders still supply real command vectors | 26 tests green, 0.549 s |
| `tests.test_review_verdict_required` (682) | Fake CLI/discovery subprocesses ran under a unit guard -> integration stage / scenario resource layer and rationale | 11 tests green, 13.254 s; `metadata_errors: []`; all existing assertions unchanged |
| `tests.test_s17c_installed_catalogue` (661) | Reordered Codex argv and added Claude options/environment broke stored transcripts -> path-specific exact preservation | All 31 tests green, 0.409 s, including both unchanged full transcript equalities |
| `tests.test_runtime_release` (709) | `child_launch.py` was registered out of sort order -> move its existing entry to the sorted position | 3 tests, 0.010 s; only current-version digest pin fails as expected pending the version bump; file-set/digest-computation checks pass |
| `root:test_linux_limits_check` (719) | Merged publish-hygiene job missing from expected inventory -> add that job to the exact set | 61 tests green, 0.248 s; authorized old -> new mapping in `assertions.md` |

The full bridge module was run alone through the required wrapper: 173 tests,
195.396 s, 180 failure subcases and 132 errors. This sandbox refuses `ps` and
collector socket creation; process-tracking refusal then prevents model-fixture
launches. These are not claimed green and no process/security guard was bypassed.
The primary must rerun `tests.test_bridge` natively through `tools/run-tests.sh`.
Its two reported assertion contracts are independently covered by the passing
unchanged catalogue transcripts, including argv order, control-file bytes and env.

Two added pure regressions first failed with five unexpected-keyword errors
(9-test module, 16.778 s), then pass: preserved existing argv/environment and the
fixed wrapper-command diagnostic. Runner initial/resume restriction capture and
the structural inventory also pass. The remaining S1 module failure is the
unchanged `test_phase_b_contracts_every_path`, with 16 subcases demanding new argv
items on preserved paths (9-test module, 16.604 s). The user was asked about this
incompatibility; no authorization to change those assertions has been received.

Real Codex 0.169.0 accepted plugin/multi-agent disables and the native-collaboration
table on `--version` and `exec resume --help` (exit 0; no model/provider calls).
The runner diagnostic remains flag-free; initial/resumed task options retain their
original ordering, including the `exec resume` prefix. Runner environment scrubbing
retains each provider's original single-variable rule; other existing paths retain
their exact supplied environment. The existing S1 Codex gate restriction equality
and the structural/profile coverage are retained.

Only the CI job-set assertion was changed; see [assertions.md](assertions.md).
Final verification: the Codex gate module passes all 13 tests (0.084 s). The final
S1 module run has 9 tests (17.153 s), with only the same 16 universal-path subcases
red; both added regressions, runner capture and structural checks pass. The root
metadata generator passes all 8 tests (6.909 s), proving two generated catalogues
are byte-identical and equal to the committed catalogue. No registry regeneration
diff is needed. Pinned repository-wide ruff and `git diff --check` pass. No
full/affected run was started and no test run remains in flight.

Changed runtime files: `child_launch.py`, `runner.py`, `runtime_files.py`,
`billing_probe_worker.py`, `login_store.py`, and adapter files `app_server.py`,
`claude.py`, `claude_runner.py`, `codex.py`, `codex_gate.py`, `codex_runner.py`.
Test/harness changes: `test_s1_child_launch.py` (two added regressions only),
`test_review_verdict_required.py` (resource rationale only),
`test_linux_limits_check.py` (authorized job-set expectation), `test-stages.json`,
and `test-layers.json`. Updated requirement docs: `STATUS.md`, `assertions.md`,
and `LAUNCH-PATHS.md`.

## Original S-1 build evidence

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

## Fix round 3 (HIGH: Codex container lacked --ignore-user-config/--ignore-rules)
- child_launch adds both flags to every Codex exec path except the bridge (which already has them, argv unchanged): runner, resume, container. App-server (gate/observation) has no such switches (CODEX-0.169-HELP.md).
- phase_b_violations now requires both on every Codex exec launch; negative controls for runner and container with either flag removed. Red before the fix (7 failures), green after.
- No existing assertion changed or removed.
