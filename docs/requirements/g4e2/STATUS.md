# G4 E2 — fix round 2 complete; native acceptance pending

COCOLO-EXCEPTION via tools/cocolo-builder.sh. Incoming ID: UAB4.
Requirements: G4E2-ORDER, G4E2-REENTRANT. Review addressed:
040-g4-e2-confirm-run-20261218-141932 (result.json and vresult.json).
Commits: original red 973cc31cf; original green a87270487; fix1 914947078.
Fix2 is uncommitted; no git commit attempted (Codex sandbox).
Fix1 and fix2 changed no production code. Verified fix1's a87270487..914947078
file list; fix2 production mutations were restored byte-for-byte in finally
blocks, and neither production file appears in the final diff.
Runner/containers OFF; every run COCOLO_SKIP_REAL_PODMAN=1. Fakes/private
synthetic state only; no real credentials, sign-ins or containers accessed.
No raw logs/evidence added to the repository; wrapper scratch retained for owner cleanup.

## Red -> green and assertion changes

Red-test file: packages/codex-agents/tests/test_g4_e2_lock_order.py.
Requirements clarified before regression edits; no IDs added or tags changed.
- G4E2-ORDER: test_static_closure_resolves_aliases_helpers_and_earlier_locks
  failed on positional, keyword/alias and unresolved-helper lock arguments;
  the exact dead Journal.entry -> helper(NETWORK_LOCK), helper(lock): lock.acquire()
  fixture separately failed with the old scanner restored (29 tests / 9.110s).
  Now conservatively reject calls passing resolved earlier-lock-bearing arguments;
  harmless helper closure remains accepted. No argument propagation is claimed.
- G4E2-ORDER: test_introspected_policy_journal_and_custody_closure_obeys_order
  failed when membership -> set equality exposed _runner, _identity and
  _checked_process_intent as unexecuted (initial red run: 29 tests / 9.381s).
  Synthetic runner, launched version-1 and process-intent version-3 records now
  exercise all discovered helpers through journal reads under policy custody.
- G4E2-REENTRANT: production-start nested-lock witness remains green without
  mutation. All four E2 tests pass. Old -> new assertions recorded in assertions.md
  under D1849; no weakened requirement or new production/inventory pin.

## Required production mutation evidence

Each mutation ran separately via tools/run-tests.sh, naming E2 + lifetime +
activation. Each ended with wrapper exit 1 and exact byte restoration afterward.
The activation boot-identity failure was also present in every sandbox run.

(a) Mutation: container_launch.NETWORK_LOCK = threading.Lock() instead of RLock().
Failing REENTRANT test / observed FAIL line:
Failing test: test_start_failure_releases_network_with_successful_balanced_nested_lock (raw output kept privately)
Assertion: may_exist was True, expected False. 29 tests / 8.987s;
Result: failed (failures=2, errors=1), including an ORDER NetworkPolicyBusy error.

(b) Mutation: LaunchJournal.custody_closed takes self._gate then network_policy(None).
Failing ORDER test / observed FAIL line:
Failing test: test_introspected_policy_journal_and_custody_closure_obeys_order (raw output kept privately)
Assertion: LaunchJournal re-enters network_policy: custody_closed.
29 tests / 8.951s; FAILED (failures=2, errors=0).

(c) Mutation: LaunchJournal.custody_closed re-enters aliased network_policy(None).
Failing ORDER test / observed FAIL line:
Failing test: test_introspected_policy_journal_and_custody_closure_obeys_order (raw output kept privately)
Assertion: LaunchJournal re-enters network_policy: custody_closed.
29 tests / 9.046s; FAILED (failures=2, errors=0).

## Final validation

- Codex wrapper: E2, container_launch_journal, lifetime_cap_guard,
  golive_activation, review_verdict_required: 73 tests / 23.272s, six failures,
  zero errors, three real-engine skips; metadata_errors: []. E2 (4 tests),
  lifetime and review-verdict pass. Five journal process_tracking_unavailable /
  dependent assertions and activation's missing boot identity match prior sandbox
  failures. Native retry rejected before execution: "approval request failed".
- Root wrapper: test_generate_test_metadata + tests.test_s1_launch_metadata:
  9 tests / 20.023s PASS; metadata_errors: [].
- parallel_tests.py: E2 + lifetime + activation, elapsed 9.476s;
  metadata_errors: [], budget_failures: []; both G4E2 IDs demonstrated;
  activation alone fails. Existing test IDs/tags unchanged; catalogue unchanged.
- Whole-tree pinned Ruff and git diff --check PASS. All runs ended.

## Outgoing hand-offs

H-G4E2-NATIVE-1 — OPEN for current uncommitted fix2; receiver primary,
E2 acceptance/batch integration; proof native + independent confirmation review.
Source: native-package/.codex/orchestration/codex_agents/container_launch.py:1745
(start), :2130 (custody callback), :2176 (_release_network).
Prior native baseline at 914947078: exact 11 modules / 317 PASS and both root
modules / 9 PASS per confirm review native-tests.txt (supersedes fix1's incomplete
baseline summary). Replay current revision, classify failures, and include this
STATUS plus the fix1/fix2 deltas in the confirmation packet:

```sh
COCOLO_SKIP_REAL_PODMAN=1 ~/Code/temp/orchestrator-child-liveness/tools/run-tests.sh ~/Code/temp/g4e2 fix/114-e2 codex tests.test_g4_e2_lock_order tests.test_container_launch tests.test_container_launch_journal tests.test_container_machine_wiring tests.test_container_recovery tests.test_host_slots tests.test_s26_container_dispatch tests.test_lifetime_cap_guard tests.test_golive_activation tests.test_golive_git_inventory tests.test_review_verdict_required
```

Also repeat root test_generate_test_metadata + tests.test_s1_launch_metadata.
No owner requirement decision needed. No full run, install or activation.
