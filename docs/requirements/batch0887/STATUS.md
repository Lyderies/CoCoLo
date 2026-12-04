# Batch 0.8.87 seams: status

State: round 1 (seams S1-S3) and round 2 (brief-r2.md: 11 failed units of the affected run on 1263498a, then the
0.8.87 bump) DONE, committed on batch/0887. Not pushed, not installed. Round 2 is at the end of this file.
(runner_transport.py and a child_launch.py comment changed: the primary refreshes it at merge).

## Changes
- S1 product: adapters/runner_transport.py `CHILD_ENV_COMMON` includes `child_launch.CHILD_COCOLO_VARIABLES`.
- S2/S2b tests: test_s1_child_launch sweep fixture (gate CODEX_HOME), exact child-session exemption, both-barrier
  disabled-filter control + defence-in-depth assertion, new child-session negative controls (assertions.md A1-A4).
- S3 test fixture: test_container_machine_wiring config names its workspace base (assertions.md A5).
- Docs: child_launch.py marker comment; a2m1/REQUIREMENTS.md kept-variable row for COCOLO_CHILD_SESSION.

## Red on 54ac9760 -> green
- codex:tests.test_s1_child_launch: 2 failures + 2 errors -> 12/12 OK (after S2 fixture: 1 failure, the disabled-filter
  control, seam S2b, then green).
- codex:tests.test_container_machine_wiring: 9 errors (native; on base too) -> 36/36 OK.

## Module runs (scripts/parallel_tests.py --module, COCOLO_SKIP_REAL_PODMAN=1, metadata_errors [] each), all green
test_s1_child_launch, test_s1_launch_inventory, test_a2a3_followups, test_audit_a4r_runner, test_a4t_custody,
test_audit_a4d_driver, test_container_launch_journal, test_host_commands, test_host_commands_cli, _cli_2,
_own_root_a, _own_root_b, test_s26_container_dispatch, test_container_recovery, test_container_machine_wiring,
test_container_runtime, _2, _3, test_container_stop, test_container_machine, test_health_containers, test_s32_runner,
_git, _lifetime, _records, _socket, _usage, test_s32_round2, _round3, _round4, test_owned_execution,
test_bridge_contract_boundary, test_s17c_installed_catalogue, test_audit_a2, root:test_s1_launch_metadata,
root:test_generate_test_metadata. Catalogue regenerated twice: byte-identical and unchanged (sha256 0ffe0e45...bf6e).
ruff clean.

## For the primary
- `--affected 54ac9760` before merge/install (runner_transport and child_launch are widely imported).
- The S26 builder's module runs were sandboxed (host scratch base None); natively test_container_machine_wiring
  differed. Other S26 sandbox-only greens may hide the same host dependency: the affected run will show them.

# Round 2 (brief-r2.md) and the 0.8.87 bump

Base a6dd376b. Each failed unit of the affected run (scrubbed logs: control project reviews/040-batch0887-seams/fail2/)
was resolved by requirement; assertion changes are mapped in assertions.md A6-A13.

| Log | Unit | Cause (confirmed) | Fix | Commit |
|---|---|---|---|---|
| 69, 211 | test_hold_lifecycle C3 | S26 S20-6 admission needs the selected login; the C3 fixture had none (nor the run network production always has) | fixture: login_names + the C4 fake network engine (A6) | afd70d2d |
| 230, 256 | settlement driver B4-4, recovery r1_M2 | not A4-D: S26 MED-2 recovers the gone container's login by `entry['container_name']` before settling; the minimal fixture entry had no name (KeyError -> back-off). Product right on both sides | fixture entries name their container (A7) | afd70d2d |
| 231 | b2 round 2 altered delivery | A3X4-1 counts `binding_unreadable` instead of hiding the run | expectation mapped old -> new (A8) | afd70d2d |
| 545 | publish gate PG-4 | the S26 line committed 56 raw evidence files | backed up to ~/CoCoLo-backups/2026-12-05-s26-raw (MANIFEST.sha256; cmp and shasum -c, 56/56), git rm by name, summaries in s26/STATUS.md; known_exceptions unchanged | 205f6f1e |
| 688 | test_s26_container_dispatch | S26 component module imports two scenario modules whose import probes real podman; the worker refuses the process (S26 builder ran with COCOLO_SKIP_REAL_PODMAN=1) | real_probe.process_free_worker(): no probe in unit/component workers (A9) | f08e5c06 |
| 692 | test_run_driver_retries M11 | S26 read the route's provider at registration even in process mode | product: admission only in container mode (S26-OFF) (A10) | f08e5c06 |
| 624 | test_lifetime_cap_guard | 9 new limit sites (A4-R, A4-T, A4-D, A3X4-1) and one moved | registry entries; A4R-8 re-send count now ends with its answered question (new test red -> green); A4R-5 events-log test (A11) | c173159a |
| 628 | test_s35_health_spiral R2-H3 | A4D-4 writes the review record in `finish`, not `verify` | fixture runs `finish` (A12) | c173159a |
| 728 | test_runtime_release | batch not bumped | 0.8.87 bump below | bump commit |

## 0.8.87 bump (mirrors 852ea2bd)
- VERSION 0.8.87. runtime-releases.json: new 0.8.87 entry `58e31e13f763ddb36a541df80fe4e0645b6c30799a12887b9f35556ce988520c`
  (COLLECTOR_RUNTIME_DIGEST computed from packages/codex-agents with PYTHONPATH=tests:../../scripts after `import tests.support`,
  as batch0886/STATUS.md describes); the 0.8.86 entry is byte-identical to 1263498a (`60b7e148...`).
  To refresh after a later runtime change (0.8.87 is installed nowhere): recompute the same way, replace the 0.8.87 entry,
  rerun tests.test_runtime_release and tests.test_verified_bytecode.
- Claude previous-releases.json gains 0.8.86 (source 1263498a); its files equal the HEAD bundle (Claude package unchanged
  since 1263498a), so bundle_sha256 stays eb34209d...; packaging.py provenance note and the catalogue count 46 -> 47 (A13).
- Floor pins 0.8.86 -> 0.8.87: test_b4t_native_p69, test_b4t_takeover_store (FloorTests test renamed to add 0886; the
  stale check name removed from the catalogue by hand, as GEN-1 keeps committed names), tests/fixtures/b4t/README.md.
- CHANGELOG 0.8.87: S26 (off), A4-D, A4-R, A4-T custody, A2/A3 follow-ups.

## Module runs (scripts/parallel_tests.py --module, one at a time, COCOLO_SKIP_REAL_PODMAN=1 unless noted; all green, metadata_errors [])
test_hold_lifecycle 9, test_account_settlement_driver 19, test_account_settlement_recovery 12,
test_b2_service_outcome_round2 45, test_s26_container_dispatch 33 (also WITHOUT the skip variable: the 688 case),
test_run_driver_retries 34, test_container_runtime 64, test_run_network 49, test_container_launch_journal 32,
test_container_recovery 31, root:test_publish_gate 37, test_audit_a4r_runner 40, test_lifetime_cap_guard 7,
test_s35_health_spiral 51, test_a2a3_followups 13, test_audit_a4d_driver 13, test_runtime_release 3,
test_verified_bytecode 47, test_s17c_installed_catalogue 31, claude:test_previous_release_catalogue 14,
test_b4t_takeover_store 52, test_b4t_native_p69 3, test_s14g_hold_queries 11, root:test_generate_test_metadata 8,
root:test_test_framework 45, root:test_s33d_terminal_release 17. Each 13-27 s wall. Catalogue regenerated twice
byte-identical after the bump (sha256 1fff62e4...f299). ruff clean. No affected or full run (the primary runs it):
test_project_driver (project_driver.py changed; ~664 s) was not run.

## For the primary / owner
- A3X4-1 `_set_aside_locked`: past MAX_UNSOUND_KEPT (8) kept unsound receipts a further tampered receipt refuses that save
  until the owner removes the kept files (no automatic end, by the requirement). Registered; flagged.
- A4-T `runner_proc.snapshot()` keeps at most CUSTODY_GROUPS_MAX (256) groups by slicing: a 257th owned group would not be
  recorded in custody.json. Not changed here (outside the failing units); worth a look.
