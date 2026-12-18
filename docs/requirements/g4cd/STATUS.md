# Cd status: Fix round 2 — candidate, native acceptance pending

COCOLO-EXCEPTION via tools/cocolo-builder.sh; builder g4-cd-fix2, LAST fix round.
Worktree g4cd, branch fix/114-cd, starting HEAD aeca5d633. Codex sandbox: all
changes remain uncommitted; no git commit attempted. Runner remains OFF.
Fakes only. No real credentials, installed services, release records, activation
settings, codex_preparation.py or contained_custody.py were changed. Read the full
040-g4-cd-confirm-run-20261218-102103/vresult.json and external builder/control/
lifecycle instructions. Scope is precisely the four requested residual findings.

## Repairs and named red -> green witnesses

All tests below are in packages/codex-agents/tests/test_container_launch.py,
class ContainedPreparationLaunchTests. Requirements G4C-1/G4C-2 and H-G4C-3.

| Finding | Named test and observed RED -> GREEN |
| --- | --- |
| Case alias after symlink swap / G4C-1/2 | test_case_alias_of_swapped_workspace_refuses_live_child_cleanup: cleanup returned True with the child live -> False, child retained, registration retained. A deterministic fake of case-insensitive canonicalization and lstat exercises the differently cased spelling on every host. Target dev/ino recorded at registration stays immutable; directory-entry dev/ino also identifies the registered entry through supported aliases after replacement. Fresh entry checks run outside map locks, then changed custody refuses. |
| Constructor under map lock / G4C-2 | test_runtime_construction_runs_outside_map_lock_and_is_cached: constructor observed _stops_lock owned -> unowned, cached object reused, one constructor call. Runtime construction is outside the map lock; setdefault under the lock publishes the shared winner. |
| Listener witness / G4C-2 | test_stop_listener_runs_outside_creation_and_record_locks: deliberate notification under record.lock produced nested [False] and failed the new [True] assertion -> mutation removed, GREEN. The controlled acquisition timeout is 0.05 seconds; completion alone cannot satisfy this test. |
| Malformed inspection / G4C-2 | test_malformed_inspection_cgroup_runs_real_cleanup: nonempty-list CgroupPath caused TypeError before stop/removal -> start_check_failed, fake-engine stop and rm both invoked, no containers remain. Both check/read-back and stop's independent inspection normalize invalid cgroup metadata; runtime stop is real, not mocked. |

The pre-repair wrapper ran 131 tests / 30.146 seconds, with six failures and one
error: alias returned True, constructor lock assertion failed, malformed list
raised TypeError, three later malformed subcases cascaded from that unremoved
child, and unchanged activation boot identity failed. The malformed test was
narrowed to the requested list witness, preserving its failing input and cleanup
assertions. Focused post-repair wrapper: 131 tests / 29.873 seconds; launch's
106 tests pass (one existing skip), lifetime's seven pass, activation alone fails
its unchanged missing-boot assertion. Listener mutation wrapper: 26 tests /
8.232 seconds, exactly the new nested-stop assertion and unchanged activation
failure. The mutation was removed before final validation.

## Validation

Final 18-module codex wrapper: **557 tests / 366.199 seconds; 97 failures,
one error**. Clean aeca5d633 base with the identical module list: **554 tests /
365.941 seconds; 97 failures, one error**. Compared all 98 named failing/error
identities, including parameterized subcases, and their terminal diagnostics:
**zero candidate-only, zero base-only, zero diagnostic differences**. The three
new tests and strengthened listener pass. These runs exceeded five minutes due
to the same bounded process-failure waits on both revisions; both ended normally.

| Base-matched failing module | Count and observed diagnostic |
| --- | --- |
| test_container_stop | 39 failures; process_tracking_unavailable / watchdog and dependent stop assertions |
| test_container_runtime | 46 failures, one error; early incomplete effective-mount refusal and downstream missing-container KeyError |
| test_host_slots | Four failures; collector endpoint could not be created |
| test_container_recovery | One failure; collector endpoint could not be created |
| test_container_machine_wiring | One failure; machine_memory versus guest_mounts_incomplete |
| test_container_launch_journal | Five failures; process_tracking_unavailable and dependent journal-state assertions |
| test_golive_activation | One failure; missing boot identity |

No native success is inferred from those sandbox failures. All other named
modules passed, including launch, profiles, identity, inventory, runtime_2/3,
contained preparation, project runtime, dispatch, lifetime and review-verdict.
Root test_generate_test_metadata + tests.test_s1_launch_metadata: nine tests /
18.578 seconds, PASS; metadata_errors: []. Catalogue execution of launch,
lifetime and activation: 131 tests / 45.3 seconds elapsed, metadata_errors: [],
budget_failures: []; only activation failed (missing boot identity).
Catalogue regenerated twice byte-identically (second output compared directly),
SHA256 9054115777e4a79483fae1bd27244add159d85fcac3ab970ffb2a19051992c74.
No new module or requirement ID; existing layer/stage/timing registrations apply.
Whole-tree pinned Ruff passes. Only four inventory hashes change; every key and
process call is unchanged. Old -> new assertions and full pins are in assertions.md.
No raw test log or evidence file was added to this repository.

Final codex wrapper module list (same list on clean aeca5d633 base):

```text
tests.test_container_launch tests.test_container_machine_wiring tests.test_golive_profiles tests.test_host_slots tests.test_container_recovery tests.test_container_runtime tests.test_container_runtime_2 tests.test_container_runtime_3 tests.test_container_stop tests.test_contained_preparation tests.test_project_runtime tests.test_container_launch_journal tests.test_golive_identity tests.test_golive_git_inventory tests.test_review_verdict_required tests.test_s26_container_dispatch tests.test_lifetime_cap_guard tests.test_golive_activation
```

Invocation: external tools/run-tests.sh <worktree> fix/114-cd codex <modules>.
Root invocation: external tools/run-tests.sh <worktree> fix/114-cd root
 test_generate_test_metadata tests.test_s1_launch_metadata.
Clean base copy retained at /private/tmp/g4cd-fix2-base for primary cleanup;
its checkout is unchanged at aeca5d633. Wrapper-owned temporary folders are also
retained for owner cleanup; no real engine or heavy/full run was started.

## Outgoing hand-offs

- H-G4CD-NATIVE-1 remains OPEN: source
  packages/codex-agents/native-package/.codex/orchestration/codex_agents/container_launch.py:2284
  (stop) and :2135 (complete_custody). Primary, Cd acceptance/batch integration:
  run the complete module list natively and review final bytes. Proof: native +
  review. Sandbox unit evidence does not grant activation authority.
- H-G4CD-BASE-1 remains OPEN for primary native classification; this round adds a
  clean aeca5d633 comparison rather than relying on the older 3ddb2e6bd results.
  Proof: native + review. Receiver: primary, batch affected acceptance.
- Mounted-object identity through start, production G2 and orphan/restart
  acceptance remain with the primary in their original receiving units.

Red-test file for the primary's red/green commit handling:
packages/codex-agents/tests/test_container_launch.py. No commit attempted.

All wrapper/catalogue runs have ended; no test, review or full run remains in flight.
