# P6 run-ahead integration: behaviour conflicts (not guessed)

Branch int/p6-runahead in ~/Code/temp/cocolo-p6int. The first feat/s33e-wizard merge (d8d6f403) was ABORTED after
feat/s33d-catalogue (7a714c96) had merged (merge commit 6e801b14), on C1 below.

RESOLVED by DECISION 664 (primary, 2026-11-29): S33e merged last as 43526e3c.
- C1: S33e's supervised launch wins (child, never os.execve; copy removed afterwards). TERM-39.MED-2 kept by starting
  the same verified private copy. Only S33d's syscall assertion changed, to the security property (old -> new in
  docs/requirements/s33d/assertions.md, "decision 664"). Red before the change: OSError Exec format error; green after.
- C2: applied as proposed (lazy module `__getattr__('CATALOGUE_PATH')`, a module-level value wins in read_catalogue()).
- C3: S33d's top-level terminal_plain import kept (S33d's test patches entry.terminal_plain) + S33e's return code.
The original analysis follows.

## C1. scripts/setup_wizard/terminal_release.py `execute()`: exec in place vs supervised child (TRUE CONFLICT)

Both branches add the file (add/add). S33e's copy is S33d 7a714c96 plus the decision-578 cleanup hook
(S33e STATUS.md "Merge the accepted S33d files with this cleanup hook"), but S33e never had S33d's tests.

- S33d side (decision 578 ACCEPTED, TERM-39.MED-2), terminal_release.py:96-110 (int/p6-runahead; os.execve at :110):
  `execute()` writes a private verified copy into a TemporaryDirectory and `os.execve()`s it.
  Pinned by tests/test_s33d_terminal_release.py:117 `test_exec_uses_private_verified_copy_despite_source_rename`
  (patches `terminal_release.os.execve` with a checker that raises InterruptedError and expects InterruptedError
  out of `execute()`; with the S33e code the real `subprocess.run` starts the fake bytes instead -> OSError).
- S33e side (decision 578's residual LOW "each launch leaves a binary copy in TMPDIR (clean-up -> S33e)";
  decision 603 round 2; S33E-CLEANUP, TERM-11), feat/s33e-wizard terminal_release.py:101-124 (supervisor at :119):
  `execute()` sweeps, creates a leased copy, runs it through `terminal_supervisor.run()` (subprocess) and returns
  its exit code; `os.execve` must NOT be called ("execve would discard TemporaryDirectory's finally block").
  Pinned by tests/test_s33e_wizard.py:58 `test_verified_copy_supervisor_cleans_on_exit_and_failure`
  (patches `os.execve` with AssertionError('exec loses cleanup'), expects 130 from a fake subprocess.run) and
  :205 `test_package_entry_propagates_supervised_terminal_exit`.
- No implementation passes both without changing an assertion. Decision needed (primary): S33e's supervisor
  is the decided fix for S33d's LOW, so the likely answer is "S33e wins; S33d's MED-2 exec test is re-read for
  the supervised copy (same verified-copy checks, at subprocess.run instead of execve)" - an assertion change
  that must be mapped in docs/requirements/s33d/assertions.md, which this merge is not allowed to make.

## C2. same file, `CATALOGUE_PATH` (reconcilable, listed with C1 because the merge is held)

- S33d: module constant `CATALOGUE_PATH = Path(__file__).resolve().parents[2] / 'packages/terminal/catalogue.json'`
  (terminal_release.py:14), read by `read_catalogue()`. Tests: tests/test_s33d_terminal_release.py:108 asserts
  `terminal_release.CATALOGUE_PATH == ROOT / 'packages/terminal/catalogue.json'`; :222 and :280
  `patch.object(terminal_release, 'CATALOGUE_PATH', path)` to feed read_catalogue() other files.
- S33e (decision 603 MED-2 / TERM-11.R2.PATH, S33E-CLEANUP): no import-time file I/O (`.resolve()` stats), so the
  path is resolved inside `read_catalogue()`; tests/test_s33e_wizard.py:147
  `test_new_launcher_modules_have_no_import_time_file_io` patches os.stat/os.lstat at import.
- Both can hold: a lazy module attribute (PEP 562 `__getattr__('CATALOGUE_PATH')` returning the resolved path)
  that `read_catalogue()` reads via the module globals first. Not applied because C1 blocks the merge.

## C3. scripts/cocolo-terminal.py (trivial once C1 is decided)

S33d imports `terminal_plain` at top level and ignores `execute()`'s result; S33e imports it lazily (it was absent
on its branch) and returns `execute()`'s exit code (S33e RED-entry-exit -> GREEN). With S33d merged the lazy
import is unnecessary but harmless; `return terminal_release.execute(...)` follows S33e and does not affect S33d's tests.

## F1. Follow-up (later step, NOT fixed in this merge; primary, decision 664)

packages/codex-agents/native-package/.codex/orchestration/codex_agents/client_runtime.py `orchestration_client`
(S37e x S37g, merge da72f816): the close reply's advisory `qa` field comes from `_orchestration_qa(endpoint, scope,
snapshot)`, which reads with the CURRENT runtime `scope`. On a close of an orchestration opened before an update
(S37g's path: `actor` carries the earlier runtime digest, reply has `opened_before_update`), that read may be refused
and the `qa` field silently missing. Neither branch's tests cover the combination.

## C4. codex:tests.test_bridge#5 vs S38-2/S38-4: a child result naming `usage_exhausted` (TRUE CONFLICT, not fixed)

Found by the P6 fix step (docs/p6-integration/FIXES.md, group A). Reproduced on 33cf72bf (full run and alone);
it fails the same way on the S38 tip 610e205b. No code change can satisfy both without changing an assertion.

- Existing assertion (generic invariant, written when `timed_out` was the only host-only execution state):
  packages/codex-agents/tests/test_bridge.py `BridgeLifecycleTests.test_schema_valid_child_axes_always_leave_a_committable_result`
  (locate by method name). It requires (1) every `contracts.EXECUTION_STATES` value to pass `validate_result` for a
  child (`assertEqual(EXECUTION_STATES, {accepted states})`) and (2) every accepted state except `timed_out` to come
  back from dispatch as outcome `result` with no `result_validation_reason_code`. Fails at test_bridge.py:2823
  (execution='usage_exhausted', both verdict/rerouted subtests): 'result' != 'invalid_result'.
- Accepted S38 requirement S38-2/S38-4 (decision 344; S38 STATUS "Child-provided usage-cutoff facts are rejected"):
  `tests/test_s38_usage_recovery.py` `UsageAuthorityTests.test_a_child_cannot_self_report_an_authoritative_usage_cutoff`
  requires `bridge._unrecordable(<child result with execution_state usage_exhausted>)` -> `invalid_result`, and
  `UsageProductBoundaryTests` requires `'usage_exhausted' in contracts.EXECUTION_STATES`.
- Why no code passes both: keeping `usage_exhausted` in EXECUTION_STATES and child-schema-valid is needed by (1);
  then (2) needs outcome `result`, which S38 forbids. Making `validate_result` refuse it breaks (1). Letting dispatch
  answer `result` while `_unrecordable` says `invalid_result` would only game the two tests.
- Proposed resolution (primary decision; an assertion change to map in docs/requirements/s38/assertions.md):
  treat `usage_exhausted` like `timed_out` in that test, i.e. `if candidate["execution_state"] in {"timed_out",
  "usage_exhausted"}: assertEqual("invalid_result", outcome)` with reason `child_set_timeout` for timed_out and
  `contract_validation_failed` for usage_exhausted (the reason bridge.py `_unrecordable` gives today). Optionally a
  fixed reason of its own (e.g. `child_set_usage_cutoff`, like `child_set_timeout`) - that is a NEW validated reason
  code (vocabulary + learning-host-observation schema + record-compatibility modules), so it needs its own decision.

## C5. codex:tests.test_git_plumbing vs the S32 runner's git change sync (TRUE CONFLICT, not fixed)

Found by the P6 fix step (FIXES.md, group C). Failing since the S32 runner base (introduced by c64317c4 "S32 runner
into the package", in a74238da and every later S32/S33/S36 base); passes on 9451a734.

- Existing assertion: packages/codex-agents/tests/test_git_plumbing.py `RepositoryLayoutTests.test_every_call_disables_repository_helpers`
  (locate by method name): every git call in codex_agents/*.py except hardened_git.py and write_merge.py is read-only
  plumbing, `assertLessEqual(set(calls), {"rev-parse", "ls-tree", "cat-file", "config"})` (the M3 rule: plumbing
  only, repository helpers disabled through git_plumbing's GIT_OPTIONS/GIT_ENVIRONMENT).
- S32 (accepted, SW-11/RUN-PKG: the runner packaged as built in orch-rt19) runs plain `git` (no GIT_OPTIONS, the
  user's own config, so a repository's core.fsmonitor or pager settings apply) for the change view the terminal
  shows: runner_core_records.py `_worktrees` (`worktree list --porcelain`), `_files` (`status --porcelain -z`),
  `sync_changes` (`log -n`, `diff HEAD -- path`), and `rev-parse` through raw `orch_proc.run(["git", ...])` in
  runner.py `_git_dir` and runner_records.py `snapshot_git` (the scan reads those as subcommand "git").
  Found set: {worktree, status, log, diff, git} beyond the allowed four.
- Why not fixed here: `status` (staged/unstaged/untracked with ignore rules) has no equivalent in the four allowed
  plumbing commands; rebuilding it from ls-tree + hashing the working tree would change S32's change view (no
  ignore rules, no index state). Hardening the runner's calls alone would not make the test green and changes S32's
  output environment (global config ignored), so it is a behaviour change too.
- Options (primary/owner decision):
  (a) keep S32's view, harden every runner git call (git_plumbing's executable, GIT_OPTIONS, GIT_ENVIRONMENT) and
      list the runner modules as a third confined exception with their own allow-list
      {rev-parse, worktree, status, log, diff}: an assertion change to map;
  (b) keep the assertion, rebuild the runner's change sync on plumbing only (worktrees from `rev-parse
      --git-common-dir` + the worktrees folder, log from `cat-file commit` walks, diff from `cat-file blob` +
      difflib, status from `ls-tree -r` + blob hashing): S32 behaviour change (untracked/ignored and staged state lost).

## Decision 669 (primary): C4 and C5 resolved; status of the two assertion edits

- C4: the proposed resolution with the existing reason codes (usage_exhausted treated like timed_out; reason
  contract_validation_failed; no new code). NOT APPLIED by the fix step: editing that existing assertion in
  tests/test_bridge.py was refused by the builder's permission check (an agent's decision is not the owner's
  approval for an assertion change). The exact edit is in FIXES.md "Decision 669"; test_bridge#5 stays red until the
  primary or the owner applies it.
- C5: option (a). The product half is done (commit 4da82af9: every runner git call hardened, new
  tests.test_s32_runner_git red -> green). The test_git_plumbing allow-list half is NOT APPLIED for the same reason
  (docs/requirements/s32/assertions.md "Decision 669"); that test stays red with {worktree, status, log, diff}.

## Decision 680: C5 closed without an assertion change

The runner's git change view is off (rev-parse only), so test_git_plumbing passes with its existing assertion; the
C5 allow-list edit (owner question 670) is no longer needed. S32c "safe change view" is a later step.
