# F4d — Fix round 2

COCOLO-EXCEPTION through the authorized `tools/cocolo-builder.sh` route. Worktree `g4f4d`, branch `fix/113-f4d`, starting/current HEAD `515050d80`. Runner OFF. Fake credentials only. No commit, push, merge, install, real-engine or live-service action. Product scope: `result_scrubbing.py` only. Both full NOT-READY review replies from `040-g4-f4d-confirm-run-20261218-080144` were read before tests or changes.

## Requirements and red-to-green evidence (GL-CON-5)

Accepted requirements were recorded before implementation: short boundary-valid suffix fallback; all protected raw credential lengths; complete secret-bearing base64 boundary sextets; auth-marker emission provenance; bounded shape/auth/active-key work; and coverage of the particular close-time shape tail. Discovery remains on ORIGINAL retained text.

The following are `ScrubberFixTests` in `packages/codex-agents/tests/test_golive_results_fix1.py`:

- `test_f4d_round2_short_boundary_failure_links`: RED at cut 4, `xq!q!q!` leaked fake `q!q`; GREEN `xq![removed]!`, whole field and every split. Shared failure links follow shorter boundary-valid suffixes.
- `test_f4d_round2_short_raw_protected_values`: RED for protected ids, keys and usage values below eight characters, including `?`; GREEN refusal in whole and streaming APIs for every tested raw length.
- `test_f4d_round2_embedded_base64_boundary_sextets`: RED with a secret-bearing residual `z` before the safe suffix; GREEN removes both dependent boundary sextets for all three byte alignments, whole and every split. Existing wrapped/ledger matrices now assert these stricter intervals too.
- `test_f4d_round2_fully_deferred_auth_marker`: RED `!` at cut 23 of the specified Bearer witness; GREEN exactly `[removed]!` whole and every split. Continuations suppress only after their originating marker is emitted.
- `test_f4d_round2_shape_regex_work`: RED 245,412 candidate token-byte visits against 24,020; GREEN. The implementation scans one trailing token run and searches only its fixed-size shape prefixes, removing the backtracking suffix quantifier.
- `test_f4d_round2_whitespace_auth_work_and_release`: RED 47,257 `_tail` characters against 6,140; GREEN incremental whitespace handling, bounded unresolved separator state, preserved ordinary auth prose and prompt release after resolved auth. Beyond 4,096 marker/separator characters refuses and clears run state.
- `test_f4d_round2_active_keys_are_incremental`: RED 60,100 dictionary-key visits against 12,000; GREEN identity/path indices and incremental blocked-frame counts. Per-identity whole-field results remain equal to the streamed output.
- `test_f4d_round1_auth_occurrences_have_linear_suffix_work`: replaced the historical spelling-dependent line counter with AST instrumentation of evaluated string-slice lengths throughout the production module, including helpers. Confirmed RED on accepted `497251d25`: **14,487,695** characters against the unchanged **580,000** budget; GREEN with a nonzero-observation assertion. No historical product bytes remain in the worktree.
- `test_f4d_round2_partial_shape_covers_this_tail`: RED whole closing field `[removed]! sk-abcd`; GREEN `[removed]! [removed]` for the whole closing field and every normal split. D1849 narrows the exemption to a span covering this particular tail, rather than any unrelated shape.

Additional integration corrections have their own red evidence: `test_f4d_round2_covered_shape_prefix_does_not_block_delivery` was RED (no delivered frame) before retaining already-emitted covered evidence in a private slot; `test_f4d_round2_init_fields_are_whole_values` was RED (init held) before resolving init metadata as whole values; `test_f4d_round2_private_suffix_charges_its_stream_key` was RED (22 source bytes versus a 2,013-byte key charge) before charging identity/path bookkeeping as well as source bytes. All are GREEN, with original source retained and exact whole/continuation results. `test_f4d_round2_message_boundaries_preserve_accounting` additionally checks wrapped messages across repeated identities and complete accounting cleanup.

## Assertion and implementation scope

All old -> new assertions, including the protected-field threshold, boundary sextets, per-tail close rule, generic operation counter, explicitly delimited transport fixtures and lifetime-registry changes are in `assertions.md`. No assertion was silently removed. The two old protected-threshold test names remain for catalogue stability. The metadata-only transport fixture clears its fake bookkeeping token, as the other result fixtures already do.

Raw and encoded prefix discovery share failure-link automata. Encoded matches preserve original source coordinates across supported wraps. Covered source can outlive its emitted frame in a private charged slot; it is never substituted with marker text before discovery. New key indices and retained evidence are discarded on close, finish or refusal. The aggregate cap, auth-dot limit, failure latch, protected structures, frame order and production callbacks remain enforced.

RED-test files for the primary's separate red commit: `packages/codex-agents/tests/test_golive_results_fix1.py`, `packages/codex-agents/tests/test_golive_results.py`, `packages/codex-agents/tests/test_golive_results_accb.py`, plus generated `scripts/test-requirements.json`. Registry changes are in `packages/codex-agents/tests/lifetime_caps.json`. This Codex sandbox leaves everything uncommitted.

## Final validation

- Full required F4d wrapper list: **271 tests / 222.056 s; 270 pass**. Every result, wrapped matrix, transport, routing, lifetime and review-catalogue test passes. The sole failure is the previously established sandbox activation test `test_u1k2_each_control_route_succeeds_with_its_effect_and_starts_nothing`, `custody['boot'] is None` at `test_golive_activation.py:747`. `metadata_errors: []`.
- Root wrapper `test_generate_test_metadata tests.test_s1_launch_metadata`: **9/9 / 18.839 s**, `metadata_errors: []`.
- Required metadata runner for all three touched modules: **64/64 tests, 10/10 units; 122.0 s elapsed**, exit 0, `metadata_errors: []`, `requirement_failures: []`. Report-only scenario budget debt: `test_golive_results` aggregate 253.670 s against its existing 60 s catalogue budget. No budget pin or waiver changed; local budgets are report-only under builder rules.
- Catalogue generated twice byte-identically: `173dd99c1ba3a88c6046ae0feadd7b8ef65255f5e60de6b236bd694bfe7acf96`. No new module, requirement ID, layer, stage or timing entry.
- Ruff passes. Final `git diff --check` and native-package `.codex` bytecode checks pass. Product SHA-256: `122dcb70847d4aeeffa4cb214d4d54c164bc358e022541457764c2ed14b756a5`.

Intermediate results are superseded, not acceptance evidence: an initial per-form boundary implementation hit the wrapper's 900-second lane limit; shared failure links removed that construction/scanning cost. The first complete matrix pass exposed the init-field ambiguity and covered-source delivery issues, which were reproduced with explicit red regressions before correction. The final required module list above ran again after the private key-accounting correction. No run remains in flight; only documentation changed afterward.

Required commands (run from the control repository's tools; test target is this worktree):

```sh
~/Code/temp/orchestrator-child-liveness/tools/run-tests.sh ~/Code/temp/g4f4d fix/113-f4d codex tests.test_golive_results tests.test_lifetime_cap_guard tests.test_golive_activation tests.test_golive_results_fix1 tests.test_golive_results_fix2 tests.test_golive_results_acca tests.test_golive_results_accb tests.test_golive_results_accc tests.test_golive_results_accd tests.test_golive_results_acce tests.test_golive_results_accf tests.test_golive_results_accg tests.test_golive_results_acch tests.test_golive_transport tests.test_golive_routing tests.test_review_verdict_required
~/Code/temp/orchestrator-child-liveness/tools/run-tests.sh ~/Code/temp/g4f4d fix/113-f4d root test_generate_test_metadata tests.test_s1_launch_metadata
COCOLO_SKIP_REAL_PODMAN=1 ~/Code/temp/cocolo-tfvenv/bin/python -B scripts/parallel_tests.py --module codex:tests.test_golive_results_fix1 --module codex:tests.test_golive_results_accb --module codex:tests.test_golive_results
```

## Outgoing hand-offs

| ID | Source | Exact obligation | Proof | Receiver/stage |
| --- | --- | --- | --- | --- |
| H-G4F4D-1 | `packages/codex-agents/tests/test_golive_activation.py:747` | Rerun the complete 16-module F4d command above outside the sandbox on this candidate and prove custody boot succeeds before acceptance. | native | Primary / F4d acceptance |

Native escalation was attempted and rejected with **“approval request failed”**. This is an execution-permission failure, not a claimed native pass. The existing independent confirmation gate remains with the primary. No new owner decision is requested; Runner stays OFF.

No raw logs or evidence files were added to the worktree. Required wrappers retain their own private temporary artifacts. Temporary source snapshots/helper scripts under `/private/tmp/g4f4d-*` are for owner cleanup; the durable handoff is this summary and the tests, not those files.
