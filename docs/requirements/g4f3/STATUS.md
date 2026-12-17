# G4 F3 status

GL-CUS-8 (BLK-12, sub-gate 4.10) requires the probe to finish the Claude
container's lease after HM-1 proves that container gone. Fix round 1 requires
the `orphan_removed` finding's subject to equal `started.name` before checking
OS death proof and finishing the lease in the launcher's runtime. HM-1 uses the
container name as the finding's subject for these launches. See
[`probe_s26_container.py:198`](../../../scripts/probe_s26_container.py#L198) and
[`health_containers.py:288`](../../../packages/codex-agents/native-package/.codex/orchestration/codex_agents/health_containers.py#L288).

## Named test fixtures

- [`test_probe_finishes_lease_after_hm1_orphan_removal`](../../../packages/codex-agents/tests/test_s26_container_dispatch.py#L1075)
  loads the production `scripts/probe_s26_container.py` from the worktree via
  `spec.loader.exec_module` in
  [`self.probe()`](../../../packages/codex-agents/tests/test_s26_container_dispatch.py#L659).
  It calls the same `hm1_removes_orphan` helper as production
  [`run`](../../../scripts/probe_s26_container.py#L1003).
- [`self.start(ClaudeAdapter())`](../../../packages/codex-agents/tests/test_s26_container_dispatch.py#L334)
  calls `self.launcher.start_dispatch`. The
  [`setUp` fixture](../../../packages/codex-agents/tests/test_s26_container_dispatch.py#L285)
  creates the launcher and injects `TimeoutPodman`, `FakeHostFiles`, and `FakeClock`
  from [`fake_launcher`](../../../packages/codex-agents/tests/test_container_launch_journal.py#L165).
  [`TimeoutPodman`](../../../packages/codex-agents/tests/test_container_launch_journal.py#L84)
  extends [`FakePodman`](../../../packages/codex-agents/tests/test_container_runtime.py#L106).
  Setup also injects [`FakeNetPodman`](../../../packages/codex-agents/tests/test_run_network.py#L384)
  into [`RunNetworks`](../../../packages/codex-agents/tests/test_s26_container_dispatch.py#L308).
- The named test replaces `networks_for_runtime` with that fixture and captures
  stdout. It executes the production `ContainerCheck._sweep` and death check
  against the injected engines. It checks that the lease stays active while
  the container runs, HM-1 removes the container, and the login accepts another
  writer after the lease finishes.

The original F3 builder ran the named test on `731b59aab` before a temporary
mutation, with the mutation applied, and after restoration.

| Named test run | Result |
| --- | --- |
| Original probe | Passed, 1 test in 2.507 s |
| Temporary mutation removing the lease finish call and its refusal branch | Failed, 1 test in 2.512 s. The orphan-removal assertion passed, then `self.assertFalse(lease.active)` failed at [`test_s26_container_dispatch.py:1091`](../../../packages/codex-agents/tests/test_s26_container_dispatch.py#L1091) because the lease was still active. |
| Restored probe | Passed, 1 test in 2.397 s |

The probe was restored byte-for-byte. SHA-256 before and after restoration was
`e68d4e41b63493e8fa53da763f1a623f32ae1ab479907873c5809ecdc13a2936`.
The temporary mutant SHA-256 was
`91fb109176e9968292ea95b5e34cbb061b67f9c281165d8efff495167412d9f1`.

## Affected tests

Both 17 December runs used `tools/run-tests.sh` in `~/Code/temp/g4f3` on
`fix/113-f3` with suite `codex` and these modules:
`tests.test_s26_container_dispatch`, `tests.test_golive_custody`,
`tests.test_lifetime_cap_guard`, and `tests.test_golive_activation`.

| Run (NZDT) | Revision | Result |
| --- | --- | --- |
| F3 builder sandbox, 21:39:51 | `731b59aab`, production probe restored | 121 tests in 44.062 s, one activation failure at [`test_golive_activation.py:747`](../../../packages/codex-agents/tests/test_golive_activation.py#L747). `custody['boot']` was `None` because the sandbox denied the `kern.bootsessionuuid` read. |
| Primary native macOS, 22:49:17 | `eee2772db`, documentation commit | 121 tests passed in 49.320 s, including all 18 activation tests. The confirmation packet records this run in `reviews/040-g4-f3-confirm/native-tests.txt` in the control checkout. |

Fix round 1 added
[`test_probe_keeps_lease_when_hm1_finding_names_another_container`](../../../packages/codex-agents/tests/test_s26_container_dispatch.py#L1151).
It runs the sweep against the fixture engines and changes the finding's
subject before returning it to the probe. It failed on `eee2772db` in 2.334 s
because the probe accepted the unrelated finding. It checks refusal with
target death proof available and verifies that the lease stays active and
owned by the runtime. The fix round's sandbox wrapper run passed all 56 dispatch
tests, 41 custody tests, and 7 lifetime tests. Of the 18 activation tests, one
failed at the same boot-identity assertion. The wrapper reported 122 tests in
42.320 s. The fixed tree still needs a native run.

The dispatch metadata run reported `"metadata_errors": []` and demonstrated
GL-CUS-8. `test_generate_test_metadata`, `tests.test_s1_launch_metadata`,
`tests.test_review_verdict_required`, and Ruff passed.

## Outgoing hand-offs

| ID | Source | Proof class | Receiver and stage | Obligation |
| --- | --- | --- | --- | --- |
| H-G4F3-1 | [`GO-LIVE-REQUIREMENTS.md:125`](../s26/GO-LIVE-REQUIREMENTS.md#L125), [`probe_s26_container.py:198`](../../../scripts/probe_s26_container.py#L198) | Live | Primary, S26 G2 machine, evidence for sub-gate 4.10 | With the runner off, exercise the production probe against a real Claude container on the G2 machine. Capture HM-1 removing the real orphan, OS death proof, and successful finish of the launcher's login lease in that order. Pending. |

## Accepted (D1880, 18 Dec): confirmation round 2 Claude and Codex ready-with-corrections at 38237932f (native 122 + 9 OK)
Unit gate met; sub-gate 4.10 live proof stays hand-off H-G4F3-1 (real HM-1 removal after G2). Corrections: the line above about
native runs is superseded by the native pass at 38237932f. LOWs for F3 follow-up or 0.5.0: project-scoped finding match (optional
hardening); a test for a matching finding followed by refused OS death proof; helper tests with a non-None machine.
