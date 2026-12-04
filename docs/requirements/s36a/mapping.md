# S36a source-to-package mapping

Base a6d5a41a, package 0.8.77; branch feat/s36a-g0-rebase. No production modules
or compatibility aliases were added. Every source test method keeps its original
name. All destinations below are in this worktree.

| Old source / name | Packaged destination | Port detail |
|---|---|---|
| orch-rt19 5c3678d `tests/test_orch_16_goal.py` | `packages/codex-agents/tests/test_orch_16_goal.py` | All 48 runner tests, including GL13, GL14, GL17, GL22 and GL23, remain present. |
| `orch_runner.Runner` | `codex_agents.runner.Runner` | Actual S32 packaged runner; `attach_goal` remains an unimplemented G3 contract. No standalone runner or stub is imported. |
| `orch_core_records.CoreRecords` | `codex_agents.runner_core_records.CoreRecords` | Actual S32 packaged core projection writer; unchanged constructor and stop-record assertions. |
| `orch_goal.GoalStore` / `GoalRefused` | `codex_agents.orch_goal.GoalStore` / `GoalRefused` | Planned G1 module name in the installed package namespace; absent at this head. |
| `orch_goal_engine.GoalEngine` | `codex_agents.orch_goal_engine.GoalEngine` | Planned G2 module name in the installed package namespace; absent at this head. |
| `orch_handoff` (design integration target) | `codex_agents.runner_handoff` | Existing S32 module; G0 has no direct import of it. GL13 reaches it through the packaged Runner. |
| `tests/goal_support.py` | `packages/codex-agents/tests/goal_support.py` | Original clock, windows, routing, launcher, sessions, checker, ledger and collector fakes; only package/deferred-initialization/lint adaptations. Routing rows and expected route strings stay unchanged. |
| `tests.helpers.Env`, `base_policy` | `tests.goal_runner_support.Env`, `base_policy` | Small local fixture using S32 `load_policy()` and its fake transport; no old runner's helper import. |
| standalone `fake_agent.py` | `tests/fixtures/s32/fake_agent.py` | Existing packaged-runner Python fake; command is the test interpreter with `-I -B`. `FAKE_NEXT_MODEL` uses installed ID `claude-sonnet-5-5`, as in S32 tests. This transport selection does not change the goal-routing fakes. |
| `orch_policy.json` | `codex_agents.runner.load_policy()` | Installed defaults plus the old fixture's context, handoff, response and quiet-time overrides. No children-check executable is needed (`None` instead of a Python no-op); fake launcher still counts children. |
| `tests.core_contract` | `tests.goal_core_contract` (imported as `core_contract`) | Entire original closed-object contract helper copied; file handle closes deterministically, assertions retained. |
| `tests/fixtures/LOOP-0.4.0-run.md` | `packages/codex-agents/tests/fixtures/LOOP-0.4.0-run.md` | 17-step import fixture, identical except a home-path placeholder on line 140 written with ~. |
| cocolo-0.4.0 73bf0fce `tests/test_core_api_goal.py` | `packages/codex-agents/tests/test_core_api_goal.py` | All 26 core API tests; same existing `codex_agents.core_api`, method names and parameters. |
| socket `CoreClient` in inherited `CoreCase` | existing `core_api.in_process` client in local `GoalCase` | These tests assert dispatch, scope, confirms, subscriptions and files, with no socket/wire assertions. The in-process client enforces the same protocol, tokens, method dispatch and envelope bound. No socket binding is required in workspace-write. Shared CoreCase and other tests are untouched. |
| cocolo-0.4.0 319c870f `tests/test_goal_ledger.py` | `packages/codex-agents/tests/test_goal_ledger.py` | All 6 ledger tests, same learning contracts/store/collector modules; schema-pin changes listed in assertions.md. |

`GoalBase.setUp` now allocates only a disposable directory. Its original goal/engine
initialization runs via `prepare_goal()` inside each expected-failure test body,
because unittest does not treat setup errors as expected failures. The two derived
fixtures (GL6/GL10) move their goal seeding into the corresponding preparation hook.
GL3 calls both `setUp()` and `prepare_goal()` per table case to rebuild its store,
engine and fakes, preserving the source's per-case reset.
The three record-only tests do not import the engine, so G1 can independently turn
them green. Mixed records/engine tests keep every assertion and stay pending through
S36d; the registry records S36b as a dependency. GL26 still uses its original engine
import/export contract; no assertion is moved to a new API.

The GL13 fixture restores its environment, stops/joins its own background thread,
and shuts down its own runner on all exits. The ledger fixture authorizes only its
disposable runtime using the existing `authorize_collector_runtime` helper (required
by this base) and closes its ledger before removing its directory. No installed
account/project state, provider CLI, Podman or network is used.

Terminal c0c71fd (Go) is intentionally not copied or run. It remains S36g's input,
after the separate S33a terminal fix round. S36h's lifecycle/live evidence is also
outside this G0 rebase; GL24's original fake-engine peer comparison remains intact.
