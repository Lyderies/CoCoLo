# Assertion changes

No pre-existing test assertion was changed or removed. Existing tests and fixture
assertions remain intact. All S32 test assertions are additive.

Round 3: no pre-existing test body or assertion changed from `5e3c4d24`.
The new S32-R3-1 test names the answered-query shortcut that omitted the canonical
record. The original core-API bodies run unchanged through a fixture-only
in-process harness; its deferred wire cases are listed, never counted as passes.

Early new-fixture corrections: use the core's actual `confirm` forwarding scope;
query with `mode=forward`; fake transports return concrete `metered`/`unsent`
values; read orchestration status through its sealed snapshot/report rather than
assuming a SQL `status` column. Lost-reply injection targets the session rollover,
not its preceding capacity check. These correct fixture setup; no product
expectation was weakened.

## Round 2

No assertion present at c64317c4 was changed or removed, including the stale root
DEFERRED assertion described in R2-PRIMARY.md. New R2 tests use the core's `reply`
field (the `text` field is the original question); this new-fixture correction was
made before the recorded baseline red run. Existing fake Codex fixture data changed
`01fake00` to `01face00` so its identifier has the UUID shape required by L2.
The lifetime-cap registry removes the obsolete file-compaction bound, describes
logical id-window retirement, and registers reply truncation; no test assertion changed.

## Primary exception (decision 550)

- tests/test_e2e_core_api.py DEFERRED: OLD {API-1, API-3, API-16, API-17, API-26, API-27, TERM-5, TERM-6, TERM-7, TERM-17}; NEW {API-3, API-26, API-27, TERM-5,
  TERM-17}. S32's requirement is exactly to move API-1/16/17 and TERM-6/7 from deferred to real checks (PLAN-0.4.0-v2 S32 "RQ API-1/16/17 and TERM-6/7 move
  from deferred to checks"); the remaining five stay deferred and the test still requires each to carry a reason.


## Round 4

No assertion present at `5d49869c` was changed or removed. Six additive tests
cover S32-R4-1 and S32-R4-2. Before the baseline red run, new-fixture setup was
corrected to create its PHASE_DONE directory and generate exactly 320/630 bytes;
no assertion was edited. The original core assertions and R3 in-process harness
remain unchanged. Socket-specific cases remain deferred, never counted as passes.

## Decision 669 (primary; P6 integration fix step, resolves docs/p6-integration/CONFLICTS.md C5 option (a))

- Product: every runner git call (runner_core_records `_git` for `_worktrees`/`_files`/`sync_changes`,
  runner `_git_dir`, runner_records `snapshot_git`) goes through `runner_proc.git`: git_plumbing's trusted
  executable, GIT_OPTIONS and GIT_ENVIRONMENT, plus attributes from the empty tree, no system/global attributes,
  `diff.external=`, `--no-ext-diff --no-textconv` on diff, no signature check, no submodule recursion. S32's change
  view (worktrees, status, log, diff) is kept.
- New test module (additive) tests/test_s32_runner_git.py, requirement S32-GIT-HARDENED (tests/requirements/s32.json):
  a real repository with a hostile core.fsmonitor, core.pager, diff.external, textconv, clean filter, gpg.program and
  hooks. Red on the old code: the change view ran `clean`, `external`, `fsmonitor` and the `post-index-change` hook
  (its diff came back empty) and the calls ran bare `git`; green after (nothing runs, the view is complete).
- NOT APPLIED: the decided assertion change in packages/codex-agents/tests/test_git_plumbing.py
  `RepositoryLayoutTests.test_every_call_disables_repository_helpers` (runner modules as a confined exception with
  their own allow-list {rev-parse, worktree, status, log, diff}). The builder's permission check refused editing an
  existing assertion on an agent's decision; it needs the owner's approval or the primary's own edit. Until then the
  test stays red with {worktree, status, log, diff} beyond the four commands.

## Decision 678, builder's own new test

- `packages/codex-agents/tests/test_s32_runner_git.py`
  `test_every_runner_git_call_uses_the_plumbing_executable_options_and_environment` (added by the P6 fix step for
  decision 669, never accepted): old `{'rev-parse', 'worktree', 'status', 'log', 'diff'}` -> new
  `{'rev-parse', 'ls-tree', 'ls-files', 'cat-file', 'rev-list'}`. Reason: decision 676 removed the porcelain reads
  (plumbing-only change view). Its executable, options and environment checks are unchanged. Red before (the old
  set), green after. test_git_plumbing stays unchanged (owner question 670).

## Decision 680 (change view off)

The builder's own never-accepted tests in tests/test_s32_runner_git.py were retired or changed; the full map (each
removed assertion with its replacement) is in docs/p6-integration/FIXES.md "Decision 680". No accepted S32
assertion changed; test_git_plumbing passes unchanged.
