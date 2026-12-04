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

## Finish round (after c9d7c2dd; builder, one module at a time, test Python 3.14.7, short TMPDIR, machine load 7-20)

Causes and fixes (commits bba3132e, b9f5112c and the two after it):
1. B4t active child, `predecessor_unproven`: NOT a bytecode regression. The World's stand-in interpreter puts
   `.e2e-bin/boot.py` between the interpreter flags and the service entry, so `pin_predecessor` (A1 I3, exact launch
   line) rightly refuses every World-run predecessor; the same refusal is reproduced at base 58968e49 with the same
   scenario minus bytecode (a temporary copy of the test, deleted). test_b4t_native.py documents the same limit. The
   idle variant failed for a real S13H bug: the takeover's stop proof (`.stopped-<digest>`) was written into the
   project's `.cocolo-bytecode` even when the predecessor had no install-local folder, so attest called it a foreign
   file ("holds a file ... such as bytecode"). `bytecode_runtime.prune` now writes proofs only when a folder exists and
   removes proofs whose folder is gone (red test `test_stop_proof_for_a_digest_without_a_folder_leaves_no_unknown_entry`).
   The idle test's last check now runs under the World interpreter (the test process has another interpreter key).
   The active-child World test still cannot pass: it needs a predecessor started with a trusted launch line, which the
   World cannot give; decision needed (start the archived service directly in that test, as test_b4t_native does).
2. test_project_start: (a) the collector verified the launch copy (fresh compile, seconds) inside the ledger owner
   call, which has a 0.8 s request deadline: `record_launch` answered `operation_rejected`. Verification now runs in
   the collector handler before the ledger call, which gets a fresh request deadline. (b) E2c_1 "not serving": launch
   verification took 0.2-0.3 s per start (base 0.05 s) because `interpreter_key()` resolved the interpreter path once
   per cache entry (1382 calls, ~36k lstat); the identity and stdlib root are now resolved once per process.
3. Other reds found and fixed: host_commands upgrade test (`_source` got a new keyword the test's stand-in does not
   take; call shape restored); setup_sh x3 (the wizard prepared bytecode with `install.py ... --apply` even for a first
   install, which the existing fake installer matched as the install; now only an existing install is prepared ahead).

Reruns (each alone; seconds are wall time under load):
| Module | Result |
|---|---|
| codex:test_bytecode_takeover_native | idle PASS, 2 security natives PASS, active child FAIL (World limit above; fails identically at base) |
| codex:test_b4t_native_p68, test_b4t_native | PASS (18 s, 16 s) |
| codex:test_project_start | PASS (all 11 units) |
| codex:test_installer | PASS (114 s) |
| codex:test_owner_backup_streamed | PASS (39 s) |
| codex:test_host_commands | PASS (after the _source fix) |
| codex:test_bytecode_update, test_verified_bytecode | PASS |
| root:test_setup_update | PASS (238 s, ceiling 275) |
| root:test_setup_sh | PASS |
| root:test_attest, root:test_install | PASS |
One transient: the socket test with a 2 s client timeout errored once while the machine was at load 20; it passes on rerun.

Start times (scripts/run_measurement.py scripts/measure_verified_bytecode.py, median of 5, `--help` entry starts, load ~7):
| Entry | base 58968e49 (source) | now, verified cache |
|---|---|---|
| cli.py | 0.488 s | 0.239 s |
| collector_host.py | 0.535 s | 0.236 s |
| project_host.py | 0.388 s | 0.208 s |
Source-only at this commit equals base (0.49 / 0.55 / 0.41). Zero runtime import compiles with the cache; cache unchanged; build 2.2 s.
