# Batch 0.8.88 merge (code-writing; careful semantic merge)
Branch batch/0888 (~/Code/temp/cocolo-0888b) = batch/0887 10e556ca + test/api3-peer-uid (accepted D1127) + feat/0889-self-unfreeze (accepted
D1133). Now merge fix/0888-update-bytecode (head 276967be; accepted D1125 + D1135). Conflicts: service_host.py (BOTH branches changed the
service's stop path: UNFREEZE adds service.stop_for_restart with a launch gate, proof digest and decision deadline; UPD-0888-7 adds the
idle-only stop_for_update with update_stop_due() re-checking held work and consent-bound lose_running), and the registry files
test-layers.json, test-stages.json, test-timings.json, test-requirements.json.
Requirements for the merge:
- Keep BOTH behaviours exactly as accepted; the two stop kinds must not weaken each other: a restart stop and an update stop each keep
  their own checks; an in-progress restart gate and an idle-only update grant interact safely (document how; add a test if they can
  meet in one serve loop: e.g. a restart closing the gate while an idle-only update grant is pending, and the reverse).
- Registry files: union of both sides' entries; then regenerate scripts/test-requirements.json twice (byte-identical).
- Version: 0.8.88 (from fix/0888); refresh the 0.8.88 runtime digest record for the merged runtime files (0.8.88 never installed); the
  release catalogues as the release process requires.
- Then run: every unfreeze module, test_upd0888_handover_stop, test_upd0888_older_install_bytecode, test_b4t_takeover*, test_dupd1_*,
  test_core_api_peer_uid, test_runtime_release, root test_generate_test_metadata and the two root e2e dupd1 journeys (COCOLO_SKIP_REAL_PODMAN=1).
  failed_units [] and metadata_errors [].
- Commit the merge (a merge commit) on batch/0888. Do NOT merge feat/s47c-clients (its live checks are still running).
BUILDER-RULES apply; no assertion weakened; ruff; identifier scan; report <8 lines.
