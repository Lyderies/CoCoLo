# PROMPT-STDIN-927 status

## Full-run fix round 2, LAST (head 01898881, 2026-12-04)

Only tests, fixtures, the requirement catalogue and evidence changed. Product
code, outcomes, custody, verifier inputs and watchdog behavior are unchanged.
No commit, push, install or older runtime-release edit. The 0.8.83 digest remains
`44fa69b96c73eefee062c80a2a2e7bb62637f2e8cca4fd3910fca7caba53925e`;
`tests.test_runtime_release` passes with the existing entry.

The primary's `040-runahead-1204/full0883-r0.log` showed six project-driver
failures in the shared `HostVerificationTests.verified` helper. Its exact path
assertion now reads the fake provider's recorded `stdin` instead of `argv[-1]`.
All six old → new checks are listed individually with reason **owner 927** in
`assertions.md`; the stored result bytes, read-only mode and custody/QA checks
are unchanged. Product tracing confirms `place_worker_result` supplies the path
to `child_prompt` through both adapters. The new
`test_verifier_worker_result_path_reaches_both_providers_on_stdin` exercises
the real prompt builder and real stdin pipes, proving the path reaches both
providers and never their argv. Existing helper calls now use the real builder
unless a test explicitly supplies a synthetic prompt.

The watchdog failure came from a selector double returning `[(None, None)]`,
which violates the documented `(SelectorKey, ready-event mask)` contract.
CPython's selector variants filter missing keys after unregister. The fixture
now supplies a matching stdout `SelectorKey`/read mask; production remains
unchanged. Both subtests retain their exact `watchdog_unavailable` /
`unparseable_stream` expectations and all cleanup assertions. Sources and
the single-thread selector ownership analysis are in `assertions.md`.

The cap preservation test exposed two missing shape-update records, not a new
cap change: `bridge.py::run_child` (4 → 5 checks) and
`container_runtime.py::_spec_problems` (1 → 2). Added their exact base/current
entries to `s15-cap-shape-updates.json`, tagged decision 927. Neither
`test_health_holds.py` nor `lifetime_caps.json` changed.

Verification, one test process at a time, using the brief's environment/Python:

- Red: watchdog ownership test, cap-preservation test and one host verifier:
  3 tests / 0.361 s, watchdog AttributeError in both subtests and cap assertion
  failure reproduced. The host test stopped earlier in setup at sandbox-denied
  collector socket creation (`fix-r2-red.log`); the primary's full log supplies
  the six original verifier assertion failures.
- Requested six complete modules: 158 / 23.071 s; 75 passed, 83 failures, no
  errors. All failures are sandbox limits: 81 project-driver checks stop in
  setup with `collector endpoint could not be created`; the two native
  watchdog-lifetime checks return `process_tracking_unavailable`. The fixed
  ownership, cap, prompt and runtime checks pass (`fix-r2-requested.log`).
- Focused green: `tests.test_watchdog_lifetime.WatchdogOwnershipTests`,
  `tests.test_health_holds`, `tests.test_prompt_stdin`,
  `tests.test_lifetime_cap_guard`, `tests.test_runtime_release`:
  **72 passed / 3.881 s** (`fix-r2-green.log`).
- Catalogue regenerated twice byte-identically / 7.402 s; SHA256
  `2f9fafd783de5cc82de53731945e7eee3dae317cdc86b820c14165ef45fa4c29`
  (`fix-r2-catalogue.txt`). Only the new owner-927 check was added.
- `parallel_tests.py --jobs 1 --module root:test_generate_test_metadata`:
  **5 passed / 8.094 s worker time**, `metadata_errors: []`,
  `failed_units: []` (`fix-r2-metadata.log`). No full/affected run or unrelated
  failure module run; the brief specifies named modules.
- Root Ruff and `git diff --check` clean (`fix-r2-ruff.log`).

All launched test commands and metadata workers finished. Fake-provider tests
assert every launched provider was reaped; no task-owned job remains in flight.
System-wide process inspection is denied (`ps: operation not permitted`).
Primary must rerun the exact six-module command from the brief natively to
verify the host paths and native watchdog checks. No permission workaround or
assertion change was used to suppress those sandbox failures.

Remaining native command, from `packages/codex-agents`:

```sh
PYTHONPATH=../../scripts:tests COCOLO_SKIP_REAL_PODMAN=1 TMPDIR=<scratch> \
  ~/Code/temp/cocolo-tfvenv/bin/python -B -m unittest \
  tests.test_project_driver tests.test_watchdog_lifetime tests.test_health_holds \
  tests.test_prompt_stdin tests.test_lifetime_cap_guard tests.test_runtime_release
```

## Fix brief round 1 (head 2d377815, 2026-12-04)

Cause: `bridge.run_child` treated stdin write errors, zero writes, and stdout EOF
with pending input as `launch_failed`, masking the already-started child's frames
and exit status. Shared delivery now unregisters/closes stdin and drains output;
both adapters retain their existing classification and cleanup/deadline fences.
Container and gated paths use inherited temporary files, not this pipe writer;
the existing container/gated tests remain green. No existing assertions changed,
no new outcome codes, no commit.

Added four checks under the existing requirement: error exits before reading or
after a partial read (both providers, compared with pre-927 DEVNULL transport),
successful exit with stdin closed, stdout EOF before input delivery, and genuine
spawn failure. Red: 17 tests / 0.496 s, eight failing subtests across both providers
(`fix-r1-red.log`). Green: 17 / 2.017 s (`fix-r1-green.log`), including unchanged
successful full delivery, partial writes/EAGAIN, timeout, container and gate checks.
The catalogue was regenerated twice byte-identically (`fix-r1-catalogue.txt`).
Metadata proof via `parallel_tests.py --jobs 1 --module codex:tests.test_prompt_stdin
--module root:test_generate_test_metadata`: 22 passed / 18.0 s worker time,
`metadata_errors: []`, `failed_units: []` (`fix-r1-metadata.log`).

Requested run: `tests.test_prompt_stdin`, the unchanged installed-schema test,
and `tests.test_claude_structured_output`: 31 / 14.348 s, 15 failure records and
15 errors from sandbox-denied process tracking/`ps` (`fix-r1-requested.log`).
The schema test was also attempted before the fix: 1 / 0.872 s, blocked at its
first assertion by `process_tracking_unavailable`, with denied `ps` in teardown;
the primary's native red remains the reproduction of its second assertion.
Primary must rerun the exact requested command natively to verify that assertion
and structured-output checks. No permission workaround or broader test run used.

Ruff root and explicit hidden `bridge.py` checks passed. All test jobs completed;
the fake providers were reaped. Global `ps` is denied, so native process inventory
remains a primary check. Changes are uncommitted as requested.

## Original implementation evidence

Base/head: 5fbd9d0a (0.8.82), branch fix/prompt-stdin. Round 1 of 2.
Implementation and local checks complete; changes are uncommitted as requested.
Primary live-provider and native process/socket verification remain outstanding.

`PROMPT-STDIN-927` is registered through `tests/requirements/prompt-stdin.json`,
the generated catalogue, and 13 checks in `tests.test_prompt_stdin`. Test module
stage/layer/timing entries are registered. The tests use real pipes with fake
providers; process-tree/watchdog custody is mocked only in the dedicated new
tests so the stdin pump is exercisable inside this sandbox.

Codex bridge uses `exec ... -`, bounded UTF-8 stdin, then EOF. Claude bridge uses
`-p --input-format stream-json --output-format stream-json` and exactly one user
message, then EOF; repo evidence is `claude_runner.py`'s argv and `_write`.
Direct input uses a nonblocking selector pump alongside stdout, including partial
writes and EAGAIN, under the original deadline and cleanup fences. Actual wire
input is bounded to 1 MiB, including Claude framing. Verified developer role text
remains in Codex config argv. Existing schemas, settings, environment and output
fences remain pinned by the updated transcript fixture.

Audit also moved both container task factories and gated Claude task input.
Owned container launches deliver stdin before the existing start gate opens;
gated launches bind the checked stdin bytes and reject prompt mutation before
spawn. See `argv-audit.md`; every existing assertion change is old → new with
reason **owner 927** in `assertions.md`. There are no remaining task-bearing
provider argv builders found by this audit. Fixed billing-probe text, verified
role text, model/effort/turn count and private paths are documented separately.

Test runs (one process at a time, real Podman skipped, short TMPDIR):

| Run | Modules | Result / seconds |
| --- | --- | --- |
| Focused launch group | `test_prompt_stdin`, `test_s17c_installed_catalogue`, `test_bridge_contract_boundary`, `test_result_diagnostics`, `test_codex_gate_transport`, `test_claude_gate_transport`, `test_s20_logins`, `test_s20_image`, `test_s20_security`, `test_s18_security_corrections` | 151 passed / 4.784 s |
| Final focused group after checked-input binding fix | `test_prompt_stdin`, `test_lifetime_cap_guard`, `test_s18_security_corrections`, `test_s20_logins`, `test_s20_image`, `test_s20_security`, `test_claude_gate_transport` | 83 passed / 4.988 s; `final-focused.log` |
| Other grep-selected adapters/runners + audits | `test_s17c_provider_adapters`, `test_s32_runner`, `test_s32_round2`, `test_s38_usage_recovery`, `test_ch_touched_files`, `test_gate_server`, `test_s14g_hold_queries`, `test_lifetime_cap_guard` | 164 / 9.730 s; only lifetime-cap inventory failed, then fixed and green in final group |
| Metadata proof | `codex:tests.test_prompt_stdin`, `codex:tests.test_lifetime_cap_guard`, `root:test_generate_test_metadata` via `parallel_tests.py --jobs 1 --module ...` | 25 passed / 10.5 s; `metadata_errors: []`, `failed_units: []`; `metadata-proof.log` |
| Root audits | `test_test_framework`, `test_s33d_terminal_release` | 55 passed / 1.289 s; `root-audits.log` |
| Native bridge | `tests.test_bridge` | 168 / 163.641 s; sandbox `ps`/socket refusals, 92 failure records + 141 errors; `native-bridge.log` |
| Native process/launch | `test_container_runtime`, `test_container_launch_journal`, `test_owned_execution`, `test_bridge_deadline_delivery`, `test_bridge_liveness`, `test_container_machine_wiring` | 224 / 76.151 s; sandbox refusals, 50 failure records + 29 errors, 3 skipped; `native-process.log` |
| Initial structured-output group | `test_claude_structured_output` plus the initial focused subset | 100 / 11.297 s; 14 failures + 14 errors from denied process tracking/`ps`; primary reruns this module too |

Codex-package command prefix (from `packages/codex-agents`):

```sh
PYTHONPATH=../../scripts:tests COCOLO_SKIP_REAL_PODMAN=1 TMPDIR=<scratch> \
  ~/Code/temp/cocolo-tfvenv/bin/python -B -m unittest <modules above>
```

No full or affected-map run was attempted; the brief requested named modules.
Both root and explicit hidden native-package Ruff checks are clean; `git diff
--check` is clean. Catalogue regenerated twice byte-identically; SHA in
`catalogue.txt`. All launched test commands finished; no test job remains in
flight. The new fake-provider processes are explicitly reaped. The sandbox denies
global `ps`, so global native process inspection remains a primary check.

The primary runs the standalone live check from this worktree:

```sh
~/Code/temp/cocolo-tfvenv/bin/python -B scripts/probe_prompt_stdin.py
```

It uses the exact adapter builders, real output schema, private temporary HOME /
working dirs, a 120 s timeout per provider, and short exit/result/argv-marker
status lines. See `probe.md`. Only its `--help` and offline argv/schema test were
run here; no provider call, real Podman, installation, commit or push was made.

## Raw evidence removed (decision 1017)

16 raw evidence file(s) were kept in this folder (2026-12-04): final-focused.log, fix-r1-green.log, fix-r1-metadata.log, fix-r1-red.log, fix-r1-requested.log, fix-r2-green.log, fix-r2-metadata.log, fix-r2-red.log, fix-r2-requested.log, fix-r2-ruff.log, metadata-proof.log, native-bridge.log, native-process.log, red-green.md, remaining-modules.log, root-audits.log. They held raw test output (red and green runs), timings and affected-test selections for this unit; the results they showed are stated in this unit's other documents. The raw logs are kept privately by the owner and are no longer in the public repository.
