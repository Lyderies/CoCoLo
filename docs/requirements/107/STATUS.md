# Local package 0.8.107 (GL-CON-2): proxy read-back and deadline version query on real Podman 6.1

State: disabled local package, never installed. Branch fix/107-podman61. Current as of D1671 round 2 (fix round 2 of 2, the last; see ROUND2.md).
Evidence: reviews/040-104-real-container/d1658-raw.txt, d1664-raw.txt (Podman 6.1.0 client / 6.1.4 server, macOS);
reviews/040-107-podman61/d1667-controls/ (primary's control containers, rootless machine). Source excerpts for the
reviewer: REVIEW-EXCERPTS.md. Changed existing assertions: assertions.md.
Created-proxy capture: packages/codex-agents/tests/fixtures/podman61-proxy-created.json.

## Runtime digest
0.8.107: `9d92bce00985bdaccee77bb3fed3d918850c9587b5d938cd25ebed1e48be8658` (packages/codex-agents/runtime-releases.json).
Previous 0.8.106 `c27d78f8...` is pinned as previous in the version tests. Only run_network.py differs from the round-before
runtime. Method: python3 -I -B -X pycache_prefix=/dev/null over packages/codex-agents/native-package/.codex/orchestration,
RUNTIME_FILES + runtime_digest. golive_spawn_inventory.json: run_network.py module_ast_sha256 `ba9a6305...` (no spawn site).

## Defect 1: proxy_unavailable on read-back (run_network.py `_read_back_problems`)
Podman 6.1 reports shapes the old rule did not know. Accepted now, each with its security meaning kept:
- CapDrop: ["ALL"] or any list holding every one of PODMAN_DEFAULT_CAPABILITIES (11). Missing one, non-string, [], null: refused.
  CapAdd must be [], Privileged false.
- EffectiveCaps / BoundingCaps: key must exist; null or [] both mean none held, in BOTH states (real running proxy reports null,
  D1664; controls: held caps are non-empty lists, none held is null, checked with /proc CapEff). Any non-empty or other value refuses.
- SecurityOpt: exactly no-new-privileges plus one seccomp=<path>: the private copy passed at create, or (existing proxy)
  <state root>/container-profiles/start-*/seccomp.json.
- Tmpfs /tmp: option set (without "rw") equals {size=16777216, rprivate, nosuid, nodev, tmpcopyup}, no duplicates, string or list.
  "noexec" is NOT in the reviewed set (the create passes only size=), so an added noexec or exec is refused.
- Cgroup namespace (round 1): HostConfig.CgroupMode must be exactly "private" (missing or any other value refuses). Podman 6.1
  never reports CgroupnsMode (D1667 controls: absent for host and private); CgroupMode reports "host" or "private" faithfully
  (verified against kernel namespace inodes). A CgroupnsMode that is reported must also be "private".
  CgroupMode in the fixture comes from the D1667 controls: the d1658/d1664 raw proxy captures do NOT record CgroupMode, so the
  primary's next real run must confirm it for the proxy itself.
- User namespace (round 1): the proxy is created with `--userns=keep-id:uid=..,gid=..` (run_network.py `_proxy_arguments`), a user
  namespace of its own. Created: "" or "private" (the d1658 created proxy reports "private"); started: exactly "private".
  host, container:, ns: and anything else refuse. No rootless-engine knowledge is used or needed (none exists in the runtime:
  grep Rootless finds nothing). Note: the D1667 control with --userns=auto reports "" while created and "private" once running;
  the proxy uses keep-id, whose real created capture is "private". The primary's next real run should confirm the started value.
- Network: empty IPAddress only before start; the egress network must be joined.

## Defect 2: deadline version query (start_check_failed, podman_unavailable): cause PROVEN (D1669), production unaffected
`ContainerRuntime._timeout_backstop` runs `podman version --format=json` through the same SubprocessPodman path as create and
inspect. PROVEN by the primary's real diagnostic run (reviews/040-107-podman61/d1669-diag2.txt): the real-test service child
(DEADLINE_SERVICE, `real_probe.patch_in_child`) inherited the FIXTURE HOME of the test process (`pin_helpers` ->
ServiceLaunchTests.located), so its SubprocessPodman ran `podman version` with no connection config under that HOME and exited
125. Every real-HOME call not deliberately aimed at an unreachable engine works (the seven real-HOME connection failures are
the deliberate unreachable-engine tests, d1671-evidence.md section 2). Production builds one client per process in the service's own environment: no product
change, runtime digest unchanged (9d92bce0...).
Test-only fix (D1669): `real_probe.child_environment()` hands a child the import-time account Podman environment (round 2: the
child's whole Podman variable set is replaced by the snapshot, fixture-only names removed, plus a JSON snapshot in COCOLO_TEST_PODMAN_ENVIRONMENT that the child's `real_probe.runner` uses); every
spawn site of a real-test service child passes it: test_container_launch_journal.RealContainerLaunchTests deadline service,
test_container_recovery.RealRecoveryTests.killed_service, test_container_stop.RealContainerStopTests.kill_service_once_armed
(the product watchdog, container_launch.py:1188, reads the service's environment, so it follows). Unit tests:
test_container_launch_journal.ServiceChildPodmanEnvironmentTests (behaviour) and ServiceSpawnEnvironmentTests in the recovery
and stop modules (spawn site passes it). tests.test_health_containers spawns no Python child.

## Tests (red before the change, green after)
- test_golive_network_fix1.Podman61ReadBackTests: real created and started shapes accepted; refusals; null caps in both states;
  D1665 running proxy; round 1: cgroup mode, user namespace, list-form tmpfs malformations, isolated state controls, null caps
  with one default drop missing.
- test_golive_network_fix1.ProxyFixTests.test_missing_fields_namespace_and_tmpfs_drift_refuse: deletes every field (the
  CgroupnsMode skip is gone: the fake no longer reports it, CgroupMode is deleted and refuses).
- test_container_runtime.PodmanEnvironmentPinTests, RealTestClientEnvironmentTests (incl. round 1 drift pin: real_probe's
  variable list equals the product PODMAN_ENVIRONMENT).

## Outgoing hand-offs
- H-107-1: the primary's real Podman 6.1.4 run must confirm CgroupMode "private" and (started) UsernsMode "private" for the real
  proxy, and the version-query cause. Proof class: live. Receiver: primary, real-engine stage.

## Round 2 (D1671)
Details and the round-1 finding -> resolution table: ROUND2.md. Summary: real_probe.child_environment now REPLACES the whole
PODMAN_ENVIRONMENT set (as product run_guarded does); two confounded lifecycle-state assertions in test_golive_network_fix1 now
change only State; the d1669 claim is corrected (see ROUND2.md). No product code change; runtime digest unchanged (9d92bce0...).
