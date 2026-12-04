# Batch 0.8.82 status
- Base 992e5dec (batch 0.8.81 85aaede2 + T-FAST part 3, decision 902). Merged fix/admission-reset 5a0f8d64 (decision 895). Only conflict: scripts/test-timings.json (timing map): kept both sides, plus the new test_admission_reset_index entry. lifetime_caps / s15-cap-shape-updates.json merged without conflict (admission_metadata reset_early + moved-bridge entries kept). No markers; all JSON loads.
- Bump: VERSION 0.8.82, runtime digest f4c3783fe5e0fcb62319e906aebfeef9d10b8997fb5adb548440f8c98a185521 (0.8.81 and 0.8.80 entries untouched), 0.8.81 Claude bundle entry, CHANGELOG, floor pins.
- Remaining: catalogue regeneration, affected run + audits (results below once filled).

## Affected run (--affected 85aaede2, 791 units, ~9.5 min)
- Only red: root:test_identifiers_parity (known environmental, test_an_empty_provisioned_denylist_means_no_private_terms). metadata_errors []. Renamed floor test name fixed in scripts/test-requirements.json, catalogue regenerated twice byte-identical.
- Audits green (s14g_hold_queries, lifetime_cap_guard, health_holds, test_framework, s33d_terminal_release, runtime_release, generate_test_metadata, admission_reset_index). Ruff clean.
- Digest refreshed after merging fix/stale-binding (not installed anywhere yet): f4c3783f -> a53ba799.
