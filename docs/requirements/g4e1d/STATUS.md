# G4 E1d status — D1876 follow-up, 2026-12-18

COCOLO-EXCEPTION via tools/cocolo-builder.sh. Branch fix/113-e1d, base
67bc23e5d. Runner remains OFF; no services, installs, commits or pushes.
Requirement first: REQUIREMENTS.md, then tests, red wrapper run, then runtime.
Codex leaves all changes uncommitted. The primary must commit red then green.

## Incoming hand-offs and evidence

All test names below belong to TransportTests in
packages/codex-agents/tests/test_golive_proxy_transport.py (U21C2-R3).

| D1876 incoming ID | Disposition and proof |
| --- | --- |
| H-G4E1-2 (HIGH) | Implemented, unit proof complete; native proof pending primary. test_double_persistence_failure_forward_retains_retry_custody and test_double_persistence_failure_stop_retains_retry_custody fail on base (replacement / stop=True), pass on candidate. Both deterministically wait for worker and helper failure before the next entry. They then restore recording and prove stop retries, persists exactly once, and releases custody. |
| H-G4E1-3 (MED) | Closed at unit level. test_partial_forward_startup_refuses_and_cleans_safely injects helper construction, helper start, worker start failures. Base produces AttributeError / unstarted-thread RuntimeError (including stop); candidate returns ProxyRefused and stop proves cleanup in all three subcases. |
| H-G4E1-4 (MED) | Closed at unit level. Assertion-bearing nested callbacks throughout the schedule tests now use capture_callback, with assert_callback_errors registered for the test thread after cleanup. The response-read assertion lambda is guarded too. test_existing_schedule_detects_swallowed_callback_assertion runs the EXISTING test_caller_final_completion_before_sent_prevents_late_admission with its verify release wait forced false: capture disabled falsely passes, capture enabled fails with the captured assertion. The harness sensitivity check already passed during red; it is not claimed as a production red-to-green defect. |
| H-G4E1-5 (review evidence) | Closed by source tracing below: the standalone CLI can run with runner off; fail-closed 503 is acceptable and preserves UAB5. No egress_proxy.py edit needed. |

Production callers: forward admission at login_proxy.py:749 checks
_Forward.cleanup_complete (:443), which now requires persistence for a sent
request as well as worker/helper/upstream termination. A failed completion stays
attached to self._operation with retry_completion (:733, published :793),
completion_recorded=False and record_failed=True; forward refuses replacement
plainly. Stop (:873) starts a tracked retry under lifecycle (:891-895), joins
outside lifecycle (:898-904), then checks cleanup_complete (:906) before network,
TLS or lease release (:911-921). Recorder/start failure or an exhausted deadline
returns False and holds custody. A later stop retries the same obligation; the
caller never acquires the completion lock or performs recording. Initial helper
publication/start still precedes worker start (:791-797). Caller-finally wakes
any started helper, and caller/stop guard joins using ident (:727, :901).
TrustedRunOwner.release calls transport.stop at container_launch.py:741 and
returns False on failed cleanup, retaining the owner journal/custody. Unit tests
reach the changed logic through production ProxyTransport.forward and stop.

The tracked retry is in-process with the retained ownership lease and owner
journal; this change does not claim a newly durable per-request recovery format.
No helper is left running indefinitely solely to poll failed persistence. Both
original participants may exit; the retained operation is the retry obligation.

## H-G4E1-5: CLI path while runner is off

Paths below are relative to
packages/codex-agents/native-package/.codex/orchestration/codex_agents/.

The EgressProxy CLI is independently runnable: egress_proxy.py:663 calls main,
whose normal serving path constructs EgressProxy at :657 and serves at :658.
Neither main (:630-659) nor EgressProxy construction (:468-493) calls
runner_refused or reads container launch activation settings. Construction uses
RecordLog.shared (:475); the socket handler calls _handle (:487), and allowed
CONNECT reaches _record (:600), then RecordLog.write (:517). Thus runner OFF is
NOT proof this path is unreachable. The contained production path also embeds
this file's source as python -I -c (run_network.py:332, :470-473), and creates /
starts the project proxy at :820 / :838. Standalone CLI invocation or an existing
proxy can serve independently of runner admission; this is reachability evidence,
not a claim a proxy is currently running (no service was inspected or started).

Runner-off gate: runner.py:3244-3256 checks container_launch.SETTINGS and the
ACTIVATION_BLOCKERS tuple; runner run checks it at :3334. Those gates are not
present in the egress CLI. A poisoned tail raises OSError under the writer/flock
before rotation or append (egress_proxy.py:352-367). _record returns False on
OSError (:527-528), so _handle sends 503 and returns (:600-602) BEFORE opening
upstream (:606). This is acceptable while dark: it denies an unrecordable
attempt and preserves the corrupted evidence rather than allowing unaudited
traffic. Existing test_failed_rollback_refuses_later_append_including_new_writer
continues to verify tail refusal for both the old and a new writer.

## Full lock-order graph

Paths are relative to the codex_agents directory above. This is the E1 graph
updated for this candidate; the historical graph in ../g4e1/STATUS.md is retained.

| Lock / edges | Acquisition and ordering evidence |
| --- | --- |
| Lifecycle RLock (:497) | login_proxy.py:387 retirement; :587 start admission; :617 startup publication; :626 start-finally; :669 CONNECT; :679 TLS context; :692 completion decision; :749 forward admission/helper publication; :775 send admission/sent; :801 timeout; :809 response; :841 accept; :852 accept-finally; :862 serving; :876 retirement; :881 stop snapshot/retry publication; :905 cleanup; :927 recovery. |
| Lifecycle -> lifecycle reentrant | :876 calls retirement.set (:387); :862 calls server_context (:679). |
| Completion -> lifecycle | :691 -> :692; lifecycle ends before recorder :707. Only worker finish (:470) and helper (:718) invoke complete; retry helper uses the same path. |
| Completion -> writer -> main flock | :707 -> container_launch.py:593 -> egress_proxy.py:295 timed writer acquisition -> :307 nonblocking main-flock polling -> :311 append. Rollback :381-385 stays inside both; main flock releases :313 before timeout fallback :316. |
| Writer -> refusal flock | egress_proxy.py:338; main flock already released. Writer releases :324. container_launch.py:599 fallback is after RecordLog.write unwinds; successful fallback is marked :603. |
| Writer registry (separate) | egress_proxy.py:272 protects lookup/construction only; no writer/flock nesting and not taken by record_attempt. |
| Forward attachment mutex | login_proxy.py:427 attach, :435 cancel snapshot; released before upstream.close (:430/:438/:440), check, or lifecycle/completion acquisition. |
| VerifiedUpstream mutex (:256) | login_proxy.py:274 TCP; :287 TLS transfer; :300 creation; :315 verified publication; :325 send snapshot; :336 payload; :346 close setup; :367 closer publication. Network I/O and closer.join (:376) occur outside it; none acquires lifecycle/completion/writer. |
| Ownership inode flock | login_proxy.py:529 LOCK_NB; startup outside lifecycle, recovery under lifecycle :927. Long-held lease, no blocking mutex wait; :515 rejects an already-held descriptor. |
| Owner -> lifecycle | container_launch.py:717 release; :1686 network custody; :1851/:1883 attempt; :1908 cleanup; :1954 refused launch -> retirement.set (:387). Owner network lock :1681 -> :1686; NETWORK_LOCK :316 -> policy flock :344 -> owner.release/transport.stop. Stop record locks :1801/:1833 precede retirement; registry :1828 releases before :1833. |
| Joins / retry publication / adapters | Caller join :729 and stop joins :902 own no lifecycle/completion/writer lock. Stop starts a retry at :893 under lifecycle but takes no completion lock or writer lock; thread start does not transfer that lock to the child. Stop releases lifecycle before cancel :896 and joins :898-904. Post-join lifecycle cleanup :905 calls bounded adapter :911 and before_unlock :920; container_launch.py:681-709 acquire no completion/writer lock. |

Edges: owner stop-record/network-policy -> lifecycle; completion -> lifecycle
(decision only); completion -> writer -> main flock; writer -> refusal flock;
lifecycle -> lifecycle reentrant; lifecycle -> ownership inode LOCK_NB on recovery.
There is no lifecycle -> completion/writer or forward/upstream -> lifecycle edge.
Retry helper startup adds no reverse lock edge. No joined participant needs a
lock owned by its joiner. Writer/fallback never calls transport/owner policy.
Startup/recovery/adapter filesystem work remains separately bounded as in E1;
arbitrary trusted hooks are not claimed to be interruptible.

## Validation

All runs used COCOLO_SKIP_REAL_PODMAN=1. No run is in flight.

| Run | Result / seconds |
| --- | --- |
| Red transport module, base runtime | 58 tests; 2 custody failures, 4 startup/cleanup errors, 2 sandbox socket errors / 11.846 s. Callback sensitivity test passes, proving false-pass detection. |
| Green transport module, wrapper | 58 tests; 56 pass, 2 sandbox socket errors, zero failures / 11.036 s. |
| Required E1 codex list, wrapper | 220 tests; 200 pass, 2 skip, 17 sandbox socket errors, existing activation K2 custody boot=None failure / 38.429 s slowest lane. metadata_errors=[]. |
| Canonical parallel_tests --module codex:tests.test_golive_proxy_transport | 58 tests; 56 pass, 2 sandbox socket errors / 12.088 s unittest (12.8 s unit wall). metadata_errors=[]; outcomes confirm all four new tests pass. |
| Root test_generate_test_metadata + tests.test_s1_launch_metadata, wrapper | 9 tests OK / 20.962 s slowest lane. metadata_errors=[]. |
| Pinned ruff check .; git diff --check | pass. |

Required E1 list actually run:
`tests.test_golive_proxy_transport tests.test_container_launch tests.test_golive_logins tests.test_run_network tests.test_s15_contract_caps tests.test_lifetime_cap_guard tests.test_golive_activation tests.test_review_verdict_required`.
No module moves, new modules or new IDs; four new checks reuse U21C2-R3.
scripts/test-requirements.json regenerated twice byte-identically, SHA256
c88e8c178f5cb3ae3cbde6118175ce34285e521707f716dc5d637f47938ef2d7.
No existing assertion changed or removed; added failure capture strengthens the
existing callback assertions (see assertions.md).

Red-test file: packages/codex-agents/tests/test_golive_proxy_transport.py.
red-tests.patch preserves the complete test diff before production edits; the
primary's red commit includes that test file and REQUIREMENTS.md/assertions.md.
Green includes login_proxy.py, regenerated catalogue, STATUS and hand-off updates.
Raw evidence retained for owner cleanup: /private/tmp/g4e1d-{red,green,e1,canonical,root}.log;
canonical result artifacts /private/tmp/pt6kqht_b4; wrapper tmp paths are in logs.
No private raw logs are added to the product tree.

## Outgoing hand-offs / acceptance limits

| ID | Source | Exact obligation / proof / receiver / stage |
| --- | --- | --- |
| H-G4E1D-1 (includes E1 H-G4E1-1 and native part of H-G4E1-2) | login_proxy.py:443,733,873; validation above | Run the complete E1 socket/process module list natively and resolve/verify activation K2; native / primary / before G4 sub-gate 4.7 acceptance. |
| H-G4E1D-2 | red-tests.patch, catalogue digest above | Commit red tests/docs then green implementation/catalogue; pin candidate digests as needed and validate committed metadata_errors=[]; review + unit / primary / before acceptance. |

Automatic approval review rejected both the red native rerun and full E1 native
rerun with "approval request failed". Native proof is pending, not claimed green.
Exact primary command (from control checkout):

```
tools/run-tests.sh ~/Code/temp/g4e1d fix/113-e1d codex tests.test_golive_proxy_transport tests.test_container_launch tests.test_golive_logins tests.test_run_network tests.test_s15_contract_caps tests.test_lifetime_cap_guard tests.test_golive_activation tests.test_review_verdict_required
```

Candidate file identities (uncommitted, tested runtime/test bytes):
- login_proxy.py SHA256 cdbe4d6ca34a18c4898cbd98e8e308eb414153d7c28b2732dda5794a2d128ef0.
- test_golive_proxy_transport.py SHA256 3c23845eae85824ccdb8f69bece075d0f75b2a02dbe90938294e983e14f746ca.
