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
