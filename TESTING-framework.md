# Test framework after test reset A

Decisions 125 and 126 retire homemade fingerprint and approval governance. Preflight
runs guarded discovery, validates stage/layer declarations, declared requirement tags,
source/catalogue links, golden-helper usage in fully tagged modules, and entrypoints.
It does not hash test implementations, fixtures, helpers or values, replay approvals or
release bookkeeping, inspect historical budget debt, or require a trusted base.
`--base` remains accepted because existing CI jobs pass it.

Use the prepared test interpreter and the ordinary runner:

```
python -B scripts/parallel_tests.py --base b531844030fa619c1f62ddd6c092ebc2ea4fca38 --module root:test_test_framework
python -B scripts/parallel_tests.py --save-timings /tmp/cocolo-tests.json
```

Use at most ten selected modules per focused run. The primary runs one quiet full run
at the default job count, with no competing test or review load. Record the printed
`preflight_seconds` (acceptance: below 60 seconds); C13's known load flake is the only
accepted full-run failure. Record socket tests blocked by the local sandbox separately.

## Which tests to run

Builder command (owner process 2026-12-03, PROCESS-0.4.0-builds.md): your requirement's
modules by name, then `python -B scripts/parallel_tests.py --affected BASE`, with BASE the
commit before your changes. No full runs by builders; CI on push is the full verification.

Time budgets are REPORT-ONLY locally: an over-budget module prints
`OVER BUDGET (report-only): ...` and is in the run record's `budget_failures`, but the exit
status is unaffected, so local runs may overlap. CI enforces them: every invocation in
`.github/workflows/ci.yml` passes `--enforce-budgets` (`COCOLO_ENFORCE_BUDGETS=1` does the same).

CI budget policy (`scripts/test-budget-policy.json`, T-FAST 2026-12-03): GitHub runners are slower and
noisy, so an enforcing run compares each module with its layer budget or debt ceiling times
`ci_factor` (3.0; recalibrated 2026-12-15 from CI run 8: CI/local seconds of 397 Linux modules with local >= 5 s, median 1.37, p75 1.97, p90 3.00; the earlier 2.0 was measured on the modules that flapped on 2026-12-03). One run fails a module only
above `fail_once_over` (1.5) times that limit; a module merely over the limit is reported
(`OVER CI LIMIT (reported ...)`) and recorded. The requirements job judges every enforced record
(`--budget-records`: both systems, every ci-profile stage; the release-replay job keeps the soak
profile's own `budget-history-soak`), with shard records first combined
into whole-module totals, under keys that keep platform and profile (`Linux/ci:codex:tests.test_x`).
It keeps the run's over-limit list as the `budget-history` artifact; `scripts/budget_history.py` fetches
the newest earlier completed run on the branch that kept one (looking back 20 runs), failing closed on
any gh error; an empty history is written only for a verified bootstrap, which the gate prints
(`BUDGET HISTORY: ...`). A missing or malformed history file fails the gate. A key over the limit in
two consecutive CI runs fails.
Weekly (Monday's nightly run) the same job passes `--suite-target`: the total job seconds of the
unit, integration and e2e records must stay under `suite_job_seconds_target`; other runs report it
(`SUITE JOB SECONDS: ...`).

CI-only modules: `scripts/test-ci-only.json` lists (with a reason each) the long real-install/e2e
modules and the large exclusive crash campaigns that CI already runs. A local full, stage or
`--affected` run prints `CI-ONLY (not run locally ...)` for each and skips it; `--module` still runs a
named one, and every CI stage run passes `--include-ci-only`. The exclusive crash campaigns that do
run locally start first, as one block, so the pool drains once instead of once per campaign.

The coverage map: `--affected` reads `.cocolo-test-cache/coverage-map.json` in the worktree, or,
when that is missing, the shared copy in the repository's common Git directory
(`<git-common-dir>/cocolo-test-cache/coverage-map.json`), so one refresh serves every worktree.
`--record-coverage` writes both. Refresh it on the integration head (version/0.4.0) after each
merge batch: `python -B scripts/parallel_tests.py --record-coverage` (a full run under coverage;
521 s for 329 modules on 2026-11-24, expect about 20-25 minutes for today's ~630 modules at 16 jobs).
Selection rules (T-FAST, 2026-12-03):
- The branch's own changes are diffed from `git merge-base BASE HEAD`, so a BASE tip that moved on
  never counts other builders' files. Python files changed since the map's commit also count (an
  older map cannot hide dependencies), so a stale map still selects widely: refresh it.
- Run-control metadata (`scripts/test-requirements.json`, `test-timings.json`, `test-budget-debt*.json`,
  `test-ci-only.json`, `tests/requirements/*.json`, all validated by every run's preflight), documents
  and evidence (`docs/`, `measurements/`, `images/`, `reviews/`, top-level `.md`/`.txt`/`.json`) and
  workflows (`.github/`) select only the modules whose source names the file (or `.github`).
- `scripts/test-layers.json` and `scripts/test-stages.json` select the modules whose entries were added,
  removed or changed (compared with the merge-base); `test-timings.json` only schedules, so it selects
  its readers (the framework tests) as the other run-control metadata does.
- A new or never-recorded Python file anywhere forces the full set (folder readers such as test helpers
  that list test names, installers and hash manifests cannot be seen from imports), except a brand-new
  test module that nothing imports: it runs itself. A module added after the map runs itself.
- Modules that start children with a reduced environment run on any change to non-test Python code.
- Any other non-Python change (fixtures, shell, config under `scripts/`, `packages/`, `tests/`,
  `setup.sh`, `requirements*`) still forces a full run.

`--affected` selects changed test modules and modules that executed changed files, including
dependencies reached through fixtures and child Python processes, and prints each reason. A full run
follows from missing or invalid coverage data, a map commit outside HEAD's ancestry, a never-recorded
Python file (except a new, unimported test module), or a non-Python change outside the exceptions
listed above.

One local full run right before asking the owner to install: `python -B scripts/parallel_tests.py`.
Refresh the ignored `.cocolo-test-cache/coverage-map.json` with a full
`python -B scripts/parallel_tests.py --record-coverage` run. This uses the pinned
coverage.py subprocess patch and reports its wall time, including preflight. The map
contains HEAD and each test module's executed repository-relative files. Ordinary and
affected runs do not enable coverage. Recording preserves each worker's short TMPDIR.

The runner retains unittest, per-worker temporary directories and stripped environments,
module/stage selection, five resource layers, process/socket/sleep guards, hard timeouts,
Hypothesis profiles, golden provenance, exclusive crash-campaign scheduling, complete
module budgets (enforced in CI, report-only locally), and disjoint complete shard/combine checks. The single budget-debt
authority retains measured limits; changes receive ordinary review. No tests
or helpers need a legacy-baseline migration to be edited.

## Release-gate replays (soak layer)

Modules whose proof is a long replay are in the `soak` layer (`scripts/test-layers.json`): the default
`ci` and `dev` profiles, and so every local full run and `--affected` run, skip them; their requirement
checks then report as unselected, never as passing. They stay mandatory at the release-end gate and in CI's
`release-replay` job (main, tags and the nightly run; a failure fails the run). Run them by name:
`python -B scripts/parallel_tests.py --profile soak --module codex:tests.test_reply_shape_live`. Under
`--profile soak` the worker timeout defaults to the soak budget (900 s) instead of 600 s. Today the list is
`codex:tests.test_reply_shape_live` (decision 175, LR-1 / RS-B-B4m-2, about 10 minutes; its replayed drivers
run against the fake provider clients only). `codex:tests.test_merge_library_soak` is the local-routing
fault-sweep campaign (TF-18) and is not part of CI.

Requirements without evidence have state `no_evidence`; skipped proofs have state `only_skipped`.
Run records contain `<state>_requirement_count` and `<state>_requirement_ids`, and the summary
lists both states. Normal runs report them; `--requirement-gate ... --release` fails on either
state for any active requirement, and still rejects planned requirements (owner 977).
Inactive states must be explicit in the requirement's source. Reports separate `product_requirements`
from `meta_requirements`. Tagged tests still validate IDs, source statements
and reciprocal links. Executed failed coverage and worker, metadata and budget failures
remain failures. Coverage is a report of what ran; an unselected check is not passing.
`test_e2e_requirements` validates the lifecycle catalogue schema and any declared links;
an empty check list is allowed. Stage-combine validation still detects missing or
incompatible execution records and linked checks that did not pass.

Lifecycle-only proof requires an executed lifecycle report from the same `COCOLO_TEST_RUN_ID`.
Pass it to the gate with `--lifecycle-evidence report.json`; declared links or a green requirement
summary without executed check entries do not establish evidence. Any supplied failed lifecycle
check also prevents its requirement from being demonstrated.

S13 B1 and its measured slowdown control carry `@performance`. Ordinary runner invocations omit
them; `python -B scripts/parallel_tests.py --stage performance --jobs 1` runs them on demand.
`.github/workflows/performance.yml` runs that stage nightly and on manual dispatch, retaining its
outcomes. The actual 5 ms bounds remain enforced without the ordinary CI timing multiplier.
Direct `python -m unittest tests.test_s13_budgets` still executes every check in the module.

`.github/CODEOWNERS` assigns owner review for root/package tests, runner/framework/worker
sources, assertion-diff and `.github/`. The new `assertion-diff` CI job reports added,
removed and changed assert expressions and deleted test methods between commits using
only the Python standard library. It never fails the build. Existing CI job and step
names remain intact. Locally: `python -B scripts/assertion_diff.py BASE HEAD`.
The report covers Python files under tests directories, including shared test helpers;
changes are paired within the same lexical scope, and syntax errors appear in the report.

Run records go to a temporary directory by default, an explicit `COCOLO_TEST_RUN_RECORD`,
or beside `--save-timings`. CI retains them as artifacts. `measurements/` is ignored
and removed from the tracked tree. The primary must tag the last commit containing it
as `measurements-0.8.52` (the starting HEAD is `36b7ef5f`) before committing this removal.
See REMOVED-CHECKS-test-reset.md for the complete removal/replacement ledger.

Known limits of affected selection (review of step 4): tests that only read source files as text (scanners) are
selected through their own file or an "unseen file" full run, not through coverage; modules that fail under
coverage or start children with a reduced environment are selected on every Python change. Any non-Python change
except Markdown outside tests/ runs everything. The reduced-environment check reads only the module's own source: an env dict built in a helper is not seen. The full run before every merge and install stays the backstop.

## Phase A1 runner custody (owner 977)

The sole budget-debt authority is `scripts/test-budget-debt-0850.json`. Phase A1 merged
both former files using the lower ceiling for each overlapping module, retaining every
unique entry; there is no fallback path. Discovery and inventory each have a 60-second
subprocess timeout and report the suite name on failure.

The parent translates GitHub CI into `COCOLO_TEST_CI=1`; workers and nested runners read
that control instead of GitHub platform variables. The environment guard scans literal
`os.environ`/`getenv` reads, including import aliases, in all test modules. Three explicit
fixture-local reads are exempt: install's isolated XDG_STATE_HOME, verified-bytecode's
COCOLO_SETUP_COMPILED and billing-gate's synthetic ANTHROPIC_API_KEY. These are supplied
inside the tests and are never inherited from the launching shell. Four existing benign
test opt-in controls are now explicitly allowlisted rather than silently dropped.

Automatic `--jobs` is max(1, min(cpu-2, available RAM / worker RSS reservation)). The
recorded initial reservation is 1024 MiB per worker (`DEFAULT_WORKER_RSS_MIB`), including
headroom for descendants. `--worker-rss-mib` supplies a measured reservation for another
machine/workload. Each completed worker records its measured `peak_rss_bytes` in the run
record for calibration. The Phase A1 named run measured worker peaks of 44–138 MiB;
the sequential named-process checks peaked at 163 MiB (171147264 bytes, macOS
getrusage). The 1024 MiB initial reservation rounds up with headroom for descendants
and heavier modules. This initial reservation is conservative, not a claim that the
small runner fixtures represent the heaviest modules. If available RAM cannot be read,
auto-sizing falls back to one worker. Explicit `--jobs` remains authoritative.
A full/stage/affected run refuses current free memory below 20%
(`MIN_FREE_MEMORY_PERCENT`): macOS uses `memory_pressure -Q`'s system-wide free
percentage; Linux uses `/proc/meminfo` MemAvailable / MemTotal. Stale swap usage
alone never refuses (decision 1003). Unreadable or invalid telemetry still skips the
heavy run with a plain refusal (decision 999). `--ignore-memory-check` is the
explicit CI override, with `--ignore-swap` retained as an alias; GitHub Actions
continues to bypass admission automatically.
On the shared Mac, owner decision 943 still requires heavy runs at `--jobs 4`, one at a
time, with no named-module tests in parallel; this supersedes the earlier overlap advice.

A fresh random `COCOLO_TEST_CUSTODY` marks each run, including discovery; a unit token
separates concurrent workers. After each unit, after the worker-group/registered-World
cleanup, and on every run exit, the runner scans initial process environments for the
exact marker, verifies kernel birth identity, stops matching PIDs, rescans and reports
each leak. Nested runners get independent markers and restore their caller's marker.
No executable name or argument pattern grants ownership. Descendants that deliberately
replace their entire environment must still use the existing registered-World mechanism;
marker custody cannot discover a marker that was discarded.

Partial CI reruns remain unsupported: run records carry an attempt-specific invocation
identity and plan digest, but no trusted workflow-run/commit provenance with which to
validate cross-attempt replacement. Accepting a new invocation ID alone would weaken
the gate's existing evidence guarantees. On mixed records the gate now immediately
fails with `rerun the whole workflow (Re-run all jobs)`, before budget processing.
A full rerun's records share the later invocation identity and remain accepted.

## Public evidence policy

Store raw timings, `.run.json` records, logs and red/green/run transcripts outside the repo,
under `$RUNNER_TEMP` in CI or `~/.local/state/cocolo-evidence` locally. Pass an external path to
`parallel_tests.py --save-timings`; its sibling `.run.json` also stays there. Commit only short scrubbed summaries.
`scripts/publish-policy.json` lists prohibited additions and existing files awaiting owner cleanup.
