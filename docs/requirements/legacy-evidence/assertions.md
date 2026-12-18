# Legacy raw-evidence removal: changed assertions (decision 1017 item 4, owner permission decision 1046)
Requirement: no legacy raw-evidence exceptions remain; a raw file can never be (re)added on any path.

| # | Test | Old | New | Why |
|---|---|---|---|---|
| L1 | tests/test_publish_gate.py (PG-4 legacy list) | `assertTrue(expected)`: at least one tracked legacy raw file exists and is listed in known_exceptions | `assertEqual([], expected)`: no tracked file matches forbidden_additions and known_exceptions is empty | The 700 legacy files were removed (backed up and verified in ~/CoCoLo-backups/2026-12-05-legacy-evidence); the old line pinned their existence by design. `assertEqual(expected, policy['known_exceptions'])` above it is unchanged, so policy and tree must still agree |
| L2 | same test, re-addition step | writes new content into `expected[0]` (an existing legacy file) and expects the scan to refuse | writes a new raw file `docs/requirements/unit/red.txt` and expects the scan to refuse | With no legacy file left, the strongest remaining case is a brand-new raw file, which the gate must refuse (PG-19). The "legacy file may only lose lines" rule has no subject any more; it stays covered by test_pg9_raw_evidence_lines_added_to_legacy_files_are_refused and test_pg14_any_added_content_in_a_legacy_raw_file_is_refused (unchanged, synthetic legacy file) |
