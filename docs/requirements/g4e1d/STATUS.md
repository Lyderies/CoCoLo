# G4 E1d status — Fix round 1 of 2, 2026-12-18

COCOLO-EXCEPTION via tools/cocolo-builder.sh. Branch fix/113-e1d, base
6d26f11b0. Runner remains OFF; no services, installs, commits or pushes.
This round is uncommitted as required for Codex. Red-test file:
packages/codex-agents/tests/test_golive_proxy_transport.py.
The primary must commit this round's red tests/docs before green runtime/catalogue.

Authoritative review: control checkout
reviews/040-g4-e1d-review-run-20261218-012121/vresult.json, not-ready.
This round addresses only its five requested findings. The original E1d red and
green commits already exist: ff2268953 and 6d26f11b0. The review packet reports
220 codex + 9 root tests OK, metadata_errors=[], at that baseline; this supersedes
old baseline native-pending/uncommitted statements but does not validate this round.

## Incoming hand-offs and current proof

All test names below are TransportTests in tests.test_golive_proxy_transport.

| ID / finding | Implementation and evidence |
| --- | --- |
| H-G4E1-2 / missing recorder (HIGH) | Constructor refuses missing/noncallable recorders before side effects (login_proxy.py:487). complete at :690 snapshots and requires a callable recorder; absent retry recording leaves completion_recorded=False. test_contained_transport_requires_completion_recorder and test_missing_retry_recorder_retains_custody are red -> green. |
| H-G4E1-2 / duplicate append (HIGH) | RecordLog._append (egress_proxy.py:366) writes the full row and fsyncs before treating append as successful. Descriptor and main/fallback lock close errors after success cannot become retryable write failures. test_durable_append_close_errors_do_not_duplicate_completion is red in all four main/fallback x row/lock subcases -> green, through the production owner recorder. |
| H-G4E1-2 / retry budget (MED) | stop (login_proxy.py:885) checks expiry before retry publication and before custody release. retry_completion (:739) checks before constructing a helper; the helper and complete recheck before recorder I/O. test_expired_stop_budget_does_not_start_retry_or_release is red -> green. test_retry_start_failure_retains_custody_and_can_retry passes on base and candidate, proving refusal and later recovery; not claimed as a new red defect. |
| Deterministic retry schedule (MED) | Existing double-failure tests now assert both original threads terminate. Stop retry signals explicit entry/exit; its thread must terminate and exactly three attempts must be observed before recorder restoration. Existing exactly-one-row and custody assertions remain. |
| H-G4E1-3 (MED) | Previously unit-closed; partial helper construction/start and worker-start failure tests remain passing. |
| H-G4E1-4 (MED) | Previously unit-closed; capture_callback and the existing false-pass sensitivity test remain passing. New retry callbacks use capture_callback too. |
| H-G4E1-5 (review evidence) | Previously source-traced and confirmed by review; runner-off CLI reachability and poisoned-tail 503 behavior remain as below. |

The production owner passes record=self.record_attempt at container_launch.py:565.
Its record_attempt at :586 uses RecordLog.write and marks an exception only after
successful fallback evidence. TrustedRunOwner.release at :741 calls transport.stop
and returns False on failed cleanup, retaining the owner journal and custody.
Forward refuses replacement at login_proxy.py:761; cleanup_complete at :443 still
requires persistence for a sent request plus worker/helper/upstream termination.
A failed retry retains the same operation and lease; restoration permits a later
stop to write exactly one completion and release network, TLS and ownership.
A missing recorder never reaches the completion success branch at :720.

The retry obligation remains in process memory with the retained lease and owner
journal. This does not establish a crash-recovery row format or an operator alert
path. Native acceptance and confirmation review remain required for this candidate.

## H-G4E1-5: CLI path while runner is off

Paths here are relative to native-package/.codex/orchestration/codex_agents/.
EgressProxy main at egress_proxy.py:651 constructs and serves EgressProxy without
consulting runner activation. Construction uses RecordLog.shared at :496; _handle
at :564 reaches _record at :536 and RecordLog.write at :292. A poisoned tail refuses
inside _append at :366, under the writer/flock, before append or rotation. _record
returns False on OSError; the allowed CONNECT branch at :621 sends 503 before
socket.create_connection at :627. This denies unaudited traffic while dark.
The contained production path embeds this source via run_network.py:332,470-473;
project proxy construction/start is at :820/:838. Runner OFF does not make the
standalone CLI unreachable. No proxy or service was inspected or started.

## Full lock-order graph

| Lock / edges | Current acquisition and ordering evidence |
| --- | --- |
| Lifecycle RLock | login_proxy.py:499, used by start, peer/context checks, forward/send admission, retirement, stop and recover. Retirement (:387) and server_context (:681, called by serving :874) are intentionally reentrant. |
| Completion -> lifecycle | complete (:693 -> :694). Lifecycle ends before recorder I/O (:713); caller and stop never acquire completion_mutex. Retry publication (:739) owns lifecycle but performs only thread construction/start, which transfers no parent mutex to the child. |
| Completion -> writer -> main flock | complete (:713) -> container_launch.py:593 -> egress_proxy.py:295 writer -> :308 main flock -> :311 _append. Write/fsync/rollback remain inside both. Main flock closes at :317/:319 before timeout fallback. |
| Writer -> refusal flock | egress_proxy.py:345; no main flock held. Fallback closes at :362/:364; writer releases at :332. container_launch.py:599 fallback runs after write unwinds. Post-append close handling adds no lock edge. |
| Writer registry (separate) | egress_proxy.py:272, construction/lookup only; never nested with writer/flock. |
| Forward attachment mutex | login_proxy.py:427/:435; released before upstream.close, checks or lifecycle/completion acquisition. |
| VerifiedUpstream mutex | login_proxy.py:274,287,300,315,325,336,346,367. Blocking I/O and closer.join (:376) occur outside it; none acquires lifecycle/completion/writer. |
| Ownership inode flock | login_proxy.py:531 LOCK_NB; startup outside lifecycle, recovery (:943) under lifecycle. Long-held lease; no blocking mutex wait. |
| Owner -> lifecycle | container_launch.py:717 release; :1686 custody release; :1851/:1883 attempt; :1908 cleanup; :1954 refused launch. Owner network lock :1681 -> network policy NETWORK_LOCK :316 -> policy flock :344 -> owner.release/transport.stop. Stop-record locks :1801/:1833 precede retirement; registry :1828 releases before :1833. |
| Joins / adapters | caller join login_proxy.py:735 and stop join :916 own no lifecycle/completion/writer lock. Post-join cleanup (:919) calls bounded network.stop (:927) and before_unlock (:936); container_launch.py:681-709 take no completion/writer locks. |

Edges: owner stop-record/network-policy -> lifecycle; completion -> lifecycle
(decision only); completion -> writer -> main flock; writer -> refusal flock;
lifecycle -> lifecycle reentrant; lifecycle -> ownership inode LOCK_NB on recovery.
No lifecycle -> completion/writer or upstream/attachment -> lifecycle edge exists.
No joined participant needs a mutex held by its joiner. Arbitrary trusted adapter,
filesystem or recorder calls are not claimed to be interruptible after entry.

## Validation — Fix round 1

All runs used COCOLO_SKIP_REAL_PODMAN=1. No run is in flight.

| Run | Result / seconds |
| --- | --- |
| Red transport + lifetime + activation, base runtime | 88 tests; 8 new failure reports (constructor 2, close errors 4, expiry 1, missing retry recorder 1), existing activation K2 failure, 2 socket errors / 15.704 s. Retry-start preservation test passes. |
| First required E1 run, before catalogue regeneration | 225 tests; new regressions pass; known K2 failure, 17 socket errors, plus five new catalogue links missing / 48.525 s. Catalogue regenerated below. |
| Final required E1 run, wrapper | 225 tests; 205 pass, 2 skip, existing activation K2 boot=None failure, 17 sandbox socket errors / 42.526 s slowest lane. metadata_errors=[]. |
| Canonical parallel_tests --module codex:tests.test_golive_proxy_transport | 63 tests; 61 pass, 2 sandbox socket errors, zero failures / 13.338 s unittest. metadata_errors=[]. All five new checks pass. |
| Root test_generate_test_metadata + tests.test_s1_launch_metadata, wrapper | 9 tests OK / 26.835 s; metadata_errors=[]. |
| Pinned ruff check .; git diff --check | pass. |

Required E1 codex list actually run:
`tests.test_golive_proxy_transport tests.test_container_launch tests.test_golive_logins tests.test_run_network tests.test_s15_contract_caps tests.test_lifetime_cap_guard tests.test_golive_activation tests.test_review_verdict_required`.
Five new checks reuse U21C2-R3; no new IDs, modules, moves or retags. Catalogue
regenerated twice byte-identically. No inventory pin change was needed. Fixture
recorder additions and stronger schedule assertions are mapped in assertions.md.

Private evidence retained for owner cleanup: /private/tmp/g4e1d-fix1-{red,green,final,root,canonical}.log,
/private/tmp/g4e1d-fix1-red-tests.patch, canonical artifacts /private/tmp/ptd3p3_aq5.
Wrapper temp paths are in those logs. No raw logs enter the product tree.

## Outgoing hand-offs / acceptance limits

| ID | Source | Exact obligation / proof / receiver / stage |
| --- | --- | --- |
| H-G4E1D-1 (includes E1 H-G4E1-1 and native part of H-G4E1-2) | login_proxy.py:443,739,885; validation above | Baseline native proof (220+9 at 6d26f11b0) is complete; rerun full E1 socket/process list on Fix round 1 and resolve/verify activation K2. native / primary / before G4 sub-gate 4.7 acceptance. |
| H-G4E1D-2 | red-test file, REQUIREMENTS.md, assertions.md, catalogue | Baseline red/green commits are ff2268953/6d26f11b0. Commit this round's red tests/docs then green runtime/catalogue/status; bind candidate identities and confirm metadata_errors=[] and review findings resolved. review + unit / primary / before acceptance. |

Automatic approval review rejected this round's required native rerun with
“approval request failed”. Native proof remains pending for these changed bytes.
Exact primary command (from control checkout):

```
tools/run-tests.sh ~/Code/temp/g4e1d fix/113-e1d codex tests.test_golive_proxy_transport tests.test_container_launch tests.test_golive_logins tests.test_run_network tests.test_s15_contract_caps tests.test_lifetime_cap_guard tests.test_golive_activation tests.test_review_verdict_required
```

Candidate file identities (uncommitted, final tested runtime/test bytes):
- test-requirements.json SHA256 bc112435261513e7803d9224cc26d1cf683aea8349724bb2f75d4a561b876992.
- login_proxy.py SHA256 68e69ffb011faad73c2952ac7a22eec8928d62bb5e2ae663785baa47b886e57d.
- egress_proxy.py SHA256 e4469a27f97d328de83956a7d03fb811b00dd1422c748cdd4687570eef86a9c2.
- test_golive_proxy_transport.py SHA256 e06863b958a94943162b9e92ab0ced30bb85b949065ab56006181132c6dc9dac.
