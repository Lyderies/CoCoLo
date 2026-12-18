# G4 E2 — fix round 1; native acceptance hand-off open

COCOLO-EXCEPTION via tools/cocolo-builder.sh; fix/114-e2 at a87270487,
original red 973cc31cf. Incoming ID: UAB4. Review:
040-g4-e2-review-run-20261218-132618 (verifier not-ready corrections).
Requirements updated before regression tests. Fix-round edits remain uncommitted
for the primary; no commit attempted. Red-test file:
packages/codex-agents/tests/test_g4_e2_lock_order.py.
Runner/containers OFF; COCOLO_SKIP_REAL_PODMAN=1 for every run; synthetic state
only. No real credentials, sign-ins or engines accessed; no raw evidence in repo.

## Requirement evidence

- G4E2-ORDER: test_static_closure_resolves_aliases_helpers_and_earlier_locks
  went red with missing alias/helper analysis; the expanded introspected witness
  also went red on the missing module-helper result (29 tests / 10.167s).
  Both now pass. Resolve renamed imports, local/annotated/tuple bindings and
  bound acquire aliases; recursively inspect module helpers, including
  LaunchJournal._read -> _read_entry and validation helpers. Direct earlier-lock
  acquisition is forbidden even on unexecuted branches. The comment now states
  the module-local static scope; imported external implementations are excluded.
- test_introspected_policy_journal_and_custody_closure_obeys_order executes all
  nine discovered journal methods, the installed custody callback and _read_entry.
  Owner.stop now covers absent and matching owned/present networks, requires one
  release_run call, and asserts held network/policy/owner order at release.
- G4E2-REENTRANT: retained production-start failure witness passes, requiring
  successful nested acquisition, cleanup, balanced release and other-thread access.
  No permanent executable production change or new inventory pin was needed.

Temporary production mutations were separately run and exactly reverted. Each
failed test_introspected_policy_journal_and_custody_closure_obeys_order:

| Mutation | Required assertion / wrapper result |
| --- | --- |
| LaunchJournal.custody_closed calls aliased network_policy | LaunchJournal re-enters network_policy: custody_closed; 29 tests / 9.599s |
| _custody_release_allowed takes journal gate then aliased _network_lock | ContainerLauncher acquires earlier lock: _custody_release_allowed; 29 / 9.808s |
| _read_entry hides aliased policy reentry on an unexecuted branch | LaunchJournal re-enters network_policy: _read_entry; 29 / 9.729s |

Each mutation run had that named failure plus the known activation boot failure;
no errors. One intermediate unbounded alias-path implementation hit the wrapper's
900s limit; finite receiver/member propagation and a self-rebinding regression
case replace it. The set/dict comparison in the new synthetic case was corrected.

## Validation

Named codex wrapper: E2, container_launch, container_launch_journal, lifetime,
activation, review_verdict_required and golive_git_inventory: 183 tests / 34.547s,
six failures, zero errors. All four E2 tests, launcher, lifetime, review-verdict
and inventory checks pass; metadata_errors: []. Remaining failures: five journal
process_tracking_unavailable/dependent assertions and activation's missing boot
identity, matching the sandbox categories previously recorded. Native retry was
rejected before execution with "approval request failed"; native replay is needed.
Root wrapper test_generate_test_metadata + tests.test_s1_launch_metadata:
9 tests / 19.525s PASS; metadata_errors: []. Final parallel_tests.py selection
(E2 + lifetime + activation): 29 tests / 10.034s, metadata_errors: [],
budget_failures: [], both G4E2 IDs demonstrated; activation alone fails.
E2 measured 4.413s. Catalogue generated twice byte-identically; only the own
G4E2-ORDER row changes. Whole-tree pinned Ruff and git diff --check pass.
Assertions old -> new are in assertions.md.

Primary baseline native evidence at a87270487: 10 modules / 305 tests PASS
(75.715s), root one module / 8 tests PASS (11.23s), from the review packet's
native-tests.txt. That summary omits the module arguments; it does not establish
execution of the full 11-module list or both root metadata modules.

## Outgoing hand-offs

H-G4E2-NATIVE-1 — OPEN; source container_launch.py:1745 (start), :2130
(custody callback), :2176 (_release_network), under native-package/.codex/
orchestration/codex_agents. Receiver: primary, E2 acceptance/batch integration.
Proof: native + independent review. Run this exact complete command and classify
remaining failures; also repeat the two root metadata modules and catalogue gate:

```sh
COCOLO_SKIP_REAL_PODMAN=1 ~/Code/temp/orchestrator-child-liveness/tools/run-tests.sh ~/Code/temp/g4e2 fix/114-e2 codex tests.test_g4_e2_lock_order tests.test_container_launch tests.test_container_launch_journal tests.test_container_machine_wiring tests.test_container_recovery tests.test_host_slots tests.test_s26_container_dispatch tests.test_lifetime_cap_guard tests.test_golive_activation tests.test_golive_git_inventory tests.test_review_verdict_required
```

Private wrapper scratch, framework-generated records and /private/tmp/g4e2-fix1-*
remain for owner cleanup. All runs ended; no full run, install or activation.
