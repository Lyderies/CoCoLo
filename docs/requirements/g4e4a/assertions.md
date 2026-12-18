# E4a assertions and incoming IDs

D1849 authorizes decided assertion/pin updates, never requirement weakening.
Incoming: UAB6 (activation register lines 15–18); D1891 (accepted E1e base); D1849 (pin authority); D1902 (two existing test edits authorized); H-G4E4A-2 (test half only; caller half to E4a2 after F5); H-G4E4A-3 (sequenced row byte boundary).
G4E4A-1 through G4E4A-9 are the local evidence IDs for UAB6.
H-G4E1E-1 and H-G4E1E-2 stay with E1f/primary as instructed; no claim of closure and no changes to E1f-owned tests.
UAB1/UAB3/UAB5 protections are retained; UAB2 belongs to E3, UAB4 and journal UAB6 items to E4b, UAB7 to E5.
H-U17A stays with F9. No runner/container/live activation is authorized.

## Applied pins

- codex_agents/egress_proxy.py module AST digest (and existing spawn entries): `4c3f448a9e175e61b794655b0432c96460905863294f6eb47dd0f32c0c321c48` -> `a4a6616c3eaa147c3f99867640d8ce0afca937125638f8f6ed262fb4a0058741`; G4E4A-1..9. No new process spawn.
- codex_agents/login_proxy.py module AST digest (and existing spawn entries): `e945667d9a2d5fd1d671e207b968c5eadbded72ebd71a5d9125c68cf43dbade8` -> `e56450a2841e0e3a8fc9edb4f388067d876a0e805c5f70a6697f7a1a1300b5b3`; G4E4A-1..9. No new process spawn.

- lifetime_caps.json egress_proxy.py::_append: checks 1 -> 2; rotation remains and a single oversized row now refuses. Evidence moves from the old pre-sequence size fixture to test_oversized_record_refuses_once_and_next_record_recovers plus test_read_records_keeps_cross_destination_append_order.
- New module registered as component/integration; no existing stage/layer/check is removed.

## Applied

- D1902/D1849, H-G4E4A-2 test half, G4E4A-7: `owner.record_attempt('peer', 'host', 'allow', 'provider request completed')` -> the same call with `completion_id=completion_id`; new per-subcase binding is `completion_id = 'synthetic-completion-' + destination + '-' + close_target`, outside the retry loop. All four subcases and every close-fault, attempts==1, rows==1 and decision=='allow' assertion remain unchanged. The production caller half remains open for E4a2 after F5 merges; container_launch.py is untouched.
- D1902/D1849, H-G4E4A-3, G4E4A-5: `size = len((json.dumps(record, sort_keys=True, ensure_ascii=True) + '\n').encode('ascii'))` -> `size = len((json.dumps(serialized_record, sort_keys=True, ensure_ascii=True) + '\n').encode('ascii'))`, where `serialized_record = {**record, '_record_sequence': sequence}`, with `sequence = 123456789` and `egress_proxy.time.monotonic_ns` fixed to that value for all three writes. Each original assertion remains: `size * 2 == current bytes` after two writes, then `size == current bytes` and `size * 2 == rotated bytes` after the third; only their indentation changes under the fake-clock context. No assertion or requirement is weakened.

## New-test fixture correction

The first ordering fixture used six 300-byte payloads, which caused the bounded refusal log to legitimately discard its oldest rotation. Eight 200-byte payloads now exercise both rotations while retaining all eight rows. Expected sequence remains exact and repeatable; no retention requirement changed.

- New lifetime_caps site at the end of sites: egress_proxy.py::_limit_record (scanner checks=0); explicit 32-character routing summaries and a 256-byte encoded identity budget, proven by escaped-field refusal and untruncated/omitted identity checks.

## Fix round 1 (incoming review 040-g4-e4a-review-run-20261218-161435)

Incoming findings: HIGH refusal-envelope overflow (G4E4A-3), HIGH equal/reboot clock ordering (G4E4A-5), MEDIUM false recording acknowledgment (G4E4A-6), deterministic concurrency negatives and unused listdir mock (G4E4A-2/-9). All original incoming IDs above remain accounted for.
- `returned.wait(.03) == False` -> actual helper `join` boundary event observed, join list nonempty, returned event unset; helper remains held until test releases it (G4E4A-2).
- event before peer.write plus `done.wait(.03) == False` -> actual failed nonblocking acquire of held production outer lock, boundary event and blocked list asserted, done unset and no rows before release (G4E4A-9).
- Unused reversed-listdir mock -> direct repeated exact-order/read-filter/absent-run assertions; both rotations and all eight rows retained (G4E4A-5).
- New lifetime_caps write_refusal entry appended at end; bounds the final refusal envelope, proven by fitting-input and oversized-input timeout cases.
- Fix1 D1849 codex_agents/egress_proxy.py AST (all existing spawn entries): `a4a6616c3eaa147c3f99867640d8ce0afca937125638f8f6ed262fb4a0058741` -> `b45adc28bb75e261f6a11df38a4b1256df71c407eec0b246e74eca1bea408354`; G4E4A-3/5/6, no new spawn.
- Fix1 D1849 codex_agents/login_proxy.py AST (all existing spawn entries): `e56450a2841e0e3a8fc9edb4f388067d876a0e805c5f70a6697f7a1a1300b5b3` -> `245ab4cb911fc0ebb7cc578ce524c5e4575cb42001228f05bcb0747bc0043a99`; G4E4A-3/5/6, no new spawn.

## Fix1b integration correction (D1849)

Incoming: primary native 459-test run at ac9a54d76, batch/0.8.114 control 5f96502b8, H-G4E4A-5 and H-G4E4A-6. These close the unit portions of the two hand-offs; H-G4E4A-1 native acceptance remains with primary. All prior incoming IDs/dispositions above remain.
- G4E4A-5 / test_run_network.test_the_record_is_bounded_by_rotation: metadata allowed exactly {egress.log.lock: 0 bytes} -> exactly {egress.log.lock: 0, egress.log.sequence: 33, egress.log.sequence.lock: 0}; explicit exact file-size and no group/world-write assertions for each, plus absent .sequence.pending. The exact two row filenames, <=2000-byte ceiling on BOTH files, empty destination-lock contents/mode, last host and sorted sequence assertions remain. New storage-only fixture invokes the same contract without unrelated listener setup, red -> green. No arbitrary extra file is permitted.
- G4E4A-3/5 / lifetime_caps _append: E4a checks=2 and rewritten ends/test -> historical checks=1 and exact historical ends/test from 5f96502b8. This supersedes the earlier Applied pins bullet changing this entry. Added size validation moves unchanged to _check_record_size, checks=1, NEW entry at END of sites with the oversize/recovery test. The entire historical prefix is byte-identical to base; the 0ea85c8f... hash and renamed-key negative mutation remain UNCHANGED and pass.
- D1849 egress_proxy AST: b45adc28bb75e261f6a11df38a4b1256df71c407eec0b246e74eca1bea408354 -> 9230297ad2956bea0a43a77313d2775b4b1f3f530ae7b53ffbcd9af6c150c7e5; extract size validation only, no new spawn. No other module AST pin changes.


## Fix round 2 (review 040-g4-e4a-confirm-run-20261218-170407)

G4E4A-5/-6/-9 are clarified in REQUIREMENTS.md before tests. No requirement or existing assertion is removed or weakened.
- D1849 egress_proxy module AST, all existing entries: `9230297ad2956bea0a43a77313d2775b4b1f3f530ae7b53ffbcd9af6c150c7e5` -> `db959fda1741a7f6b3e92809feb8f3c735c7d1b561d3759c28ff36fddd95bcf4`.
- D1849 login_proxy module AST, all existing entries: `245ab4cb911fc0ebb7cc578ce524c5e4575cb42001228f05bcb0747bc0043a99` -> `d7432b1fa9050b7407044599533e16810bc65d2c6ae787a4894fed47cbd6bde7`. No spawn, command or spawn-site key changed; primary still regenerates the merged inventory.
- G4E4A-5/-6 existing test_counter_sync_failure_does_not_invalidate_durable_row fault predicate: `fstat(fd).st_ino == stat(counter).st_ino` -> `Path(counter).exists() and fstat(fd).st_ino == stat(counter).st_ino`. The now-required temporary-file sync succeeds before the counter first exists; the injected published-counter sync failure still fires AFTER the durable row. All original assertions remain: fault observed, original row succeeds, replacement writer recovers strict order, exactly the two expected rows. New test_counter_sync_failure_before_row_refuses_then_recovers separately requires pre-row temporary/directory sync failures to refuse without a row or durable acknowledgment and then recover both destinations.
- Historical lifetime_caps.json and its pinned prefix remain unchanged. New checks only register under existing G4E4A IDs; no new requirement ID or module.

### Original fix2 fixture handoff (H-G4E4A-7; applied by fix2b below)

The final affected run has seven new assertion failures in three out-of-scope test_golive_proxy_transport fixtures. G4E4A-5 now requires temporary-counter fsync before rename and row append; their broad fsync mocks therefore hit metadata before their intended row boundary. Retarget only the injected fd to the actual main/refusal row inode, passing metadata sync through to real fsync. Preserve every existing row, uncertainty, custody, cleanup and timing assertion:
- test_complete_row_double_fault_retains_custody_and_reconciles_once, lines 290-298: universal sync failure -> failure on the selected main/refusal row fd only (two destinations). Keep rollback failure and all completion/transport stop/custody assertions unchanged.
- test_failed_rollback_proof_or_truncate_recovers_after_peer_change, lines 648-651: universal sync failure -> main row fd only; preserve all four truncate/rotation combinations, uncertainty checks and exactly-one-completion assertions.
- test_stalled_direct_write_is_bounded_and_handlers_remain_bounded, lines 670-674: thread-name-only stall -> same thread AND main row fd; retain bounded direct caller/handler waits and the durable peer-refusal assertion. Other thread-name-based stalled-fsync fixtures should likewise target their intended row sync before native integration acceptance.

The accepted requirements are unchanged. Allowed-file tests test_row_sync_stall_keeps_independent_refusal_persistence and test_row_sync_and_rollback_failure_reconciles_one_completion demonstrate the intended row fault semantics with inode-targeted injection. Full production-entry custody proof still belongs to the primary's retargeted existing fixture/native run, not these supplemental storage tests. No out-of-scope fixture was edited.

### Fix2b applied fixture retargeting (D1849, H-G4E4A-7, G4E4A-5/-6/-9)

Pre-approved test-only continuation of fix round 2; product files and all prior uncommitted work are preserved. In test_golive_proxy_transport.py, every selected row match uses `row_path.exists()` and `os.path.samestat(os.fstat(fd), row_path.stat())` (device AND inode); every nonmatching fd calls the saved real `os.fsync`, so counter and directory syncs succeed.
- test_complete_row_double_fault_retains_custody_and_reconciles_once: unconditional sync failure -> failure only on the current main row for `main`, or `.refused` row for `fallback`. Both destination cases, rollback injection, fault-observed assertions, row identity/count, custody, stop and reconciliation/replacement assertions remain exact.
- test_failed_rollback_proof_or_truncate_recovers_after_peer_change: unconditional `OSError('proof failed')` -> same error only on the main row fd, including rollback proof. All four truncate-failure/rotation combinations, uncertainty assertions and exactly-one completion assertion remain exact.
- test_stalled_direct_write_is_bounded_and_handlers_remain_bounded: direct-writer thread names alone -> same thread names AND main row device/inode. All waits, TimeoutError, audit, durable peer-refusal, recovery and exactly-one completion assertions remain exact.
- test_stalled_fsync_never_stalls_competing_proxy_handlers: `egress-record-stalled-record` thread name alone -> same thread AND main row device/inode. All 20 handler cases, timing, evidence/client counts, saturation reasons, response and cleanup assertions remain exact.

AST comparison against HEAD confirms all 517 assertion calls in the module are unchanged. No destination, rotate, truncate, timing or cleanup case was removed or loosened. Baseline wrapper: 146 tests / 18.091 s, seven targeted assertion failures plus inherited activation K2 and three errors (two native socket tests and one transient cleanup error). Corrected wrapper: 146 tests / 17.725 s, zero targeted failures; only inherited K2 and the two sandbox native socket errors remain. The additional thread-name fixture passes and its cleanup error did not recur. Full native replay remains H-G4E4A-1; automatic approval review rejected the fake-only escalated rerun with "approval request failed". Ruff 0.16.3 and git diff --check pass. No new/renamed tests, requirement IDs or tags; no catalogue changes required by this continuation.

## Acceptance correction (confirmation 2, 2026-12-18)

G4E4A-5/-9, D1849: EVERY retained-row read now reuses the safe-open logic extracted from fix2's sequence scan. Completion lookup, sequence scan, read_records, uncertain-row reconciliation and append-tail proof all pass through `_open_retained`: O_NONBLOCK|O_NOFOLLOW, fstat, single-link/current-owner regular inode before any read. Lookup and sequence recovery skip unsafe candidates; strict reconciliation/tail proof refuse them. Completion lookup now skips RecursionError just like ValueError; read_records retains its existing RecursionError handling. Completion fsync failures still propagate, preserving durable acknowledgment authority.
- Existing FIFO assertion `assertTrue(done.wait(1), 'FIFO open blocked the sequence reservation')` -> `assertTrue(done.is_set())` plus an actual FIFO-open event, exact O_NONBLOCK/O_NOFOLLOW checks before real os.open, regular-fd check before fdopen, and rejection of builtin-open bypass. `worker.join(2)` is only a cleanup guard. Existing worker-not-alive, empty-errors and exact main/refusal persisted-row assertions are preserved in the shared test helper/caller; both original rotated FIFO cases remain. No pass condition waits one second.
- D1849 egress module AST: `db959fda1741a7f6b3e92809feb8f3c735c7d1b561d3759c28ff36fddd95bcf4` -> `7b565a161abb362b4ac2554c24d72d41739cd6816bf3a36c6b04afe48485b159`. Only that existing inventory value changes; no spawn sites, commands, login pins or lifetime registry entries change.
- New completion-ID FIFO and recursive-JSON tests cover main AND refusal destinations; new read_records FIFO test proves the open boundary. Original nested recovery and all other assertions remain. New checks are added under existing G4E4A-5/-9; module registration is unchanged.
