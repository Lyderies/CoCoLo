# E1e STATUS — Fix round 2 (last); native acceptance pending

COCOLO-EXCEPTION via tools/cocolo-builder.sh. Branch fix/113-e1e,
base bf2d726c7. Runner OFF. Fake inputs only. No commit, install, push,
provider call or live service changes. All round 2 changes are uncommitted.
Red-test file: packages/codex-agents/tests/test_golive_proxy_transport.py.
Primary commits red tests/requirements before green implementation/pins/catalogue.

## Scope and disposition

Only findings 1–5 from the latest confirmation are addressed:
reviews/040-g4-e1e-confirm-run-20261218-071303/vresult.json (not-ready;
verifier takes precedence). Requirements 9–12 were written before the red run.
U21C2-R3 remains the registry ID; no new module, row shape, reason code or
spawn site. D1883 and E1d NOT ACCEPTED remain authoritative. Acceptance still
requires the primary's native run and independent confirmation.
Incoming H-G4E1-2 through H-G4E1-5 remain received: required recorder,
completion custody/retry, post-fsync close handling, cleanup budgets, closer
recovery, callback faults and CLI reachability are retained.
H-G4E1-1's native obligation remains with the primary.
Round 1 history and evidence are retained in the supplied base commit's STATUS.

## U21C2-R3 — round 2 evidence

All test names below are TransportTests in tests.test_golive_proxy_transport.

| Finding / requirement | Change and evidence |
| --- | --- |
| 1 HIGH / 9 | Count successful write bytes. Before any successful write, an OSError or zero return creates no uncertain tail and needs no rollback. test_zero_byte_failure_failed_truncate_peer_append_recovers covers exception and zero return with truncate configured to fail, then peer append on the same inode and original-writer recovery. Both subcases red on bf2d726c7: OSError('record file has an uncertain row') at recovered write; both green after implementation. Exactly prefix, peer, recovered remain, with one completion ID. |
| 2 MEDIUM / 10 | fstat is inside the descriptor's cleanup try/finally. test_append_fstat_failure_closes_descriptor red: expected close once, called zero times; green: opened descriptor closed on inspection failure. The red test itself cleans up the leaked descriptor. |
| 3 MEDIUM / 11 | Narrow the former isolation claim; shared admission is retained. test_completion_waiter_occupies_shared_fallback_slot holds the real completion flock, observes the ID-bearing helper entering acquisition, then proves an ID-less fallback expires at admission, emits stderr and writes no row. Releasing the flock lets the first helper persist. This behaviour passes on base and candidate. |
| 4 LOW / 12 | Synchronous stderr and late-main/fallback limits are documented below. |
| 5 / 12 | test_waiting_record_admission_uses_released_main_slot holds both main slots, observes timed admission, proves no return, releases one before expiry and requires a main row without fallback. Burst uses fake successful fsync; all 24 rows, client identities, eight 200s, eight 403s and eight connection-limit rows remain required. Supporting checks pass on base/candidate. |

Existing test_failed_rollback_refuses_later_append_including_new_writer remains
green: partial writes plus failed truncate still poison the tail and refuse both
existing and new writers. test_failed_rollback_proof_or_truncate_recovers_after_peer_change
retains its four complete-write peer append/rotation cases, all green.
test_two_processes_deduplicate_completion_id passes in the final named run.
No existing row, custody, dedup, response-code or timing assertion was weakened.

## Deadline, admission and audit limitations

Main admission and I/O share one deadline; fallback ends by that deadline + .2 s
(default filesystem/admission wait 1.2 s). Main helpers take writer RLock ->
admission mutex -> completion flock for ID-bearing rows -> destination flock.
Fallback has one independent helper and writer mutex, then the same flock order.
All mutex/flock waits are timed; append checks the deadline before starting.
Filesystem syscalls cannot be cancelled: a stalled helper retains locks until
the syscall returns, bounded to two main and one fallback helpers per instance.

ID-less fallback avoids the completion flock but shares the only fallback slot
and fallback writer mutex with ID-bearing fallback. An ID-bearing helper waiting
for the completion flock can therefore send ID-less handlers to stderr. Durable
ID-less fallback is conditional on fallback admission and working filesystem I/O;
it is not isolated from ID-bearing fallback contention.

_stderr uses synchronous print(..., flush=True). A blocked stderr sink can block
the caller beyond the filesystem/admission budget; the 1.2 s value is not an
unconditional end-to-end bound. This round documents that LOW rather than adding
another helper/admission mechanism. Tests use an in-memory stderr sink.

An already-started main syscall can finish after timeout and after a deny fallback.
For ID-less handler attempts, both the late original allow row and deny fallback
can remain; there is no completion-ID dedup for those attempts. The handler still
returns 503 when _record fails and does not open the upstream connection. An allow
row alone is therefore not proof that the CONNECT was served. Completion-ID rows
retain cross-destination serialization and require durable proof to acknowledge.
Retention beyond current/.1 and owner crash recovery remain outside this unit.
Standalone main -> _handle -> _serve -> _record -> write remains reachable with
Runner OFF; recorder helpers acquire no lifecycle mutex.

## Validation at this candidate

All tests used tools/run-tests.sh or the required canonical harness with
COCOLO_SKIP_REAL_PODMAN=1. No test run remains in flight.

| Run | Result / seconds |
| --- | --- |
| Red: transport + lifetime + activation, base runtime | 107 tests / 17.101 s; descriptor close failure and both zero-byte recovery subcases red; known K2 and two socket errors also present. |
| Pre-pin/catalogue full named list | 339 tests / 25.790 s; new regressions green; expected two stale-pin failures and missing-catalogue failure, known K2 and 17 socket errors. |
| Final full named list, RT_VERBOSE=1 | 339 tests / 26.644 s; all four new tests, fake-fsync burst, partial-tail refusal, recovery matrix and process dedup pass. One known K2 failure, 17 socket errors, two skip entries detailed below. |
| Canonical --module codex:tests.test_golive_proxy_transport | 82 tests / 18.066 s unittest, 18.7 s harness; only the two sandbox socket errors; metadata_errors=[]. |
| Root test_generate_test_metadata + tests.test_s1_launch_metadata | 9 tests OK / 18.652 s; metadata_errors=[]. |
| Catalogue regeneration twice | Byte-identical SHA256 c84f3f5da513210b85df292ba6225c5ceb9e33b8be97c004371d7a924f837040. |
| Pinned ruff 0.16.3 check .; git diff --check | Pass. |

Final named module outcomes: transport 82 (two socket errors); container_launch
49 (one Linux-only test skipped); golive_logins 4 OK; run_network 47 (15 socket
errors, plus RealNetworkTests setUpClass skipped for COCOLO_SKIP_REAL_PODMAN=1);
golive_probe 91 OK; s15_contract_caps 26 OK; lifetime_cap_guard 7 OK;
golive_activation 18 (only K2 fails); golive_git_inventory 4 OK;
review_verdict_required 11 OK. Probe checks actually executed; no probe skips.
K2 is test_u1k2_each_control_route_succeeds_with_its_effect_and_starts_nothing,
which sees custody['boot'] is None, also present in the red run.
Transport socket failures are test_native_listener_connect_tls_request_and_stop
(ProxyRefused at listener startup) and
test_native_stop_interrupts_partial_tls_upstream_response (bind EPERM).
All 15 run_network errors occur at local listener bind (EPERM).
Container skip: test_native_trusted_listener_process_tls_and_absence,
'Linux process/socket proof; Mac gateway placement remains live-blocked'.

Exact final invocation from the control checkout (use RT_VERBOSE=1):

```
tools/run-tests.sh ~/Code/temp/g4e1e fix/113-e1e codex tests.test_golive_proxy_transport tests.test_container_launch tests.test_golive_logins tests.test_run_network tests.test_golive_probe tests.test_s15_contract_caps tests.test_lifetime_cap_guard tests.test_golive_activation tests.test_golive_git_inventory tests.test_review_verdict_required
```

Automatic approval review rejected the native red-run retry with
“approval request failed”. No native pass is claimed. The primary must rerun the
complete final command natively with named outcomes, confirm K2 and preserve the
platform skip reasons before acceptance. No further permission request was made.

## Outgoing hand-offs

| ID | Source | Obligation / proof / receiver / stage |
| --- | --- | --- |
| H-G4E1E-1 | egress_proxy.py:321,400,481,544,706; validation above | Full ten-module command above at this candidate, including probe, socket/process concurrency and activation K2; metadata_errors=[] and lint. native / primary / before G4 sub-gate 4.7 acceptance. |
| H-G4E1E-2 | REQUIREMENTS.md, assertions.md, red-test file, catalogue | Commit red tests/requirements before green implementation/pins/catalogue/status; bind identities and obtain independent confirmation of round 2 against D1883 and the latest vresult. unit + review / primary / before acceptance. |

Tested SHA256 identities:
- egress_proxy.py: 41a23f1aefe1184f6bd6005f130511fc99fc42c6d4dccfb67338cdf79677369e.
- test_golive_proxy_transport.py: 887f9db1621fa7358b5c3ae5f446e14fde18da12de9d6adc782f9f6e0e14d63b.
- golive_spawn_inventory.json: bd4ad21a2fbf73a4d618f51fe36ddb192dd3f6ef1c48479b8e67c30bb4c61c2d.
- scripts/test-requirements.json: c84f3f5da513210b85df292ba6225c5ceb9e33b8be97c004371d7a924f837040.

Pre-approved AST pin old -> new is recorded in assertions.md. No other pins change.
Private evidence retained for owner cleanup: /private/tmp/g4e1e-fix2-*.log,
g4e1e-fix2-red-tests.patch; wrapper dirs rt-g4e1e-{72478,73316,74463,74464}
under /private/tmp/claude-501; canonical artifacts /private/tmp/ptbc53ely0.
The red patch preserves the original failing tests; later edits only strengthen
supporting admission checks and use a real held completion flock. Scrubbed red
failure details and named final outcomes needed for hand-off are recorded above.
