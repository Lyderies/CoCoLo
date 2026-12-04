# Batch 0.8.84 status

- Worktree cocolo-0884, branch batch/0884, base 0c4615ef (0.8.83 base 601207c0 plus Phase A1, Phase A2, S29a, terminal source, goal-engine fixes and C3 claim-fence fix). No commit, install or push.
- Mirrored version-bump commit 01898881: VERSION 0.8.84; runtime release digest `dd7fe221c0941394c7d99097a6550f4a9e0df8d81698cf5689e63481932a11b5`, computed with the repository's `runtime_digest` over `RUNTIME_FILES`, exactly as test_runtime_release does. Historical entries preserved.
- Added superseded Claude release 0.8.83 from source 601207c0. Archived that commit's package inputs and compiled with `compile_bundle`; result `eb34209dacdac6d3fe00fcd8a3f4c055bb3cdf661683ea270abc527f95ff62d3` matches the existing pin. Updated packaging.py's pin provenance comment.
- Updated b4t floor pins, older-release refusal coverage, fixture README and both requirement catalogue method references. Every changed assertion and red evidence is in assertions.md.
- CHANGELOG covers Phase A1/A2 (977/999), S29a (950/954), terminal source (955), goal engine (993/998) and C3 (992/1001).
- Catalogue regenerated twice byte-identical: SHA256 `c29230d9c7eb1681258504bd61c6d45affc43839b44646f2f5650adcf034dd4e`.

## Verification

Named modules only, one test process at a time. Python: `~/Code/temp/cocolo-tfvenv/bin/python -B -m unittest`; environment: `COCOLO_SKIP_REAL_PODMAN=1 TMPDIR=<scratch> Codex cwd packages/codex-agents, `PYTHONPATH=../../scripts:tests`; Claude cwd packages/claude-agents with `src` additionally on PYTHONPATH (needed to import claude_agents); root cwd repository with `PYTHONPATH=scripts:tests`.

- tests.test_runtime_release: 3 passed, 0.010 s.
- tests.test_verified_bytecode: 47 passed, 13.265 s.
- tests.test_s17c_installed_catalogue: 31 passed, 0.424 s.
- tests.test_b4t_native_p69: 3 failed, 3.946 s. All failed in setUp before their assertions: `collector did not start`, transport `transport_unavailable`, empty collector.err. Process inspection reports `sysmond service not found` / `pgrep: Cannot get process list`. This matches the 0.8.83 bump's recorded sandbox startup failure. No assertion was weakened or skipped. Native verification remains required with the exact Codex environment/command above and module `tests.test_b4t_native_p69`, outside this sandbox.
- tests.test_b4t_takeover_store: 52 passed, 10.466 s, including the new floor and refusal of 0.8.83. Existing fixture file-handle/TemporaryDirectory ResourceWarnings did not fail the module.
- Claude tests.test_previous_release_catalogue: 14 passed, 0.278 s. Git emitted temporary-directory lookup warnings and used /tmp.
- Root test_generate_test_metadata: 8 passed, 6.928 s.
- Requested module total: 158 tests, 155 passed / 3 failed, 35.317 s unittest execution. The preliminary red runs are separate, as recorded in assertions.md.
- `~/Code/temp/cocolo-lintvenv/bin/ruff check .`: clean. `git diff --check`: clean. Both release catalogues' historical records were compared to HEAD and are unchanged; the requirement catalogue retains the recorded hash after testing.
- All launched commands completed; no test session is left in flight. Test cleanup returned; system-wide process enumeration is unavailable in the sandbox, so no independent orphan audit is claimed.

No full or affected run: the owner's brief explicitly requests named modules only, one at a time. No live installation or service operations.

## Changed files

- CHANGELOG.md
- packages/codex-agents/native-package/VERSION
- packages/codex-agents/runtime-releases.json
- packages/claude-agents/previous-releases.json
- packages/claude-agents/src/claude_agents/packaging.py
- packages/claude-agents/tests/test_previous_release_catalogue.py
- packages/codex-agents/tests/test_b4t_native_p69.py
- packages/codex-agents/tests/test_b4t_takeover_store.py
- scripts/test-requirements.json
- tests/fixtures/b4t/README.md
- docs/requirements/batch0884/STATUS.md
- docs/requirements/batch0884/assertions.md
