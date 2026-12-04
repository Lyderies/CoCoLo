# Batch 0.8.86 assertion map (merged units + version bump)

## Version-bump assertions (0.8.85 -> 0.8.86), this unit
- `test_b4t_native_p69.py`: expected `floor_version` and accepted `check_floor` version 0.8.85 -> 0.8.86 (the build publishes and accepts its own floor); the 0.8.69 refusal is unchanged.
- `test_b4t_takeover_store.py`, `FloorTests`: runtime floor row `[(1, '0.8.85')]` -> `[(1, '0.8.86')]`; refused-older loop adds 0.8.85 (HistoryError and unchanged-store assertions kept). Method suffix `_0882_0883_and_0884` -> `_0882_0883_0884_and_0885`; both RS-B-B4t-3/-9 references in scripts/test-requirements.json follow.
- `test_previous_release_catalogue.py`: both catalogue count assertions 45 -> 46 (superseded Claude release 0.8.85, source 7ef0adf5; same bundle digest as the existing pin, so the pinned-digest assertion is unchanged).
- Runtime release, verified bytecode, installed catalogue tests: no assertion edits.

## Existing assertions changed by the merged units (see each unit's assertions.md for the full text)
- docs/requirements/0885-s1/assertions.md (S-1): `test_codex_gate_transport...test_owned_launch_untrusted_no_network_and_bounded_kill` exact argv now includes the 13 feature disables and collaboration/web-search overrides; `test_linux_limits_check...test_S29a_8_...` job set adds `publish-hygiene`; `test_s1_child_launch.test_phase_b_contracts_every_path` (new on this branch) now checks the S-1 property per path; Codex `container` row removed from the preserve-arguments test.
- docs/requirements/publish-gate/assertions.md (design A): `test_pg6_ci_never_runs_candidate_code_with_the_secret` (trap cleanup assertion replaced by PG-10 no-DENYLIST check; secret count 1 -> 0; `denylisted-term` assertIn -> assertNotIn) and `test_pg7_missing_secret_fails_in_repo_and_forks_say_general_only` (empty-secret loop: returncode 2 -> 1, secret messages -> `general patterns only` / `raw-evidence`); policy schema gains `forbidden_added_lines` (required) and `known_case_variant_exceptions`.
- docs/requirements/audit-a1/assertions.md: fixture setup only (HM-2b `WriteWorkspaceTests.folder`, `MountBoundaryTests...mount_device_refused...` now write version 2 markers via `bind_write_marker`); assertions byte-identical.
- docs/requirements/0886-small/, audit-a2/, audit-a3/, d-upd-1/, s53g/: no existing assertion changed or removed; their owner proposals (audit-a2 context.push, audit-a3 recorder unknown, d-upd-1 idle wording, s53g 1-3, audit-a1 container) are NOT applied.
