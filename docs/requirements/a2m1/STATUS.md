# A2-M1 status (builder, worktree ~/Code/temp/cocolo-a2m1, branch fix/a2m1-token, base afc8c409)

State: DONE, committed; not pushed, not installed, runtime digest NOT refreshed (the primary does it at merge).

## Change
- `codex_agents/child_launch.py`: `CHILD_COCOLO_VARIABLES` (COCOLO_RUN_TAG, COCOLO_TEST_CUSTODY,
  COCOLO_TEST_UNIT_TOKEN) and `without_cocolo_variables`; applied once right after the environment copy, before every
  return (diagnostic/login, the exact-contract paths, the S-1 restricted paths).
- `codex_agents/owned_execution.py`: the container client that streams a bridge child's output (the only child
  environment built without `child_launch`, from `os.environ`) uses `without_cocolo_variables` too.
- Launch-site check (S-1 inventory, `tests/s1_launch_structure.py` PROFILE_SINKS): every provider sink binds
  `launch.environment`. Callers already passing the minimal `client_environment` (bridge, billing, observation,
  diagnostics) had no COCOLO_* variables; the ones passing their caller's environment (Codex/Claude runner, the
  runner's Codex version check, the Claude gate) leaked and are now covered. The Codex gate refuses any variable
  outside its own allowlist (unchanged). Non-provider processes (git, ps, podman, collector/service starts) are
  out of scope: they run CoCoLo's own code or host tools.
- docs/security-model.md: one sentence in the owner-authority boundary entry.

## Tests (red on afc8c409 -> green)
- codex:tests.test_s1_child_launch `CredentialEnvironmentTests` (4 tests): red 46 failures + 2 errors -> green.
- codex:tests.test_container_launch_journal `RegistryContainerTests.test_A2M1_1_the_local_attach_process_gets_no_cocolo_credential`:
  red (COCOLO_TOKEN, COCOLO_CORE_SOCKET, cocolo_token reached the attach process) -> green.
- Existing assertions: none changed or removed (no S-1 contract test pinned a COCOLO_* variable), so no assertions.md.

## Runs (scripts/parallel_tests.py --module, COCOLO_SKIP_REAL_PODMAN=1, metadata_errors [])
- test_s1_child_launch, test_s1_launch_inventory, test_container_launch_journal: 2.4 s elapsed, green.
- test_owned_execution, test_audit_a2, test_bridge_contract_boundary, test_launch_signature_preparation,
  test_billing_probe_worker, root:test_s1_launch_metadata: 15.8 s elapsed, green.
- test_bridge ClaudeBridgeTests.test_run_is_contained_and_a_late_rejection_stops_it_and_blocks_until_reset (the
  bridge child environment pin): green, 1.4 s.
- Catalogue regenerated twice, byte-identical; ruff clean.
- For the primary: `--affected afc8c409` before merge (child_launch and owned_execution are widely imported).
