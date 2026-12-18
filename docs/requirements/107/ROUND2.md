# 0.8.107 fix round 2 (D1671, the last round)

Evidence: reviews/040-107-podman61/d1671-evidence.md (control repo), CoCoLo review reviews/040-107-podman61-run-20261213-212719.
No product code change in this round; runtime digest unchanged (9d92bce00985bdaccee77bb3fed3d918850c9587b5d938cd25ebed1e48be8658).

## Fixes
1. HIGH environment: tests/real_probe.py `child_environment()` only overlaid the import-time snapshot, while product run_guarded
   removes every PODMAN_ENVIRONMENT name before applying its own. It now removes every such name from the child environment and
   adds exactly the snapshot's values (a name absent from the snapshot stays absent). Test:
   test_container_runtime.RealTestClientEnvironmentTests.test_round2_a_child_gets_the_complete_snapshot_podman_environment_and_no_fixture_only_variable
   (a real python child reports booleans: HOME equals the snapshot, the fixture-only Podman variable is absent). Red before (child
   held the fixture-only XDG_RUNTIME_DIR), green after.
2. MED tests (test_golive_network_fix1.Podman61ReadBackTests), both now assert exactly the lifecycle problem and fail when the
   before_start state check is removed (proved by a local, uncommitted break of run_network.py):
   a. reverse control (`test_round1_only_the_state_differs...`): a passing created view with its own matching profile, only State
      changed to running, read with before_start=True.
   b. `test_unreported_capability_sets_mean_none_held...`: a started view (valid address and profile) with only State changed to
      created, read as started.

## Corrected claims (d1671-evidence.md section 2)
Every real-HOME Podman call in d1669-diag2.txt that was not deliberately aimed at an unreachable engine worked. The 7 real-HOME
"Cannot connect to Podman" failures are the deliberate unreachable-engine tests (test_real_unreachable_podman_is_a_plain_refusal in
test_run_network.py and test_container_runtime_2.py, test_real_podman_stopped_mid_recovery_settles_nothing in
test_container_recovery.py). The only failing call with a non-real HOME was the deadline service child's version query.

## Deadline test, post-fix stage (d1671-evidence.md section 3, real run at e7c957c5f)
The version query no longer fails (0 "version could not be asked" lines, no podman_unavailable). The test now stops at the start
check: the container is no longer running when the nested-user-namespace exec runs ("can only create exec sessions on running
containers: container state improper"). That is a D1631-area failure, outside this unit.

## Direct CgroupMode capture (d1671-evidence.md section 1)
Running controls: default and CAP_ADD report CgroupMode 'private'; --cgroupns=host reports 'host' and is the only one sharing the
VM init cgroup namespace (inode 4026531835). CgroupnsMode is absent in all. This confirms the CgroupMode rule on real Podman 6.1.

## Round-1 findings -> resolution
- Cgroup namespace unproven (CgroupnsMode absent): CgroupMode must be "private"; now directly captured (above).
- User namespace not checked: created "" or "private", started "private"; isolated state controls (round 1 tests).
- List-form tmpfs malformations: refused (test_round1_list_form_tmpfs_malformations_refuse).
- Null caps hiding an incomplete CapDrop: refused (test_round1_null_caps_do_not_excuse_an_incomplete_capdrop_after_start).
- Product-list drift in the test snapshot: pinned (test_round1_the_test_snapshot_names_exactly_the_product_podman_environment).
- Test child environment (round 2 HIGH): replaced, not overlaid (fix 1). Confounded state controls (round 2 MED): fix 2.
