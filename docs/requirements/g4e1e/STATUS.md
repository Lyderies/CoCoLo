# E1e status — implementation complete, native acceptance pending

COCOLO-EXCEPTION via tools/cocolo-builder.sh. fix/113-e1e, base 466515721.
Runner OFF. No commit, install, push, service launch or real credential access.
All changes remain uncommitted. Red-test file:
packages/codex-agents/tests/test_golive_proxy_transport.py.
Primary must commit red tests/requirements before green implementation/pins/catalogue.

## Authoritative rejection and retained obligations

D1883: E1d NOT ACCEPTED. Read the control checkout's
reviews/040-g4-e1d-decision-run-20261218-043831/vresult.json,
040-g4-e1d-confirm2-run-20261218-041450/{result,vresult}.json and
040-g4-e1d-confirm2-run-20261218-034719/result.json.
The supplied docs/requirements/g4e1d/STATUS.md lacks the requested NOT ACCEPTED
heading; these verdicts establish that disposition. E1d native 228+9 covers
an unnamed eight-module scope and does not validate E1e or the required list.

H-G4E1-2 through H-G4E1-5 are received here: required recorder, stable completion
custody/retry, post-fsync close-error handling, cleanup-stage deadlines, closer
startup recovery, callback fault capture and CLI reachability are retained.
No login_proxy runtime bytes changed. Existing checks all pass apart from the
baseline sandbox socket restrictions and activation K2 boot=None failure below.
H-G4E1-1's native obligation remains with the primary before acceptance.

## Requirements -> implementation and red-to-green evidence

All tests named here are TransportTests in tests.test_golive_proxy_transport,
registered under existing U21C2-R3. Requirements preceded tests and runtime edits.

| Requirement | Implementation / proof |
| --- | --- |
| 1: no handler stall | egress_proxy.py:657 _record limits handler wait to 1.2 s, with at most two outstanding I/O helpers per shared log. Saturation/timeout emits the exact refusal to stderr. Main and fallback writer mutexes are independent and timed; all flocks poll only within their deadline. write_refusal at :440 waits at most .25 s, with one outstanding fallback helper per instance; stalled I/O retains its locks and does not claim completion persistence. test_stalled_fsync_never_stalls_competing_proxy_handlers: red stalled handlers -> green; 12 allowed/denied handlers plus eight saturated connection-limit refusals finish in <2 s, each client has observable evidence, and no upstream connects. test_direct_refusal_is_bounded_during_stalled_fsync_and_recovers: red unbounded fsync wait -> green timeout/evidence then exactly-one-row recovery. test_fallback_is_independent_of_main_writer_and_all_locks_expire additionally covers main writer mutex saturation, refusal flock, identity flock and subsequent recovery. |
| 2: rollback / rotation | _append at :482 tracks successful ftruncate separately and fsyncs rollback while the destination flock is held. A proved rollback clears its uncertainty immediately. A truncate whose proof fsync failed retains its rolled-back state for later reconciliation. test_rollback_then_peer_append_or_rotation_recovers: both peer-append and rotation variants red uncertain-row errors -> green, one recovered completion ID. |
| 3: cross-process dedup | _persist at :392 holds one .completion.lock flock across lookup in current/rotated main/fallback and destination insertion. The same flock is used by every ID-bearing writer in either destination, independent of Python instance. test_concurrent_instances_deduplicate_across_destinations and test_two_processes_deduplicate_completion_id: red duplicate/error outcomes -> green, main/main and main/fallback cases each leave exactly one row. Actual concurrent threads with separate instances and two forked processes run; no mock replaces flock. |
| 4: busy flock / one fallback | Busy main flock uses the timed poll, then independent fallback. Timeout exceptions identify attempted and successful fallback; EgressProxy no longer writes fallback a second time. TrustedRunOwner.record_attempt at container_launch.py:586 skips an already attempted timeout fallback, retaining custody unless completion_recorded is true. test_busy_completion_flock_has_one_bounded_fallback: red BlockingIOError -> green bounded TimeoutError with persisted completion flag and one row. test_idless_proxy_timeout_does_not_repeat_internal_fallback: red two rows -> green one row. |

The first six tests were shown red against base runtime before implementation.
The direct fallback fsync test was added and shown red before adding its bounded
helper. The eighth test strengthens saturation/recovery coverage. No existing
test assertions changed. Pre-approved pins are listed old -> new in assertions.md:
container_launch and egress_proxy plus the inherited stale login_proxy digest
(module and three unchanged spawn expressions). No process-spawn sites changed.
Eight catalogue links added; regenerated twice byte-identical, SHA256 below.

## Lock order and production reachability

Main: writer RLock -> admission mutex -> identity flock (ID-bearing rows only)
-> destination flock. Fallback: bounded helper slot -> fallback writer RLock
-> identity flock -> fallback destination flock. Neither fallback admission nor
fallback lookup takes the main writer mutex. An unresolved same-ID write on the
other destination may require its flock, also deadline-bounded. All ID-bearing
writers own the identity flock first, preventing opposite destination lock cycles.
ID-less writers own one destination only. Proven main rollback needs no fallback
mutex or flock. Uncertainty entries are accessed while their destination is held;
shared same-ID access is serialized by the identity flock.

Handler admission is nonblocking. Helpers release slots in finally; filesystem
calls themselves cannot be cancelled. A stalled helper stays bounded in number
and keeps its locks until I/O returns. Handlers and direct write_refusal callers
stop waiting within their budget and emit evidence. stderr availability is the
observable emergency channel, not a durability/completion acknowledgement.
Transport lifecycle/completion/cleanup lock order remains as in E1d STATUS;
no lifecycle mutex is acquired by recorder helpers, and stop retains custody
until the stable completion ID has successful persistence acknowledgement.

EgressProxy.main constructs and serves without a runner gate. _handle -> _serve
-> _record -> RecordLog.write -> _persist -> _append remains reachable from the
standalone CLI; run_network embeds/launches this source. Runner OFF does not
remove this path. Poisoned tails still refuse before rotation/append. No real
proxy, provider or service was started. Completion uncertainty/retry obligations
remain in process memory; owner crash recovery and retention beyond the current
and one rotated file are not established by this unit.

## Validation — final candidate

All runs use the wrapper or the required canonical metadata harness, fake data
and COCOLO_SKIP_REAL_PODMAN=1. No run remains in flight.

| Run | Result / seconds |
| --- | --- |
| Initial red: transport + lifetime + activation | 97 tests / 14.206 s; each of requirements 1–4 fails, plus baseline activation K2 and two sandbox socket errors. |
| Direct fallback red, before bounded fallback helper | 98 tests / 14.625 s; direct fallback fsync stalls, plus mixed-process budget edge and baseline failures. |
| Final required E1 list + review catalogue + spawn inventory | 331 tests / 26.098 s slowest lane; 311 pass, two skip, baseline activation K2 boot=None failure and 17 sandbox socket errors. All eight new checks and corrected pins pass; metadata_errors=[]. |
| Canonical parallel_tests --module codex:tests.test_golive_proxy_transport | 74 tests / 14.126 s unittest (14.8 s harness); 72 pass, only two sandbox socket errors, zero failures; metadata_errors=[]. |
| Root test_generate_test_metadata + tests.test_s1_launch_metadata | 9 tests OK / 19.322 s; metadata_errors=[]. |
| Count-limit audit: codex tests.test_s14g_hold_queries + lifetime + activation | 36 tests / 8.906 s; only baseline activation K2 fails. |
| Count-limit audit: root test_test_framework + test_s33d_terminal_release + test_generate_test_metadata | 72 tests OK / 11.162 s. |
| Pinned ruff check .; git diff --check | pass. |

Final affected modules:
 tests.test_golive_proxy_transport tests.test_container_launch
 tests.test_golive_logins tests.test_run_network tests.test_golive_probe
 tests.test_s15_contract_caps tests.test_lifetime_cap_guard
 tests.test_golive_activation tests.test_review_verdict_required
 tests.test_golive_git_inventory.
Record consumers/enumerators were searched; probe covers the additional record
path reference. Refusals preserve original_reason as an additional JSON field;
no reason code, op set, database schema, requirement ID or test module changed.

## Outgoing hand-offs

| ID | Source | Exact obligation / proof / receiver / stage |
| --- | --- | --- |
| H-G4E1E-1 | egress_proxy.py:321,440,657; validation above | Primary runs the full named E1 socket/process list below natively at this candidate, confirms K2, all new concurrency/stall tests, pins and metadata_errors=[]. native / primary / before G4 sub-gate 4.7 acceptance. |
| H-G4E1E-2 | REQUIREMENTS.md, assertions.md, red-test file, catalogue | Primary commits red tests/requirements before green implementation/pins/catalogue/status, binds candidate identities, and obtains independent confirmation against D1883. unit + review / primary / before acceptance. |

Automatic approval review rejected the native rerun with “approval request failed”.
No native success is claimed. Exact primary command from the control checkout:

```
tools/run-tests.sh ~/Code/temp/g4e1e fix/113-e1e codex tests.test_golive_proxy_transport tests.test_container_launch tests.test_golive_logins tests.test_run_network tests.test_golive_probe tests.test_s15_contract_caps tests.test_lifetime_cap_guard tests.test_golive_activation tests.test_review_verdict_required tests.test_golive_git_inventory
```

Private evidence retained for owner cleanup: /private/tmp/g4e1e-red.log,
g4e1e-refusal-red.log, g4e1e-red-tests.patch, g4e1e-green1.log,
g4e1e-full1.log, g4e1e-pins-red.log, g4e1e-final{,2}.log,
g4e1e-root-final.log, g4e1e-canonical-final.log,
g4e1e-audit-{codex,root}.log and g4e1e-lint.log under /private/tmp.
Canonical artifact directory: /private/tmp/pt3l81l_ok.
Wrapper TMPDIR identities are retained in those private logs; no raw logs copied.

Final tested runtime/test identities (SHA256):
- egress_proxy.py: 7a05e1535b358ff63e0235e60a8363ca0d6dc976546cd8e00bf9c00eadaadd1b.
- container_launch.py: 97e3536c5c4f31aadf920cb078134445994f5896622c771faf31c4f4ea59a84d.
- test_golive_proxy_transport.py: 904b1931ba72955009a98383746fea1923e2196e2e061c124aa6af42d4bc958e.
- golive_spawn_inventory.json: 1a041d3142b131c180697c58163050d8b54a998621ca5cfcaa8a553ab1f3c2e9.
- scripts/test-requirements.json: fc15158b2a9818d33f0309416cd78b4c3b5ad6e515de6dead970da1a1b0660b4.
