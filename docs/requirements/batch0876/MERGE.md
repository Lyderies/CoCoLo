# 0.8.76 batch: merge of int/0876-phase4 (442c1e1d) onto 0.8.75 (version/0.4.0 8ce8968e)

Worktree ~/Code/temp/cocolo-batch23, branch merge/batch-0876, `git merge --no-ff`. No VERSION bump, no digest refresh (0.8.76 is
cut when the remaining fixes land). Phase 4 content: S17c, S19+S19b, S21+S23, S22, S29a (see docs/requirements/int0876/MERGE.md).
Merge base 0cfa25cd. No assertion was changed to make the merge pass.

## Conflicts (4 files) and resolutions
- `codex_agents/session_guard.py`: S17c turned it into a compatibility shim over `adapters/session_guard.py`; 0.8.75 (S13h round 3,
  5b3fe8ca) changed the old file (`tempfile.gettempdir()` -> `default_temp_root()` for the TMPDIR fallback). Resolution: keep the
  shim, port the 0.8.75 change into `adapters/session_guard.py` (drop `import tempfile`, import `default_temp_root` from
  `..host_paths`, use it in the `tmpdir` branch). Both behaviours kept.
- `scripts/test-layers.json`, `test-stages.json`, `test-timings.json`: both sides only appended entries at the end; resolved as the union
  (0.8.75's entries then Phase 4's, comma fixed). 524 / 524 / 3279 entries; JSON valid.

## Auto-merged files checked by hand
- `runtime_files.py` RUNTIME_FILES: set check, 277 entries = union of 0.8.75 and int/0876-phase4; nothing from the base dropped.
- `tests/lifetime_caps.json`: three-way check key by key against 0cfa25cd / 0.8.75 / Phase 4: 570 sites, no key differs
  from the expected three-way result; the only 0.8.75 key change (`host_commands.py::_runtime_contents`) is kept; S17c's `adapters/`
  relocations, S19b's `user_settings.py` relocation and S23's sites kept. `tests/s15-cap-shape-updates.json` carries the
  `user_settings.py::load` -> `_read` record (`moved_to`/`moved_entry`); `test_health_holds` passes with it.
- `scripts/test-requirements.json`: regenerated with `generate_test_metadata.py --catalogue` twice, byte-identical, and equal to the
  auto-merged file (no stale names found, none removed).

## Interactions
(a) S20-relevant only later: nothing to do in this merge.
(b) S19b container/machine code vs S13h verified-bytecode entry points: no shared file. S19b edits `container_launch`,
    `container_runtime`, `container_recovery`, `health_*`, `user_settings` and small call sites in `learning_store`,
    `project_driver`, `run_network`; none is an entry point. `egress_proxy.py` is untouched by Phase 4 and still activates the loader
    only when `'__file__' in globals()` (kept). `bytecode_runtime.py` and the RUNTIME_FILES list contain both sides' files.
(c) Ledger schema: `LEDGER_SCHEMA_VERSION = 19` and `learning_source_image.SCHEMA_VERSION = 19` (S17c, 0.8.75 had 18). S13h's
    `projects.bytecode_digest` is not a versioned migration: it is an additive idempotent column added by
    `_initialize_launch_and_wake` and listed in `LOCAL_PROJECT_COLUMNS` (`launch_copy`, `launch_digest`, `bytecode_digest`), so it is
    excluded from images/backups. Both are present after the merge; an 18 -> 19 upgrade still gets the column from
    `_initialize_launch_and_wake`, and the 0.8.74 fixtures (schema12/17/18) are exercised by the upgrade tests (group A below).
(d) Test modules split by 0.8.75 (test_project_start*, test_install*, test_host_commands*, test_setup_*, test_billing_*): Phase 4
    edits no old split module (its modified test files are the account/health/learning/b4t/s17c ones; its new ones are new modules
    and the two new root `test_setup_vm_*` modules, which are not split parts). Nothing had to be moved between split parts.
    Phase 4's new modules are registered in test-layers/stages/timings (union above).

## Results
See RESULT.md in this folder.
