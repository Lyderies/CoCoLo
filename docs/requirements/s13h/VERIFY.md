# S13h verification (final verdict on 4224e587)

Verifier: separate clean checkouts (not the builder worktree), test Python 3.14.7, macOS, TMPDIR short under /tmp,
COCOLO_TEST_B4T_SKIP_SOCKETS unset, one module at a time, another full run active on the machine.
Columns: A = ed314039 (round 2), C = 4224e587 (round 4, verdict). Round 3 (5b3fe8ca) results noted where different.
Base for comparison: 58968e49.

## Test results

| Module | A ed314039 | C 4224e587 | Failure reason |
|---|---|---|---|
| codex:test_bytecode_takeover_native (idle) | FAIL | FAIL | update step 4: "installed files ignored or could not be checked": the `.cocolo-bytecode/...pyc` files are reported as ignored by the project's .gitignore, and the installed-copy check warns the folder holds a file the package does not install |
| codex:test_bytecode_takeover_native (active child) | FAIL | FAIL | update stopped `predecessor_unproven`: old service with 1 child "could not be confirmed to be this project's own service", so it was not stopped |
| codex:test_bytecode_takeover_native (2 new security natives, socket + Seatbelt) | n/a | PASS 1 of 2 in a stable run; one run showed an ERROR under load (not reproduced) | |
| codex:test_verified_bytecode | pass | pass | |
| codex:test_bytecode_update | pass | pass | |
| codex:test_project_host_start_cost | pass | pass | |
| codex:test_b4t_native_p68 | pass | pass | |
| codex:test_host_paths, test_hook_config, test_watchdog_lifetime | pass | pass | |
| codex:test_host_commands | pass | pass | |
| codex:test_e2a_launch_record | pass | pass | |
| codex:test_installer | pass | FAIL (1 of 30) | `test_installed_runtime_creates_registered_project_partition_backup`: "project backup cannot represent projects exactly" (passed at round 3) |
| codex:test_owner_backup_streamed | pass | FAIL (2 units) | same backup family as above (passed at round 3) |
| codex:test_project_start | pass | FAIL (4 tests) | `E2c_1` due projects not serving within one interval (fails from round 3 on); `E2c_4 probation kept`, `E2c_7 earlier-runtime host`, `E2c_10 killed service`: `CollectorError: collector rejected request: operation_rejected` |
| root:test_setup_update | FAIL (12 of 26) | FAIL (12 of 26) | "copy preparation failed: the project lies in a temporary directory" (update fixtures live under the temp dir); "update hand-over not finished"; same on every round. Base 58968e49 passes this module |
| root:test_setup_sh | FAIL (8 of ~58 units) | FAIL (same set) | same family (temp-directory refusal, Commit/Commands prompts never reached). Base passes |
| root:test_attest, test_install, test_setup_wizard_git, test_setup_wizard_source | pass | pass | |

Notes. (1) Early runs on the builder worktree were invalid because it held uncommitted edits; all verdict runs use clean checkouts.
(2) The setup_update/setup_sh failures are a regression against the base: the new pre-switch bytecode preparation of
the protected copy refuses a project in a temporary directory, which the existing fixtures use. Either the fixtures must
create their project outside the temp dir, or the preparation must not refuse there; this needs a primary decision.
(3) Harness issue fixed: none; no product or test code was changed.

## Start times (this Mac, median of 5, `-I -B -S -X pycache_prefix=/dev/null`, `--help` entry starts)

Base 58968e49 source (no cache): `cli.py learning-status --help` 0.471 s; collector_host 0.513 s; project_host 0.370 s.
4224e587 source only (no cache): 0.462 s, 0.503 s, 0.363 s.
4224e587 with verified cache (scripts/measure_verified_bytecode.py logic, fixture location injected; build 2.2 s):
- project_host 0.376 -> 0.219 s (zero runtime import compiles)
- collector_host 0.511 -> 0.247 s (zero runtime import compiles)
- cli.py 0.465 -> 0.464 s: the cache did NOT activate for cli.py (120 runtime modules compiled per start). Needs a look.
(ed314039 cached: project 0.388 -> 0.439, collector 0.528 -> 0.567, cli 0.482 -> 0.290: slower for hosts at that commit, so round 3/4 changed it.)

Modules compiled per start: base cli 121 compile events / 288 modules imported; hosts 265-322 modules imported, all compiled
from source. 4224e587 cached: hosts 0 runtime-import compiles; cli 120.

Not measured: a real collector start to first health answer and a real project host start to serving. Both need a
registered account install and launch records; no fixture runs them without touching ~/.local/state, so the stock
`scripts/measure_verified_bytecode.py` scope (import + argument parser, not socket readiness) was used.
Also: that script itself fails at 4224e587 (it iterates the cache folder as files; per-version folders are directories;
and its runtime_imports==0 assertion trips for cli.py). I used a patched private copy; the script is unchanged.
