# F4 builder handoff — sub-gate 4.7

Branch `fix/113-f4`, base `731b59aab`. Runner remains OFF. All work is uncommitted, as requested; no commit/install/push or live service action was performed. No other-lane source was changed. Red tests: `packages/codex-agents/tests/test_golive_results.py`; the primary can commit that test plus its metadata before the green `result_scrubbing.py` change.

## Requirement evidence

- GL-TEST-1 / BLK-11: the exact named `ContainedResultsTests.test_contained_claude_result_is_recorded` now reuses `test_golive_results_fix1.DispatchRecordingTests.test_h5_production_dispatch_records_claude_result` via unittest's fixture lifecycle. That helper calls real `bridge.dispatch`, the registered Claude adapter, and `LearningLedger.record_dispatch_result`; it checks real ledger persistence and raw-answer artifacts. No test-side handoff substitutes for production dispatch recording. Temporary mutation of Claude's adapter terminal return (`result` to `None`) fails the exact named test. Restored bytes match SHA-256 `4558e86fa10faf466078284bb0ebb79cc513e2df15462d890f6db2f136770c47` (also no adapter diff).
- H-U17F / GL-CON-5: `ContainedResultsTests.test_wrapped_base64_every_offset_and_wrap_position_on_both_result_paths` was red with 32 subtest failures before the product fix; the added split-CRLF cases were separately red with 16 subtest failures before the tail fix. Final matrix is green for both real bridge provider entries, every byte offset 0–3, standard and URL-safe base64 (Unicode canary ensures distinct encodings), LF/CRLF at every interior wrap position, repeated wraps, and fragments cut before/inside/after actual and JSON-escaped wraps. Checks include original callback frames, provider result, report, raw-answer equality, real Records handoff equality, one redaction per encoded copy and preserved safe prose. The H-U17F unit obligation has evidence; U21's independent activation review and primary native acceptance remain pending.
- `result_scrubbing.py` retains interior base64 forms for all three bit alignments and matches optional wrapping between encoded characters. Tail retention understands complete and partial wraps, including JSON escapes, while keeping original source offsets and the existing aggregate pending-byte bound.
- Assertion replacements are itemized in [assertions.md](assertions.md): four test-side Claude handoff assertions become seven existing production-dispatch/ledger/raw-answer assertions. Scrubbing assertions are added; none weakened.

## Verification

- Final named affected run: 237 tests, 34.337 s; 236 pass, only the independently established baseline activation failure remains (`test_u1k2_each_control_route_succeeds_with_its_effect_and_starts_nothing`, custody boot is None). Primary must run natively before acceptance. Baseline was 28 tests / 8.658 s with the same failure; original result and lifetime-guard tests passed.
- Root metadata and launch metadata: 9/9, 19.283 s. Review-verdict catalogue module included in the affected run.
- Required `parallel_tests.py --module codex:tests.test_golive_results`: 4/4, 18.2 s elapsed, `metadata_errors: []`, `requirement_failures: []`, `failed_units: []`.
- The strengthened module uses the existing real-dispatch fixture's temporary Git workspace, so its layer changes component -> scenario (stage remains integration), matching fix1/fix2. Measured timing 1.0 -> 15.8 s. Fixture isolation removes only the metadata worker's synthetic numeric custody token from its temporary environment, restoring it at cleanup; otherwise the real scrubber mistakes `1` for a credential and redacts the fake client's version. No scrubber is mocked.
- Catalogue regenerated twice after final test/layer changes: byte-identical SHA-256 `b69d4e350e78af316691edb1741d21c439f0e85ac81dc857851da1c20f01f27d`. No new requirement ID or module. `ruff check .` and `git diff --check` pass.
- Durable sanitized numbers are in [evidence.json](evidence.json). Temporary raw logs retained for owner cleanup: `/private/tmp/g4f4-{red,split-red,propagation-mutation,final-affected,root,metadata-final}.log`; wrapper temp directories are named in those logs. Earlier diagnostic logs may also remain under `/private/tmp/g4f4-*`. No run remains in flight.

## Exact primary native commands

Run after freezing this tree, including the full grep-derived result-scrubbing consumer set:

```sh
~/Code/temp/orchestrator-child-liveness/tools/run-tests.sh ~/Code/temp/g4f4 fix/113-f4 codex tests.test_golive_results tests.test_lifetime_cap_guard tests.test_golive_activation tests.test_golive_results_fix1 tests.test_golive_results_fix2 tests.test_golive_results_acca tests.test_golive_results_accb tests.test_golive_results_accc tests.test_golive_results_accd tests.test_golive_results_acce tests.test_golive_results_accf tests.test_golive_results_accg tests.test_golive_results_acch tests.test_golive_transport tests.test_golive_routing tests.test_review_verdict_required
~/Code/temp/orchestrator-child-liveness/tools/run-tests.sh ~/Code/temp/g4f4 fix/113-f4 root test_generate_test_metadata tests.test_s1_launch_metadata
COCOLO_SKIP_REAL_PODMAN=1 ~/Code/temp/cocolo-tfvenv/bin/python -B scripts/parallel_tests.py --module codex:tests.test_golive_results
```

The direct-consumer grep covered `_forms`, `_base64_forms`, `_form_pattern`, `_refresh`, `_tail`, `ResultScrubber` and `result_scrubbing` across root, Claude and Codex tests. It names result fix1/fix2, acceptance a–h, routing and transport; all are in the command above. Review uses this evidence but does not close the native activation failure or turn the runner on.
