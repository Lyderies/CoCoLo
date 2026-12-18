# F4e — D1894 activation blockers

COCOLO-EXCEPTION via tools/cocolo-builder.sh; worktree g4f4e, fix/114-f4e,
base 5f96502b8b038ec1830b179a7b2f47d69989c981 (batch/0.8.114).
Runner OFF, containers OFF, COCOLO_SKIP_REAL_PODMAN=1 for every test run.
Fake credentials only. No commits, service actions, installs or raw evidence files.

Requirements were written before tests. RED-test file for the primary's separate
red commit: packages/codex-agents/tests/test_g4_f4e_scrub.py.

## Final evidence (not ready for acceptance)

- D1894-1: test_marker_collision_refuses_protected_raw_on_detection is RED on
  unchanged base, all ten protected surface/API combinations (ValueError absent).
  Product fix detects spans before replacing, without comparing changed output.
- D1894-2: test_shape_search_has_nonzero_linear_work is RED with just the
  historical 515050d80 regex temporarily restored: 32,175 probes >= 6,180 budget.
  The regex and call site are restored to the candidate. The test interprets the
  parsed regex's actual operations; every search is checked against re's span.
- D1894-3: test_six_active_state_indices_have_bounded_work_and_shape is RED with
  a temporary repeated traversal/copy of all six maps: 66,885 >= 20,000 budget.
  Mutation restored. The batch base already passes the strengthened active-key
  budget; its defect was incomplete instrumentation in the inherited test.
- Initial baseline/negative-control runs each included lifetime and activation.
  The previously documented activation custody-boot sandbox failure persists at
  test_golive_activation.py:747; no native pass is claimed.

The six-structure test exercises 40 and 160 concurrent identities over six rounds,
requires every structure to become active, and verifies every nested set remains
instrumented. Construction includes discarded `set()` defaults and copied entries.
Point operations, iteration, nested membership and updates are charged. The work
and construction bound is linear (500 per identity). Retained shape is <20 entries
per identity; cumulative sampled shape is <100*N*N over 6*N frames, since N live
identities persist across those frames. Every identity's text equals the whole
scrubber result, and all six maps must be empty after finish.

## Validation

- Final complete 20-module codex wrapper: **170 tests / 99.868 s, 168 pass**.
  All `test_golive_results*`, new F4e tests, lifetime caps and git inventory pass.
  Failures are only the known sandbox activation custody boot and review metadata
  validation for the missing layer/stage registration described below.
- Final focused wrapper after both final-instrumentation negative controls were
  restored: **28 tests / 8.968 s, 27 pass**; F4e's three tests and seven lifetime
  tests pass, with only the same activation failure. The prior focused inventory
  and review check ran **43 tests / 20.088 s, 41 pass**, with the same activation
  and missing-registration failures. The new module alone takes about 0.3 s.
- Root `test_generate_test_metadata tests.test_s1_launch_metadata`: **9 tests /
  19.027 s, 8 pass**. All eight generator tests pass. S1 fails solely on missing
  stage/layer for `codex:tests.test_g4_f4e_scrub`.
- Required `parallel_tests.py --module codex:tests.test_g4_f4e_scrub` was invoked;
  preflight refused selection because that new module has no registered layer/
  stage. **No `metadata_errors: []` or metadata-runner pass is claimed.** The
  GL-CON-5 catalogue entries are present and generation is twice byte-identical.
- Ruff and `git diff --check` pass; native-package `.codex` has no `__pycache__`.
  Product SHA-256: `0bba963c3134f0c09501e21695c72df289c5fcba6ce1388259a8bc62b11f0398`.

Native escalation for the fake-only focused wrapper was rejected with **“approval
request failed”**. This is a permission failure, not native proof. No tests remain
in flight. No weakening or additional product scope is proposed.

## Registration scope handoff

The brief permits editing only the product file, new test module, unit docs and
the listed shared registries. `scripts/test-layers.json`, `test-stages.json` and
`test-timings.json` are outside that explicit list. The builder rules require
registration; permission to add only this unit's entries was asked asynchronously
and remains unanswered. These three files were therefore left untouched. Primary
can add these exact entries, then run the checks in H-G4F4E-2:

| File | Key | Value |
| --- | --- | --- |
| scripts/test-layers.json | codex:tests.test_g4_f4e_scrub | unit |
| scripts/test-stages.json | codex:tests.test_g4_f4e_scrub | unit |
| scripts/test-timings.json | codex:tests.test_g4_f4e_scrub | 0.3 |

## Exact required commands

Use the control repository's `tools/run-tests.sh`, with
`COCOLO_SKIP_REAL_PODMAN=1` exported. Test target is this worktree and branch:

```sh
~/Code/temp/orchestrator-child-liveness/tools/run-tests.sh ~/Code/temp/g4f4e fix/114-f4e codex tests.test_g4_f4e_scrub tests.test_lifetime_cap_guard tests.test_golive_activation tests.test_golive_git_inventory tests.test_review_verdict_required tests.test_golive_results tests.test_golive_results_fix1 tests.test_golive_results_fix2 tests.test_golive_results_acca tests.test_golive_results_accb tests.test_golive_results_accc tests.test_golive_results_accd tests.test_golive_results_acce tests.test_golive_results_accf tests.test_golive_results_accg tests.test_golive_results_acch tests.test_golive_results_wrapped_urlsafe tests.test_golive_results_wrapped_standard tests.test_golive_results_exact_offsets_03 tests.test_golive_results_exact_offsets_12
~/Code/temp/orchestrator-child-liveness/tools/run-tests.sh ~/Code/temp/g4f4e fix/114-f4e root test_generate_test_metadata tests.test_s1_launch_metadata
~/Code/temp/cocolo-tfvenv/bin/python -B scripts/parallel_tests.py --module codex:tests.test_g4_f4e_scrub
```

## Outgoing hand-offs

| ID | Source | Exact obligation | Proof | Receiver/stage |
| --- | --- | --- | --- | --- |
| H-G4F4E-1 | packages/codex-agents/tests/test_golive_activation.py:747; inherited H-G4F4D-1 | Run the final F4e codex module list outside the sandbox and prove custody boot succeeds before activation/acceptance. | native | Primary / F4e acceptance |
| H-G4F4E-2 | docs/requirements/g4f4e/STATUS.md, Registration scope handoff | Add only the three F4e module-registration entries above, regenerate catalogue twice identically, rerun root generator/S1 and codex review metadata checks plus the explicit module metadata runner; require metadata_errors: []. | unit | Primary / F4e acceptance |

Incoming obligations and all old -> new assertions are enumerated in assertions.md.
Temporary mutation helper scripts under /private/tmp/g4f4e-* remain for owner
cleanup; no handoff depends on them. Required wrappers retain their own private
temporary logs. No raw logs or evidence files are written into this worktree.
