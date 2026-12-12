# A2-M1: no CoCoLo credential or endpoint reaches a child

Source: the CoCoLo review of 2026-12-05 (worker result and independent verifier agree, HIGH, blocks the 0.8.86
install; control project reviews/040-verifier-extras-run-20261205-001024). Path C (security / launch path).
Base: afc8c409 (batch 0.8.86).

| ID | Finding | Requirement (observable) |
|---|---|---|
| A2M1-1 | HIGH: `child_launch` copied the caller's environment and removed only effort/agent-team variables, so every return (diagnostic/login, billing/observation/Claude bridge/gate, the S-1 restricted paths) passed `COCOLO_TOKEN` (a bearer token `core_api.resolve_token` accepts; owner-scope `decision.answer`, `unit.verdict`, `unit.message` and `goal.create` need no confirmation) and `COCOLO_CORE_SOCKET` to the child | No child launched by CoCoLo, on any provider, purpose or path, receives a `COCOLO_*` variable (any case) other than the listed process-custody markers. `child_launch` removes them once, right after it copies the environment, so every return path gets the removal; the caller's own mapping is not changed. The one launch site that builds a child environment without `child_launch` (the container client that streams a bridge child's output, `owned_execution` container path) removes them as well. |

## Variables a child keeps (written, tested reason)

`child_launch.CHILD_COCOLO_VARIABLES`; any other `COCOLO_*` name, including ones added later, is removed.

| Variable | Why a child needs it |
|---|---|
| `COCOLO_RUN_TAG` | The per-run process-custody marker (`process_tree.RUN_TAG_VARIABLE`): a fresh unguessable value naming the child's own run. Stop and cleanup find every descendant by it; it grants no authority. |
| `COCOLO_TEST_CUSTODY` | The test runner's custody marker (`scripts/runner_resources.py` `reap_marked_processes`): the leak check finds and stops test-started descendants by it. Test-only; grants nothing. |
| `COCOLO_TEST_UNIT_TOKEN` | The test runner's unit number (a counter, not a credential) that scopes the same leak check to one test unit. |
| `COCOLO_CHILD_SESSION` | (batch 0.8.87 seam, A2M2-1) Not a pass-through marker: `child_launch` sets it to `1` AFTER this filter, only on the non-primary Codex model children A2M2-1 names; a caller's copy is still removed. It grants nothing: its only effect is that the protected runtime copy refuses the primary-host commands. See docs/requirements/batch0887/REQUIREMENTS.md. |

Tests: `codex:tests.test_s1_child_launch` `CredentialEnvironmentTests` (every provider x purpose x path profile with
synthetic `COCOLO_TOKEN`, `COCOLO_CORE_SOCKET`, a later `COCOLO_*` name and a lower-case spelling; the production
builders that pass on their caller's environment: Codex and Claude runners, the runner's Codex version diagnostic and
the checked Claude gate; the marker list; negative controls: a reintroduced variable, a pre-fix plain copy and a
disabled filter are each caught) and `codex:tests.test_container_launch_journal`
`RegistryContainerTests.test_A2M1_1_the_local_attach_process_gets_no_cocolo_credential`.

Not in this unit: A2-M2 (user-wide host-command rule), A3-X1..X5 (later 0.4.0 batch / documented limits).
