# E1e STATUS — Fix round 1; native acceptance pending

COCOLO-EXCEPTION via tools/cocolo-builder.sh. Branch fix/113-e1e,
base 643f4ab81. Runner OFF. Fake inputs only; no commit, install, push,
provider call or live service changes. All changes are uncommitted.
Red-test file: packages/codex-agents/tests/test_golive_proxy_transport.py.
Primary commits red tests/requirements before green implementation/pins/catalogue.

## Scope and disposition

Fix round 1 of 2 addresses only findings 1–4 in
reviews/040-g4-e1e-review-run-20261218-054202/result.json (worker not-ready;
verifier incomplete). D1883 and E1d NOT ACCEPTED remain authoritative.
This candidate is not accepted until the primary's native run and independent
confirmation. Incoming H-G4E1-2 through H-G4E1-5 remain received: required
recorder, stable completion custody/retry, post-fsync close handling, cleanup
budgets, closer recovery, callback faults and CLI reachability are retained.
H-G4E1-1's native obligation remains with the primary.

## U21C2-R3 — requested corrections and red -> green evidence

All named checks below are TransportTests in tests.test_golive_proxy_transport.
Requirements 5–8 were written before tests, then the tests were shown red on
643f4ab81 before runtime implementation. Four catalogue links reuse U21C2-R3;
no new module or requirement ID, stored row shape, reason code or spawn site.

| Review finding / requirement | Change and evidence |
| --- | --- |
| 1 HIGH / 5 | RecordLog.write now waits for either of two helper slots within the shared one-second main deadline. Every saturation/timeout attempts independent fallback before stderr, with an absolute fallback deadline .2 s later. EgressProxy._record calls this bounded writer directly. test_ordinary_handler_burst_records_every_attempt: red only 2/24 durable rows -> green all 24 durable, eight allowed CONNECTs get 200, eight policy denials get 403, eight connection-limit denials are recorded. test_saturated_record_helpers_attempt_independent_fallback: red no row -> green one durable .refused row while both main slots are held. |
| 2 MEDIUM / 6 | Uncertainty includes the destination device/inode. Under its flock, reconciliation clears stale state after a peer moves away that inode; completion lookup still fsyncs any retained row in the rotated file before acknowledging it. test_failed_rollback_proof_or_truncate_recovers_after_peer_change covers failed rollback proof and failed truncate, each with peer append and rotation: red failed-truncate/rotation permanently refuses -> green all four cases clear uncertainty and retain exactly one completion ID. Existing poisoned-tail and double-fault custody checks pass. |
| 3 MEDIUM / 7 | All RecordLog.write callers, including TrustedRunOwner.record_attempt and login_proxy pending-policy recording, use the same bounded helper path. test_stalled_direct_write_is_bounded_and_handlers_remain_bounded reaches production owner.record_attempt: red direct caller still blocked at four seconds -> green TimeoutError, audit_required, and handler durable fallback before direct fsync is released; retry leaves one completion row. |
| 4 LOW / 8 | Timing assertions allow scheduler slack (full old -> new list in assertions.md). Thread/process dedup delays drop .1 -> .02 s. test_two_processes_deduplicate_completion_id polls WNOHANG with a shared five-second deadline, then kills/reaps only the exact overdue child; successful statuses must still be [0, 0]. Existing main/main and main/fallback dedup cases pass. |

The first red run proved the three primary regressions. A second base-runtime
run also proved saturated-slot fallback red after strengthening the direct test
to use the production owner. Its adapted stalled-helper injection also fails on
the old runtime because that runtime executes direct fsync on the caller thread.
No existing custody, row-count, dedup or response-code expectation was removed.
Pre-approved pin: egress_proxy AST ffee27456ceebf72524e4a851cf722dbaaa82200102d91c0e4d8ab19db62aba2
-> 1cc9c16cfbbed3867f3084ae6e43fc1bb8423d952ed5809f27dbc482adf55e69.
Container-launch and login-proxy runtime bytes/pins are unchanged in this round.

## Deadline, locks and limits

Admission and main I/O share one deadline; fallback ends by that deadline + .2 s
(default overall wait 1.2 s). Main helpers hold writer RLock -> admission mutex
-> completion flock for ID-bearing rows -> destination flock. Fallback has one
independent helper and writer mutex, then the same completion/destination lock
order. Every mutex/flock wait is timed. A deadline check precedes append.
Filesystem syscalls cannot be cancelled: a stalled helper retains its locks
until the syscall returns, bounded to two main and one fallback helpers per log.
An ID-bearing stalled write retains the completion flock to prevent duplicate
insertion; another completion can therefore time out to stderr, while ID-less
handler fallback remains independent and durable when its filesystem works.
Timeouts never acknowledge completion without durable proof. A syscall already
in flight may complete after its caller times out. Retention beyond current/.1
and owner crash recovery remain outside this unit, as before.
Standalone main -> _handle -> _serve -> _record -> write remains reachable with
Runner OFF. No lifecycle mutex is acquired by recorder helpers.

## Validation at this candidate

All tests used tools/run-tests.sh or the required canonical harness, with
COCOLO_SKIP_REAL_PODMAN=1. No run remains in flight.

| Run | Result / seconds |
| --- | --- |
| Initial red: transport + lifetime + activation | 102 tests / 18.957 s; all three new regressions red, plus known K2 and two sandbox socket errors. |
| Strengthened red: same modules plus fourth new test | 103 tests / 18.332 s; all four new checks red on base (plus adapted helper hook mismatch and known baseline restrictions). |
| Pre-pin/catalogue affected run | 335 tests / 25.576 s; four new checks pass; expected two stale-pin failures and one missing-catalogue failure, known K2 and 17 socket errors. |
| Final required affected modules (all ten below) | 335 tests / 27.275 s; 315 pass, two skip, known K2 boot=None failure and 17 sandbox socket errors. All new checks, pins and review catalogue validation pass. |
| Canonical --module codex:tests.test_golive_proxy_transport | 78 tests / 18.546 s unittest, 19.2 s harness; 76 pass, only two sandbox socket errors; metadata_errors=[]. |
| Root test_generate_test_metadata + tests.test_s1_launch_metadata | 9 tests OK / 19.138 s. |
| Catalogue regeneration twice | byte-identical, SHA256 e7d0d4030a8cd2fc79cce52e297a4ea65bb6867afde594d8ead07d3e8ddba012. |
| Pinned ruff 0.16.3 check .; git diff --check | pass. |

Exact final affected invocation from the control checkout (includes probe):

```
tools/run-tests.sh ~/Code/temp/g4e1e fix/113-e1e codex tests.test_golive_proxy_transport tests.test_container_launch tests.test_golive_logins tests.test_run_network tests.test_golive_probe tests.test_s15_contract_caps tests.test_lifetime_cap_guard tests.test_golive_activation tests.test_golive_git_inventory tests.test_review_verdict_required
```

The native retry of that command was rejected by automatic approval review:
“approval request failed”. No native pass is claimed. The primary must rerun
this complete list natively, preferably RT_VERBOSE=1 to retain test identities,
confirm activation K2, and attach native results to the confirmation packet.

## Outgoing hand-offs

| ID | Source | Obligation / proof / receiver / stage |
| --- | --- | --- |
| H-G4E1E-1 | egress_proxy.py:321,400,481,700; validation above | Full ten-module command above at this candidate, including probe, socket/process concurrency and activation K2; metadata_errors=[] and lint. native / primary / before G4 sub-gate 4.7 acceptance. |
| H-G4E1E-2 | REQUIREMENTS.md, assertions.md, red-test file, catalogue | Commit red tests/requirements before green implementation/pins/catalogue/status; bind identities and obtain independent confirmation of fixes 1–4 against D1883. unit + review / primary / before acceptance. |

Tested SHA256 identities:
- egress_proxy.py: cf3ced5deefdb1fbf5e9a4ccfa5e486f3e44415ad7f5504240df20427e7219ee.
- test_golive_proxy_transport.py: d771ea4f96f2b00654333334b1c2d00cf40bae1f40a108fe015766420e99e45a.
- golive_spawn_inventory.json: 68ba924979746639923cc52db480a1b14d9f851be41891c476f9a149dcaf6f58.
- scripts/test-requirements.json: e7d0d4030a8cd2fc79cce52e297a4ea65bb6867afde594d8ead07d3e8ddba012.

Private evidence retained for owner cleanup: /private/tmp/g4e1e-fix1-*.log,
g4e1e-fix1-red-tests{,-final}.patch, g4e1e-fix1-candidate.py;
canonical artifacts /private/tmp/pt4cibeuw1. Raw logs remain private; the scrubbed
results and failure explanations needed for hand-off are recorded above.
