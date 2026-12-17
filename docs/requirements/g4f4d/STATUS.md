# F4d builder handoff — activation blockers

COCOLO-EXCEPTION via the authorized builder route; branch fix/113-f4d, base 497251d25 (accepted F4). Runner OFF. No commits, install, push, real engine or live-service action. Only production file changed: `packages/codex-agents/native-package/.codex/orchestration/codex_agents/result_scrubbing.py`. Requirements were written before the failing tests, then H-G4F4-4 was fixed and verified first.

## Incoming hand-offs and evidence (existing GL-CON-5)

All five final tests live in `packages/codex-agents/tests/test_golive_results_fix1.py`, class `ScrubberFixTests`, and use fake credentials. These and `scripts/test-requirements.json` are the RED-test files for the primary to commit separately. Product and documentation are GREEN changes; this Codex sandbox never commits.

- H-G4F4-4: `test_f4d_deferred_overlap_every_split_and_order`: accepted base RED (32 subtest failures), GREEN after preserving original-source tail candidates and deferring whole overlapping match unions. Both credential orders, all two-frame splits and exact safe prose/output/accounting pass. Separate overlap-first run: 27 tests / 8.340 s; only the established sandbox activation failure.
- H-G4F4-1: `test_f4d_undecided_prefix_empty_frames_do_no_rescans`: accepted base RED (1,000 resolutions), GREEN (zero resolutions, one carry slot). Empty strings stay in ordered pending frames without duplicate carry slots or rescanning. Nonempty fragments advance existing bounded undecided prefixes; detected short tokens retain existing bounded incremental wrap state. Existing aggregate budget, equality/overflow, cleanup and latched refusal tests pass.
- H-G4F4-2: `test_f4d_encoded_context_normalization_is_linear`: accepted base RED (19,998,004 normalized characters versus a 200,000 budget), GREEN. Leading-wrap/context eligibility is computed once, without per-token preceding-prefix slices/normalization; exact safe output is asserted.
- H-G4F4-3: `test_f4d_raw_replacements_size_each_field_once`: 493b724cd RED (48,016,028 serialized characters versus a 120,000 budget), accepted base and candidate GREEN. The accepted F4 correction already batches raw/encoded/shape spans in `_replace_short_spans`; this unit retains it and adds the missing regression. No additional per-occurrence edit path is introduced.
- H-G4F4-5: `test_f4d_reverse_overlap_discriminates_original_head`: 493b724cd RED (156 subtest failures, including direct output in both orders); accepted base RED on streaming (78 failures); candidate GREEN, direct and every split in both credential orders. The longer raw credential extends beyond the encoded credential, so longest-form ordering cannot make the old sequential replacement pass. Earlier non-discriminating test remains unchanged.

The final five tests were run unchanged against a temporary product snapshot from `git show 493b724cd`; 30 tests / 8.300 s, all five new regressions RED plus the established activation failure. Accepted product bytes were restored in `finally` and checked equal before implementation. Accepted-base RED: 30 tests / 8.170 s. Focused candidate: 54 tests / 12.819 s, all 29 result-fix1 tests and seven lifetime guards pass; only established activation failure.

Production callers remain `codex_agents/bridge.py:901` and `codex_agents/adapters/contained_transport.py:336`, both calling `ResultScrubber.feed`; `container_launch.py:1315` constructs the scrubber. Full F4 includes real bridge/registered-adapter/ledger tests in both provider fixtures with fake engines, beyond the isolated feed/finish regressions. This is unit/contained integration proof; activation still requires primary native verification.

## Validation

All F4 modules/consumers below ran together: **252 tests / 240.887 s**. All product/result/transport/routing/lifetime tests pass. Two failures: established sandbox `test_u1k2_each_control_route_succeeds_with_its_effect_and_starts_nothing` (`custody['boot'] is None`) and the catalogue check before adding the five new test names. Catalogue corrected afterward; the catalogue/registration test now passes in the final 36-test rerun with `metadata_errors: []`. No product/test code changed after the full run. No existing assertion changed; old -> new behavior and catalogue pin are in assertions.md.

Catalogue generated twice byte-identically using the prescribed read-only test virtualenv: SHA-256 `3843530d2e489734bb12e59861148bfe1ae6bedb2dc206867e3c03edeecb16bf`. The system interpreter lacks hypothesis; no dependency was installed. Existing module/layer/stage/timing registration applies, with no new requirement ID. Final Ruff and `git diff --check` pass. Native-package `.codex` has no `__pycache__`. Product SHA-256: `0f798ccd343c1278ce9efe7933e33ef5cff6db8c15ca58959ba32967dae9f335`.

Exact full command (use frozen candidate for primary native verification):

```sh
~/Code/temp/orchestrator-child-liveness/tools/run-tests.sh ~/Code/temp/g4f4d fix/113-f4d codex tests.test_golive_results tests.test_lifetime_cap_guard tests.test_golive_activation tests.test_golive_results_fix1 tests.test_golive_results_fix2 tests.test_golive_results_acca tests.test_golive_results_accb tests.test_golive_results_accc tests.test_golive_results_accd tests.test_golive_results_acce tests.test_golive_results_accf tests.test_golive_results_accg tests.test_golive_results_acch tests.test_golive_transport tests.test_golive_routing tests.test_review_verdict_required
~/Code/temp/orchestrator-child-liveness/tools/run-tests.sh ~/Code/temp/g4f4d fix/113-f4d root test_generate_test_metadata tests.test_s1_launch_metadata
COCOLO_SKIP_REAL_PODMAN=1 ~/Code/temp/cocolo-tfvenv/bin/python -B scripts/parallel_tests.py --module codex:tests.test_golive_results_fix1
```

Raw evidence retained privately for owner cleanup: `/private/tmp/g4f4d-{red,493-red,overlap-green,focused,full}.log`, wrapper directories named therein, the restored accepted-product snapshot and two catalogue generation outputs under the same prefix. No outgoing new hand-off is created; primary native activation and independent acceptance remain the existing gate. No run remains in flight.

## Final catalogue and metadata verification

- Root wrapper `test_generate_test_metadata tests.test_s1_launch_metadata`: **9/9 / 18.553 s**, `metadata_errors: []`.
- Codex wrapper `tests.test_review_verdict_required tests.test_lifetime_cap_guard tests.test_golive_activation`: **36 tests / 19.175 s**, 35 pass; only the established sandbox activation custody-boot failure. Catalogue/review checks and all seven lifetime guards pass; `metadata_errors: []`. This corrects the full run's missing-new-check registration failure.
- Required `parallel_tests.py --module codex:tests.test_golive_results_fix1`: **29/29 / 12.9 s**, `metadata_errors: []`, `requirement_failures: []`, `failed_units: []`; logs `/private/tmp/ptjnnf83d6`.
- Final raw logs: `/private/tmp/g4f4d-{root,catalogue-check,metadata}.log`. All H-G4F4-1..5 have unit regression proof; H-G4F4-3 was already fixed on accepted F4 and now has discriminating CPU coverage. Existing assertions and budget limits are unchanged; catalogue old -> new pin is recorded in assertions.md. Primary native activation verification remains required before activation; Runner stays OFF.
