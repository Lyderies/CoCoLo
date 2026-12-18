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
