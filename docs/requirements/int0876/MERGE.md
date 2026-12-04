# int/0876-phase4 merge notes (run-ahead integration, NOT the 0.8.76 cut)

Base version/0.4.0 0cfa25cd. No VERSION bump, no digest refresh, no install. Merge order and commits:

1. feat/s17c-provider-adapters (0c4118a8): clean, no conflicts.
2. feat/s19b-vm-wiring (939ae7e6): conflicts, resolved below.
3. feat/s23-patch-out (95f1eddc): conflicts, resolved below.
4. feat/s22-t7-write-ids (ad93a52f): clean.
5. feat/s29a-linux-limits (c8d26f0c): one generated-file conflict.

## Non-trivial resolutions
- `runtime_files.py` RUNTIME_FILES (S17c + S19b): both added files. Resolved as the sorted union of the base list, S17c's
  adds (adapters/*, installed_catalogue, model_catalogue, provider_registry, provider_schema_step, stored_providers,
  config/model-catalogue.json, config/provider-registry.json) and S19b's add (health_vm.py). 266 entries. Nothing removed by
  either side. Quote style kept as the base's (double quotes).
- `tests/lifetime_caps.json` (S17c+S19b, then +S23): resolved key by key (three-way on `sites`), not by lines. S17c removed 18
  sites that moved to `adapters/...` (kept removed; its 18 `adapters/...` sites kept); S19b removed `user_settings.py::load`
  and added `_read`, `_folder`, `machine_setting`, `store_machine` (both kept). S23 added its own sites (kept). No key was
  changed differently by two sides. File rewritten as `json.dumps(indent=1)` (the file's own format).
- `scripts/test-layers.json`, `test-stages.json`, `test-timings.json` (S17c/S19b, S23): both sides only appended entries;
  resolved as the union of both sides' lines (all entries kept, comma fixed).
- `scripts/test-requirements.json` (S23, S29a): generated; took the head side, regenerated with
  `scripts/generate_test_metadata.py --catalogue` twice, byte-identical.

## Where S19b's container/machine code meets S17c's adapters
They do not share a file: S17c's adapters cover provider/bridge/session code (`adapters/*`, `bridge`, `catalog`,
`claude_*`, `codex_activity`), and S19b changes `container_launch`, `container_runtime`, `container_recovery`,
`health_*`, `user_settings`, and small call-site edits in `learning_store.py`, `project_driver.py` and `run_network.py`
(auto-merged cleanly, different regions). No container or machine code builds a provider-specific command, so nothing
was re-routed through the adapters. No assertion was changed to make any merge pass.

## Test results on the merged head (COCOLO_SKIP_REAL_PODMAN=1, parallel_tests.py --module, jobs 2; never full/--affected)
- ruff 0.16.3 `check .`: clean. `root:test_generate_test_metadata` + ci_stages + entrypoint_inventory + e2e_requirements + check_identifiers: green, 18 s, metadata_errors [].
- S17c group (22 modules: schema/backup/upgrade/ledger/capacity/s17c x3), 56 s: ONE failure, `test_health_holds.HoldsTests.test_unrelated_lifetime_caps_bytes_are_preserved` ('user_settings.py::load' not in current lifetime_caps). Cause is S19b, not the merge: S19b moved `load` to `_read` in lifetime_caps.json without recording the relocation in `tests/s15-cap-shape-updates.json` (the test pins every 95ebe3a5 site unless an approved change lists it; S17c used `moved_to` for its relocations). The test fails on feat/s19b-vm-wiring alone too. Proposed fix (primary decision, not applied: it edits an approved-changes fixture): add `user_settings.py::load` -> new null, `moved_to` `user_settings.py::_read`, `moved_entry` = the current `_read` entry.
- S19/S19b group (9 codex + 2 root modules incl. container_runtime/stop/run_network), 75 s: green.
- S21/S23/S29a group (health_workspaces, patch_out, workspace, hardened_git, git_plumbing, linux_limits_check/probes), 28 s: green.
- bridge + learning_store, 120 s: green. project_driver (alone), 151 s: green.
