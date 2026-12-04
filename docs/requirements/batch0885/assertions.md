# 0.8.85 assertion map (merge seams; integration, decision 670 rule)
- scripts/test-stages.json / test-layers.json: codex:tests.test_review_verdict_required unit/unit -> integration/scenario (its test
  runs the fake Codex client as a process; the unit stage forbids processes). No assertion changed.

## Version-bump assertions (0.8.84 -> 0.8.85)

- `test_b4t_native_p69.py`: expected `floor_version` and accepted `check_floor` version 0.8.84 -> 0.8.85; the build must publish and accept its own floor. The 0.8.69 refusal stays unchanged.
- `test_b4t_takeover_store.py`, `FloorTests`: runtime floor row `[(1, '0.8.84')]` -> `[(1, '0.8.85')]`; refused-older loop adds 0.8.84, preserving HistoryError and unchanged-store assertions. Method suffix `_0882_and_0883` -> `_0882_0883_and_0884`; both RS-B-B4t-3/-9 catalogue references follow. The superseded release must also be refused.
- `test_previous_release_catalogue.py`: both catalogue count assertions 44 -> 45, for the superseded Claude release 0.8.84. Accepted digest-set assertion stays unchanged if source compilation confirms the existing bundle pin.
- Runtime release, verified bytecode and installed catalogue tests: no assertion edits. VERSION selects the new release; historical records stay unchanged.

## Version-bump red evidence

All tests used the checked run-tests wrapper, one process at a time.
- `FloorTests`: 4 tests in 1.212 s; one failure, expected floor 0.8.85 versus actual 0.8.84, before VERSION changed.
- Both Claude catalogue count tests: 2 tests in 0.044 s; both failed, expected 45 versus actual 44, before adding the previous-release record.
- `tests.test_runtime_release`: 3 tests in 0.010 s; one failure because VERSION 0.8.85 had no runtime release record, before adding the computed digest.
- Compiling archived 0.8.84 source `cd061472` with `compile_bundle` confirmed bundle digest `eb34209dacdac6d3fe00fcd8a3f4c055bb3cdf661683ea270abc527f95ff62d3`; accepted digest-set assertion remains unchanged. Source paths were resolved before compilation, as the packaging tool refuses symlink ancestors.

Final module results and the native sandbox limit are recorded in STATUS.md. No other existing assertion was changed or removed; the earlier merge-seam entries above are preserved.
