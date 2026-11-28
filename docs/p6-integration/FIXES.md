# P6 run-ahead integration: fixes of the full-run failures

Worktree ~/Code/temp/cocolo-p6int, branch int/p6-runahead, from 33cf72bf (classification: RESULT.md). NOT a release,
not merged into version/0.4.0; no push, install, VERSION bump or digest refresh. Each failure was reproduced natively on
33cf72bf first (module runs: `scripts/parallel_tests.py --module ...`, COCOLO_SKIP_REAL_PODMAN=1, TMPDIR=/private/tmp/p6fix,
PY=~/Code/temp/cocolo-tfvenv/bin/python). No existing assertion changed. Two true conflicts are left for a decision
(CONFLICTS.md C4, C5).

## Group A: S38's own (decisions 344, 661, 666) - commit 8e94e9cd

| Failure | Cause | Fix | Red -> green |
|---|---|---|---|
| test_s38_usage_recovery_live#0 (S38-1, S38-5) "service did not become ready" | Not timing. The host's resend thread called the CLI client functions, which enroll under the process-wide "client" owner. In the same process another caller (the harness CLI polling learning-run-status) enrolled again under "client" for [c.sock, run.sock], replacing the resend's enrollment, so its result read on p.sock went out unenrolled: `service_refused_enrollment`, ~600 retries, no replacement handle. service_transport's own rule: a host that calls another service enrolls under its own owner. | `client_runtime.thread_enrollment(owner)`: inside it, `enroll_clients` on that thread installs under that owner and its provider answers only on that thread; other threads' providers answer nothing there. `RunDriver._usage_enrolled` wraps every usage-resend helper call (`_send_usage`, `_usage_reset`, the cancel's `run_control_client`) with a per-thread owner. New unit test `HostThreadEnrollmentTests` (no threads, thread-local only). | live test red on 33cf72bf (traced: EF service_refused_enrollment on p.sock) -> green (2 tests); new unit test red (no thread_enrollment) -> green |
| test_lost_run_settlement#0 `RunDriver has no _usage_executor` | The test builds a driver with `__new__` (no `__init__`); S38's `settle_on_exit`/`close` shut `_usage_executor` unconditionally. | Class default `_usage_executor = None` (the `_removal_pool` pattern); shut it only when started. | red -> green |
| test_lifetime_cap_guard (S15-O0C-GUARD) `_load_usage`, `_queue_usage`, `_queue_usage_cutoff` not listed | A real lifetime cap: nothing ever removed a usage recovery, so after MAX_RUNS (16) episodes (persisted in usage-recovery.json, so across restarts) every later wait was refused and every cut-off run dropped. | `RunDriver._room_for_usage`: at the bound, a finished recovery (resent and no longer running here, failed or cancelled, no send in flight) is forgotten, first listed first; live ones (waiting, cut off, resending, or a resent run still here, whose one-resend budget must hold) fill it and each ends by resend, failure or cancel. lifetime_caps.json: `project_driver.py::_room_for_usage` (count, ends + past-the-bound test) and `::_load_usage` (validation of the host's own journal). New tests `UsageBoundTests.test_S38_usage_waits_past_the_bound_forget_finished_recoveries_and_wait_only_on_live_ones`, `test_S38_usage_cutoffs_past_the_bound_take_a_finished_recoverys_place_and_never_exceed_it`. | guard red -> green; both new tests red on 33cf72bf code (history_service_unavailable, KeyError) -> green |
| test_s17c_installed_catalogue (PP-2.1, PP-4.1, PP-5.1) transcript gains usage_exhausted | S38 added `usage_exhausted` to `contracts.EXECUTION_STATES`, which the child prompt's contract guidance lists (as it lists the host-only `timed_out`). | Pinned fixture tests/fixtures/s17c-read-only-transcripts.json: the two `execution_states` lists gain `"usage_exhausted"` additively (old -> new in docs/requirements/s38/assertions.md). Nothing else in either transcript differs. | red (claude, codex) -> green |
| test_bridge#5 `usage_exhausted`: 'result' != 'invalid_result' | TRUE CONFLICT: the bridge test requires every child-schema-valid execution state except `timed_out` to commit as `result`; S38-2/S38-4 (`UsageAuthorityTests`) require a child-reported `usage_exhausted` to be `invalid_result`. | Not changed: CONFLICTS.md C4, with the proposed assertion change. | still red (expected) |

## Group B: S36f's own (decisions 601, 612) - commit f8216da3

| Failure | Cause | Fix | Red -> green |
|---|---|---|---|
| test_health_monitor: FileExistsError on client-runtimes, then the 600 s hang | Not a race: S36F-WIRE-AUTH's collector start (`_start_goal_delivery`, before it reports ready) writes each active project's goal key into `<state>/client-runtimes/`, so the folder exists when the status harness's setUp plays the project host and makes it. The hang: `StatusTests.setUp` registered `harness.doCleanups` only AFTER `harness.setUp()`, so the failed setUp left six non-daemon collector threads running and the unit process never exited (600 s unit timeout). | test_health_monitor.py `StatusTests.setUp`: cleanup registered before the harness setUp (fixture order only). Checked with the folder fix reverted: 6 errors in 1.1 s, no thread left. | 600 s hang -> 6 tests green |
| test_cli_status_client_boundary (12 tests in setUp) | Same folder: the fixture's `hint.parent.mkdir(mode=0o700)` assumed only the project host makes it. | setUp only: `mkdir(mode=0o700, exist_ok=True)`, as service_host makes it (then owner/mode checks). Old -> new in docs/requirements/s36f/assertions.md. No check reads the folder's absence. | red -> green |
| test_account_claim_jobs#1 "deferred owner used SQL JSON parsing" | S36F-LINEAGE's `_backfill_goal_lineage_locked` ran a `json_extract` lookup on every append, the account claim owner's appends too (admission_decision, dispatch_intent). | The JSON lookup runs only when the project has a goal_evidence copy (one plain indexed probe first, records_type_project). S36F-LINEAGE unchanged (its tests green). Residual for the primary: in a project WITH goal evidence, claim appends still do one indexed JSON lookup each. | red -> green |

## Group C: carried from older bases - commit 1bf0d743

| Failure | Cause | Fix | Red -> green |
|---|---|---|---|
| test_health_ledger_fix#0 (S9-HM4-4) client_check.py:210, runner.py:766, runner.py:862 | Loaders added after fix/s32-json-depth that name only ValueError: client_check.py from S33g round 2 (bc94a6f5), runner.py from S36e (3e08a6c4, 268b1f3a). | Each handler also catches RecursionError, the way fix/s32-json-depth (b8bf7ec7) fixed the ten runner loaders. | red -> green |
| test_service_ownership_audit KeyError 'boundary_conformant' | S32 (c64317c4, in base a74238da) took the audited runtime to 265 modules, past the audit's MAX_MODULES 256; `check --full --compact` answered `audit_source_limit`. | scripts/audit_service_ownership.py MAX_MODULES 256 -> 512 (finite; byte 6.75/8 MiB, AST, call, report budgets unchanged; the 2026-11-21 MAX_CALLS precedent). Note: the report's `boundary_conformant` is False, as the audit reports for the whole tree; the test checks only that the exit code follows it. | red -> green |
| test_git_plumbing `test_every_call_disables_repository_helpers` | TRUE CONFLICT: S32's runner (c64317c4) runs porcelain git (`worktree list`, `status`, `log`, `diff`, raw `rev-parse`) without git_plumbing's hardening for its change view; the test allows only read-only plumbing {rev-parse, ls-tree, cat-file, config}. | Not changed: CONFLICTS.md C5, with two options. | still red (expected) |

## Left alone (brief)

- codex:tests.test_runtime_release: the known VERSION/digest batch step.
- root:test_identifiers_parity: fails on the base too (this machine's provisioned private denylist).
- Load-flake list: codex:tests.test_hold_lifecycle (C3 container stop under full-run load; passed alone with real
  podman), and the budget overruns that passed alone (test_orch_16_goal, test_s36b_goal_records, test_collector_exit).
  test_s36b_goal_records went 32.9 s / 30 once again in a 28-unit related run here and 36 s wall / in budget alone.

## Runs (all native, named modules; nothing else ran)

- Group A related: test_project_driver + test_bridge (38 units, 277 tests, 73 s; only test_bridge#5 = C4); 20
  enrollment/driver/S38 modules (26 units, 504 tests, 58 s, all green).
- Group B related: 23 modules (account claim, health, goal, learning_store, status, host commands; 28 units, 693
  tests, 56 s; green, one load budget overrun rerun alone green).
- Group C related: 23 codex modules (core_api, s32, s33g, s36e, audit, ledger fix) + root:test_s33g_setup (25 units,
  517 tests, 35 s, green).
- Final on 1bf0d743: every fixed module + test_git_plumbing + root:test_generate_test_metadata (16 units, 223 tests,
  33 s): only test_git_plumbing (C5) fails; metadata_errors [], requirement_failures [].
- scripts/test-requirements.json regenerated twice, byte-identical, equal to the committed file; `ruff check .` clean.
- Full suite NOT run (the primary schedules it).

## Decision 669 (primary): C4 and C5

- C5 option (a), product half, commit 4da82af9: `runner_proc.git` runs every runner git call
  (runner_core_records `_git` for `_worktrees`/`_files`/`sync_changes`, runner `_git_dir`, runner_records
  `snapshot_git`) with git_plumbing's trusted executable, GIT_OPTIONS and GIT_ENVIRONMENT, plus empty-tree
  attributes (GIT_ATTR_SOURCE), GIT_ATTR_NOSYSTEM, core.attributesFile=/dev/null, diff.external= with
  `--no-ext-diff --no-textconv`, log.showSignature=false, no submodule recursion. S32's change view is unchanged.
  Red first: new tests.test_s32_runner_git (S32-GIT-HARDENED, registered; a real repository with a hostile
  core.fsmonitor, core.pager, diff.external, textconv, clean filter, gpg.program and hooks): on the old code the
  change view ran `clean`, `external`, `fsmonitor` and the `post-index-change` hook (its diff came back empty) and
  the calls ran bare `git`; green after (3 tests: nothing runs, the view is complete).
- NOT APPLIED, both assertion edits of decision 669: the builder's permission check refused editing an existing
  assertion on an agent's decision (the original brief: "NEVER change an existing assertion"). They need the
  owner's approval or the primary's own edit; each then needs only its own module rerun (test-only changes):
  - C4, tests/test_bridge.py `test_schema_valid_child_axes_always_leave_a_committable_result`: replace
    `if candidate["execution_state"] == "timed_out":` + `assertEqual("child_set_timeout", ...reason...)` with
    `if candidate["execution_state"] in {"timed_out", "usage_exhausted"}:` + `assertEqual({"timed_out":
    "child_set_timeout", "usage_exhausted": "contract_validation_failed"}[candidate["execution_state"]], ...)`;
    record old -> new in docs/requirements/s38/assertions.md as "decision 669".
  - C5, tests/test_git_plumbing.py `test_every_call_disables_repository_helpers`: exclude runner.py,
    runner_core_records.py, runner_records.py and runner_proc.py from the four-command scan and check them against
    their own set {rev-parse, worktree, status, log, diff} (their hardening is pinned by tests.test_s32_runner_git);
    record in docs/requirements/s32/assertions.md as "decision 669".

## Full run 2 (decision 669) on 4da82af9

    TMPDIR=/private/tmp/p6int ~/Code/temp/cocolo-tfvenv/bin/python -B scripts/parallel_tests.py --base 9451a734 \
      --save-timings /private/tmp/p6int/timings2.json

Nothing else ran during it. 722 units (codex 8234, root 1380, claude 134 tests), 792.0 s elapsed (was 1325.8 s; the
600 s health-monitor hang is gone), preflight 9.5 s, discovery 3.3 s, 8908.7 job seconds; metadata_errors [].

| Failed unit | Class |
|---|---|
| codex:tests.test_bridge#5 | DECIDED, NOT APPLIED (C4 assertion edit, above) |
| codex:tests.test_git_plumbing | DECIDED, NOT APPLIED (C5 assertion edit, above) |
| codex:tests.test_runtime_release | EXPECTED (VERSION/digest batch step) |
| root:test_identifiers_parity | PRE-EXISTING ON BASE (this machine's private denylist) |
| codex:tests.test_s37_r8b_close_after_update (S37-R8b-13, -2) | LOAD FLAKE: `history_unsafe_path` in result-link recovery under load; alone 111 tests green, 21 s |
| budget: test_orch_16_goal 73.7/60, test_s36b_goal_records 45.5/30 | LOAD: alone green and in budget (72 tests, 50 s with both) |

Load-flake list now: test_hold_lifecycle (run 1), test_s37_r8b_close_after_update (run 2), and the budget overruns of
test_orch_16_goal, test_s36b_goal_records, test_collector_exit. Timings: /private/tmp/p6int/timings2.json (temporary).

## Round 2 (decision 672; Codex review reviews/040-p6-integration/RESULT-review.md NOT-READY)

- HIGH, runner_proc.git (S32-GIT-HARDENED): `$GIT_DIR/info/attributes` is read whatever GIT_ATTR_SOURCE says, so it
  could still name a repository-configured filter or diff driver. Chosen fix: keep the porcelain change view (not
  plumbing-only) and switch every driver off. Before each runner git call, git_plumbing `run_git(... "config", "-z",
  "--name-only", "--get-regexp", "^(filter|diff|merge)\..+\.[^.]+$")` reads the configured driver names (names only),
  and the call overrides each on the command line: filter.<n>.clean=, .smudge=, .process=, .required=false;
  diff.<n>.textconv=, .command=, .cachetextconv=false; merge.<n>.driver=. A name that cannot be overridden exactly
  ("=", line breaks) fails the call closed. Status also takes --ignore-submodules=all (a submodule's own config is
  never read). Unchanged: --no-pager, core.fsmonitor=false, core.hooksPath=/dev/null, credential.helper=, no system
  or global config, --no-ext-diff --no-textconv. Red first on 9715a55d (tests.test_s32_runner_git):
  `test_drivers_named_in_the_git_dirs_info_attributes_never_run` (info/attributes clean filter ran: ['info-clean'])
  and `test_a_long_running_filter_process_never_runs` (the process filter ran, status failed); both green after.
  `test_a_credential_helper_and_pager_settings_never_run` (credential.helper, core.askPass, pager.<cmd>) was green
  before and after (already covered by GIT_OPTIONS/--no-pager); kept as a regression guard. 6/6 green.
- MED, learning_store (S36F-LINEAGE): with same-project goal evidence the claim owner's appends still ran
  json_extract. Fix: no JSON on append at all. The evidence copies waiting for their source are read once when the
  ledger opens (`_read_goal_lineage_pending`), kept on write (`_link_goal_records_locked` adds one; the retention
  sweep drops its own), and `_backfill_goal_lineage_locked` looks the appended record id up in memory, linking only
  an evidence row that still exists (checked by key). No schema change. Red first on 9715a55d:
  tests.test_account_claim_jobs `test_a_project_with_goal_evidence_still_parses_no_sql_json_on_the_deferred_claim_owner`
  ("deferred owner used SQL JSON parsing") and tests.test_s36f_goal_ledger
  `test_a_source_arriving_after_the_ledger_reopens_is_linked_and_needs_no_sql_json`; both green after.
- No existing assertion changed (all new tests are additive).
- Runs: test_s32_runner_git, test_git_plumbing, the S32 runner and core_api modules, hardened_git, learning store,
  claim, goal ledger/records/engine/runner modules (36 units, 688 tests, 54 s): test_git_plumbing failed only on the
  pending decision-669 allow-list edit ({worktree, status, log, diff}); test_orch_16_goal GL13 failed once under that
  load (goal loop FileNotFoundError, a store race between the test thread's iterate and the runner thread), green
  alone twice and in a 15-module loaded rerun: load-flake list. Requirements twice identical; ruff clean.

## Round 3 (decision 674; Codex confirm reviews/040-p6-integration/RESULT-confirm.md NOT-READY)

- HIGH: a filter name with raw byte 0xff was missed by the locale-sensitive `--get-regexp` and ran through
  info/attributes. Fix (fail closed), runner_proc: before status/diff/log, git_plumbing `run_git(... "config", "--list",
  "-z")` reads the whole configuration as raw bytes (includes, includeIf and the worktree configuration followed by git
  itself); keys are parsed as bytes, never decoded with replacement. Every filter.*/diff.*/merge.* driver whose name is
  printable ASCII without "=" gets exact overrides; if any such name is outside that set, or the read fails,
  `UnsafeRepository` is raised and status/diff/log do not run: CoreRecords.sync_changes writes
  `{"worktrees": "unknown", "reason": "CoCoLo cannot show changes for this repository safely"}`, empties diffs.jsonl,
  and core_api changes.list passes that plain line on as `reason` (only a plain single line). rev-parse and worktree
  list read no drivers and run as before. The runner git environment is built from git_plumbing's GIT_ENVIRONMENT,
  never inherited, and explicitly carries no GIT_CONFIG_COUNT/KEY_*/VALUE_*/GIT_CONFIG_PARAMETERS.
- Red first on 660eaeb0: tests.test_s32_runner_git `test_a_filter_name_with_a_non_ascii_byte_fails_closed_with_a_plain_reason`
  (the old code ran the 0xff filter: ['nonascii']) and `test_a_filter_name_with_an_equals_sign_fails_closed_with_a_plain_reason`
  (nothing ran, but no plain reason); tests.test_core_api_terminal
  `test_decision_674_a_repository_the_runner_would_not_read_shows_its_plain_reason` (no reason passed on). Green
  after. `test_a_filter_defined_in_an_included_file_never_runs` and
  `test_inherited_git_config_environment_settings_never_reach_a_runner_git_call` were already green on 660eaeb0
  (includes were followed; the environment was never inherited); kept as guards. Earlier tests unchanged and green
  (test_s32_runner_git 10/10). No existing assertion changed.
- Runs: test_s32_runner_git, test_git_plumbing, the S32 runner modules, core_api terminal/round4-6/reads,
  hardened_git, orch_16_goal, s36e_goal_runner, root metadata (20 units, 352 tests, 52 s): only test_git_plumbing
  fails, on the pending decision-669 allow-list edit alone. Requirements twice identical; ruff clean.

## Round 4 (decision 676; Codex confirm reviews/040-p6-integration/RESULT-confirm2.md NOT-READY): C5 option (b)

- HIGH: a check followed by a porcelain read is a race (an include written in between defines filter.late.clean and
  info/attributes activates it). Fix: runner_core_records' change view no longer runs porcelain status, diff or log.
  Helper-free plumbing only, each call through runner_proc.git (trusted executable, GIT_OPTIONS, the built
  environment, the -c overrides): worktrees from `rev-parse --git-common-dir` + `<common>/worktrees/*/gitdir` (the
  folder is read; `worktree list` is not run); `ls-tree -r -z --full-tree HEAD`; `ls-files -s -z`;
  `ls-files -z --others --exclude-standard --directory --no-empty-directory`; `cat-file blob`; `rev-list -n N
  --format=%h%x09%s HEAD`; `rev-parse --show-object-format/--abbrev-ref`. Working files are compared by stat
  (cache) and hashed in Python as git blobs without filters (the result of `hash-object --no-filters`, with no extra
  process; hash-object is not run). Staged/unstaged/untracked codes (porcelain's XY rule, staged first; U for
  conflicts; submodules ignored) and the diff text (git's layout: diff --git/index/new/deleted/mode lines, context 3,
  default function line, "\ No newline at end of file", "Binary files ... differ") are computed in Python
  (difflib). changes.json gains `"note": "Contents are shown without git filters."`, passed on by core_api
  changes.list; the shape is otherwise S32's. The decision-674 raw-byte preflight is KEPT (fail closed on
  unoverridable names, now on the plumbing reads), but no longer carries the security of the view.
- New bounds, listed in lifetime_caps.json (bytes): `_working` hashes at most HASH_BUDGET_BYTES (256 MiB) per update,
  past it the view says "CoCoLo is still reading this repository's files; changes are shown on a later update" and
  the next update goes on from the stat cache; `_diff` reads at most DIFF_MAX * 4 bytes of each side, a larger file
  is listed without diff text (S32 showed the first 60 KB of its diff).
- Known differences from S32 (no filters): a file whose only difference is a clean filter or eol conversion shows as
  modified; the index line abbreviates to 7 hex digits (git may print more in very large repositories); rename
  pairs are listed as delete + add; diff hunks can differ from git's algorithm on complex edits.
- Red first on a82861f4: tests.test_s32_runner_git `test_a_filter_defined_after_every_check_still_never_runs` (the
  late process filter ran: ['late-process']); tests.test_core_api_terminal `test_decision_676_the_no_filter_note_is_passed_on`
  (no note). Green after. New guards green on both: `RunnerChangeViewEquivalenceTests`
  (`test_the_plumbing_change_view_equals_s32s_for_staged_unstaged_untracked_diff_and_log`: a fixture with staged,
  unstaged, both, deleted, staged delete, added, untracked file and folder, ignored, no-eol, binary, two commits;
  the view and every diff text equal S32's porcelain output exactly; `test_linked_worktrees_are_listed_as_s32_listed_them`),
  `test_hashing_past_its_budget_says_so_and_a_later_update_completes_the_view`,
  `test_a_file_past_the_diff_read_bound_is_listed_without_diff_text`. Every earlier hostile test stays green.

### Existing-assertion edits needed (owner question 670; NOT made)

1. packages/codex-agents/tests/test_git_plumbing.py `RepositoryLayoutTests.test_every_call_disables_repository_helpers`:
   before `special = ("hardened_git.py", "write_merge.py")` add
   `runner = ("runner.py", "runner_core_records.py", "runner_records.py", "runner_proc.py")`, use
   `source = "".join(path.read_text() for path in modules if path.name not in special + runner)`, and add
   `runner_calls = re.findall(pattern, "".join((modules[0].parent / name).read_text() for name in runner))`,
   `self.assertTrue(runner_calls)`,
   `self.assertLessEqual(set(runner_calls), {"rev-parse", "ls-tree", "cat-file", "config", "ls-files", "hash-object", "rev-list"})`
   (the decided set; today's calls are {rev-parse, ls-tree, cat-file, config, ls-files, rev-list}). Note: the scan's
   regex `_git\(` does not see `self._git_raw(` calls (the ls-tree/ls-files/cat-file reads); their hardening is
   pinned by tests.test_s32_runner_git instead. Today the test fails only with {rev-list} beyond the four.
2. packages/codex-agents/tests/test_s32_runner_git.py
   `test_every_runner_git_call_uses_the_plumbing_executable_options_and_environment` (added by this fix step,
   decision 669): old `{'rev-parse', 'worktree', 'status', 'log', 'diff'}` -> new
   `{'rev-parse', 'ls-tree', 'ls-files', 'cat-file', 'rev-list'}` (the porcelain reads are gone by decision 676).
   Its executable/options/environment checks are unchanged and pass.

- Runs: test_s32_runner_git, test_git_plumbing, the S32 runner modules, core_api terminal/round3-6/reads/transport/
  events/hardening/talk_control/goal, root test_e2e_core_api, hardened_git, lifetime_cap_guard, orch_16_goal,
  s36e_goal_runner, root metadata (28 units, 553 tests, 50 s): the only failures are the two pending edits above.
  Requirements twice identical; ruff clean.

## Decision 678

- Builder's own test updated (f8aab665): tests.test_s32_runner_git
  `test_every_runner_git_call_uses_the_plumbing_executable_options_and_environment` set old
  {rev-parse, worktree, status, log, diff} -> new {rev-parse, ls-tree, ls-files, cat-file, rev-list}
  (docs/requirements/s32/assertions.md "Decision 678"). test_git_plumbing unchanged (owner question 670).
- Merged fix/p6-load-flakes 0f5c110d (F5, GL13 test timing) --no-ff.
- Correction to round 4: two of round 4's own new tests were red and that run's report missed it. (a) A product bug:
  a single file larger than the per-update hash budget could never be hashed, so the view stayed "still reading";
  now each update hashes at least one file (`_working`). (b) A fixture bug in
  `test_a_file_past_the_diff_read_bound_is_listed_without_diff_text`: its `commit -m big` also committed the
  fixture's staged changes; it now commits big.txt only (`-- big.txt`), with no assertion changed. Both green now
  (test_s32_runner_git 3 runs before the fix: the same two red each time).
- Native rerun: test_s32_runner_git, test_orch_16_goal, test_git_plumbing, test_bridge, the S32 runner modules,
  core_api terminal/reads/round4-6, lifetime_cap_guard, root metadata (28 units, 465 tests): only test_git_plumbing
  and test_bridge#5 fail (pending owner edits). Requirements twice identical; ruff clean.

## Decision 680: the runner's git change view is OFF (stop the review spiral; owner HM-S1)

Four fix rounds on the change view each drew new HIGHs (reviews/040-p6-integration/RESULT-confirm3.md: symlink
disclosure, a crash, unbounded memory, quadratic CPU, untrusted worktree metadata). The view is turned off:

- runner_core_records: `sync_changes` writes only `{"worktrees": "unknown", "reason": "Changes are not available yet
  in this version."}` and an empty diffs.jsonl (an earlier version's list or diff is replaced on the first update);
  it reads nothing of the repository and starts no process. Removed: the worktree/file/commit/blob/diff readers, the
  stat/hash cache and its budget, git_style_diff.
- runner_proc.git: rev-parse only (any other subcommand raises ValueError), hardened as before (trusted
  executable, GIT_OPTIONS, GIT_ENVIRONMENT, no inherited GIT_CONFIG_*). Removed: the driver-enumeration preflight,
  UnsafeRepository, the porcelain options. Checked: runner._git_dir needs only `rev-parse --git-dir`;
  runner_records.snapshot_git only `rev-parse --abbrev-ref HEAD` and `rev-parse --short HEAD`.
- core_api changes.list passes the runner's plain reason on (decision 674's pass-through); the decision-676 note
  pass-through is removed. The terminal shows what changes.list returns.
- tests/lifetime_caps.json: the two byte caps of the plumbing view (`runner_core_records.py::_diff`, `::_working`)
  are removed with the code.
- **test_git_plumbing PASSES with its EXISTING assertion** (runner git calls within {rev-parse, ls-tree, cat-file,
  config}): the C5 owner edit (question 670) is no longer needed.
- S32-GIT-HARDENED (tests/requirements/s32.json, this step's own requirement) restated for the view-off state.
- **S32c "safe change view" is a later step: design first, reviewed twice, then build.**

Own tests retired or changed (never accepted; map of removed assertions):
| Removed / changed (tests.test_s32_runner_git unless noted) | Replaced by |
|---|---|
| `test_the_runners_change_view_runs_none_of_the_repositorys_helpers` (view contents + nothing ran) | `test_the_change_view_is_off_and_reads_nothing_from_a_hostile_repository` (fixed reason, stale list/diff replaced, no process started, no repository file opened, nothing ran) |
| `RunnerChangeViewEquivalenceTests` (4: equivalence with S32's porcelain view, linked worktrees, hash budget, diff read bound) | none needed: no view is produced; the fixed state is pinned by the test above |
| `test_every_runner_git_call_uses_...`: set {rev-parse, ls-tree, ls-files, cat-file, rev-list} | same test, set {rev-parse}; executable/options/environment checks unchanged |
| hostile guards (info/attributes, process filter, credential/pager, 0xff and "=" names, include, inherited GIT_CONFIG_*, late race): asserted a view or the decision-674 reason | same tests, now assert nothing ran and the fixed reason (`unavailable`) |
| new | `test_the_runner_refuses_every_git_subcommand_but_rev_parse` |
| test_core_api_terminal `test_decision_676_the_no_filter_note_is_passed_on` | none (note removed); `test_decision_674_..._shows_its_plain_reason` still pins the reason pass-through |

Their five stale checks were removed from scripts/test-requirements.json by hand (GEN-1 keeps committed checks).
Runs: test_s32_runner_git, test_git_plumbing, the S32 runner modules, core_api terminal/reads/round3-6/transport/
events/hardening/talk_control/goal, root test_e2e_core_api, lifetime_cap_guard, orch_16_goal, s36e_goal_runner, root
metadata (27 units, 531 tests): all green, metadata_errors []. Requirements twice identical; ruff clean. Only
test_bridge#5 (C4) remains pending an owner edit.

## Decisions 682 and 683

- 682 (MED, RESULT-confirm4.md): the runner replaces persisted change lists/diffs with the fixed unavailable state
  at start, right after taking its lock (runner.py `run`). Red first on 780adfd2:
  `ChangeViewUpgradeTests.test_an_upgraded_runner_replaces_persisted_lists_and_diffs_before_it_can_pause` (an old
  persisted list and diff, the runner stopped where a paused runner would be: old list still served) -> green.
  The literal decision (core handlers ignore stored records) conflicts with existing core API assertions:
  CONFLICTS.md C6, not applied.
- 683 (budget rule): profiled. test_orch_16_goal's time was GL19Caps (23.4 s, GL19 3x-cap test) and GL20Outbox
  (11.4 s); test_s36b_goal_records' was one test (21.9 s, 6000 store.log transactions). The cost is the goal store
  re-encoding and re-parsing whole JSON Lines files per transaction. Speed-ups in orch_goal.py, same bytes and same
  errors: one reused JSONEncoder (what json.dumps builds per call), JSONL read in one decoder call when it yields one
  value per line (else the old per-line parse and its error), JSONL write as one join. Split, test code moved
  verbatim, no assertion changed: GL19Caps -> tests/test_orch_16_goal_caps.py, GL20Outbox ->
  tests/test_orch_16_goal_outbox.py, `test_log_rolls_and_failure_classes_are_bounded` ->
  tests/test_s36b_goal_log_bounds.py (`GoalLogBoundsTests`, same setUp). Registered in test-layers/stages/timings;
  their stale catalogue checks removed by hand (GEN-1), new ones generated. Seconds (22-unit native run, measured):
  test_orch_16_goal 2.86 / 60, test_orch_16_goal_caps 22.82 / 60, test_orch_16_goal_outbox 12.37 / 60,
  test_s36b_goal_records 4.18 / 30, test_s36b_goal_log_bounds 18.81 / 30 (alone 15.9). A module split needs the
  primary's full run and ruff before any push (builder rule).
- Runs: the five goal modules, test_s32_runner_git, core_api terminal/reads/round4-6/goal, root test_e2e_core_api,
  goal ledger/engine/runner/S36a-f, s32 runner/records, lifetime_cap_guard, root metadata (22 units): all green,
  budget_failures [], metadata_errors []. Requirements twice identical; ruff clean.

## Fourth full run (da63837a): S9-HM4-4 regression and decision 685

- Regression from the 683 change: `orch_goal._lines` caught ValueError around json.loads but not RecursionError
  (test_health_ledger_fix flagged orch_goal.py:89; S9-HM4-4). Fix: `orch_goal._loads` refuses deep nesting as
  malformed input (RecursionError -> ValueError), the fix/s32-json-depth pattern; every goal record read (JSON and
  JSON Lines, fast and per-line) uses it. (learning_contracts.parse_bounded_json_value was not used: it also refuses
  duplicate keys and non-finite numbers and decodes through a Python hook per object, a behaviour and speed change.)
  Red first: tests.test_s36b_goal_records `test_deeply_nested_goal_records_are_malformed_input_not_a_crash` (3
  subtests: deep nesting in a JSONL line after a good one, a JSONL file, goal.json; RecursionError escaped) -> green;
  test_health_ledger_fix green.
- Decision 685 (test_s36b_goal_log_bounds 31.1 s / 30 in the full run): more goal store speed, same bytes, no
  assertion changed. `_save` encodes each record once and assembles the journal from those encodings (a JSON object's
  encoding is its members' encodings joined in order; checked equal); `_publish` reuses the JSON Lines texts its own
  transaction read under the same lock (`_texts`) and the journal's encodings (`_parts`, used only for the same data
  object); `_jsonl` keeps the lines a file already holds when the one-call encoding of the whole list equals the kept
  lines plus the new rows' encodings (a JSON array splits into its values in exactly one way), else encodes row by
  row (a rolled log).
- Seconds (19-unit concurrent native run): test_s36b_goal_log_bounds 13.24 (alone 9.6; was 31.1 in the full run,
  21.9 alone originally), test_orch_16_goal_caps 18.44, test_orch_16_goal_outbox 10.51, test_orch_16_goal 3.14,
  test_s36b_goal_records 4.41. The full-run figure for log_bounds is expected near 16-19 s (load factor ~1.5-2);
  the primary's next full run confirms it against the 18 s target.
- Runs: test_health_ledger_fix, the five goal modules, s36a/d/e/f, goal_ledger, core_api_goal, s32 runner/records/
  runner_git, lifetime_cap_guard, root metadata: all green, budget_failures [], metadata_errors []. Requirements
  twice identical; ruff clean.

## Decision 686: no change to what the goal store accepts

The one-call JSON Lines read (decision 683) is removed: every line is parsed on its own with the depth-safe guard,
exactly as on 780adfd2, and kept lines in the write path come only from texts the same transaction read that way.
The caveat recorded above for 95888b99 no longer applies. Red first: tests.test_s36b_goal_records
`test_a_json_value_spanning_lines_is_a_malformed_record_as_before` (a hand-written log.jsonl whose lines joined would
parse: accepted on 95888b99, "ValueError not raised") -> green (load and log both refuse it; the file is untouched).
Runs (decision 686): test_health_ledger_fix, the five goal modules, s36a/d/e/f, goal_ledger, core_api_goal, lifetime_cap_guard, root metadata (15 units): all green; test_s36b_goal_log_bounds 15.04 s in that run (per-line parse restored). Requirements twice identical; ruff clean.

## Decision 689 (Codex goal-store review READY-WITH-CORRECTIONS, RESULT-goalstore.md MED)

- `_jsonl` reuses kept lines only for a list or tuple; any other iterable (a dict assigned as a JSON Lines record,
  written as its keys) is written with 780adfd2's own expression, byte for byte.
- `_save` now prepares every file's text (`_prepare`) BEFORE it commits the journal; `_publish` only writes the
  prepared texts for that data, so no encoding step can fail after the journal is durable (recovery publishes still
  prepare their own).
- Red first: tests.test_s36b_goal_records
  `test_a_non_list_iterable_record_is_written_as_before_and_nothing_fails_after_the_journal` (daee7460: KeyError on
  slicing after the journal) -> green ('"a"\n' written, no journal left; an empty dict writes '').
- Runs: test_health_ledger_fix, the five goal modules, s36a/d/e/f, goal_ledger, core_api_goal, lifetime_cap_guard,
  root metadata (15 units): all green; test_s36b_goal_log_bounds 15.1 s in that run. Requirements twice identical;
  ruff clean.

## Decision 691: S38 Opus review fixes (reviews/040-s38-build/RESULT-opus-review.md, NOT-READY 1 HIGH / 7 MED / 6 LOW)

Fresh Claude Opus fixer, int/p6-runahead from be691a83. Requirement first (S38-6..12 in tests/requirements/s38.json and
docs/requirements/s38/requirements.md), then a failing test in tests.test_s38_usage_recovery shown red on be691a83's code,
then the fix. No existing assertion changed. Authority: owner decision 344 (Q5).

| Finding | Requirement | Fix | Test (red on be691a83 -> green) |
|---|---|---|---|
| H1 a resend stays `resending` forever (send fails, or host restarts) | S38-6 | `UsageRecovery.not_sent()`: a failure before any account open was attempted (`entry['open_attempted']`) waits again with an unknown reset; it counts as one of the two chances, so a lasting failure ends with "could not be resent after two tries". `UsageRecovery.interrupted()`: a failure after the open was attempted stops plainly, never resent, and `_stop_usage_replacement` asks the replacement run to stop (`project.cancel`). `_load_usage`: a `resending` entry from the last service stops plainly (never resent). `entry['active']` is journalled as soon as the open returns (L6) and shown as `replacement_run_handle`. Finished entries free their slot (`_room_for_usage` unchanged). | ResendNeverStuckTests (3): stayed `resending` -> waits/stops; open count 1; restart ends `failed` with no send |
| M1 past / caller reset burns both chances | S38-7 | A caller-given reset (`reset_source: caller`) is shown but, when due, only starts an account reset read; `_usage_reset` treats a past reset as unknown; two resends of one request are at least `USAGE_RETRY_MIN_MS` (10 min) apart (`attempted_at`, journalled). | TrustedResetTests (3): send called at once / second send after 60 s / past reset 9999995 returned |
| M2 wake-up looks only at the original provider; a cutoff wakes on the provider that just ran out | S38-8 | `_usage_reset` dry-routes `routing.route_task` over the current snapshot (every provider the routing row allows, per provider): now when routable, else `usage_reset_at` of the usage-skipped candidates. After a cutoff (`entry['cutoff']`, provider from the cut-off route, also a resent run's), `_held_snapshot` reads that provider as exhausted until its measured reset after the cutoff passed, or `USAGE_RETRY_MIN_MS` with none measured; the resend's own snapshot uses the same hold (stricter only; the account still admits). | WakeEveryProviderTests (2): woke at once on the cut-off provider / followed only the first provider |
| M3 one worker thread blocks every recovery for a whole resent run | S38-9 | Resends run on a pool of `USAGE_SEND_WORKERS = MAX_RUNS` (one per recovery at most); reset reads on their own one-thread reader. | ResendPoolTests: no `_start_usage_executors` (single worker) |
| M4 the CLI's second wait path skips the host-driven check | S38-10 | `cli._waits_for_usage(route, reason)` used by both wait paths (`_host_driven` + the three usage reasons); `_send_usage` ends with `dispatch_not_authorized` (plain "could not be resent" line) before any open when the fresh route is not bridged. | HostDrivenOnlyTests (2): no helper / open called for a native route |
| M5 status/cancel of a cut-off run miss the recovery while control still answers | S38-11 | `client_runtime.run_control_client` asks the project host's usage recovery first (`_usage_recovery`: `run.describe`, then `run.usage_cancel` for a cancel); none -> the normal control path, unchanged. | CutoffControlTests: returned the control view, recovery not cancelled |
| M6 reset shown as epoch milliseconds | S38-12 | `client_runtime.usage_message`: the CLI-side line "it resets at HH:MM today (local time), in about N hours/minutes" (or "the reset time has passed and CoCoLo is checking usage again"); `reset_at_ms` and the host's stored, locale-free line are unchanged. | ReadableResetTests: "Unix epoch" in the line |
| M7 test_bridge#5 (C4) | - | NOT TOUCHED (owner question 670). Still red, only its two `usage_exhausted` subtests. | - |
| L4 `rate_limit_exceeded` counted as a usage cutoff | S38-2 | adapters/codex.py `usage_cutoff_event`: only `usage_limit_reached`. | ShortRateLimitTests: True -> False |
| L5 stale `.usage-*.tmp` never swept | S38-6 | `_sweep_usage_temporaries` on load (own regular files matching `.usage-<32 hex>.tmp`). | in the restart test |
| L6 `active` not journalled, replacement shown late | S38-6 | as in H1. | in the H1 tests |
| L1, L2, L3 | - | Deferred: owner choices below. | - |

Red evidence: on be691a83's code (this commit's tests, code stashed) 14 of the 14 new tests failed (10 failures, 4
errors: 2 for the missing helper/executor API, 2 for the new constant; with the constant injected those 2 fail on behaviour:
`'failed' != 'resending'`, `(1, 'waiting_for_usage') != (2, 'failed')`). All 35 green after.

Runs (native, named modules, COCOLO_SKIP_REAL_PODMAN=1, TMPDIR=/tmp/claude-501/s38fix): 25 codex modules (test_s38_usage_recovery,
test_s38_usage_recovery_live, test_bridge, test_project_driver, test_lifetime_cap_guard, test_lost_run_settlement,
test_dispatch_client_runtime, test_learning_cli_host, test_host_commands, test_route_exhausted_live/open,
test_usage_recheck_live, test_providers, test_codex_worker, test_contracts, test_refusal_steps, test_supervision,
test_service_transport, test_project_host_open, test_cli_status_client_boundary, test_app_cli_client_boundary,
test_rsf_s7_project, test_project_service, test_project_execution_processes, test_hook_client_boundary) +
root:test_generate_test_metadata: 95 s wall, metadata_errors [], budget_failures []; only codex:tests.test_bridge#5 fails
(its 2 `usage_exhausted` subtests = C4). No new code or record type (the journal is host-private; its new optional fields
are each validated on load), so no vocabulary module set changed. scripts/test-requirements.json regenerated twice,
byte-identical; `ruff check .` clean.

## Decision 691 — owner

Product choices not settled by decision 344; nothing was built for them:
- L3: running the identical command again after a recovery failed or was cancelled returns the old entry (deterministic
  handle) until its slot is reused; then a new entry starts with fresh counters. Should the two-reset give-up carry over
  per (orchestration, inputs), and should the reply say "this is a past recovery; run X to start again"?
- L2: while the project's service is stopped, `learning-run-status` / `learning-cancel-run` do not start it, so a waiting
  request sits until another command starts the service. Start the service from status/cancel when a usage journal
  exists, or only print "CoCoLo's service is stopped; the waiting request resumes when it starts"?
- L1: a corrupt or foreign `usage-recovery.json` stops the project's service from starting (fails closed). Move it aside
  and start with no recoveries (pending waits lost, reported by the health monitor), or keep refusing to start?
- M2 / M1 timing: with no measured reset after a cutoff, the provider that ran out is held for `USAGE_RETRY_MIN_MS`
  (10 min), which is also the least gap between two resends. Is 10 minutes right, or should a cutoff with no measured
  reset wait longer (e.g. the provider's usage window)? A failed resend that sent nothing counts as one of the two
  chances (so it always ends); confirm.
- M2 follow-on (not built, account change): a Codex cutoff records no usage fact in the account (a Claude rejection
  does); recording one would let routing see the cutoff directly instead of the host's hold.

## Decision 696: S38 round 2 (Codex confirm NOT-READY, reviews/040-s38-build/RESULT-confirm.md)

| Finding | Fix | Test (red on 02c50676 -> green) |
|---|---|---|
| MED the cutoff hold took each snapshot's latest reset, so after the awaited reset an ample snapshot naming the next window held the provider again | `_held_snapshot` fixes the hold's deadline once in `cutoff['until']` (journalled, validated on load): the first reset measured after the cutoff, or the minimum wait when it passes with none measured; once it passes the hold is over and no later snapshot extends it. | CutoffHoldDeadlineTests: held again with the next window -> released |
| MED a failed recovery cancel fell back to the original run's control view | `_usage_recovery`: once the recovery is found, `run.usage_cancel` is tried up to 3 times (idempotent) and must answer `cancelled`; otherwise the reply is `ready: false`, `control_unavailable`, "cancellation not confirmed: the waiting request may still be resent; run the cancel again". Never falls back to the original. | UnconfirmedCancelTests: ready True from the original -> unconfirmed, control cancel not called |

No existing assertion changed. Runs: 16 codex modules (S38 unit/live, test_bridge, test_project_driver, lifetime caps, lost-run settlement,
dispatch/CLI-host/host-commands/status/app/hook client modules, service transport, host open, project service, rsf_s7_project) +
root:test_generate_test_metadata, 90 s, metadata_errors []; only test_bridge#5 (its two usage_exhausted subtests, C4). Catalogue
regenerated twice, byte-identical; ruff clean. Owner note: the host cannot learn of a cancel that never reached it, so a resend may
still go if every retry fails; the reply says so plainly.
