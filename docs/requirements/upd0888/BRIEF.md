# UPD-0888: update from an older install fails the bytecode proof (blocks every 0.8.85 -> 0.8.86/0.8.87 update)

## What happened (owner's real update, 2026-12-06, control project on 0.8.85, setup from 0.8.87 10e556ca)
Setup -> Update stops at step 4 every time:
"installed bytecode was not proven against a fresh compilation (unproven bytecode removed): installed: bytecode verification
failed: [Errno 2] No such file or directory: '63151cb8...'". The service is untouched; the installed bytecode folder is removed
(fail closed; launch then uses source). A second run fails the same way.

## Cause (primary's reading; confirm it with a failing test before changing code)
packages/codex-agents/scripts/install.py `_bytecode_problem(target, manifest)` computes the INSTALLED runtime digest with the NEW
release's `codex_agents.runtime_files.RUNTIME_FILES`. 0.8.87's list has three files the 0.8.85 install does not have
(codex_agents/child_launch.py, enforce_guard.py, health_enforce.py), so `set(RUNTIME_FILES) <= set(contents)` is false, it falls
back to `contents_digest(...)`, gets a digest the old install never used, and opening `.cocolo-bytecode/<that digest>` fails
ENOENT. `verify_bytecode` (setup's S13H-S9 proof, "verify-bytecode") then reports the installed folder unproven and removes it.
The same digest choice may exist in other places that read an OLDER install with the new code (check `_prepare_bytecode`,
`_staged_bytecode`/obsolete-bytecode handling, `orchestration_extras`, host_commands runtime copy checks); fix every place that
judges an older install's bytecode by the new file list, and name each in STATUS.md.

## Requirements
- UPD-0888-1: updating an install made by an earlier version whose runtime file list differs (fewer or other files) passes
  setup's bytecode proof and the update proceeds; the installed (old) bytecode is judged by the digest the installed version
  itself used (e.g. derived from the installed files' own runtime_files list or the installed bytecode manifest bound by the
  install manifest's bytecode_digest; your choice, explain it). No weaker check: a tampered or foreign installed bytecode
  folder is still refused and removed.
- UPD-0888-2: a real-shaped regression test: an installed tree from the PREVIOUS release (0.8.85-shaped: the runtime file list
  without child_launch.py/enforce_guard.py/health_enforce.py, bytecode written the way that version wrote it), then the
  0.8.87 setup/installer path `prepare-bytecode` + `verify-bytecode` + update: red on today's code (show the exact ENOENT
  digest error), green after. Prefer the real installer entry points over unit calls.
- UPD-0888-3: when the installed bytecode folder is already absent (a previous attempt removed it), the update also proceeds
  (absence = nothing to prove; launch uses source), with its own test.
- UPD-0888-4: version bump to 0.8.88 (package VERSION, runtime-releases.json / previous-releases.json and the runtime digest
  record as the release process requires; 0.8.87 is published and must never be refreshed in place).
Path C (launch path / installer): a security review follows.

## Rules
Read and follow ~/Code/temp/orchestrator-child-liveness/BUILDER-RULES-0.4.0.md fully. Work ONLY in ~/Code/temp/cocolo-0888upd
(branch fix/0888-update-bytecode). Never touch the control project or its services. Requirements -> failing test (red shown)
-> code -> green. No existing assertion weakened; list any changed assertion in docs/requirements/upd0888/assertions.md.
Register new tests/requirement IDs (tests/requirements/upd0888.json etc.) and prove metadata_errors []. Run your modules plus
test_bytecode_update, test_verified_bytecode, test_upgrade_0885_preservation, test_setup_bytecode_exit_proof*, the
bytecode_takeover_native* modules and root tests touching install.py. ruff check . before commit. Commit when green.
Keep docs/requirements/upd0888/STATUS.md current. Report under 10 lines.
