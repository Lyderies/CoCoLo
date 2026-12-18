# S36c round 3 — complete locally, uncommitted at 56055490

The owner narrow round-3 brief supersedes the historical status below. S36C-R3-1 through S36C-R3-9 are implemented with red-before-code evidence in R3-red.txt, R3-types-red.txt and R3-bytes-red.txt. Twelve new tests are green; every assertion in the 34 existing goal tests is unchanged (R3-assertion-verification.txt). The sole old fixture adjustment advances the retention test's fake clock between rate windows. No commits, live-install writes, sockets, provider CLIs, real Podman or full-suite run were made; no checks remain running.

| Sub-ID | Red → green evidence in GoalReviewRound3 |
| --- | --- |
| S36C-R3-1 | test_proposal_reviewer_probe_and_per_kind_allow_lists; test_proposal_text_is_bounded_quoted_untrusted_data; test_non_scalar_kinds_are_plain_invalid_params; test_sanitized_proposal_body_keeps_its_byte_limit |
| S36C-R3-2 | test_routing_keys_are_case_insensitive_at_every_depth |
| S36C-R3-3 | test_deep_requests_are_plain_invalid_params (600 levels) |
| S36C-R3-4 | test_proposal_rate_window_survives_runner_drain_and_reconnect |
| S36C-R3-5 | test_retention_open_failure_preserves_unavailable |
| S36C-R3-6 | test_goal_and_step_reads_neutralise_routing_fields |
| S36C-R3-7 | test_commands_validate_shapes_sizes_and_ids_before_confirm_or_intent; test_non_scalar_kinds_are_plain_invalid_params |
| S36C-R3-8 | test_steps_and_log_require_goal_id |
| S36C-R3-9 | test_list_summaries_are_one_line_bounded_and_counted |

Validation: R3-green.txt records five named modules, 66 tests (62 codex + 4 root), 9.8 worker seconds, metadata_errors/requirement_failures/failed_units/budget_failures all empty. Modules: test_core_api_goal (46), test_s36a_pending, test_lifetime_cap_guard, test_s32_runner_records, root:test_generate_test_metadata. R3-core-inprocess.txt records 270 original-plus-new core API tests green in 14.730 seconds via the existing S32 fixture adapter, with 45 socket cases explicitly deferred. Root Ruff and git diff --check pass. The requirement catalogue was regenerated twice byte-identically: acf3c7f6692746a8d2e44b515e4c859f9557f0ec0fa00f4a2bffbcb406092a22. Existing modules remain registered in test-layers/stages/timings; nine new sub-IDs are sourced from tests/requirements/s36c-r3.json and registered in scripts/test-requirements.json.

Runner handoff: consume proposal body as untrusted quoted data; see R3-requirements.md for per-kind fields and precise validation/rate caps. Per-caller rate state is service-local, like context.push. New envelope shape is covered by the existing intake backup/restore/upgrade round trip and S32 records modules; record-family search found no other goal archive consumers. No new schema, record operation or reason code. Canonical goal files remain runner-owned.

Primary: socket module names and the rerun command are in PRIMARY.md. No additional owner decision is needed for these corrections.

---

# S36c G4 — implemented; local checks green, primary gate pending

Round 2 at 96d4e56a (decision 568), uncommitted: updated only the round4 scope
expectations, exhaustive scope-union assertions, and goal matrix fixtures/effect
checks; no runtime changes. Exact old → new is in assertions.md. Original schema
test red: 2 tests, 1 failure, 0.031s (`R2-red.txt`); green: all 42 in-process
round4 cases, 2.541s, including 48 methods × 5 scopes (`R2-green.txt`). The harness
`R2-core-inprocess.py` uses S32 R3's fixture transport and blocks socket events.
Six socket-specific cases are deferred to primary. Root Ruff and diff checks
pass. No new test module or requirement ID; no catalogue changes needed.
Primary must rerun the complete original module from packages/codex-agents:
`COCOLO_SKIP_REAL_PODMAN=1 ~/Code/temp/cocolo-tfvenv/bin/python -B -m unittest tests.test_core_api_round4`
with a short TMPDIR, plus the broader S36c socket gate in PRIMARY.md.
No checks remain running. The round-one history below predates decision 568.

Base: 168a7934, Phase 6 run-ahead; uncommitted, no gate merge.
Authority: DESIGN-0.4.0-goal-loop.md §§2,4,7 and owner decisions;
PLAN-0.4.0-v2.md S36c. Scope: core API only, no runner engine.

G0 core tests were run with expectedFailure disabled in memory before edits:
26 red (13 failures, 13 errors), 0.076 seconds; see red.txt. All 26 now pass;
their markers and S36c pending registry rows were removed and normal requirements
metadata/rationale added. All original assertion AST fingerprints match 168a7934.
No G0 assertion is questioned or changed. See mapping.md and assertions.md.

10 GL IDs have green **core facets**: GL-2, GL-7, GL-8, GL-15, GL-16, GL-17,
GL-18, GL-19, GL-26, GL-27. Runner/ledger coverage of those IDs remains pending;
this does not claim whole cross-component requirements are finished.

Core implementation adds five reads, seven command methods, orchestrator-only
proposals, the scope/confirm matrix and four event kinds. Create is owner-only
without confirm, per the owner exception. Goal controls request work only;
canonical goal files never change as a side effect of a control call. Proposals
have 100-open admission, terminal-row retention, monotonic IDs, byte bounds,
directory pinning, inter-service locking, and archive round-trip coverage.
Eight additional boundary tests cover those invariants and no import-time I/O.

Final verification (`verification.txt`): 7 named modules, 108 tests, 10.5 seconds;
no failed units, budget failures, requirement failures, or metadata errors.

| Module | Worker seconds |
| --- | ---: |
| codex:tests.test_core_api_goal (34 green) | 0.6 |
| codex:tests.test_orch_16_goal (48 expected failures) | 0.2 |
| codex:tests.test_goal_ledger (6 expected failures) | 0.7 |
| codex:tests.test_s36a_pending | 0.7 |
| codex:tests.test_lifetime_cap_guard | 0.9 |
| codex:tests.test_s32_runner_records | 0.9 |
| root:test_generate_test_metadata | 6.5 |

The existing socket-free core checks `test_core_api_round6.IdsAcrossProcesses`
(1) and `test_core_api_hardening.RecordsFolderTests` (2), plus all 34 goal tests,
passed together: 37 tests in 0.464 seconds (`socket-free-core.txt`).
Standalone pending audit: 54 tests all genuinely red, 0.263 seconds (`pending.json`).
The required root `ruff check .` passed. Catalogue regenerated twice byte-identically:
`0c13d3de0e4ed904338b6d0e9fe29eb806d72e5ed84410da09a0eb8296d0c196`.

New stored intake shapes: **yes**, design-defined proposals and goal command
params/actions, plus allow-listed goal event kinds; no database schema change.
Backup/restore/upgrade/retention/lifetime rules and evidence: records-upgrade.md.

Primary work: socket reruns and review of one stale exhaustive schema assertion
in test_core_api_round4 (unchanged here); exact old → proposed and design lines
are in assertions.md. See PRIMARY.md for module list/command. No sockets,
provider CLIs, Podman, network, .git writes, commits, merges, or full run were used.
No checks remain running. This run-ahead is not merged past the Phase 6 gate.

Runner contract: canonical goal files use the shapes in test_core_api_goal.py;
goal controls append commands with full method action and params. Runner applies
and acknowledges them. Proposals are the core's bounded intake exception to the
runner-only goal record writer rule; runner applies/refuses them under the shared
records lock. No runner interface is implemented here.

## Raw evidence removed (decision 1017)

7 raw evidence file(s) were kept in this folder (2026-11-29 to 2026-12-04): R2-green.txt, R2-red.txt, R3-bytes-red.txt, R3-green.txt, R3-red.txt, R3-types-red.txt, red.txt. They held raw test output (red and green runs), timings and affected-test selections for this unit; the results they showed are stated in this unit's other documents. The raw logs are kept privately by the owner and are no longer in the public repository.
