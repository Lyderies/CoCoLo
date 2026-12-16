# U21C2 assertion-change approval request

## Session-5 record rotation — APPROVED D1852 standing approval, applied

`test_run_network.RecordTests.test_the_record_is_bounded_by_rotation`:
old directory entries exactly `[egress.log, egress.log.1]` -> record files exactly
`[egress.log, egress.log.1]`, with `egress.log.lock` the only other entry, empty,
and neither group nor world writable (`st_mode & 0o022 == 0`). Preserve the
2000-byte bound on each record file and the latest-host and ordering assertions.
The lock remains alongside the shared records so project-proxy and trusted
per-run writers serialize the same rotations; it contains no authority material.
No production behavior changes.

Status: APPROVED D1849, applied. The primary approved these exact requirement-driven
assertion and setup changes on 2026-12-17; all unrelated assertions are preserved; D1850 additions are recorded below.

1. `packages/codex-agents/tests/test_golive_proxy_transport.py`,
   `TransportTests.test_invalid_upstream_certificate_refused_before_credentials`:
   old `self.credential.assert_not_called()` after upstream verification failure ->
   proposed credential hook called once before verification, upstream `send` still
   uncalled, no credential sent on failed TLS. Add separate before-upstream refusal
   coverage for both a hook returning None and a hook raising. Reason: U21C2-R4
   explicitly requires ANY refusing hook to open NO upstream connection; the current
   assertion encodes the opposite callback order. The test name should change to
   describe refusal before credential transmission rather than before hook invocation.
   The existing `U21-C4` statement also says “verified system-store upstream TLS before
   credentials”; primary must confirm that this means before transmission, and approve
   that wording clarification in `tests/requirements/s26-golive-u21.json`.

2. `packages/codex-agents/tests/test_golive_proxy_transport.py`,
   `TransportTests.test_ca_key_private_certificate_only_launch_plan_and_real_tls`
   and `test_native_listener_connect_tls_request_and_stop`:
   old `plan = self.transport.launch_plan()` succeeds without roots -> proposed
   supplying the complete checked workload roots, plus a new assertion that empty
   roots refuse. Preserve certificate-only, private modes, trust handshake and TLS
   verification assertions. Reason: U21C2-R2 forbids provisional empty-root plans.
   The shared `start_fake` fixture and all direct `start()` sites must also supply
   complete checked roots; empty-root start becomes a tested refusal. This changes
   accepted setup behavior even where no explicit assertion is written.

The D1850 changes below are also applied. Unrelated assertions remain preserved.

## Newly exposed R4 cancellation conflicts — APPROVED D1850, applied

D1850 withdraws the prior preservation restriction for these R4-driven order
changes. The following exact replacements are applied:

- `TransportTests._blocked_establishment` (shared by
  `test_stop_cancels_blocked_tcp_connect` and
  `test_stop_cancels_blocked_tls_handshake`): old
  `self.credential.assert_not_called()` after cancelling upstream establishment ->
  proposed `self.credential.assert_called_once_with(self.login)` and an unchanged
  call count after retirement, with `connection.request.assert_not_called()` kept.
- `test_unfinished_connect_retains_custody_and_cannot_inject_after_retirement`:
  old `self.credential.assert_not_called()` -> proposed the same one-pre-retirement
  call assertion and no further calls after retirement. Keep all elapsed-time,
  stop=False/custody, retry, physical-close, and no-transmission assertions.

Reason: U21C2-R4 requires invoking any credential hook before upstream connect or
handshake. The original assertions cannot coexist with that ordering; they must
track transmission and post-retirement calls separately. No weakening is proposed.

## Inventory refresh — APPROVED D1850, applied

The four changed runtime modules have refreshed module AST hashes in
`packages/codex-agents/tests/golive_spawn_inventory.json`; the unchanged OpenSSL
call inherits login_proxy's new module hash. There are two new process sinks:
`login_proxy.py:ListenerProcess.start:Popen` (trusted Linux namespace acceptor,
private pipes, fixed Python entry, no workload argv) and
`login_proxy.py:ListenerProcess._members:run` (fixed `/bin/ps` absence fallback,
one-second/remaining-deadline bound). Exactly those two S1 sink rows were added in
`packages/codex-agents/tests/fixtures/s1-launch-inventory.json`; all old
sink/builder/detector rows are preserved. The exact old -> new packet is [inventory-proposed.json](inventory-proposed.json).
Every old row is preserved, every unchanged call string is identical, and only
the four changed module hashes and exactly two new sink rows are applied.
The ps executable is resolved with `os.path.realpath('/bin/ps')`, as in Q1773.

Fake-engine setup extensions (no assertion removed or changed): FakeNetPodman now
honors explicit --subnet/--gateway; ContainedCase doubles the new listener-process
boundary and supplies a distinct workload IP in its independent engine read-back.
The new launch tests keep effective mounts, protected roots and private path checks.

### Applied module AST hashes (old -> new)

- `codex_agents/container_launch.py`: `97a0bc9f0c723d578b0fd97dbd45945b725fc4ffaee558cda05475c301e29532` -> `79aa1b85c4f4ee9c2cb2ea4ee2e93573b49c6e8ebe7860836e4b7b490f2ee79b`.
- `codex_agents/egress_proxy.py`: `2efd2556cd4eb44d0a53208467544bb0e816153f3d0fbf092d5e159c4132679f` -> `6d05a25b8adfc0392ff6ddacc1679083b38e237564b68367e9ca2590406f84cf`.
- `codex_agents/login_proxy.py`: `f218c69aeba641fe4141ed90cd968eaa56f624c2ed1ab5f8465fc555bcebf467` -> `b979805d35ba41d344e269a182bae275ddba7b41937b87a6e8bd71820ae5a530`.
- `codex_agents/run_network.py`: `be2a1b9f6a958dc6517ed1cfacbd1602fd0fcd2207fa747024dbc1ffdfb42654` -> `31ceec15761167bad5494f70e075cc3b562ce73460edec572ccfb0e3c00e128e`.

The unchanged OpenSSL sink inherits the new login_proxy module hash; its call text
is unchanged. The two new calls and their hashes are recorded verbatim in the packet.

Shared fake_launcher setup: previously implicit host scratch discovery -> explicit
fake-host scratch base under the fixture root. All protected-root and effective
mount checks remain real, and every existing assertion is unchanged. This supplies
missing trusted platform facts in the clean sandbox; it changes no product behavior.

## Additional R5 conflict — APPROVED D1852, applied

`test_s26_container_dispatch.DispatchTests.test_r1_unsafe_login_lock_never_turns_proven_gone_into_stop_failed`:
old successful `store.start(...)` immediately after an unsafe lock was skipped ->
new LoginBusy while custody is retained, then make that synthetic lock private,
retry `complete_custody`, and preserve the existing successful reuse check afterwards.
Keep OS `gone`, network absence and the foreign marker-content assertions unchanged.
Reason: R5 explicitly keeps custody on skipped recovery, matching the new production
launch test `test_skipped_login_recovery_keeps_selected_writer_and_runtime`.
D1852 approves this replacement; the session-4 standing approval covers further
requirement-driven assertion changes. Applied without changing production code.

The first session-4 run proved chmod alone remains refused: GL-ID-4 intentionally
retains a reconciliation note for the same inode, even after permissions recover.
Additional setup/replacement under U21C2-R5: after chmod, assert complete_custody
False and LoginBusy again; replace the synthetic lock with a private new inode
containing the identical foreign marker, then assert complete_custody True and
the existing successful reuse. Assert the foreign marker is unchanged after retry
as well. This models reconciliation without weakening GL-ID-4 or skipped custody.
Old immediate reuse -> retained custody until explicit reconciliation; no assertion
was removed without replacement, and OS gone/network absence assertions stay exact.

Additional setup changes, with every assertion preserved: component fake launchers
now double certificate generation and the listener process (TrustedLaunchTests opts
into real TLS); independent fake workload IP read-back remains distinct. Dispatch
fixtures enter start_dispatch to bind the journal identity. Restart fixtures model
OS closure of the TLS lock descriptor and reconstruct TrustedContainerRuntime.
Recovery fixtures use synthetic public exports/records outside protected state and
scratch; their isolated legacy cleanup base contains no private control material.
The probe fixture supplies consistent private authority parents for its injected
runtime identity. S20 supplies its fake host scratch base. The composite custody
mock now supplies the trusted owner's manager/release shape.


Session-4 additional setup (U21C2-R2/R5; no assertion change):
`test_container_recovery.RecoveryCase` and `NetworkLabelTests` previously relied on
host scratch discovery -> explicitly supply their own fake-host fixture root.
Protected-root, plan and effective-mount checks stay real. This fixes 13 setup
errors and the valid-network launch failure; all existing assertions are retained.
# Security fix round 1 (2026-12-17, base 3d8d8279c)

No existing test assertion changed: AST comparison of assert expressions,
assert* calls and fail calls against HEAD is identical for every pre-existing
method in test_container_launch.py and test_golive_custody.py. New M1–M5 tests
and their red/green evidence are listed in STATUS.md.

D1852/M1 fixture-only old -> new: InterruptedCompositeTests' synthetic network
owner data `{phase: prepared}` -> the same phase plus project/token/owner_id;
add its runtime and read_record's matching durable snapshot. Reload under the
preparation policy lock is now required; no original assertion is removed or
weakened. The helper-unknown/one-container-stop test is green again.

Lifetime cap registry old -> new: egress_proxy.py::write ->
egress_proxy.py::_append, because main and independent refusal logs use that same
rotation implementation. Existing byte count, ends statement and past-limit test
are preserved. Both process inventories and their assertions remain unchanged;
inventory-fix1-proposed.json lists the exact proposed primary-only re-pin.
