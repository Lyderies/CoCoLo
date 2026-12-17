# F4d — Fix round 1

COCOLO-EXCEPTION via the authorized `tools/cocolo-builder.sh` route. Worktree `g4f4d`, branch `fix/113-f4d`, starting HEAD `68fdd2578`; accepted F4 base `497251d25`. Runner OFF. Fake credentials only. No commits, install, push, real engine or live-service actions. Production scope remains `result_scrubbing.py` only.

## Requirement -> red -> green

Seven additive tests in `packages/codex-agents/tests/test_golive_results_fix1.py`, class `ScrubberFixTests`, refine existing GL-CON-5 and H-G4F4-1..5. Requirements were recorded before tests; all findings reproduced on the starting product before implementation. RED-test files for the primary: that Python module and `scripts/test-requirements.json`. The primary must commit the red tests separately; this Codex sandbox leaves all changes uncommitted.

- Overlapping occurrences: `test_f4d_round1_overlapping_starts` RED in both whole and streaming 16+1+finish subtests (`[removed]a`); GREEN exactly `[removed]`.
- Original short-encoding discovery: `test_f4d_round1_raw_overlap_preserves_short_encoded_candidate` RED (refusal after original evidence was destroyed); GREEN exactly `[removed]!` for the named two-frame witness.
- Auth carry CPU/release: `test_f4d_round1_auth_carry_work_and_release` RED (80,601 slot visits against 12,000 budget); GREEN, with more than 380 of 401 frames releasable before finish.
- Cyclic overlap CPU: `test_f4d_round1_cyclic_credential_work` RED (641,600 original characters visited against 96,000 budget); GREEN, exactly one marker over 400 alternating 8-character blocks.
- Third CPU budget: `test_f4d_round1_auth_occurrences_have_linear_suffix_work` RED on BOTH starting HEAD and accepted `497251d25`: 14,487,500 suffix characters copied against a 580,000 budget. GREEN after one trailing-dot boundary scan. The earlier inherited raw-sizing test remains unchanged; this test supplies the missing accepted-base discrimination.
- Deferred shape offset: `test_f4d_round1_shape_continuation_preserves_leading_prose` RED (` [removed]!`); GREEN (`see [removed]!`).
- Uppercase escapes: `test_f4d_round1_uppercase_escape_forms_every_split` RED inside uppercase percent/Unicode escape sequences; GREEN at every split and for whole fields.

The original five F4d tests remain unchanged. Original H-G4F4-4 and reverse-overlap regressions still cover every split and both credential orders. New whole/stream overlap subtests were separately rerun RED on the original snapshot after strengthening test reporting, then candidate bytes were restored before validation. Historical snapshot runs used exact `git show` product bytes, saved/restored locally; no Git index or commit changes.

## Implementation

Credential discovery advances one original start past every regex hit, preserving literal-prefix optimization and including overlapping occurrences. Whole fields and retained original suffixes plus new frames are inspected before any mutation, including continuations and short encoded tails. Original intervals merge once; one batch per resolution renders all changes and sizes each changed field once.

Coverage intervals record whether a marker has already been emitted. Only intersections with unresolved suffix candidates survive into the next resolution; a connected cycle cannot pull retention back through all earlier matches. The first retained slot has an explicit source offset, so safe leading output is not rediscovered or consumed by continuation handling. Auth and other shape continuations carry explicit offsets. Already resolved auth bytes drain promptly. Tail normalization is limited to the maximum possible credential-form suffix, and incomplete escape hex digits use the same canonical case as complete forms.

The existing aggregate pending budget, refusal latch, cleanup, ambiguous-dot threshold, protected fields, frame order and callback structure remain in force. The pre-approved lifetime registry count changes 3 -> 2 because two dot-limit comparisons now share one source line; existing refusal tests pass. Catalogue old -> new SHA and every behavior/budget change are in `assertions.md`.

## Validation

Initial RED run: 36 tests / 19.031 s, seven failures plus the short-encoding refusal error (all seven new tests RED). Accepted-base third-budget run: 1 test / 0.012 s, RED. Whole/stream overlap confirmation: 1 test / 0.004 s, both subtests RED.

First focused GREEN: 52/52 / 21.010 s. Initial all-F4 run: 259 tests / 340.925 s; five existing wrapped-matrix subtests timed out at their 5-second containment deadlines, plus the established sandbox activation custody-boot failure and expected static lifetime registry re-pin failure. Literal-prefix matching and bounded tail normalization were then optimized, and the registry corrected without changing functional assertions. Final focused GREEN: 59/59 / 12.208 s, including all result-fix1, lifetime, continuation-offset, punctuation and accounting tests.

Final all-F4 run: **259 tests / 242.332 s**, 258 pass. The only failure is the previously recorded sandbox `test_u1k2_each_control_route_succeeds_with_its_effect_and_starts_nothing` (`custody['boot'] is None`); all eight contained-results tests, wrapped-output matrices, transport/routing tests, result-fix1/2, acceptance modules, lifetime guards and catalogue checks pass. `metadata_errors: []`. No production or test code changed after this run.

Root wrapper: **9/9 / 19.494 s**, `metadata_errors: []`. Required `parallel_tests.py --module codex:tests.test_golive_results_fix1`: **36/36 / 13.1 s unit time (13.2 s elapsed)**, `metadata_errors: []`, `requirement_failures: []`, `failed_units: []`, private logs `/private/tmp/ptslyawjrz`. Catalogue generated twice byte-identically and compared equal with the candidate: SHA-256 `5c2568fe7ed6731f342cb4596232fb99d7566c2443a9b785dbbaa09bb0a4465d`. No new module, requirement ID, layer, stage or timing entry was introduced.

Final Ruff and `git diff --check` pass. Native-package `.codex` has no `__pycache__`. Final product SHA-256: `5d340a1e90e7b38fad24441a9c7c19e4a06a71c7697e44697f065f200b69b9c6`. No run remains in flight. No native/live claim is made; primary native verification and independent acceptance remain required. Runner stays OFF.

## Commands and private evidence

```sh
~/Code/temp/orchestrator-child-liveness/tools/run-tests.sh ~/Code/temp/g4f4d fix/113-f4d codex tests.test_golive_results tests.test_lifetime_cap_guard tests.test_golive_activation tests.test_golive_results_fix1 tests.test_golive_results_fix2 tests.test_golive_results_acca tests.test_golive_results_accb tests.test_golive_results_accc tests.test_golive_results_accd tests.test_golive_results_acce tests.test_golive_results_accf tests.test_golive_results_accg tests.test_golive_results_acch tests.test_golive_transport tests.test_golive_routing tests.test_review_verdict_required
~/Code/temp/orchestrator-child-liveness/tools/run-tests.sh ~/Code/temp/g4f4d fix/113-f4d root test_generate_test_metadata tests.test_s1_launch_metadata
COCOLO_SKIP_REAL_PODMAN=1 ~/Code/temp/cocolo-tfvenv/bin/python -B scripts/parallel_tests.py --module codex:tests.test_golive_results_fix1
```

Private evidence for owner cleanup: `/private/tmp/g4f4d-round1-{red,497-red,overlap-red,focused,focused2,full,full2}.log`, `/private/tmp/g4f4d-round1-{root,metadata}.log`, the two catalogue-generation outputs and wrapper directories named there. Product snapshots and helper scripts under the same prefix are temporary evidence only; no handoff depends on their continued existence. No new outgoing handoff; primary native activation/independent acceptance are existing gates.
