# Batch 0.8.85 fast release status

- Code-writing builder exception, authorised by the owner. Worktree cocolo-0885fast, branch release/0885-fast, base 8e6e8fd8. No commit, install, push or service changes; no NATIVE-LAUNCHES.md created.
- Mirrored the original 0.8.84 bump 146464bd and its cleaned-history equivalent 270680d1, found with the requested git log message search.
- VERSION is 0.8.85. Runtime digest `a78dbfdee0c39ecfd1e0c49cf759553f108b2dc9702c4fa64d615d9c1afb3419` was computed by the repository's `runtime_digest` over `RUNTIME_FILES`, exactly as test_runtime_release does; all historical runtime release records are unchanged.
- Added superseded Claude release 0.8.84 from cleaned-history source cd061472. Archived the commit's package inputs and compiled with `compile_bundle`; digest `eb34209dacdac6d3fe00fcd8a3f4c055bb3cdf661683ea270abc527f95ff62d3` matches the existing installer pin. packaging.py records the provenance; all historical previous-release records are unchanged.
- Updated b4t floor pins, added 0.8.84 to refused older releases, updated the fixture README and both requirement catalogue method references. Appended old -> new assertion explanations and red evidence to the existing assertions.md, preserving the merge-seam entries.
- CHANGELOG covers required non-null review verdicts for both providers and the recorded live Codex probe (decisions 1017/1021), plus the per-commit scanner, publish-hygiene CI job, pre-push hook and raw-evidence policy (1017/1022/1023). The required-check ruleset action follows the first CI run and is outside this builder's scope.
- Requirement catalogue generated twice byte-identical; SHA256 `18aaac06542bec64eac7c125ed72908effbe834005294220352a1c5efa462a9f`.

## Verification

Every test used the owner's `tools/run-tests.sh` wrapper against this worktree and branch, one module/process at a time, with its checked memory, package environment, temporary directory and real-Podman opt-out. Only the requested modules were run, apart from the preliminary red cases recorded in assertions.md.

| Suite | Module | Tests | Result | Seconds |
|---|---|---:|---|---:|
| codex | tests.test_runtime_release | 3 | pass | 0.010 |
| codex | tests.test_verified_bytecode | 47 | pass | 13.699 |
| codex | tests.test_s17c_installed_catalogue | 31 | pass | 0.434 |
| codex | tests.test_b4t_native_p69 | 3 | fail during setup | 4.000 |
| codex | tests.test_b4t_takeover_store | 52 | pass | 10.642 |
| claude | test_previous_release_catalogue | 14 | pass | 0.290 |
| root | test_generate_test_metadata | 8 | pass | 7.195 |

Total: 158 tests, 155 passed / 3 failed, 36.270 s unittest execution; preliminary red runs excluded.

The three native P69 tests fail in setUp before their takeover/floor assertions: collector did not start, transport_unavailable, empty collector.err. Process inspection reports sysmond unavailable and cannot get the process list. This matches the sandbox startup failure recorded for 0.8.84; no assertion was weakened or skipped. Native verification remains required outside this sandbox with the same wrapper command and codex module tests.test_b4t_native_p69.

Takeover-store fixture file-handle and TemporaryDirectory ResourceWarnings, and Claude git temporary-directory lookup warnings, did not fail their modules. Ruff and git diff --check are clean. No test session remains in flight; independent orphan enumeration is unavailable in this sandbox. No full or affected run: the brief explicitly requested named modules only, sequentially.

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
- docs/requirements/batch0885/STATUS.md
- docs/requirements/batch0885/assertions.md
