# 0.8.76 batch merge result (int/0876-phase4 442c1e1d onto 0.8.75 8ce8968e)
Conflicts: session_guard.py (shim kept, 0.8.75 default_temp_root change ported to adapters/session_guard.py), test-layers/stages/timings (union). See MERGE.md.
Checks (COCOLO_SKIP_REAL_PODMAN=1, parallel_tests.py --module, jobs 2, no full/--affected run):
- ruff 0.16.3 check .: clean
- root:test_generate_test_metadata + ci_stages + entrypoint_inventory + e2e_requirements + check_identifiers: green, metadata_errors [], 20 s
- A ledger/backup/upgrade/S17c (22 modules): green 83 s
- B S19/S19b container+health+setup_vm (11 modules incl. container_runtime/stop/run_network): green 84 s
- C S21/S23/S29a/hardened_git/git_plumbing/linux_limits/check_identifiers: green 29 s
- D bridge + learning_store: green 132 s
- E project_driver: green 186 s
- F verified_bytecode, bytecode_update, setup_bytecode_exit_proof, session_guard: green 47 s
No assertion changed. VERSION and digest untouched. Not run: full suite, --affected (primary runs before push).
