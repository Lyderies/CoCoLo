# Batch 0.8.81 status
- Base f44e3f1c (version/0.4.0 = 0.8.80 + CI harness fixes). Merged in order: fix/m11b dc9fdc89, fix/cancel-effects 4f310b11, fix/ml-powerloss 9a0de5f7 (all clean, no conflicts; no markers; JSON loads).
- Bump: VERSION 0.8.81, runtime digest eaf6b712f052078cde04c3c52a76b93a5cd3b51f91ab77baabd19ec38ea63e09 (0.8.80 entry untouched), 0.8.80 Claude bundle entry, CHANGELOG, floor pins.
- LOW 843: flow.refused_update_hint (control-project refusal no longer advises "try again when none is running").
- test-requirements.json regenerated twice, byte-identical.
- Remaining: affected run + audits (see below once filled).

## Affected run (--affected f44e3f1c, 710 units, ~11 min)
- Red: root:test_identifiers_parity (known environmental, test_an_empty_provisioned_denylist_means_no_private_terms); root:test_generate_test_metadata + 8 metadata_errors: the committed catalogue still linked the renamed floor test (old name) and lacked the new ML/ONE-15 tests. Fixed by renaming the old check name in scripts/test-requirements.json and regenerating with `generate_test_metadata.py --catalogue` twice (byte-identical).
- After the fix: test_generate_test_metadata, test_s14g_hold_queries, test_lifetime_cap_guard, test_test_framework, test_s33d_terminal_release, test_runtime_release, test_b4t_takeover_store, test_merge_library_machine, test_engine_session, claude test_previous_release_catalogue all green, metadata_errors []. Ruff clean.
