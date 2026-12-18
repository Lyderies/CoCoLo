# S52 early pass — decision 925, batch 0.8.83, round 2

## Confirm review (Sonnet) NOT ACCEPT — final fix round 2

Worktree: fix/publish-hygiene at e4bba395. No commit. The new HIGH is reproduced and fixed; all three round-1 fixes remain unchanged. No existing assertion changed or removed; no new module or requirement ID.

- ONE-A / missing download helper: added packages/codex-agents/scripts/package_files.py to build_download_layout.PACKAGE_FILES. The helper ships explicitly, independently of the engine's preload scan.
- test_every_path_loaded_helper_is_in_the_download_manifest calls the builder's shipped_files(ROOT), discovers every spec_from_file_location call in the installer and attestation source AST, resolves its location expression with that source module's namespace, and checks membership. Helper paths are not hard-coded, so future file-based imports are checked too.
- test_installer_and_attest_import_from_a_built_download lays out the real tracked source with fixture terminal bytes, then loads each entry point in a separate isolated Python process, outside the repository, with a clean environment. Neither process can fall back to the source checkout.
- Red: 2 tests / 0.574 s, 4 failing subcases: both manifest omissions and both built-download FileNotFoundError imports (r2-layout-red.log). Green after the single manifest addition: 2 tests / 0.559 s (r2-layout-green.log).
- Required sequential root run: tests.test_download_layout + tests.test_attest, 141 tests / 250.471 s (r2-root-verification.log). All download tests pass. Attest has 7 failures and 9 errors: private-cache/getconf and scratch restrictions, denied cache writes and Unix socket bind, and six real-ssh terminal timeouts. The exact failing test names all occur in r1-root-verification.log; no new failing names. Primary native rerun remains needed for those previously documented failures.
- Required sequential Codex run: tests.test_installer, 18 tests / 17.296 s, 3 existing readiness/collector failures (r2-installer-verification.log). All three failing names occur in r1-installer-verification.log; the shared-list publishing regressions pass.
- Both required runs used the prescribed cocolo-tfvenv Python with -B, TMPDIR=<scratch> COCOLO_SKIP_REAL_PODMAN=1, and PYTHONPATH=scripts:tests at root or ../../scripts:tests in packages/codex-agents. Named modules only, per brief; no full/affected run.
- Catalogue regenerated twice and compared byte-for-byte: e46e2fb34d6fc8383b356af39374b1bd3b0998823c9bd631c14a9bfa39e1940e (r2-catalogue-first.sha256, r2-catalogue-second.sha256). Only the two new ONE-A checks were added. tests.test_generate_test_metadata: 5 tests / 7.694 s, passes (r2-metadata-verification.log).
- Ruff clean (0.06 s; r2-ruff.log); git diff --check clean. All invoked processes completed and test child cleanups finished; nothing left in flight. Evidence logs replace the account home prefix with <home>.

## Review 0883 section B — fix round 1

Worktree: fix/publish-hygiene at 5506b73b. No commit. No existing assertion changed or removed; no new test module or requirement ID.

- MED 1, unrelated outer repository: red tests reproduced both the empty untracked-download refusal and the partly tracked download's omitted files. The shared package_files.bundle_files now recognizes the clone root from the package layout, checks git rev-parse --show-toplevel equals that root before using ls-files, and refuses a clone whose VERSION is untracked. Downloads inside unrelated repositories use the full file walk. Regression installs both download variants and compares every bundled byte and manifest entry.
- MED 2, attestation list: red test showed installer omitted an untracked runtime note while attest expected it. Installer and attest now call the same source-list function; attest selects the orchestration subtree from that list. Regression compares selected bytes and checks the installed runtime passes attestation without the note.
- MED 3, scanner boundary: red test missed all six reported punctuation endings for both macOS path spellings. The rule now ends with (?![A-Za-z0-9_-]). Regression checks the exact findings through both CI CLI and local QA wrapper; generic <tmp>/T and xx/T fixtures remain clean.
- LOW, source bytes: same as before. The index selects clone files, including staged additions, and setup installs working-tree bytes, including modifications. Keep this developer workflow: setup runs the clone's working code, so installing only HEAD bytes would mix that code with an older installed runtime and prevent testing local changes. Both installer and attestation now use the same selection and bytes. A fully committed-source setup would require a broader change to every setup entry, outside this hygiene fix.

Red evidence: r1-root-red.log (2 tests / 0.277 s) and r1-installer-red.log (2 tests / 0.438 s; both download subcases reproduced). Green evidence: r1-root-focused-green.log (2 regression tests plus tests.test_generate_test_metadata, 7 tests / 8.472 s), r1-installer-focused-green.log (2 regression tests / 2.694 s). All three MEDs red -> green; both outer-repository download variants and the untracked VERSION refusal pass. The shared-list test passes the actual project-runtime attestation check; scanner checks both CI/local entry points and both neutral fixtures.

Required broad runs, sequential, with PYTHONPATH=scripts:tests at the root or ../../scripts:tests in packages/codex-agents, COCOLO_SKIP_REAL_PODMAN=1, TMPDIR=<scratch> and the prescribed cocolo-tfvenv Python:
- tests.test_identifiers_parity + tests.test_attest: 165 tests / 250.241 s; 8 failures, 9 errors, 1 skip (r1-root-verification.log). The known empty-provisioned-denylist failure remains. Attest: cache/getconf/private-scratch restrictions (3 errors + 1 failure), denied writes to the account cache (5 errors), denied Unix socket bind (1 error), and six real-ssh passphrase terminal timeouts (6 failures). The publishing regressions pass. Primary must rerun these native checks; no sandbox permission workaround attempted.
- tests.test_installer + tests.test_installer_2: 33 tests / 35.034 s; the same four readiness/collector failures recorded in original install-baseline.log (r1-installer-verification.log): test_clean_project_installs_with_explicit_empty_mapping, test_install_verify_and_remove, test_installed_runtime_creates_registered_project_partition_backup, test_clean_project_mapping_can_select_packaged_agent. New regressions and the existing untracked-owner-file regression pass. Primary native rerun still needed.
- Catalogue regenerated twice byte-identical, SHA-256 c1d43bdb6efbb3b2c610adc3c07abd9a8c9d4fb97fc68a623dc03cf881cf6f88; no catalogue diff (r1-catalogue-first.sha256, r1-catalogue-second.sha256). Catalogue generator tests all pass in the focused root run. No new module/ID registration required.
- Ruff clean; git diff --check clean; final repository identifier scan PASS with 6 private denylist terms (r1-identifier-scan.txt). Named modules only, per fix brief; no full/affected run. Evidence logs replace the account home prefix with <home>.
- All invoked test processes finished, including pty cleanup; no worker left in flight. No commit made. No existing assertion changed.

## Original build evidence

Merge bar: no HIGH findings; MED findings on publishing hygiene fixed; LOW/new ideas deferred.
No existing assertions changed. No commit made.

64 tracked evidence files scrubbed. Each final byte stream was verified against HEAD with only the per-user temp prefix replacement; affected JSON files load. No pinned fixtures identified. Two generic fixtures remain unchanged: test_container_machine.py (mount root and synthetic xx/T path), test_verified_bytecode.py (synthetic temp root without a per-user ID). Full list: scrub-audit.json.

Shared scanner: macos-temp-path detects macOS two-character bucket plus long per-user folder ID, including /private-prefixed paths. New tracked-file regression failed before the rule and passes through CI CLI and local QA template after it. Neutral placeholders pass. Existing generic roots lack a long per-user ID.

Installer: Git index file list scoped to the bundle, with refusal on Git failure; Git-less downloads retain the existing walk. New regression failed because private-notes.json was installed; now it passes, checks absence from disk and manifest, compares installed tracked bytes/digests, and verifies Git-less file-walk behavior.

Validation (sequential test processes, TMPDIR=<scratch> COCOLO_SKIP_REAL_PODMAN=1):
- root tests.test_identifiers_parity, tests.test_check_identifiers, tests.test_generate_test_metadata: 56 tests / 10.643 s; only the known test_an_empty_provisioned_denylist_means_no_private_terms failure, 1 skip.
- codex tests.test_installer, tests.test_installer_2: 31 tests / 33.430 s; 4 existing readiness/collector failures. All 4 reproduce with b315b8fa's original _bundle_files restored in memory (4 tests / 10.783 s): test_clean_project_installs_with_explicit_empty_mapping, test_install_verify_and_remove, test_installed_runtime_creates_registered_project_partition_backup, test_clean_project_mapping_can_select_packaged_agent.
- New installer regression alone: 1 test / 1.440 s, passes.
- Catalogue regenerated twice byte-identical (hash evidence alongside); generated catalogue has no diff. Metadata preflight: metadata_errors=[]; no new module or requirement ID introduced.
- Ruff: clean. Final repository identifier scan recorded separately.
- Named modules only, per brief; no full/affected run. All invoked test processes finished. Process inventory via ps was refused by the sandbox; no attempt made to bypass it.

## Raw evidence removed (decision 1017)

19 raw evidence file(s) were kept in this folder (2026-12-04): install-baseline.log, install-focused-green.log, install-green.log, install-red.log, r1-installer-focused-green.log, r1-installer-red.log, r1-installer-verification.log, r1-root-focused-green.log, r1-root-red.log, r1-root-verification.log, r2-installer-verification.log, r2-layout-green.log, r2-layout-red.log, r2-metadata-verification.log, r2-root-verification.log, r2-ruff.log, root-verification.log, scanner-green.log, scanner-red.log. They held raw test output (red and green runs), timings and affected-test selections for this unit; the results they showed are stated in this unit's other documents. The raw logs are kept privately by the owner and are no longer in the public repository.
