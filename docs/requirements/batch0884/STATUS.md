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

## Integration fixes on 146464bd — 2026-12-04

Scope: the four failed merged-batch units in the owner's fixer brief. Branch remains `batch/0884`; no commit, push, install, runtime source, version, release digest, scanner or shipped QA-template change. Named modules only, one test process at a time; no full/affected run.

1. Fake-client AST seam: Phase A2 made `FAKE_CHILD` an expression while e2e_support still literal-evaluated it. `learning_support.py` now owns one plain-literal `FAKE_CHILD_BODY`; its normal caller and e2e_support prepend the strict-schema import using their respective orchestration roots. The shared strict rule remains unchanged. A new test in the existing `test_e2e_strictness` module first failed at the same AST conversion, then passed and verified the strict rule was imported from a separate copy under test with `-I -B`. No new module or requirement ID.
2. S29a-8 expectations: `release-evidence` is intentional Phase A2 M2 tag evidence (see `docs/requirements/phase-a/STATUS.md`); `terminal-build` is intentional optional S50a candidate packaging (see `docs/requirements/s50a-terminal-src/STATUS.md`). The exact job-set and requirements-needs expectations now describe the merged workflow. Existing names, matrices, pins and the linux-limits exclusion remain checked. Two expectation-value changes are mapped old -> new in assertions.md under decision 670.
3. Identifier parity: actual template stderr was `qa-security:1: home-path` and `qa-security:4: home-path`. The scanned file is the test's generated, committed fixture wrapper: its interpreter placeholders contained the home-directory venv symlink from `sys.executable`. `fill_template()` now resolves that link to the installed interpreter before committing the fixture. There was no merged source-file leak and no scanner/template change; all existing scan assertions remain intact.

### Final module verification

Root environment: `PYTHONPATH=scripts:tests TMPDIR=<scratch> Codex environment from `packages/codex-agents`: `PYTHONPATH=../../scripts:tests TMPDIR=<scratch> COCOLO_SKIP_REAL_PODMAN=1`. Interpreter: `~/Code/temp/cocolo-tfvenv/bin/python -B -m unittest <module>`.

| Module/class | Tests | Seconds | Result |
| --- | ---: | ---: | --- |
| root `test_e2e_strictness` | 24 | 0.415 | pass; fake-source regression red -> green; deliberate missing-tool traceback is part of the existing negative test |
| codex `tests.test_bridge.StrictSchemaTests` | 8 | 0.131 | pass, including real fake-client rejection of an unsupported schema |
| root `test_linux_limits_check` | 61 | 0.246 | red -> green; all S29a workflow tests pass |
| root `test_identifiers_parity` | 33 | 2.232 | red -> green; one existing platform skip |
| root `test_ci_stages` | 12 | 0.001 | pass, including Phase A2 M2 evidence wiring |
| root `test_s33d_terminal_release` | 17 | 0.121 | pass, including workflow action-pin audit |
| root `test_test_framework` | 45 | 0.960 | pass |
| codex `tests.test_s14g_hold_queries` | 11 | 1.187 | pass |
| codex `tests.test_lifetime_cap_guard` | 7 | 0.772 | pass |
| root `test_generate_test_metadata` | 8 | 6.938 | pass |
| codex `tests.test_b4t_native_audit_p66` | 1 | 0.025 | sandbox error before source extraction: World cannot create its required account-home `.cache` scratch folder |
| codex `tests.test_b4t_native_audit_v34` | 1 | 0.025 | same sandbox error before source extraction |
| codex `tests.test_claude_structured_output` | 13 | 5.103 | sandbox failures: dispatch returns `process_tracking_unavailable` before provider launch; teardown's `ps` is denied; 14 assertion/subtest failures and 14 errors |

The initial P66 run was likewise blocked (1 test, 0.021 s); direct `fake_child_source()` plus the new isolated-copy test reproduced the requested AST red independently. Neither native module nor structured-output coverage is claimed green. Native confirmation outside this sandbox remains required, from `packages/codex-agents`, one module per invocation:

```sh
PYTHONPATH=../../scripts:tests TMPDIR=<scratch> COCOLO_SKIP_REAL_PODMAN=1 ~/Code/temp/cocolo-tfvenv/bin/python -B -m unittest tests.test_b4t_native_audit_p66
PYTHONPATH=../../scripts:tests TMPDIR=<scratch> COCOLO_SKIP_REAL_PODMAN=1 ~/Code/temp/cocolo-tfvenv/bin/python -B -m unittest tests.test_b4t_native_audit_v34
PYTHONPATH=../../scripts:tests TMPDIR=<scratch> COCOLO_SKIP_REAL_PODMAN=1 ~/Code/temp/cocolo-tfvenv/bin/python -B -m unittest tests.test_claude_structured_output
```

Catalogue regenerated twice in sequence with `python -B scripts/generate_test_metadata.py --catalogue`; `cmp` confirms byte-identical output, also unchanged from HEAD. SHA256 remains `c29230d9c7eb1681258504bd61c6d45affc43839b44646f2f5650adcf034dd4e`. Ruff 0.16.3 `check .` passes. `git diff --check` passes. A repository-wide `scripts/check_identifiers.py` scan with a provisioned empty denylist also passes (zero findings).

All launched commands have exited. Both native audits stopped before World started its cleanup guardian, and structured-output dispatch refused at the process-tracking preflight before launching a provider; completed fixture/provider probes used synchronous subprocess waits. The scratch folder contains no leftover test directories. A system-wide orphan inventory is unavailable because this sandbox denies `ps`; no independent global-process audit is claimed. No running test/tool session is left.

Integration files: `packages/codex-agents/tests/learning_support.py`, `scripts/e2e_support.py`, `tests/test_e2e_strictness.py`, `tests/test_linux_limits_check.py`, `tests/test_identifiers_parity.py`, `docs/requirements/batch0884/assertions.md`, `docs/requirements/batch0884/STATUS.md`.
