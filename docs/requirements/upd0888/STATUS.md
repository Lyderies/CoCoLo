# UPD-0888 status (branch fix/0888-update-bytecode, worktree ~/Code/temp/cocolo-0888upd)

State: DONE, committed (see git log). Brief: BRIEF.md. Changed assertions: assertions.md.

## Cause (confirmed by a failing test before any code change)
`scripts/install.py _bytecode_problem` named the INSTALLED bytecode folder by THIS release's
`runtime_files.RUNTIME_FILES`. 0.8.87's list has child_launch.py, enforce_guard.py and health_enforce.py, which a
0.8.85 install lacks, so it fell back to a digest of all installed .py files, a folder 0.8.85 never wrote. Red run on
10e556ca code with a tree installed by the REAL 0.8.85 installer (git archive 7ef0adf5): the proof process failed with
exactly the owner's error, "installed: bytecode verification failed: [Errno 2] No such file or directory:
'63151cb85d4941d03be14b20e48da6caff254989fc8d69229fdfee389d445fef'" (the owner saw '63151cb8...'), and removed the
folder; after removal it failed with "No such file or directory: '.cocolo-bytecode'". 5 of the new tests were red.

## Fix (choice explained)
- install.py `_installed_runtime_digest` (new): the folder is named by the runtime list the INSTALLED version shipped
  (its own codex_agents/runtime_files.py, read with ast, never executed: `bytecode_runtime.declared_runtime_files`,
  extracted from `runtime_contents`, which launch/installed_inventory already use for the same purpose), with the
  same rule the installing version's `_prepare_bytecode` used (all listed files present -> that list's digest, else the
  digest of all .py files). Chosen over "find the bytecode manifest the install manifest binds" because it is the exact
  rule the installed runtime itself uses (bytecode_runtime.folder/installed_inventory) and needs no directory scan.
  Not weaker: the digest only names the folder; the bytecode there must still be bound by the install manifest's
  bytecode_digest, record this digest, list exactly the installed .py sources and equal a fresh compilation of each.
  An edited or unreadable installed list is refused (tests).
- install.py `_bytecode_problem(..., absent_is_proven=True)` from `verify_bytecode` only (installer `verify` stays
  strict): the bound folder simply absent (ENOENT; O_NOFOLLOW makes a symlink ELOOP, never absent) is nothing to
  prove (UPD-0888-3) ONLY if `_absent_bytecode_problem` finds nothing else unproven in `.cocolo-bytecode`: beside the
  bound name only this release's prepared candidate may be there, and it is proven against a fresh compilation of the
  candidate bundle (new: the proof did not check the candidate before). Anything else (another version's folder, a
  name the installed list was edited away from) is a problem and is removed, as before.
- `_private_folder` (new helper: O_NOFOLLOW open, owner and 0700 checks, the same checks as before).
- Wider except in `_bytecode_problem` (SyntaxError, StopIteration, RecursionError from the installed list) -> a plain
  "installed" problem instead of the proof's general fail-closed path.

## Other places checked (brief: "fix every place that judges an older install's bytecode by the new file list")
- `_prepare_bytecode`, `_bytecode_paths(files)`, `_staged_bytecode`, `_load_pending`, `orchestration_extras(candidate)`,
  prepare-bytecode's launch-copy contents: all judge the NEW bundle (the candidate) -> the new list is right. Unchanged.
- Obsolete old-version bytecode in update (`installed_bytecode_files` -> `bytecode_runtime.installed_inventory`) and
  `host_commands.project_extra_files`: already use the installed tree's own list (runtime_contents). Unchanged; the
  update test proves the old 0.8.85 folder is removed by the update.
- `host_commands.runtime_copy_root/_runtime_contents/runtime_copy_problem`: use the constant list by design (module doc:
  never a project-supplied list). On an older install `runtime_copy_root` raises HostCommandError ("an installed
  runtime file is missing"), which verify_bytecode treats as "no protected copy": the predecessor's protected copy is
  skipped by the proof, not removed. NOT changed (launch path; see decisions below).
- `takeover_preflight` already parses the predecessor's own RUNTIME_FILES. `collector_runtime` checks only the running
  version. Unchanged.

## UPD-0888-4 (0.8.88)
VERSION 0.8.88; runtime-releases.json "0.8.88": 5f8d9349... (0.8.87 2f004c8a... unchanged); Claude previous-releases.json
0.8.87 record (source 10e556ca, bundle eb34209d, compiled from 10e556ca); packaging.py comment; floor pins (assertions.md);
CHANGELOG; tests/fixtures/b4t/README.md; catalogue regenerated twice byte-identical.

## Tests
New module codex:tests.test_upd0888_older_install_bytecode (integration, scenario layer, ~38 s, 14 tests; registered in
test-stages/test-layers/test-timings; tests/requirements/upd0888.json). Red on unchanged code: 5 of 13 (ENOENT on
'63151cb8...' and on '.cocolo-bytecode'); UPD-0888-4 test red with VERSION 0.8.87. All green after.
Named-module runs (scripts/parallel_tests.py --jobs 4, COCOLO_SKIP_REAL_PODMAN=1), failed_units [] and metadata_errors []:
- run 1 (101 s wall): upd0888, test_bytecode_update, test_verified_bytecode, test_upgrade_0885_preservation,
  test_setup_bytecode_exit_proof, _2, test_bytecode_takeover_native, _active, _security, test_runtime_release,
  test_b4t_takeover_store, test_b4t_native_p69, claude test_previous_release_catalogue, test_host_commands_cli,
  test_health_ledger_fix, root test_install_journal, test_attest, test_download_layout, test_entrypoint_inventory,
  test_generate_test_metadata (one metadata error, fixed; rerun below).
- run 2 (22 s): upd0888 + root test_generate_test_metadata: metadata_errors [].
- run 3 (25 s): codex test_installer, test_host_commands, test_audit_a4r_runner.
Not run here: --affected (bytecode_runtime.py is imported almost everywhere, so it is a near-full run: primary), root
test_setup_sh (269 s ceiling). ruff check . clean.

## Open for the primary / owner
- The proof does not prove the PREDECESSOR's protected copy while the project still runs an older install (runtime_copy_root
  uses this release's constant list), nor this release's prepared candidate copy if an update stops between
  prepare-bytecode and install. Pre-existing; a decision whether the proof should cover them.
- runner.py RUNNER_OFF still says "not offered in 0.8.87" (user-visible text, pinned by test_audit_a4r_runner); left as is.
- Exactly which step-4 failure made the owner's setup stop first was not reproduced; the proof failed on every exit path
  with an older install, which this fixes.
