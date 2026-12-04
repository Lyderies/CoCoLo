# Batch 0.8.87 seams: status

State: DONE, committed on batch/0887 (base 54ac9760). Not pushed, not installed; runtime digest NOT refreshed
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
