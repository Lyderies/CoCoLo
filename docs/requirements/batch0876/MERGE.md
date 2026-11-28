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

## S20 merge (feat/s20-image-logins f97d829b, built on int 442c1e1d)
Merged with `git merge --no-ff`; git reported no textual conflicts. Checked by hand:
- `egress_proxy.py`: S20 does not touch it; the 0.8.75 `python3 -I -c` launch and "loader only when `__file__` exists" are intact.
  `run_network.py` keeps `self.proxy_source` and the `-I -c <source>` command, and S20's `cr.reviewed_start_arguments` /
  `private_seccomp` / read-back is added around it.
- `scripts/parallel_tests.py`: 0.8.75 allowlist entries kept; S20's `COCOLO_SKIP_REAL_PODMAN` added (one line).
- `RUNTIME_FILES`: union (child-image-recipe.json, child-seccomp.json, login_store.py from S20; patch_out.py moved into its sorted place).
- `lifetime_caps.json`: S20 does not change it. Test layers/stages/timings: S20 entries appended after the batch ones (528/528/3283).
- Split test modules: none of S20's edited tests (container_runtime, run_network, container_launch_journal, container_recovery,
  hold_lifecycle, container_stop) was split by 0.8.75; no moving needed.
- `scripts/test-requirements.json`: regenerated twice, byte-identical; it added one S20-4a check (`test_agent_socket_prefixes_are_case_insensitive`,
  S20's last commit had not regenerated it).
- ONE semantic fix (not an assertion change): the 0.8.75 test `test_the_proxy_program_runs_exactly_as_the_container_launch_line_runs_it`
  (test_run_network.py) found the program after the hard-coded image `"python:3.12-slim"`; S20 makes the network case use a pinned
  digest image (`self.fake_recipe["output_image"]`), so the lookup is now `create.index(self.fake_recipe["output_image"])`. Every
  assertion is unchanged and the test still runs the real recorded create/exec lines with `--help` and `--set-policy`.
- Checks: ruff clean; root test_generate_test_metadata, test_test_framework_guards, test_s20_test_safety; codex test_s20_security/image/logins,
  container_runtime, run_network, container_launch_journal, container_recovery, container_stop, hold_lifecycle, s17c_stored_records,
  verified_bytecode, container_machine(+wiring), health_containers: all pass, `metadata_errors: []`.

## Owner-after-update fix merge (fix/0875-owner-after-update 9fc9e5b3, RS-B-B4t-2.1)
`git merge --no-ff`: no textual conflicts. The branch refreshed the 0.8.75 digest in place (dd10d8b3...) after its rebase onto
8ce8968e; the merge carried that value into `runtime-releases.json`, which is wrong once 0.8.76 exists (0.8.75 stays the
released digest 04cb4fb4...). The bump commit restores 0.8.75 to 04cb4fb4 and gives 0.8.76 the new digest. No product-code conflict
touched S17c's adapter routing or S20's container paths (the fix changes history_service, project_history, project_takeover,
project_result_contexts, reply_shapes, result_persistence, result_read_service and service_host). No assertion changed to make the
merge pass (the fix's own two edits, test_b2_service_outcome and test_reply_shape_live, came with its reviewed branch).

## Bump to 0.8.76
VERSION 0.8.76; runtime-releases 0.8.75 stays 04cb4fb4 (restored), 0.8.76 = new digest (see runtime-releases.json); claude-agents
previous-releases gets 0.8.75 (source 8ce8968e, same bundle eb34209d; Claude package unchanged since 0cfa25cd) with the
packaging.py pin comment and the catalogue count 35 -> 36 (test_previous_release_catalogue, two assertions, bookkeeping only);
takeover floor 0.8.76 (test_b4t_takeover_store floor test now also lists 0.8.75 as refused, renamed ..._0874_and_0875;
test_b4t_native_p69 floor 0.8.75 -> 0.8.76; fixtures README); CHANGELOG entry; catalogue regenerated twice (byte-identical).
