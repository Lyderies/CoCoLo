# Batch 0.8.83 status

## CI run 2 investigation and fix (aa1721c1, uncommitted)

Scope: only `merge/batch-0883`, no product change, commit, push or live install.
Runtime 0.8.83 remains
`44fa69b96c73eefee062c80a2a2e7bb62637f2e8cca4fd3910fca7caba53925e`;
`runtime-releases.json`, including every older entry, is untouched.
No sub-agents, full/affected runs or overlapping test runs were used.

### Admission work-limit failure (S14A-1)

The public error **combines three different limits**, not just a step count:
`account_service.py:410` maps `sql_read_work_limit`, `sql_read_deadline` and
`sql_read_value_limit` to `admission_capture_work_limit`. In
`sql_read_budget.py:74-94`, poll checks elapsed **monotonic wall time** (including
time descheduled), while progress independently counts callbacks every 256 VM
instructions. Installed `ACCOUNT_READ_LIMITS` are 100,000 callbacks, 1,000 ms and
2 MiB per SQL value (`account_host.py:83`), unchanged here.

The named doubled-peak test passes locally. Its eight captures use only
**7,771-7,773 callbacks each**, below 8% of the installed count limit, with no
scope refusal ([probe](ci2-admission-probe.log)). Advancing only the SQL clock
from 0 to 2,000,000,000 ns reproduces the CI traceback at the same parity capture;
the latched deadline maps to the same public error. The original 12-test module
passes in **10.598 s**. `git diff 5fbd9d0a aa1721c1 --` the admission inputs,
metadata, content, queries, account_service, signature_job_intake, sql_read_budget
and this test file is empty. The 0.8.82 reset-index speedup is in
`admission_metadata._reset_early_check`, used by later classification, not the
SQL capture being refused; `5a0f8d64` itself changes only the cap-shape registry.

The CI log lacks the original SQL reason because the product intentionally maps
it. The deadline/slow-runner explanation is therefore an inference, supported by
the small callback count, unchanged capture implementation/fixture, successful
real-clock run and exact clock-only reproduction; it is not a measured CI CPU
profile. This capacity requirement now fixes SQL's test clock **after fixture
population** (`test_admission_capture_bytes.py:213-218`). Real row/byte accounting,
tool/oracle equality, exact acceptance/refusal edges, both providers, anchors and
20% margin still run with the installed callback/value limits. Independent
`tests.test_sql_read_budget` tests still expire real read scopes using an injected
clock. No product deadline is changed or bypassed in production.
The [same injected clock jump after the fix](ci2-admission-probe-green.log) is
green, **1 test / 1.715 s**, with all eight scopes retaining exactly the same
7,771-7,773 callbacks and all installed limits. The complete capacity module is
**12 tests / 10.425 s**, from 10.598 s; this removes timing variance, not work.

### Wizard and framework guard timing (TERM-11/12; TF-1/9-13)

[Complete CI evidence](ci2-ci-evidence.json), retrieved through GitHub's read-only
job-log API, records wizard **11.749 s Darwin / 13.465 s Linux** against 10 s,
guards **184.480 s** against 120 s (two fragments), and journal **216.203 s**
against 120 s (two fragments). The guard module was already **169.703 s** in
0.8.82 run 47203069152, job 144611831894; that was the first strike, below the
180 s fail-once threshold. Its source and the test-worker/framework/runner are
unchanged between releases. The older Darwin wizard was 8.938 s, job
144599708369. Neither module executes an install, bytecode publication or fsync
campaign. Exact runner scheduling/CPU differences are not available in the logs.

Wizard's mocked entry test accidentally calls real `inproc.preload()` twice.
The [profile](ci2-s33e-profile.txt) puts 3.828 of 3.878 profiled test seconds there,
including 1,734,564 AST-walk calls traversing the current package sources. Its
Wizard and Terminal were already mocks; preload is now mocked at the same
boundary, with an added once-per-entry assertion. Local **16 tests, 1.984 ->
0.044 s**. No wizard ceiling changes.

Guard tests repeatedly start real interpreters, activate the Hypothesis profile,
and import common modules. A module-scoped **private** compiled-import cache
keeps these workers separate and avoids writes to the checkout or shared venv;
its setup and cleanup are inside unittest's module fixture. Cache-only first
pass: **26.213 s**, from **30.644 s**. Independent process, socket, wait and
selector denials now share a worker **per layer**. Each case has its own cwd,
markers, actual outcome and sticky violations; every previous API/assertion is
retained. A control proves one failed case cannot hide a permitted case. Socket
convenience cases retain separate pre-created descriptors, closed by each case.
Import-time, async, allowed-operation, runner, timeout, descendants and
shard tests keep their real boundaries. Final **47 tests, 18.910 s**. No guard
ceiling changes. The isolated probes are cheaper; no assertion is dropped to fit
a budget. See [assertions.md](assertions.md).

### Journal timing and measured ceiling (RS-B-B4t-0/10)

This **new 0.8.83 module** already uses `installed_base`: one real predecessor
install per worker, not per test. Its initial recorded acceptance was **7 tests /
49.172 s** ([original evidence](../install-journal/STATUS.md)); it now has **17
tests / 77.987 s** locally and **216.203 s** in CI, fragments 86.738 + 129.465 s.
The added work includes three real obsolete source/cache unlink/rmdir process
deaths, J12/J13 takeover-journal recovery, hostile-marker/configuration checks
and the distinct-runner identity witness. Five original publication cuts and
the separate pre-publication death remain, for **nine real child-process crash
cuts** in total. Each resumes and verifies a real package/cache publication;
durable writes, directory fsyncs, digest checks and process starts are intended.

Fixture changes cache the trusted interpreter identity/prefix probe once per
interpreter per class, retaining its same-build assertion **in every setUp**.
Only the two multi-cut tests make their second predecessor snapshot, instead of
copying the entire target for all 17 tests. **17 tests, 77.987 -> 74.861 s**;
every fsync and real crash/resume remains. These savings do not eliminate the
legitimate added crash/recovery work. The journal-only timing debt ceiling is
therefore **120 s local / 240 s CI**, from 60/120, in
`scripts/test-budget-debt.json`. Derivation: the measured complete CI workload
216.203 / unchanged factor 2 = 108.102 s, rounded to 120 (11% margin), above the
74.861 s optimized local module. This is a test-time ceiling for new durability
coverage, not a runtime allowance, product deadline or global policy increase.
The suite-wide budget, CI factor, fail-once rule and every other ceiling remain.

### Final serial verification and handoff

All commands used the durable `~/Code/temp/cocolo-tfvenv/bin/python`, `-B`,
`COCOLO_SKIP_REAL_PODMAN=1` and `TMPDIR=<scratch>

- From root, `PYTHONPATH=scripts:tests $PY -B -m unittest test_s33e_wizard
  test_test_framework_guards test_install_journal`: **80 passed / 92.658 s**
  ([final combined log](ci2-root-final.log)). Each module was also measured
  separately, serially, before and after: wizard **1.984 -> 0.044 s**; guards
  **30.644 -> 18.910 s**; journal **77.987 -> 74.861 s**. Their corresponding
  `ci2-*-before.log` / `ci2-*-after.log` files retain the original unittest output.
- From `packages/codex-agents`, `PYTHONPATH=../../scripts:tests $PY -B -m unittest
  tests.test_admission_capture_bytes tests.test_runtime_release`: **15 passed /
  10.463 s** ([log](ci2-codex-final.log)). Admission alone: **12 passed / 10.425 s**,
  from **10.598 s**. Clock-only witness: red before, green after, unchanged scope
  callback counts and installed limits. `tests.test_sql_read_budget`: **35 passed
  / 0.013 s**, including progress and callback-free deadline expiration
  ([log](ci2-sql-deadlines.log)).
- `scripts/generate_test_metadata.py --catalogue` ran **twice**, byte-identical
  SHA-256 `bb2e357e58580ab2b02bd023ab1c7a76c1baf57d4e25d9c3f00e19acb0271757`
  ([proof](ci2-catalogue.log)). The catalogue remains identical to aa1721c1.
- `scripts/parallel_tests.py --module root:test_generate_test_metadata --module
  root:test_test_framework --jobs 1 --save-timings <task scratch>`: **43 passed /
  8.584 worker seconds**, `metadata_errors: []`, no failed units or budget
  failures ([portable summary](ci2-registered-summary.json), [log](ci2-metadata.log)).
- Full repository `~/Code/temp/cocolo-lintvenv/bin/ruff check .` and
  `git diff --check` pass. [Assertion audit](ci2-assertion-audit.json) retains all
  444 original assertion calls unchanged and adds seven; [mapping](assertions.md).

Every task-started exec session has returned, including the timeout/descendant
fixture tests and real crashed installers. No test or measurement is left
running. The sandbox refuses `ps`, so a machine-wide orphan inventory was not
available; no refusal was bypassed and no live service was touched. Private
module caches and install snapshots clean up with their test processes; the
profile and temporary registry records were removed after saving portable
evidence. No native CI rerun, full/affected pass, commit, push or install was
performed. Only named modules ran, one test invocation at a time.

- Base d222df7e, branch merge/batch-0883: installed 0.8.82 (5fbd9d0a) plus fix/install-journal, fix/publish-hygiene and fix/prompt-stdin. No commit or install authorized.
- Bump: VERSION 0.8.83; runtime digest 44fa69b96c73eefee062c80a2a2e7bb62637f2e8cca4fd3910fca7caba53925e, computed from RUNTIME_FILES with runtime_digest exactly as test_runtime_release does. All historical entries preserved, especially 0.8.82 / 0.8.81 / 0.8.80.
- Added superseded 0.8.82 Claude bundle record, source 5fbd9d0a. Its bundle inputs match 0.8.81 (only the packaging pin comment changed between those releases); existing eb34209d digest remains pinned.
- Updated takeover floor pins and fixture README, renamed floor test references in scripts/test-requirements.json. See assertions.md for every changed assertion and red evidence.
- CHANGELOG includes crash-safe install, publishing hygiene, stdin task text (owner decision 927), and the missing 0.8.82 stale-binding note.

## Verification

- Requested Codex command, from packages/codex-agents: `PYTHONPATH=../../scripts:tests COCOLO_SKIP_REAL_PODMAN=1 TMPDIR=<scratch> ~/Code/temp/cocolo-tfvenv/bin/python -B -m unittest tests.test_runtime_release tests.test_b4t_native_p69 tests.test_b4t_takeover_store`: 58 tests, 15.696 s, 55 passed / 3 failed. Runtime release and takeover store passed, including the new floor and older-release refusal. The three RealP69LaunchCopyTests failed in setUp before reaching assertions: collector did not start, transport_unavailable, empty collector.err. Sandbox process inspection also reported sysmond unavailable / pgrep cannot get process list. Native verification remains required: rerun this exact command outside the sandbox. No production code or assertions were changed to suppress these failures.
- Requested Claude command with PYTHONPATH=../../scripts:tests could not import claude_agents. With its local src added (`PYTHONPATH=../../scripts:tests:src`, same other environment and Python), `-B -m unittest tests.test_previous_release_catalogue` passed all 14 tests, 0.315 s.
- Requirement catalogue regenerated twice byte-identical, SHA256 2bdae3ecf300735db4a617f0e41d81bd61b5728e9474195ce1261e818df0a3a6. Root `PYTHONPATH=scripts:tests COCOLO_SKIP_REAL_PODMAN=1 TMPDIR=<scratch> ~/Code/temp/cocolo-tfvenv/bin/python -B -m unittest test_generate_test_metadata`: 5 tests passed, 7.952 s.
- `~/Code/temp/cocolo-lintvenv/bin/ruff check .`: clean. `git diff --check`: clean. No affected/full run: the brief explicitly scopes tests to the named modules. No commits, installs or pushes.
- All launched test commands finished; test cleanup returned without error. Native collectors exited during startup; no test command or worker remains in flight. System-wide process enumeration is unavailable in this sandbox.

## PROMPT-STDIN-927 full-run fixes, round 2 of 2 (LAST)

- Baseline `01898881`, branch `merge/batch-0883`; uncommitted as requested. Test/fixture/evidence changes only; no product change. Runtime digest and the 0.8.83 release entry remain `44fa69b96c73eefee062c80a2a2e7bb62637f2e8cca4fd3910fca7caba53925e`; older entries untouched.
- Verifier helper's exact worker-result path assertion moved from `argv[-1]` to recorded stdin; all six affected checks are individually mapped with reason **owner 927** in `../prompt-stdin/assertions.md`. New real-pipe coverage verifies both adapters include the worker-result path on stdin and exclude it from argv.
- Watchdog selector double corrected from `(None, None)` to a stdout `SelectorKey`/read-event mask, as required by Python's selectors contract; no production or watchdog/fence assertion change. Exact owner-927 cap-shape records added for `bridge.py::run_child` and `container_runtime.py::_spec_problems`; health-holds test and live cap registry unchanged.
- Red: 3 checks / 0.361 s reproduced both watchdog errors and the cap failure; host check blocked by socket denial. Requested six modules: 158 / 23.071 s, 75 passed / 83 sandbox failures (81 collector-socket setup failures, 2 process-tracking refusals). Native rerun of the brief's exact command remains required; no product/test relaxation to hide these limits.
- Focused green: watchdog ownership + health holds + prompt stdin + lifetime cap guard + runtime release: 72 passed / 3.881 s. Root metadata proof: 5 passed / 8.094 s worker time, `metadata_errors: []`, `failed_units: []`.
- Catalogue twice byte-identical / 7.402 s, SHA256 `2f9fafd783de5cc82de53731945e7eee3dae317cdc86b820c14165ef45fa4c29`. Root Ruff and diff checks clean. No full/affected or unrelated failure-module run. Evidence and exact remaining native command are in `../prompt-stdin/STATUS.md` and `fix-r2-*` files beside it.
- All task-owned test commands/workers finished; fake providers reaped. Global `ps` remains sandbox-denied. No commit, install or push.

## Linux CI crash-safe install, fix round 2 of 2 (LAST)

Baseline `2668f8ca`, branch `merge/batch-0883`. **Test fixture / measurement
harness fixes only.** No shipped runtime or installer code changed; the 0.8.83
runtime digest remains `44fa69b96c73eefee062c80a2a2e7bb62637f2e8cca4fd3910fca7caba53925e`.
No release entry, older version, workflow, schema, runtime limit or refusal was changed.

- **SW-3 / RS-B-B4t-0 / RS-B-B4t-10:** `tests/test_install_journal.py:60`
  built through `installer._python()` but loaded the fault-injected native installer
  in the runner process. Linux CI uses toolcache Python for that runner and a real
  copy at `/usr/local/cocolo-python` for installs (`.github/workflows/ci.yml:61`).
  On this Mac the two executable paths resolve to the same Homebrew binary.
  Interpreter identity is part of the immutable bytecode key
  (`bytecode_runtime.py:231`); the runner could neither enumerate the installed
  cache nor find the candidate interpreter folder, so the exact-file walk reported
  `.cocolo-bytecode` before writing a marker. This is a fixture mismatch, rather
  than a platform branch, stale staging directory or directory ordering defect.
- The fixture queries the actual installer interpreter and prefix and uses them
  for in-process hook checks and bytecode identity. It first asserts identical
  Python version, magic and optimization, so fault injection cannot silently
  simulate compilation by a different Python build. All production checks remain
  active. Decision 937's forged-marker, project-configuration, obsolete-cache and
  wrong-interpreter refusal assertions are unchanged and pass.
- **Deterministic macOS red -> green:** copied the runner's actual executable to
  `.test-scratch/ci-toolcache-python` (a file copy, not a symlink), retaining
  `COCOLO_TEST_PYTHON=/opt/homebrew/bin/python3` for real installers. The original
  `test_pending_skips_only_listed_paths_at_the_new_digest` failed with the exact
  CI `.cocolo-bytecode` refusal: [red](install-journal-linux-red.log), 1 / 4.027 s.
  The final module passes all **17 / 77.029 s** with those distinct paths:
  [green](install-journal-linux-green.log). The added witness also forces a
  distinct runner path on every OS and verifies intent, wizard recovery and completion.
- **RS-B-B7-5 is independent:** the [full CI job](https://github.com/Lyderies/CoCoLo/actions/runs/47232237783/job/144702063931)
  reports S3 retirement medians **589.388 / 54.204 ms**, despite equal VM samples
  `[38797,39108,39428]` at 0 / 100,000 tombstones. B3/B4/B5 passed; the measurement
  does not consume install-journal results. [Original numeric evidence](ci0883-b7b-evidence.json)
  also records B2's separate startup overrun, without relabelling it. The retirement
  timer enclosed a Python callback for every SQLite VM instruction
  (`packages/codex-agents/scripts/measure_b7b.py:348`). The harness now measures
  VM counts and wall time on separate fresh ten-result passes, one warm-up plus
  three samples each. Real commits, result/context deletion, failure statuses and
  every limit remain. A new guard in the existing measurement test is
  [red on the old nesting](b7b-counter-red.log), 1 / 1.872 s; the final medians
  are **8.490 / 7.451 ms**, with identical VM samples across tombstone populations.
  CI scheduling/I/O variance can still affect real wall-clock budgets; native
  service-startup measurements remain unmeasured in this socket-denied sandbox.
- Requested serial verification: root `PYTHONPATH=scripts:tests
  COCOLO_SKIP_REAL_PODMAN=1 TMPDIR=<scratch> $PY -B -m unittest
  tests.test_install_journal`: **17 passed / 78.285 s** ([log](install-journal-green.log)).
  From `packages/codex-agents`, the same environment and Python with
  `-m unittest tests.test_b7b_budgets tests.test_runtime_release`: **6 tests OK /
  11.464 s**, one existing socket-startup subtest skipped ([log](b7b-runtime-green.log)).
  `$PY` is the brief's durable `cocolo-tfvenv/bin/python`; every test run used `-B`.
- Existing assertions changed/removed: **none**, as recorded in [assertions.md](assertions.md).
  The new journal witness is catalogued under both existing B4t requirement IDs;
  its module's layer, stage and timing registrations already exist. Catalogue
  regenerated twice byte-identical, SHA-256
  `bb2e357e58580ab2b02bd023ab1c7a76c1baf57d4e25d9c3f00e19acb0271757`
  ([proof](crash-r2-catalogue.log)).
- Serial registry proof, `scripts/parallel_tests.py --module
  root:test_generate_test_metadata --jobs 1`: **5 passed / 7.371 worker seconds**,
  `metadata_errors: []`, `failed_units: []`, no budget failures
  ([log](crash-r2-metadata.log)). Full-repository [Ruff](crash-r2-ruff.log) and
  `git diff --check` are clean. No affected/full run was requested or run; only
  the brief's modules and catalogue metadata check ran. All task-owned test
  sessions and subprocesses returned, and the copied executable/scratch files
  were removed. No commit, live install, push or service change.


## Raw evidence removed (decision 1017)

23 raw evidence file(s) were kept in this folder (2026-12-04): b7b-counter-red.log, b7b-runtime-green.log, ci2-admission-after.log, ci2-admission-before.log, ci2-admission-probe-green.log, ci2-admission-probe.log, ci2-catalogue.log, ci2-codex-final.log, ci2-guards-after.log, ci2-guards-before.log, ci2-journal-after.log, ci2-journal-before.log, ci2-metadata.log, ci2-root-final.log, ci2-s33e-after.log, ci2-s33e-before.log, ci2-sql-deadlines.log, crash-r2-catalogue.log, crash-r2-metadata.log, crash-r2-ruff.log, install-journal-green.log, install-journal-linux-green.log, install-journal-linux-red.log. They held raw test output (red and green runs), timings and affected-test selections for this unit; the results they showed are stated in this unit's other documents. The raw logs are kept privately by the owner and are no longer in the public repository.
