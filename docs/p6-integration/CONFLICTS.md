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
