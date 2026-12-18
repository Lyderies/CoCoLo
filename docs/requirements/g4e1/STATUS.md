# G4 E1 status — fix round 2 of 2 (last), 2026-12-17

COCOLO-EXCEPTION via tools/cocolo-builder.sh; branch `fix/113-e1`, HEAD
`3154d3f70c4af293aa2ab8d11d5b105ef3fd99bd`. Runner stays OFF.
The primary committed round 1 red as `b9474813a`, green as `3154d3f70`.
The confirmation packet's native-tests.txt reports 523 codex + 12 root checks OK
at that green revision, metadata_errors=[]. Those results do not validate round 2.
The authoritative confirmation vresult.json is not-ready; this round addresses
only its caller-completion ordering, deadline, deterministic-test and status gaps.
Round 2 remains uncommitted as instructed; no git commit was attempted.
Only login_proxy.py changes at runtime in this round. No services or installs.

## Round 2 behavior and tests

The caller never acquires completion_mutex or invokes a recorder. A persistence
helper is published and started with the operation under the lifecycle mutex,
before either caller timeout or stop can observe it. Worker cleanup signals it
regardless of recording success. Unsuccessful caller-finally also closes send
admission, including exceptional waits that bypass the timeout cancellation. Caller normal and finally paths signal the same
helper and join only for the remaining caller deadline; expiry returns the plain
public refusal. Worker/helper serialize writes and retain the existing durable
fallback semantics. cleanup_complete and stop include the helper, so an expired
caller cannot allow a replacement forward or release custody during persistence.
Prepublication of the helper also prevents stop from missing a late-created retry.

All names below are TransportTests in tests.test_golive_proxy_transport. The final
four new tests were run against all three original runtime files from 3f602f4d8,
then against 3154d3f70, before restoring the round-2 implementation. No sleeps are
used in these schedules. Every event wait in the module now has a timeout whose
unexpected expiry fails the test; new lock acquisition is also timed/asserted.

| New test | Red on 3f602f4d8? | On 3154d3f70 | Round 2 evidence |
| --- | --- | --- | --- |
| test_caller_final_completion_before_sent_prevents_late_admission | Yes: exception subcase lacks cancellation; timeout subcase passes | red: exception exit then late worker recorder failure loses completion; timeout subcase passes | verify paused; force timeout or wait exception; caller exits its finally with sent=False; only then release verify; new finally cancellation prevents late send and its failing recorder |
| test_stalled_worker_recorder_forced_timeout_respects_caller_deadline | Yes: caller exceeds deadline | caller exceeds deadline | forces done.wait=False with successful=True while worker owns completion_mutex inside recorder; caller refuses within join budget, stop retains custody, release yields exactly one row |
| test_stalled_caller_recorder_retains_custody_after_worker_exits | Yes: no retry reaches recorder after initial worker failure | caller runs stalled retry beyond deadline | worker's first recorder fails, helper's second recorder stalls; caller refuses, worker exits, cleanup stays incomplete, stop refuses release, eventual exactly-one persistence |
| test_completion_mutex_all_caller_contexts_are_bounded | No: passes; original had no completion_mutex, so fixture supplies it | red in normal, timeout and exception subcases | externally held completion_mutex cannot delay any caller/cleanup context; release permits worker/helper to retain exactly one row |

H1 was reachable through exceptional caller exit on 3154d3f70: the final caller
complete observed sent=False, then the released worker admitted a send and its
recorder failed, leaving completion_recorded=False with no participant to retry.
The deterministic exception subcase fails with exactly that lost-completion
assertion on 3154d3f70. The timeout subcase already prevented admission via cancel.
The fix closes admission on EVERY unsuccessful caller-finally at
login_proxy.py:804-806 before the final helper request at :807. Send admission,
cancellation check and sent publication share lifecycle at :757-760. If final
completion sees sent=False, a later worker check (:758; check :419-421) sees the
already-set cancellation and cannot send. If admission wins first, complete's
lifecycle check at :689-690 sees sent=True and the prepublished helper retains the
retry even after the caller deadline. Worker cleanup invokes finish at :464-470
and wakes that retry even after recorder failure. No timeout-only reachability
claim is used to dismiss the formerly reachable exception path.

Assertions changed: blocked_completion(stop=False) previously expected a 200 after
logging crossed the deadline; it now expects public refusal, while asserting the
provider was judged successful and exactly one allow row remains. This is required
by final brief item 2. blocked_send_outcome waits boundedly for helper persistence
before its unchanged exactly-one error-row assertion. See assertions.md for the
old -> new mapping. No evidence-count assertion was removed or weakened.

Red-test file: packages/codex-agents/tests/test_golive_proxy_transport.py.
fix2-red.patch contains that diff plus REQUIREMENTS.md and assertions.md, relative
to 3154d3f70, for the primary's tests-first red commit. Four methods reuse existing
requirement IDs; catalogue regeneration adds five links, no module moves/renames.

## Round 1 evidence retained

The original round-1 tests and requirements remain. Their historical red on
3f602f4d8 -> green at 3154d3f70 mapping is:

| Finding | TransportTests test | Original behavior -> correction |
| --- | --- | --- |
| H1 / UAB3 | test_completion_recorder_raises_once_other_participant_retains_one_row | lost row -> retry exactly once |
| H1 / UAB3 | test_completion_evaluation_raises_still_retains_error_row | worker exception -> error row/public refusal |
| H1 / UAB1 | test_failed_main_and_fallback_leave_completion_retryable | lost row -> retry; audit_required retained |
| H1 / UAB1 | test_recordlog_timeout_completion_fallback_retained_exactly_once | duplicate fallback -> one row |
| H1 / UAB1 | test_durable_completion_fallback_is_not_duplicated | passes both revisions; preservation guard, never claimed red |
| H2 / UAB3 / D1854 | test_blocked_recorder_does_not_block_retirement_deadline | recorder blocked stop -> bounded stop/custody |
| M1 / UAB5 | test_failed_rollback_refuses_later_append_including_new_writer | corrupt next row -> poisoned tail refuses before rotation |
| M2 / UAB3 | test_timely_success_survives_logging_across_deadline | original clock/log evaluation defect; round-2 caller-expiry expectation supersedes round-1 public 200 |
| M3 / UAB3 | test_deadline_cancel_after_send_still_records_completion; test_stop_keeps_completion_before_forward_caller_resumes | explicit event ordering, worker remains pending, exactly one row, background exceptions asserted |
| M4 / D1854 | test_retirement_before_send_admission_prevents_send | existing admission-race guard; previously admitted physical sends may finish after retirement |

## Full lock-order graph for completion, cancellation and retirement

Paths in this section are relative to
packages/codex-agents/native-package/.codex/orchestration/codex_agents/.
Every explicit acquisition of the involved transport/upstream/writer locks is
listed below; thread start never transfers the parent's held mutex to its child.

| Lock / edges | Acquisition sites and release/ordering evidence |
| --- | --- |
| Lifecycle RLock (constructed login_proxy.py:494) | login_proxy.py:387 retirement; :584 start admission; :614 startup publication; :623 start-finally; :666 CONNECT; :676 TLS context; :689 completion decision; :731 forward admission/helper publication; :757 send admission/sent publication; :782 timeout decision; :790 response decision; :822 accept client; :833 accept-finally; :843 serving; :857 stop retirement; :862 stop snapshot; :880 post-join cleanup; :900 recovery |
| Lifecycle -> lifecycle (reentrant) | stop at login_proxy.py:857 calls retirement.set at :858, whose acquisition is :387; serving at :843 calls server_context, nested acquisition :676; RLock deliberately allows both |
| Completion -> lifecycle | complete takes completion_mutex at login_proxy.py:688, then lifecycle at :689; lifecycle released at :701 before recorder at :704; only worker finish (:467) and helper (:715) call complete |
| Completion -> writer -> main flock | recorder :704 calls container_launch.py:593; egress_proxy.py:295 timed writer acquire -> :307 nonblocking main-flock polling -> :311 append. Rollback :381-385 is inside both. Main flock released :313 before timeout fallback :316 |
| Writer -> refusal flock | egress_proxy.py:338 takes refusal flock, reached while writer may remain held from :295 on timeout; no main flock held. Writer released :324. container_launch.py:599 fallback runs after RecordLog.write unwinds and also uses :338; successful fallback marked :603 |
| Writer registry (separate) | egress_proxy.py:272 takes _writers_lock for shared-writer lookup/construction only; it never nests writer or flock acquisitions and is not called by record_attempt |
| Forward attachment mutex | login_proxy.py:426 attach and :434 cancel snapshot; released before upstream.close (:429/:437/:439), current.check, or any lifecycle/completion acquisition |
| VerifiedUpstream mutex (constructed login_proxy.py:256) | login_proxy.py:274 TCP ownership; :287 TLS ownership transfer; :300 connection creation; :315 verified publication; :325 send snapshot; :336 payload check; :346 close setup; :367 closer publication. Blocking network I/O and closer.join (:377) run outside it; none of these scopes acquires lifecycle/completion/writer |
| Ownership inode flock | login_proxy.py:526 LOCK_NB in _lock. Startup acquires outside lifecycle; recovery calls it under lifecycle :900. This is a long-held ownership lease, never a blocking mutex wait; _lock rejects an already-held descriptor at :512-513, and competing leases refuse immediately |
| Owner -> lifecycle | container_launch.py:717 release; :1686 custody network release; :1851/:1883 attempt; :1908 cleanup; :1954 refused-launch stop all call retirement.set -> login_proxy.py:387. Owner network lock acquisition :1681 precedes :1686; network_policy's reentrant NETWORK_LOCK :316 then policy flock :344 (call :1691) precede owner.release/transport.stop. Stop record lock acquisitions :1801/:1833 precede retirement; registry snapshot :1828 is released before :1833 |
| Joins, cleanup and adapter work | login_proxy.py:717-726 caller joins helper with remaining deadline and NO lifecycle/completion lock; :857/:862 stop releases lifecycle before cancel :872 and joins :874-879, including the prepublished helper. :880 lifecycle cleanup invokes bounded adapter stop :884 and before_unlock :893 after joins; container_launch.py:681-706 adapter stop and :709 before_unlock do not acquire completion/writer locks |

Graph edges: owner stop-record/network-policy -> lifecycle; completion ->
lifecycle (decision only); completion -> writer -> main flock; writer -> refusal
flock; lifecycle -> lifecycle reentrant; lifecycle -> ownership inode LOCK_NB on
recovery. There is NO lifecycle -> completion/writer or forward/upstream mutex ->
lifecycle edge. Caller and stop joins own none of the locks needed by their joined
participants. Writer/fallback code does not call transport/owner policy. Thus no
reverse edge forms an ABBA cycle on these paths. Filesystem and adapter operations
under startup/recovery/post-join cleanup remain the existing separately bounded
work; no claim is made that arbitrary trusted adapters are interruptible.

## Validation and remaining native hand-off

All builder runs used COCOLO_SKIP_REAL_PODMAN=1. No run is in flight.

| Final tests | Result / seconds |
| --- | --- |
| Final test file on 3f602f4d8 original three runtime files | 54 checks, 15 failure reports (including background exception), 2 socket errors and one round-2 preservation assertion accessing the absent successful field / 10.587 s; new-test red/pass distinctions above |
| Final test file on 3154d3f70 | 54 checks, 7 failure reports, 2 socket errors / 11.809 s |
| Round-2 full E1 module list below, via tools/run-tests.sh | 216 checks, 196 pass, 2 skip, 17 socket errors, existing activation K2 custody boot=None failure / 33.239 s; metadata_errors=[] |
| Root test_generate_test_metadata + tests.test_s1_launch_metadata via wrapper | 9 checks OK / 19.502 s; metadata_errors=[] |
| Canonical parallel_tests --module codex:tests.test_golive_proxy_transport | 54 checks, 52 pass, 2 sandbox socket errors / 9.438 s; metadata_errors=[] |
| Pinned ruff check .; git diff --check | pass |

Required E1 codex module list (prefix each with tests.):
test_golive_proxy_transport, test_container_launch, test_golive_logins,
test_run_network, test_s15_contract_caps, test_lifetime_cap_guard,
test_golive_activation, test_review_verdict_required.
Command: tools/run-tests.sh ~/Code/temp/g4e1 fix/113-e1 codex <list>.
The full list was executed above, not merely proposed. A native rerun was requested
after the socket errors; automatic approval review rejected it with
“approval request failed”. Round-2 native acceptance is therefore still required.
This supersedes the stale round-1 uncommitted/native-pending statements.

scripts/test-requirements.json regenerated twice byte-identically; SHA256
c9a5a90528eb2066efbed97ed2c9f1e70cae3369440c1065985c3f62e5dbbae1.
Round-2 tested file identities (uncommitted on HEAD above):
login_proxy.py SHA256 acc37bd91577e67a421774a2c75dca2144897e988302ef912b88a9a7ab2fb91f.
test_golive_proxy_transport.py SHA256 e1bef4782f446f4cf7c86d53110b45deef264c931df97040768ca7a07d86661f.

Raw evidence for owner cleanup: /private/tmp/g4e1-fix2-final-original.log,
g4e1-fix2-final-red.log, g4e1-fix2-affected.log, g4e1-fix2-root.log,
g4e1-fix2-canonical.log; canonical artifacts /private/tmp/pt7p569ei7. Earlier
fix2-* logs and runtime snapshots remain private in /private/tmp. Original
red-tests.patch, catalogue.patch and fix1-red.patch were present on arrival and
left untouched. No raw private test log is added to this product branch.

## Outgoing hand-offs

| ID | Source | Obligation | Proof / receiver / stage |
| --- | --- | --- | --- |
| H-G4E1-1 | login_proxy.py:685-726,854-897; validation above | Re-run complete E1 list natively on round-2 candidate, including socket/process tests and activation K2; round-1 523+12 native success is historical only. | native / primary / before G4 sub-gate 4.7 acceptance |
| H-G4E1-2 | scripts/test-requirements.json; validation above | Canonical registration verified; re-pin affected runtime digests where required and validate committed candidate catalogue. | unit + review / primary / before E1 acceptance |
| H-G4E1-3 | fix2-red.patch; red-test file above | Round-1 red/green commits already exist; commit round-2 tests/requirements/assertions first (red), then runtime/catalogue/STATUS (green). Builder must not commit. | review / primary / before E1 acceptance |

## Accepted dark by independent decision (D1876, reviews/040-g4-e1-decision-run-20261218-001732: Claude and Codex decision A)
E1 enters batch 0.8.113 dark. Outgoing hand-offs, ACTIVATION BLOCKERS for G4 sub-gate 4.7, receiver unit E1d (failing tests first):
- H-G4E1-2 (HIGH, pre-existing evidence-loss gap): worker AND helper persistence both fail -> completion_recorded stays false, cleanup_complete
  checks liveness not persistence, forward/stop can release custody (login_proxy.py ~705-709, 442-446, 735-736, 874-895). Proof: unit + native.
- H-G4E1-3 (MED, new in E1): helper construction/start failure lets caller-finally touch None or join an unstarted thread (~773-777, 723-724);
  stop joins an unstarted worker (~778, 874-877, pre-existing). Proof: unit.
- H-G4E1-4 (MED): assertions inside mocked callbacks can be swallowed by production handlers; capture callback failures and assert in the
  test thread. Proof: unit.
- H-G4E1-5 (verification): show the EgressProxy CLI RecordLog path (poisoned tail -> 503, intended UAB5 fail-closed) is unreachable or
  acceptable while the runner is off. Proof: review.
- H-G4E1-1 (native) stays as listed above.

### E1d disposition of the D1876 hand-offs — Fix round 1 (2026-12-18)

Original E1d red/green commits are ff2268953 / 6d26f11b0. The confirmation
packet reports 220 codex + 9 root checks OK with metadata_errors=[] at 6d26f11b0;
old statements that those baseline bytes were uncommitted/native-pending are
superseded. The authoritative review vresult.json in
reviews/040-g4-e1d-review-run-20261218-012121 is not-ready: H-G4E1-2 still needed
missing-recorder, exactly-once close-error and retry-deadline corrections, plus
deterministic retry proof and current status. H-G4E1-3/-4 remain unit-closed;
H-G4E1-5 has confirmed CLI fail-closed source evidence.

[../g4e1d/STATUS.md](../g4e1d/STATUS.md) records Fix round 1 red -> green proof
for those gaps, retry-start-failure preservation, and explicit retry termination.
This round is uncommitted as required. Final required wrapper run: 225 tests,
205 pass, 2 skip, 17 sandbox socket errors and existing activation K2 failure;
metadata_errors=[]. Root metadata checks: 9 OK. Native rerun automatic approval
was rejected with “approval request failed”; the previous native pass does not
validate the changed bytes. Runner stays OFF. H-G4E1D-1 now requires native proof
on Fix round 1; H-G4E1D-2 requires this round's red/green commits, committed
catalogue validation and confirmation review. Receiver for both is the primary,
before G4 sub-gate 4.7 acceptance. See E1d for the exact command and lock graph;
the historical E1 graph/validation above describe only their original revision.
