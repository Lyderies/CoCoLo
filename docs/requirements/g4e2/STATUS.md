# G4 E2 — candidate; primary native acceptance pending

COCOLO-EXCEPTION via tools/cocolo-builder.sh. Worktree g4e2, branch fix/114-e2,
base 5f96502b8 (batch/0.8.114). Incoming ID: UAB4, activation-register lines
12–13, review reviews/040-g4-briefs-a-run-20261218-125951.
Requirements written before tests and source documentation. Codex sandbox:
all changes UNCOMMITTED; no git commit attempted. Red-test file:
packages/codex-agents/tests/test_g4_e2_lock_order.py.
Runner/containers remain OFF; every test run uses COCOLO_SKIP_REAL_PODMAN=1.
All fixtures, credentials, owner files and engine state are synthetic/private
per-test state. No real sign-in or container was read/copied/logged. No raw log
or evidence file is added to this repository.

## Result and requirement evidence

The base already constructs NETWORK_LOCK as threading.RLock and aliases the
launcher _network_lock to it. No executable launcher change was necessary;
retain that implementation and start's failure-path control flow. Production
changes only expand the canonical lock-order docstring and constructor comment.
Cd's accepted D1897 alias/stop-preparation logic is untouched.

- G4E2-ORDER: test_introspected_policy_journal_and_custody_closure_obeys_order
  first failed on missing explicit launcher-lock contract (initial wrapper:
  27 tests / 8.748s; this failure plus the existing activation boot failure).
  A deliberate temporary _custody_release_allowed -> network_policy mutation
  then failed with the instrumented journal/custody reentry assertion. Removed
  the mutation. Final witness passes; it introspects all 11 owner methods, all
  nine reachable journal methods, the installed runtime custody callback and
  the three indirect owner callbacks. Every discovered journal helper executes,
  including marker_path via a synthetic legacy process entry. Callback open,
  missing, helper-open and helper-closed paths execute through the production
  runtime guard. Real owner stop/recover/before_unlock execute over fake state.
- G4E2-ORDER: test_instrumented_locks_reject_reverse_order_before_policy_entry
  proves journal gate -> policy is rejected before any policy folder is created;
  successful acquisitions/releases are recorded and balanced in the main path.
- G4E2-REENTRANT:
  test_start_failure_releases_network_with_successful_balanced_nested_lock
  observed RED after temporarily replacing only the launcher's RLock alias with
  threading.Lock: real _release_network could not nest and may_exist stayed True.
  The combined mutation wrapper ran 27 tests / 9.540s, with exactly both new
  witnesses and the existing activation assertion failing. Mutation removed.
  Final witness starts through real ContainerLauncher.start, acquires a fake
  network, fails preparation, and calls real _release_network while the outer
  launcher lock is held. It requires successful nested acquisitions on the same
  thread, fake-network/owner removal, matched counts, zero residual depth and
  successful acquisition by another thread afterwards. A timeout is not success.

Introspection inventory is recorded in REQUIREMENTS.md. No existing assertion
is edited. The sole AST pin old -> new is recorded in assertions.md (D1849).
Both requirement IDs and the new module are registered in their own requirement
source, catalogue, layer, stage and timing entries; no other registry rows change.

## Validation

All named runs use external tools/run-tests.sh with this worktree and fix/114-e2.
Initial affected codex run: 316 tests / 81.074s, 14 failures, zero errors.
Three E2 tests pass. Two failures were the expected expanded-docstring inventory
pin; corrected ONLY container_launch.py's one inventory row, with every key and
process-call expression checked unchanged. The other 12 failures are listed below.
Final focused codex run after the pin and final callback/fake-network witnesses:
32 tests / 9.076s; E2 (3), git inventory (4), lifetime (7) all pass; activation
alone fails its existing missing-boot assertion (18 tests, one failure).

| Affected failure module | Count / diagnostic |
| --- | --- |
| test_host_slots | 4; collector endpoint could not be created |
| test_container_recovery | 1; collector endpoint could not be created |
| test_container_launch_journal | 5; process_tracking_unavailable and dependent journal-state assertions |
| test_container_machine_wiring | 1; machine_memory expected, guest_mounts_incomplete observed |
| test_golive_activation | 1; custody boot unexpectedly None |

These same failure categories are documented in the accepted Cd STATUS on this
base; this unit did not run a separate clean-base comparison or infer native
success. The 11-module affected list was:

```text
tests.test_g4_e2_lock_order tests.test_container_launch tests.test_container_launch_journal tests.test_container_machine_wiring tests.test_container_recovery tests.test_host_slots tests.test_s26_container_dispatch tests.test_lifetime_cap_guard tests.test_golive_activation tests.test_golive_git_inventory tests.test_review_verdict_required
```

Root wrapper test_generate_test_metadata + tests.test_s1_launch_metadata:
9 tests / 22.612s, PASS; metadata_errors: []. Review-verdict was included above
and reported metadata_errors: []. Catalogue execution of E2 + lifetime + activation
reported metadata_errors: [], budget_failures: [], both G4E2 IDs demonstrated;
only the existing activation test failed. Final catalogue execution after all
callback/fake-network refinements: 9.869s elapsed, metadata_errors: [],
budget_failures: [], G4E2-ORDER and G4E2-REENTRANT both demonstrated; exit 1
solely from the same activation missing-boot assertion. Catalogue regenerated twice byte-identically, SHA256
 e0c2069b65b2a9d726c5c868276556f21b71e4d419b4faf8d098b0dce7a23c13.
Whole-tree pinned Ruff passes. AST comparison after removing docstrings confirms
all executable launcher statements are identical to HEAD; parsed inventory
comparison confirms exactly one changed row. git diff --check passes. No heavy/full run, install or activation requested.

## Outgoing hand-offs

- H-G4E2-NATIVE-1 — OPEN. Source:
  packages/codex-agents/native-package/.codex/orchestration/codex_agents/container_launch.py:1745
  (start), :2130 (custody callback), :2176 (_release_network).
  Receiver: primary, G4 E2 acceptance/batch integration. Obligation: run the
  complete 11-module list above with COCOLO_SKIP_REAL_PODMAN=1 natively, classify
  the 12 sandbox/previously documented failures, and review final lock proof.
  Proof class: native + review. The attempted escalation retry could not start:
  tool rejection stated "approval request failed". No native success is claimed.

All wrapper runs have ended; no full run is in flight. Primary owns red/green
commit handling and the native/independent-review acceptance gate.
