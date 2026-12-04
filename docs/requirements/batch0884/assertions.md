# Batch 0.8.84 changed assertions (old -> new, reason)

The accepted version bump is 0.8.83 -> 0.8.84. The takeover floor follows PACKAGE_VERSION; no requirement or refusal is weakened.

- `test_b4t_native_p69.py`, `RealP69LaunchCopyTests.test_B4t_0871_idle_real_P69_service_is_taken_over_without_a_signal_and_the_floor_rises`: expected `floor_version` `'0.8.83'` -> `'0.8.84'`; `check_floor(db, '0.8.83', RuntimeError)` -> `check_floor(db, '0.8.84', RuntimeError)`. The update must publish and accept its own floor. The released 0.8.69 refusal and its assertions remain unchanged. Docstring, requirement explanation and floor comment follow the new version.
- `test_b4t_takeover_store.py`, `FloorTests`: expected runtime_floor row `[(1, '0.8.83')]` -> `[(1, '0.8.84')]`. The refused-older loop `'0.8.68'` through `'0.8.82'` -> `'0.8.68'` through `'0.8.83'`: the existing `HistoryError` and unchanged-store assertions now also cover the superseded 0.8.83 release. Method suffix `..._0880_0881_and_0882` -> `..._0880_0881_0882_and_0883`; both RS-B-B4t-3/-9 catalogue references follow. Comments and fixture README update 0.8.83 -> 0.8.84.
- `test_previous_release_catalogue.py`, `CatalogueTests.test_the_shipped_catalogue_is_accepted`: expected count `43` -> `44`; `CatalogueTests.test_cl1_a_catalogue_up_to_2_mib_is_accepted`: expected count `43` -> `44`. The new record is superseded release 0.8.83, source 601207c0. `compile_bundle` on that commit's archived inputs produced the already pinned `eb34209dacdac6d3fe00fcd8a3f4c055bb3cdf661683ea270abc527f95ff62d3` digest; the accepted digest-set assertion is unchanged. The packaging pin comment and catalogue test comment now include that release.
- `test_runtime_release.py`, `test_verified_bytecode.py` and `test_s17c_installed_catalogue.py`: no assertion edits. VERSION selects the new runtime release record; all historical runtime release entries are preserved.

## Red evidence before implementation

- FloorTests: 4 tests, 1.200 s; one failure: expected `[(1, '0.8.84')]`, actual `[(1, '0.8.83')]`.
- The two Claude catalogue count tests: 2 tests, 0.039 s; both failed `44 != 43` before adding the record.
- After VERSION changed, before recording its computed digest: RuntimeReleaseTests, 3 tests, 0.010 s; one failure because 0.8.84 was absent from runtime-releases.json.
- Two preliminary test invocations from the repository root failed module imports (0.000 s each); corrected by running from the requested package directory. These are command-location errors, not red requirement evidence.

Final module results and any sandbox verification limits are recorded in STATUS.md. No other existing assertion was changed or removed for the version bump.

## Integration fixes on 146464bd (owner decision 670)

These reconcile already accepted merged units; they introduce no product behavior change. Two existing expectation values change in `tests/test_linux_limits_check.py`, `WorkflowTests.test_S29a_8_existing_job_names_are_unchanged_and_the_new_job_is_not_required_yet`:

- Expected job set `{checks, unit, integration, full, release-replay, integration-budget, pr-e2e, lifecycle-e2e, requirements, assertion-diff, linux-limits}` -> the same set plus `{release-evidence, terminal-build}`. Phase A2 M2 intentionally adds the tag-only release-evidence producer; S50a intentionally adds the optional terminal-build producer. All previous job names and the exact-set equality remain. The loop checking that other jobs do not depend on linux-limits now also checks both added jobs.
- Expected requirements dependencies `[unit, integration, full, pr-e2e]` -> `[unit, integration, full, pr-e2e, release-evidence]`. Phase A2 M2 intentionally feeds performance and lifecycle evidence to the tag release gate; its own recorded assertion change and `test_ci_stages` already require this dependency. The separate assertion excluding linux-limits, matrix names, Linux job action SHA pins, and existing required-job version-tag assertions remain unchanged.

Red: `test_linux_limits_check` ran 61 tests in 0.242 s, with the exact-set assertion failing on the two added jobs. Inspection also found the stale dependency expectation immediately below it. Green: 61 tests, 0.246 s; `test_ci_stages` 12 tests, 0.001 s; `test_s33d_terminal_release` 17 tests, 0.121 s.

No existing assertion changed in the fake-client or identifier fixes:

- `fake_child_source()` directly reproduced `ValueError` from literal-evaluating the f-string/concatenation. New `test_e2e_strictness.FakeChildSourceTests.test_the_shared_fake_imports_the_strict_rule_from_the_copy_under_test` reproduced that error before implementation (24-test module, 0.390 s), then passed after extracting the single plain-literal `FAKE_CHILD_BODY`. Both callers retain the shared strict-schema import and supply their own orchestration root. The regression runs the generated client with an isolated interpreter against a separate source copy and checks the imported rule's actual filename. Final module: 24 tests, 0.415 s; existing `tests.test_bridge.StrictSchemaTests`: 8 tests, 0.131 s.
- `test_identifiers_parity` reproduced the empty-denylist failure (33 tests, 2.190 s). Running its actual template and reading stderr identified `qa-security:1: home-path` and `qa-security:4: home-path`. This test scans its own tiny committed fixture repository, not merged repository files: `fill_template()` had inserted the home-directory venv symlink path at both interpreter placeholders. Resolve that symlink to the installed interpreter before writing the fixture. The scanner and shipped template are untouched; no exclusion or allowlist is added. Green: 33 tests, 2.232 s, one existing platform skip.

The requested native audits and structured-output module were rerun without skips or assertion edits. Their sandbox failures and exact native rerun instructions are recorded in STATUS.md; no native green is claimed.
