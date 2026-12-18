# E4a fix round 1b — integration corrections unit-proven; native acceptance pending

COCOLO-EXCEPTION via tools/cocolo-builder.sh. Worktree g4e4a, branch fix/114-e4a, correction base ac9a54d76 (earlier fix1 base a1696183f).
Runner OFF; containers OFF; FAKES ONLY; every test run used COCOLO_SKIP_REAL_PODMAN=1.
No commit attempted. This correction remains uncommitted; earlier work is already in the supplied base. Red-test file: packages/codex-agents/tests/test_g4_e4a_proxy.py.
Requirements were extended before the red tests, then implementation changed. No raw logs/evidence were written into the repository; wrapper-managed temporary output remains for owner cleanup. No run remains in flight.

## Fix1b correction (18 December 2026)

Incoming: primary native run at ac9a54d76 (459 tests, three failures), control batch/0.8.114 at 5f96502b8 (93 tests green), D1849, H-G4E4A-5/-6. This brief authorizes the rotation-test edit and requires historical registry restoration. Earlier fix1 validation and identities below are historical, superseded by this section where applicable.

- Requirement added first. Red: the three requested modules ran 122 tests / 12.893 s, reproducing both historical-prefix failures plus 15 sandbox socket setup errors. New test_rotation_directory_contract_without_listener in packages/codex-agents/tests/test_g4_e4a_proxy.py reused the original rotation assertions on synthetic files without listener setup: 30 tests / 0.197 s, one directory assertion failure. These are the red-test files for primary: test_g4_e4a_proxy.py (new fixture), test_golive_transport.py (unchanged existing red assertions), test_run_network.py (original contract reached by the fixture).
- Green storage contract: main/current and .1 remain <=2000 bytes; exactly the original empty destination lock plus the 33-byte sequence counter and empty sequence lock are permitted. Both metadata locks/counter prohibit group/world writes; .pending must be absent after 200 successful writes. Existing row order, last host and lock-content assertions remain.
- Restored _append registry entry byte-for-byte from 5f96502b8, including checks=1, historical ends and historical test. The entire prefix before adapters/contained_transport.py::offer is byte-identical to base. No pinned hash or test_golive_transport assertion changed. Extracted the added serialized-size check into _check_record_size; registered its one byte limit at the END of sites. Oversize refusal behavior is unchanged and still tested.
- Final codex wrapper: run_network, golive_transport, g4_e4a_proxy, lifetime_cap_guard, golive_activation, golive_git_inventory, s15_contract_caps, s14g_hold_queries, review_verdict_required: 200 tests / 30.945 s. Both historical registry tests and the 30-test E4a module pass; only the known activation K2 custody boot=None failure and 15 sandbox socket setup EPERMs remain. metadata_errors=[].
- Root wrapper: test_generate_test_metadata, tests.test_s1_launch_metadata, test_test_framework, test_s33d_terminal_release: 73 tests / 20.421 s, all pass, metadata_errors=[]. Ruff 0.16.3 and git diff --check pass. Canonical both-touched-module run also encounters the same 15 run_network socket setup errors; no new assertion failure.
- Canonical E4a-only run: 30 tests pass, elapsed 0.8 s, metadata_errors=[], failed_units=[]. Catalogue regenerated twice byte-identically: SHA256 dd08359069156246560e2bfa70c47c1982f1e6715417e0045f392be19b8457cc. Current egress AST pin: 9230297ad2956bea0a43a77313d2775b4b1f3f530ae7b53ffbcd9af6c150c7e5.
- Automatic approval review rejected the fake-only native retry with "approval request failed". Primary must rerun the named native modules before acceptance (H-G4E4A-1); no native pass is claimed. Runner/containers remain OFF and every test run sets COCOLO_SKIP_REAL_PODMAN=1. No raw test logs/evidence were written by this correction, no commit attempted, and no run remains in flight.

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
| H-G4E4A-5 | test_run_network.py:314; test_g4_e4a_proxy.py:212 | CLOSED unit by fix1b: D1849 exact bounded metadata assertions and unchanged rotation ceilings; storage-only fixture red -> green. Native invocation remains H-G4E4A-1 / primary / before acceptance. |
| H-G4E4A-6 | test_golive_transport.py:520; lifetime_caps.json | CLOSED unit by fix1b: historical entry/prefix restored byte-for-byte; unchanged pinned hash and negative mutation both pass. New size limit has its own helper entry at end / primary review / before acceptance. |

## Tested source identities

- egress_proxy.py SHA256: 6506d0e43961507a0982ee94119d2f9c898c60db90387810089b8fe47c61f23a.
- login_proxy.py SHA256: eaed27475541be84f8a61f8ed8362fc313ce8db1866c754db3c6e91252b4624a.
- test_g4_e4a_proxy.py SHA256: cfac85d5cf0432a3d6f7091122580dfa22c25343f6f64953139dfbd81e8b09d2.
