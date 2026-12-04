# Batch 0.8.80 status
- Merged: version/0.4.0 4814d198, one/int, one/u4p, feat/changes-files, fix/hg-cleanup, then 13bc0c7a (CI run-6 fixes; clean merge).
- Bump done: VERSION 0.8.80, runtime digest 72b6a9c5fc7450851eb9933164a514874490894e741fa5a086ac9e980eea8b76 (test_runtime_release green after merge), 0.8.79 Claude bundle entry, CHANGELOG, floor pins.
- test-requirements.json regenerated twice, byte-identical, no change.
- Remaining: affected run + audits, then commit. No push/install.

## Affected run (--affected 4814d198, 709 units) result
- Fixed in the batch: lifetime_caps.json registered the 11 changes-record limit sites (guard was red); scripts/cocolo_standard.py excludes core_api.CHANGE_KINDS (s40_standard/l20/std24 were red). No existing assertion changed for these.
- test_engine_session#2: failed under load, passes alone.
- Still red, need the primary: root:test_setup_foreign_interpreter (never saw project question; setup now in-process after one/int, the foreign-interpreter simulation no longer matches), codex:tests.test_setup_bytecode_exit_proof_2 (screen.timeouts [None,300] expected [300]; ONE change), codex:tests.test_health_holds test_unrelated_lifetime_caps_bytes_are_preserved (pins health_workspaces.py::_owner, renamed _marker_value by fix/hg-cleanup).
- root:test_identifiers_parity test_an_empty_provisioned_denylist: fails identically on 13bc0c7a (pre-existing).

## Merge-red fixes (debugger)
- test_health_holds: relocation record `_owner` -> `_marker_value` in s15-cap-shape-updates.json (fix/hg-cleanup rename). Green.
- test_setup_bytecode_exit_proof_2: stand-in Screen notes `run_inproc` starts (one/int ONE-4). Green; assertions unchanged.
- test_setup_foreign_interpreter: direct driver runs owner tools through the owner_tool loader under the foreign simulation (one/int ONE-4). Green.
- No product file changed, digest unchanged. Modules green via parallel_tests --module (metadata_errors []); test-requirements.json regenerated twice, unchanged.
