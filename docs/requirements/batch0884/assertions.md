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

Final module results and any sandbox verification limits are recorded in STATUS.md. No other existing assertion was changed or removed.
