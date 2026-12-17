# G4 E1d status — Fix round 2 of 2 (LAST), 2026-12-18

COCOLO-EXCEPTION via tools/cocolo-builder.sh. Branch fix/113-e1d, base
and confirmed Fix round 1 head d7ddfce44. Runner remains OFF. No service,
install, push or commit performed. Fix round 2 changes remain uncommitted.
Red-test file: packages/codex-agents/tests/test_golive_proxy_transport.py.

Authoritative review: control checkout
reviews/040-g4-e1d-confirm-run-20261218-023443/vresult.json, not-ready.
Its packet reviews/040-g4-e1d-confirm/native-tests.txt confirms native
225 codex tests OK, metadata_errors=[], and 9 root tests OK at d7ddfce44.
Earlier baseline 6d26f11b0 had 220+9 OK. Those results supersede the old
Fix round 1 native-pending statements; they do not validate these changed bytes.

## Fix round 2 evidence

All names below are TransportTests in tests.test_golive_proxy_transport;
checks reuse U21C2-R3. The required recorder and post-fsync close-error fixes stay.

| Finding / hand-off | Fix and proof |
| --- | --- |
| HIGH uncertain completion / H-G4E1-2 | _Forward allocates a stable completion_id; complete passes it to TrustedRunOwner.record_attempt and the JSON row. RecordLog shares a writer RLock across main/fallback. Before any new append it reconciles uncertain writes; an existing ID in current or rotated main/fallback counts only after successful fsync under its flock. Failed fsync never marks completion_recorded. test_complete_row_double_fault_retains_custody_and_reconciles_once: duplicate rows red -> green, main and fallback. Both faults fire on a complete newline row, failed stop retains lease/TLS/network, successful recovery calls fsync and leaves one row with the same ID. Replacement writer also leaves one row. Existing partial-prefix rollback test remains. |
| MED cleanup budget / H-G4E1-2 | stop checks before network cleanup, TLS deletion, before_unlock and unlock. test_stop_expiry_during_cleanup_keeps_custody: network/TLS/before_unlock red -> green; retry-publication expiry passes before and after. Later stages remain uncalled and lease stays held when expiry is injected. A later stop succeeds. |
| MED closer startup / H-G4E1-3 | VerifiedUpstream.close catches construction/start failure under its mutex, resets _closing and _closer, returns False and never joins an unstarted thread. test_upstream_closer_startup_failure_can_recover: two startup exceptions red -> green; later cancellation closes connection/socket exactly once. |
| MED test evidence / H-G4E1-4 | Missing-recorder retry wraps the actual target with entry/exit events, proves termination before restoration, and still asserts exactly one persisted completion after recovery. Close-error test now asserts its targeted row/lock fault fired in all four cases. Complete-row rollback coverage is the new double-fault test above. Callback assertions still propagate through capture_callback. |
| STATUS | Native baseline above corrected from the authoritative packet; this candidate's limited sandbox results and rejected native request are explicit below. |

Production caller: container_launch.py TrustedRunOwner.__init__ passes
record=self.record_attempt to ProxyTransport. record_attempt preserves the ID in
both main and fallback. TrustedRunOwner.release returns False when transport.stop
fails, retaining its journal/custody. Forward refuses replacement while a sent
operation lacks recorded completion; cleanup_complete includes persistence,
worker/helper termination and VerifiedUpstream physical close.

The operation/retry obligation and uncertain-write map remain in process memory.
Stable IDs can reconcile rows retained in current/rotated logs, including a new
writer. This does not establish crash recovery of the owner/operation, retention
beyond log rotation, or an operator alert path. Native acceptance remains pending.

## Lock order and retained CLI reachability

- Completion mutex -> lifecycle for decisions only; lifecycle releases before
  recorder I/O. Completion -> RecordLog writer RLock -> admission mutex -> main
  flock. Fallback reenters the writer RLock on the same thread; main flock is
  closed first. Direct fallback takes writer -> refusal flock, never admission.
- Identity lookup and uncertainty reconciliation take main/refusal flocks one at
  a time under writer; there is no nested main/refusal flock. Registry mutex is
  construction-only, independent of writer. No lifecycle -> completion/writer.
- Lifecycle is an RLock (retirement/server_context reentry). Stop publishes retry
  under lifecycle, then joins outside lifecycle/completion/writer. Retry I/O is
  outside lifecycle. Cleanup under lifecycle calls bounded network.stop and
  before_unlock, with deadline checks between stages and before ownership unlock.
- Forward attachment mutex releases before upstream.close or lifecycle checks.
  Upstream mutex protects closer publication/reset; physical I/O and join happen
  outside it. No upstream/attachment -> lifecycle edge. Ownership inode flock is
  long-held and acquired LOCK_NB; no blocking mutex wait for that lease.
- Owner stop-record/network-policy -> lifecycle; owner network lock -> policy
  NETWORK_LOCK -> policy flock -> owner.release/transport.stop. Registry releases
  before owner stop-record acquisition. No joined participant needs its joiner's
  mutex. Arbitrary adapter/recorder/filesystem calls are not interruptible claims.

H-G4E1-5 stays source-traced: EgressProxy.main constructs/serves without runner
activation; _handle -> _record -> RecordLog.write -> _append rejects a poisoned
tail before append/rotation. _record failure sends 503 before upstream connection.
run_network.py embeds this proxy source and starts the project proxy. Runner OFF
does not remove the standalone CLI path. No real proxy/service was started.

## Validation — Fix round 2

All tests used COCOLO_SKIP_REAL_PODMAN=1 and fake credentials. No run is in flight.

| Run | Result / seconds |
| --- | --- |
| Red transport + lifetime + activation against base runtime | 91 tests / 12.465 s. Five new failure reports (duplicate main/fallback and network/TLS/before_unlock expiry), two new closer startup errors; existing activation K2 failure and two sandbox socket errors. Retry-publication expiry already passes. |
| Final required E1 list plus record-enumeration probe module, wrapper | 319 tests / 33.594 s slowest lane; 299 pass, 2 skip, existing activation K2 boot=None failure and 17 sandbox socket errors. metadata_errors=[]. All new checks pass. |
| Canonical parallel_tests --module codex:tests.test_golive_proxy_transport | 66 tests / 12.137 s unittest (12.8 s harness), 64 pass and two sandbox socket errors, zero failures; metadata_errors=[]. |
| Root test_generate_test_metadata + tests.test_s1_launch_metadata, wrapper | 9 tests OK / 21.637 s; metadata_errors=[]. |
| Pinned ruff check .; git diff --check | pass. |

Final codex modules: tests.test_golive_proxy_transport tests.test_container_launch
 tests.test_golive_logins tests.test_run_network tests.test_s15_contract_caps
 tests.test_lifetime_cap_guard tests.test_golive_activation
 tests.test_review_verdict_required tests.test_golive_probe.
The last module covers another record-file enumeration reference; a search found
record consumers in transport, container_launch, run_network and golive_probe.
No database schema, new reason code, requirement ID, module, move or retag.
Three new checks registered in the catalogue, regenerated twice byte-identically.
No inventory pin changed. Recorder fixture protocol changes and stronger assertions
are documented old -> new in assertions.md.

## Outgoing hand-offs / acceptance limits

| ID | Source | Exact obligation / proof / receiver / stage |
| --- | --- | --- |
| H-G4E1D-1 (E1 H-G4E1-1 and native part of H-G4E1-2) | login_proxy.py complete/retry_completion/stop and egress_proxy.py reconciliation; validation above | Baseline native 225+9 at d7ddfce44 is confirmed. Primary reruns the full E1 socket/process list plus golive_probe on Fix round 2, verifies K2 and all new cases, and records metadata_errors=[]. native / primary / before G4 sub-gate 4.7 acceptance. |
| H-G4E1D-2 | red-test file, REQUIREMENTS.md, assertions.md, catalogue | Primary commits this round's red tests/docs then green runtime/catalogue/status and binds candidate identities; independent confirmation of only these findings remains required. review + unit / primary / before acceptance. |

Automatic approval review rejected the required native E1 rerun with
“approval request failed”. Native proof for Fix round 2 remains pending.
Exact primary command (from control checkout):

```
tools/run-tests.sh ~/Code/temp/g4e1d fix/113-e1d codex tests.test_golive_proxy_transport tests.test_container_launch tests.test_golive_logins tests.test_run_network tests.test_s15_contract_caps tests.test_lifetime_cap_guard tests.test_golive_activation tests.test_review_verdict_required tests.test_golive_probe
```

Private evidence retained for owner cleanup: /private/tmp/g4e1d-fix2-red{,2}.log,
/private/tmp/g4e1d-fix2-red-tests.patch, /private/tmp/g4e1d-fix2-green.log,
/private/tmp/g4e1d-fix2-final{,2}.log, /private/tmp/g4e1d-fix2-root.log,
/private/tmp/g4e1d-fix2-canonical{,2}.log. Final canonical artifacts:
/private/tmp/ptyl9wwwrp. Wrapper paths are in the logs. No raw logs enter the repo.

Candidate file identities (uncommitted, final tested runtime/test bytes):
- test-requirements.json SHA256 76db8b6f681c2cacb018ca84b1da3fcc3db1edeb2f2f48e91e7386173c16993f.
- login_proxy.py SHA256 7e17e8fed0d336e4fbd51c939b65c8cea93a2d344bfce2f2cb67153654c5552e.
- egress_proxy.py SHA256 5d715430f5fed60a4701874f3a485eb172b9ae8cca1dcdda18be520b4ade855f.
- container_launch.py SHA256 8b11f418752f59b7f78e527ec29e771b9a694b8ce6dfb08b9a59702629ec6167.
- test_golive_proxy_transport.py SHA256 089599ba2ea2b578c88f467e20d86b0e49d6ec006b0eeb5b3d0949d4bccbf9b3.
