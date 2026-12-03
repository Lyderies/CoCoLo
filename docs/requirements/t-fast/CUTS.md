# T-FAST: where a local full run's time goes, and the cuts

Branch test/t-fast (worktree ~/Code/temp/cocolo-tfast), from version/0.4.0 3810ca84.
Source data: the 0.8.79 full run (`/tmp/claude-501/b79full/timings.json.run.json`, 16 jobs, 18 cores =
6 performance + 12 efficiency): 885 s wall, 10 375 job-seconds, 756 units, 629 modules.

## What the numbers say

- The suite grew: local full runs of 0.8.68-0.8.73 were ~6 000 job-s / ~610 s (docs/batch-08*-full-run
  records); 0.8.79 is 10 375 job-s / 885 s (+73% in ten days). Cutting alone will not hold 7 min unless the
  weekly suite-seconds check (now in CI, `suite_job_seconds_target`) is acted on.
- The machine is CPU-bound during a full run: a 46-unit sample at 16 jobs averaged ~19% idle with
  user+sys = 7.5 cores of waited children alone; sys time is 36% of CPU (process starts, file copies,
  git, fsevents). More jobs will not help; less work will.
- Bytecode is not the cost: two experiments (workers sharing a run-scoped pycache; product processes
  allowed a precompiled cache instead of `pycache_prefix=/dev/null`) moved user CPU by <3% (noise).
- Distribution is flat: the top 45 modules are only 35% of job-seconds; median unit 10 s.
- Scheduling waste: the 17 exclusive merge-library crash campaigns stop all launches while the pool
  drains, once per campaign, then run alone (198 s serial). Simulated on the measured unit times:
  834 s with campaigns as one block vs 1016 s interleaved by size; 636 s with no exclusive campaigns.

## Top 15 cost centres (0.8.79 job-seconds) and the cut for each

| # | Cost centre | Job-s | What it repeats | Cut | Est. saved (local) | Status |
|---|---|---|---|---|---|---|
| 1 | Exclusive crash campaigns `codex:test_merge_library_*` (17) | 198 + ~180 s of drain idling | kill/fault sweeps that must run alone | (a) queue them as one leading block (scheduler only); (b) six large ones CI-only | (a) ~180 s wall (sim); (b) 174 job-s and ~170 s serial wall | DONE (a) 4b2b4563, (b) 4b2b4563 |
| 2 | `root:test_setup_sh` (5 fragments 60-82 s) | 244 | the real setup.sh wizard in a terminal | CI-only (e2e stage; CI pr-e2e + full run it) | 244 job-s | DONE 4b2b4563 |
| 3 | `root:test_e2e_version_jump` | 125 (one 124 s unit = critical path) | one real 0.3.x -> 0.4.0 jump | CI-only (integration shards run it) | 125 job-s, removes the longest unit | DONE 4b2b4563 |
| 4 | `codex:test_bytecode_takeover_native{,_active,_security}` | 170 | real native takeover installs | CI-only (e2e stage) | 170 job-s | DONE 4b2b4563 / c0ec4b3b |
| 5 | `root:test_install*` + `test_install_claude_upgrade*` (12, e2e) | ~450 | real installer per test | CI-only (rest of the e2e stage) | ~450 job-s | DONE c0ec4b3b |
| 6 | `root:test_setup_update*` (16 modules, ~33 tests) | 578 | each test first runs a full wizard install via `installed()` (7.5 s alone, ~15 s loaded) then an update (~8 s) | share one installed project per class: install once in setUpClass into a fixed per-class base path, snapshot it, restore (rmtree + copytree to the same absolute path) per test; absolute paths stay valid. Needs the 2-test split modules merged back per class to pay off | ~250 job-s | PROPOSAL (fixture redesign; the base path is per test today, installs leave running services; needs a builder unit + its review) |
| 7 | `root:test_setup_straight*` (14) | 496 | same `installed()` / `set_up_to_commit()` wizard walk-throughs | same shared-install fixture as #6 | ~200 job-s | PROPOSAL (as #6) |
| 8 | `root:test_setup_wizard*` (20) | 430 | wizard pty flows | review for scenarios unit tests already prove (wizard_direct_driver); CI-only for the rest | up to 430 job-s | PROPOSAL (owner: local runs would then not drive the wizard at all) |
| 9 | `codex:test_project_driver` (29 fragments, 109 tests) | 577 | real dispatch + fake children per test; setUp is only 10% (0.3 s), bodies 2-7 s | none safe found: time is in the flows themselves (dispatch subprocess, child waits). Candidate: the `wait_for` poll interval and fake-child delays (needs per-test review) | ? | PROPOSAL (measure first) |
| 10 | `codex:test_bridge` (9 fragments, 168 tests) | 355 | BridgeTestCase.setUp: 5 git calls + copytree of the 350-file bundle per test (~0.2 s alone) | APFS clone copy (`cp -cR`) saves ~20 ms/test only; a shared read-only bundle would risk cross-test writes | <40 job-s | NOT WORTH IT |
| 11 | `codex:test_write_merge` (10 fragments) | 221 | kill-at-every-file-system-call sweeps: 4 tests = 91 of 144 s alone | move the four sweep tests to a `test_write_merge_sweeps` module and list it CI-only (tests moved, not changed; ids change -> registry update + full run + ruff before push) | ~140 job-s | PROPOSAL (module move) |
| 12 | `codex:test_project_start*` (9) | 308 | real project-host starts | fixture review: one started host per class where tests only read | ? | PROPOSAL (measure first) |
| 13 | `codex:test_run_holds` + `test_active_run_capacity` family | 61 + | setUp 0.53 s of 0.65 s per test (82%): AccountClaimOperationTests fixture chain, ~12 subprocesses + 330-file copy per test | class-level ledger/fixture template (copy one prepared state per test) | ~40 job-s here; more across the account_* family | PROPOSAL (fixture chain shared by many modules; needs a unit) |
| 14 | `codex:test_container_stop` | 67 | one test waits out a 14 s total deadline (`test_a_stop_that_never_answers...`) | inject a shorter total through the existing deadline parameter | ~13 s | PROPOSAL (changes a test input; owner rule: list old -> new) |
| 15 | `codex:test_host_commands` (5) / `test_billing_gate*` (4) / `test_core_api*` (11) | 191 / 174 / 155 | service starts per test | same "one service per class for read-only tests" review | ? | PROPOSAL (measure first) |

No implemented cut removes or alters an assertion: CI still runs every CI-only module (`--include-ci-only`
on every CI stage run, pinned by `test_ci_stages`), and `--module` runs any of them locally.
Requirements proved only by CI-only checks show as not selected in a local run record, never as passing.

## Caveat for the CI-only moves
ci.yml runs on pull requests, pushes to main/tags and nightly; a plain branch push runs nothing. A batch
branch therefore needs an open pull request for CI to run the CI-only modules before install.

## Measured
- Before: 885 s wall (0.8.79 full run, 16 jobs).
- After (one local full run on ef88b81a, 16 jobs, COCOLO_SKIP_REAL_PODMAN=1, 2026-12-03 20:25-20:38): 772 s
  wall, 721 units, 11 929 job-s; 23 CI-only modules listed and skipped; 38 modules reported over budget
  (report-only, exit unaffected). The machine was shared (load average 26-34 from other builders): the
  same modules took 1.30x their 0.8.79 seconds (11 929 vs 9 209 job-s), so this is not a clean number.
  Normalised by that factor: ~595 s, matching the simulation for these cuts (598 s). Estimated on a quiet
  machine: ~10 min, down from 14.75 min. 7 min needs the proposals (#6-#8, #11, #13) or the suite to stop
  growing.
- Failures in that run: root:test_identifiers_parity (machine-only, known) and
  codex:tests.test_s37h2_pool_busy (`run_unavailable` != `run_abandoned`, a load timing; passed alone right
  after). Neither touches T-FAST code.
- Command to rerun: `$PY -B scripts/parallel_tests.py --save-timings <file>` in ~/Code/temp/cocolo-tfast.

## --affected and the coverage map
- The map in ~/Code/temp/cocolo-test-affected is from 2026-11-24 (1b08d463, 329 modules, 2 253 files changed
  since). With it every run selected everything. It now lives shared in the common Git dir
  (`<git-common-dir>/cocolo-test-cache/coverage-map.json`); refresh once on version/0.4.0 after merging this:
  `$PY -B scripts/parallel_tests.py --record-coverage` (a full run under coverage; 521 s for 329 modules on
  11-24, expect ~20-25 min now). Until then a stale map still selects widely (Python changed since the map
  counts), but no longer falls back to a full run for docs, workflows, metadata, new files or new modules.
- Simulated with the old map re-stamped at 3810ca84: this branch's own diff selects 80 modules plus 266 that
  are only missing from the old map (they vanish after a refresh).

## Coordinator decisions 2026-12-03 (all five yes) - status
1. Shared real install per class in setup_update*/setup_straight*: DEFERRED (coordinator). The runner splits
   these modules into one process per test, so sharing saves at most one install in 13 modules; the
   fixture-correctness test hung on its first run. Work kept, uncommitted, as
   ~/Code/temp/cocolo-tfast/docs/requirements/t-fast/decision-1-shared-install.patch (snapshot restore to the same
   absolute paths, pre-install state check, keep-together runner list, stub fixture tests).
2. setup_wizard pty flows CI-only: DONE c054f8d6 - 14 test_setup_wizard_direct* + test_setup_wizard_progress,
   ~446 job-s off a local full run (0.8.79 numbers); the cheap wizard unit modules stay local.
3. write_merge sweeps: DONE 1b1dfeaa - four tests moved verbatim to test_write_merge_sweeps (CI-only).
   Measured: test_write_merge 94.5 job-s (0.8.79 full run 220.6; 144 s alone before), sweeps 111.7 job-s;
   70 tests before and after; assertion_diff: 42 removed / 2 re-scoped in test_write_merge = 40 added in the
   new module (the 2 are points() helper asserts now under CrashRecoveryWorkspace). Debt ceiling 247.71 split
   113.4 + 134.31.
4. run_holds/account family: per test, setUp is ~80% (0.77 of 0.96 s): the 350-file bundle copy (~0.2 s
   under load), provider observation (~0.3 s, product code) and five git processes (~0.09 s). A whole-fixture
   snapshot would mean splitting BridgeTestCase.setUp (base of ~480 tests plus the account chain) into file
   building and object opening; not done. DONE instead (safe, no assertion touched): the git project every
   BridgeTestCase built with five git processes is built once per process and copied whole. Alternating A/B
   of 40 setUps x3 under shared load: 0.30/0.36/0.41 s after vs 0.41/0.41/0.54 s before, ~0.05-0.13 s per
   setUp; ~900 setUps per full run (484 direct + the account fixture chain) = ~70-110 job-s. Whole-module
   timings on this machine were unusable (load average 30-52 from other builders); the 12 family modules plus
   test_bridge pass.
5. container_stop 14 s wait: NOT DONE by the decision's own condition - the deadline is the product constant
   process_tree.WATCHDOG_STOP_TOTAL_SECONDS (17 s) read inside the separate watchdog process, not a parameter;
   shortening it would need a product change. No assertion touched.
