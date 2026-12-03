# PROMPT-STDIN-927 status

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
PYTHONPATH=../../scripts:tests COCOLO_SKIP_REAL_PODMAN=1 TMPDIR=/tmp/claude-501/pstdin \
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
