# E4a fix round 1 — review findings unit-proven; integration acceptance pending

COCOLO-EXCEPTION via tools/cocolo-builder.sh. Worktree g4e4a, branch fix/114-e4a, base a1696183f.
Runner OFF; containers OFF; FAKES ONLY; every test run used COCOLO_SKIP_REAL_PODMAN=1.
No commit attempted. All changes remain uncommitted. Red-test file: packages/codex-agents/tests/test_g4_e4a_proxy.py.
Requirements were extended before the red tests, then implementation changed. No raw logs/evidence were written into the repository; wrapper-managed temporary output remains for owner cleanup. No run remains in flight.

## Incoming IDs and disposition

UAB6 maps to G4E4A-1..9. D1849 authorizes decided pins/assertions, D1891 supplies the accepted E1e base, and D1902 authorizes the earlier two existing-fixture edits. Incoming review 040-g4-e4a-review-run-20261218-161435 supplies this round's two HIGH findings, MEDIUM acknowledgment finding and deterministic-test corrections; all four are unit-proven below.
H-G4E4A-2 test half remains applied; its production caller half stays with E4a2 after F5. H-G4E4A-3 remains unit-proven by the unchanged byte/rotation assertions. H-G4E1E-1/-2 remain open with E1f/primary; this round changes no E1f-owned tests. UAB1/UAB3/UAB5 protections remain; UAB2 belongs to E3, UAB4 and journal UAB6 to E4b, UAB7 to E5, H-U17A to F9. No live activation is authorized.
not in E4a files: E4b (_attempt/retry_at, cleanup callbacks, journal stopped errors and launcher _network_lock).

## Review findings: red -> green

| Item / requirement | Evidence |
| --- | --- |
| 1 HIGH / G4E4A-3 | test_main_timeout_refusal_overflow_is_bounded_and_durable: both an initially fitting 850-byte reason and a 2048-byte reason escaped RecordLimitError on base -> both now leave exactly one named record_limit_invalid denial, audit_required and a <=1024-byte refusal file. The actual main lock is held through fallback. test_timeout_refusal_maximum_escaped_summary_fits additionally proves the largest escaped routing summaries plus an exactly retained 256-byte encoded completion ID fit. No ValueError is swallowed as a substitute for persistence. |
| 2 HIGH / G4E4A-5 | test_equal_clocks_and_restart_keep_strict_cross_destination_order: equal clock returned [1,3,0,2] and decreasing clock returned [2,3,0,1] -> both return [0,1,2,3] with four unique strictly ordered reservations, using a new writer instance on every row. test_retained_rows_recover_stale_or_missing_counter_after_restart proves clock-only migration and crash recovery from rows even when a counter rename was lost. Existing cross-destination rotations and exact-byte fixture remain green. The previous STATUS ordering limitation is CLOSED by these implementation/tests; no reboot exception weakens G4E4A-5. |
| 3 MEDIUM / G4E4A-6 | test_forward_acknowledges_only_durable_initial_record: initial recorder failure and missing recorder falsely acknowledged recorded=True on base -> neither acknowledges; an exception explicitly marked as durably recorded still acknowledges. Existing listener malformed-frame and once-only refusal RPC tests remain green. |
| 4 tests / G4E4A-2/-9 | Helper exclusion now observes the actual helper join boundary while helper exit is held. Competitor exclusion observes a failed nonblocking acquire on the actual held outer lock. Both fail under explicit restored old-behavior mutations (empty join/blocked lists), then pass after restoring production code. No timing-based negative waits remain. The unused listdir mock is removed; exact repeated/filter/absent-run and both-rotation assertions remain. |

All G4E4A-1..9 protections remain exercised by the 29-test E4a module; prior evidence for peer-before-read, per-forward credentials, absolute shared ownership, structured identity, outer lock order and malformed rows is retained. assertions.md lists every incoming ID and every old -> new assertion/pin change.

## Implementation

Refusal size is measured after adding its audit envelope, reserving space for the maximum sequence width. Oversized envelopes are reduced to bounded named summaries before helper persistence. Completion identities are preserved exactly when their encoded value fits 256 bytes and otherwise omitted; identity strings are never truncated. write() marks refusal_recorded only after write_refusal succeeds, and takes its completion result from the persisted summary.

A shared flock serializes reservation of a strictly increasing integer across both destinations and all writer instances. The counter is published by atomic replace, with one fixed 33-byte counter, an empty lock file, and at most one 33-byte pending file during reservation/failure. Retained rows recover the high-water mark on every reservation, covering migration and a lost counter rename. Counter format/ownership violations fail closed. Row I/O and all fsync calls run outside the reservation flock, preserving independent fallback during a stalled main sync. Successful persistence requires row fsync; counter/directory metadata sync is best effort after the durable row, and a metadata error cannot invalidate it or trigger duplicate audit; gaps for failed reservations are harmless. read_records orders by these reservations and strips the internal field; unsequenced legacy rows keep deterministic file/line order. This closes the prior equal-clock/reboot limitation. Reservation order is the append-admission order across destinations.

The first implementation synced metadata before row append and exposed seven transport fault-injection failures; it was corrected before final validation. Final uncertain-row, rollback, deduplication and stalled-main/fallback tests pass without editing their assertions. Additional requirements-first regressions caught counter metadata sync errors invalidating a durable row (53 tests / 9.121 s red) and a short reservation leaving a staging file that blocked a healthy retry (54 tests / 9.016 s red). test_counter_sync_failure_does_not_invalidate_durable_row and test_short_sequence_reservation_refuses_then_next_writer_recovers are both green in the final 29-test run. Only metadata sync after a successful row fsync is suppressed; row persistence failures still refuse and retain their original recovery semantics.

## Validation

- Initial corrected-fixture red wrapper: 50 tests / 8.891 s; four new failing acknowledgment/order subcases, two refusal-overflow errors, plus the pre-existing activation K2 failure. Both exclusion mutations were subsequently rejected by their specific new boundary assertions (50 tests / 8.754 s mutation run); source was restored in finally before later runs.
- Canonical `COCOLO_SKIP_REAL_PODMAN=1 ~/Code/temp/cocolo-tfvenv/bin/python -B scripts/parallel_tests.py --module codex:tests.test_g4_e4a_proxy`: 29 tests pass, total 0.781 s, metadata_errors=[].
- Final affected wrapper below: 459 tests / 71.518 s; all 29 E4a tests pass. Three inherited failures and 17 sandbox socket errors remain; no new product assertion failure. test_review_verdict_required reports metadata_errors=[].
- The three inherited failures: activation K2 custody['boot'] is None; test_golive_transport's two historical registry-prefix pins expect 0ea85c8f... but calculate e0c0657e.... The pinned prefix is byte-identical to HEAD a1696183f; this round only appends its own lifetime entry at the end of sites. No historical entry was rewritten. Those two tests were newly included in this round's affected command, not represented as a prior green baseline.
- Socket errors: 15 test_run_network local-bind EPERMs, native transport listener startup refusal and native partial-TLS-response bind EPERM. Existing skips: real Podman disabled and Linux-only trusted-listener proof. No native pass is claimed.
- Root wrapper (test_generate_test_metadata, tests.test_s1_launch_metadata, test_test_framework, test_s33d_terminal_release): 73 tests / 21.027 s, all pass, metadata_errors=[].
- Ruff 0.16.3 check . and git diff --check pass. Catalogue regenerated twice byte-identically; SHA256 06efb874b0d977ed8848a2adfd9c0c139f73fa8b9c90726aaccb584cd94fd137.
- Automatic approval review rejected the fake-only native retry with "approval request failed". No native process/socket result was obtained.

Final affected invocation (from control checkout):

```
COCOLO_SKIP_REAL_PODMAN=1 tools/run-tests.sh ~/Code/temp/g4e4a fix/114-e4a codex tests.test_g4_e4a_proxy tests.test_golive_proxy_transport tests.test_golive_logins tests.test_golive_routing tests.test_lifetime_cap_guard tests.test_golive_activation tests.test_golive_git_inventory tests.test_run_network tests.test_s15_contract_caps tests.test_container_launch tests.test_review_verdict_required tests.test_s14g_hold_queries tests.test_golive_transport
```

The proxy-record consumers/enumerators found by source search are the transport, run_network, container_launch and s15_contract_caps modules; all are included. golive_transport is included for its lifetime-registry copy/pin checks. No learning-source/backup schema uses these egress row files. Required count-limit audit and metadata modules were included.

## Outgoing hand-offs

| ID | Source | Obligation / proof / receiver / stage |
| --- | --- | --- |
| H-G4E4A-1 | login_proxy.py listener/process and affected command above | Remains open: native fake-only run of the complete 13-module command, socket/process outcomes/skips, canonical metadata and lint. native / primary / before E4a acceptance and G4 activation. Native escalation was rejected automatically. |
| H-G4E4A-2 | container_launch.py:604-623; assertions.md | D1902 test half already applied in all four close-fault cases. Caller half stays open: replace prose-derived completion flags at all three caller sites with valid structured completion_id semantics. unit + production-entry + review / E4a2 after F5 / before merge acceptance. container_launch.py untouched. |
| H-G4E4A-3 | test_s15_contract_caps.py:421-432 | CLOSED unit: existing sequenced-byte fixture retains every exact two-row ceiling and two-rotated/one-current assertion; final affected run passes it. unit / primary integration review / before merge. |
| H-G4E4A-4 | REQUIREMENTS.md, assertions.md, test_g4_e4a_proxy.py | Commit requirements/red tests before green implementation, pins and catalogue; independently review all four corrected findings and the counter format. review / primary / before merge. Builder makes no commit. |
| H-G4E4A-5 | tests/test_run_network.py:314-325 | Scope extension requested, no answer yet: update exact directory enumeration to separately assert .sequence (33 bytes), .sequence.lock (empty), no leftover .pending after successful writes, while preserving both bounded row files, rotation and original empty destination-lock assertions. This file is outside the authorized edit list and is unchanged. Its test is blocked at socket setup in sandbox and will otherwise reject the new counter files. unit + native / primary / before acceptance. |
| H-G4E4A-6 | tests/test_golive_transport.py:520-583; lifetime_caps.json | Resolve inherited registry-prefix/negative-mutation pins against the already accepted _append checks 1 -> 2 requirement; preserve every historical registry assertion with only specifically authorized normalization and a still-effective negative mutation. Existing pin failures reproduce from the byte-identical HEAD prefix; test file is outside this round's scope and untouched. unit + review / primary / before acceptance. |

## Tested source identities

- egress_proxy.py SHA256: 6506d0e43961507a0982ee94119d2f9c898c60db90387810089b8fe47c61f23a.
- login_proxy.py SHA256: eaed27475541be84f8a61f8ed8362fc313ce8db1866c754db3c6e91252b4624a.
- test_g4_e4a_proxy.py SHA256: cfac85d5cf0432a3d6f7091122580dfa22c25343f6f64953139dfbd81e8b09d2.
