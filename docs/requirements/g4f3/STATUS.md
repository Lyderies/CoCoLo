# G4 F3 status

GL-CUS-8 (BLK-12, sub-gate 4.10) was already met on `731b59aab`.
`test_probe_finishes_lease_after_hm1_orphan_removal` imports the production probe
and calls `hm1_removes_orphan`, the same helper called by `run` at
[`scripts/probe_s26_container.py:1003`](../../../scripts/probe_s26_container.py#L1003).
The helper runs the real HM-1 sweep with fixture engines, requires an
`orphan_removed` finding and OS death proof, then finishes the lease in the
launcher's runtime. The test checks that the lease stays active while the
container runs, that HM-1 removes the container, and that another writer can
reserve the login after the lease is finished.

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

`tools/run-tests.sh` ran 121 tests in 44.062 s. Dispatch (55 tests), custody
(41), and lifetime cap guard (7) passed. Activation ran 18 tests with one
failure at [`test_golive_activation.py:747`](../../../packages/codex-agents/tests/test_golive_activation.py#L747).
The release-custody assertion found `custody['boot']` was `None`. The sandbox
denied access to `kern.bootsessionuuid`, the boot identity read by
`runner_proc._read_boot_id`.

Primary native run through `tools/run-tests.sh` with suite `codex`:
`tests.test_s26_container_dispatch`, `tests.test_golive_custody`,
`tests.test_lifetime_cap_guard`, and `tests.test_golive_activation`.

## Outgoing hand-offs

| ID | Source | Proof class | Receiver and stage | Obligation |
| --- | --- | --- | --- | --- |
| H-G4F3-1 | [`GO-LIVE-REQUIREMENTS.md:125`](../s26/GO-LIVE-REQUIREMENTS.md#L125), [`probe_s26_container.py:198`](../../../scripts/probe_s26_container.py#L198) | Live | Primary, S26 G2 machine, evidence for sub-gate 4.10 | With the runner off, exercise the production probe against a real Claude container on the G2 machine. Capture HM-1 removing the real orphan, OS death proof, and successful finish of the launcher's login lease in that order. Pending. |
