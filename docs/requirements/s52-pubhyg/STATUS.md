# S52 early pass — decision 925, batch 0.8.83, round 1

Merge bar: no HIGH findings; MED findings on publishing hygiene fixed; LOW/new ideas deferred.
No existing assertions changed. No commit made.

64 tracked evidence files scrubbed. Each final byte stream was verified against HEAD with only the per-user temp prefix replacement; affected JSON files load. No pinned fixtures identified. Two generic fixtures remain unchanged: test_container_machine.py (mount root and synthetic xx/T path), test_verified_bytecode.py (synthetic temp root without a per-user ID). Full list: scrub-audit.json.

Shared scanner: macos-temp-path detects macOS two-character bucket plus long per-user folder ID, including /private-prefixed paths. New tracked-file regression failed before the rule and passes through CI CLI and local QA template after it. Neutral placeholders pass. Existing generic roots lack a long per-user ID.

Installer: Git index file list scoped to the bundle, with refusal on Git failure; Git-less downloads retain the existing walk. New regression failed because private-notes.json was installed; now it passes, checks absence from disk and manifest, compares installed tracked bytes/digests, and verifies Git-less file-walk behavior.

Validation (sequential test processes, TMPDIR=/tmp/claude-501/pubhyg, COCOLO_SKIP_REAL_PODMAN=1):
- root tests.test_identifiers_parity, tests.test_check_identifiers, tests.test_generate_test_metadata: 56 tests / 10.643 s; only the known test_an_empty_provisioned_denylist_means_no_private_terms failure, 1 skip.
- codex tests.test_installer, tests.test_installer_2: 31 tests / 33.430 s; 4 existing readiness/collector failures. All 4 reproduce with b315b8fa's original _bundle_files restored in memory (4 tests / 10.783 s): test_clean_project_installs_with_explicit_empty_mapping, test_install_verify_and_remove, test_installed_runtime_creates_registered_project_partition_backup, test_clean_project_mapping_can_select_packaged_agent.
- New installer regression alone: 1 test / 1.440 s, passes.
- Catalogue regenerated twice byte-identical (hash evidence alongside); generated catalogue has no diff. Metadata preflight: metadata_errors=[]; no new module or requirement ID introduced.
- Ruff: clean. Final repository identifier scan recorded separately.
- Named modules only, per brief; no full/affected run. All invoked test processes finished. Process inventory via ps was refused by the sandbox; no attempt made to bypass it.
