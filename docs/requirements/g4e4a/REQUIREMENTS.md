# E4a — proxy side of UAB6

Authority: UAB6, activation register lines 15–18, D1849; batch/0.8.114.
Runner and containers remain OFF. Every fixture is synthetic. Requirements precede tests.

- G4E4A-1: Reject an untrusted CONNECT peer before reading any head bytes, in both acceptors.
- G4E4A-2: Refresh credentials for every forward; rotation is visible on the second request and revocation refuses it.
- G4E4A-3: A record-limit ValueError becomes a named record_limit_invalid refusal, with exactly one refusal row and no uncaught ValueError at the proxy request boundary.
- G4E4A-4: Relative and absolute spellings use one abspath record key and one production writer; conflicting limits refuse.
- G4E4A-5: read_records returns append sequence order across main/refusal rotation, repeatably and independently of listing order. Legacy rows retain deterministic file/line order.
- G4E4A-6: One refused listener exchange records once, including owner-refused CONNECT and forward responses; malformed local input still records.
- G4E4A-7: Record completion derives from a structured completion_id, never message/body/reason text or the legacy completed flag alone.
- G4E4A-8: RecordLog.lock is the outer main-record lock, before writer and persistence locks. Independent refusal persistence must remain possible while the main lock is held.
- G4E4A-9: Competing production writers share ownership; a held writer excludes a competitor until release. Negative malformed-record cases fail closed without corrupting later rows.

Merge bar: deterministic regression tests, named affected suites, canonical metadata_errors=[], lint, and primary native socket/process run before acceptance. No weakening of E1e audit, fallback, admission or custody requirements.

_attempt is not in E4a files: E4b. Journal cleanup, callbacks and _network_lock remain E4b. E1f retains E1e native/admission/fstat/dedup evidence obligations.

Acceptance details: oversized serialized records must take G4E4A-3's bounded refusal path, not exceed max_bytes. Malformed listener RPC frames are not acknowledged as already recorded. A structured completion ID is a nonempty string; invalid types and empty IDs are ordinary attempts.

G4E4A-2 also requires a successful forward to finish both its forwarding worker and its completion helper within the existing deadline before it returns; an immediate next forward must not be refused because a completed helper is still exiting.

G4E4A-3 includes the standalone proxy CLI startup boundary: invalid or conflicting max_bytes returns a refusal status with record_limit_invalid and one audit row before opening a listener, rather than leaking the configuration ValueError.

D1902 scope extension (D1849 assertion authority): H-G4E4A-2's existing close-error test must supply one stable synthetic completion_id per each of its four destination/close-target subcases, preserving the close fault, one attempt, one allow row and no duplicate completion assertions (G4E4A-7). H-G4E4A-3's existing byte-boundary test must size the actual sequenced serialized row under a fixed fake monotonic_ns clock, preserving two rows exactly at max_bytes and third-write rotation to exactly two rotated rows and one current row (G4E4A-5). The H-G4E4A-2 production caller change is deferred to E4a2 after F5 merges; container_launch.py is outside this extension's edits.

Fix round 1 (review 040-g4-e4a-review-run-20261218-161435): G4E4A-3 requires serialization bounded AFTER refusal audit fields and sequence metadata are added, including main-lock timeout and initially fitting rows; exactly one named durable refusal, never a swallowed ValueError. G4E4A-5 requires strictly increasing sequence reservations shared across destinations and surviving writer/process restart and decreasing/equal clocks. G4E4A-6 acknowledges recorded only after a successful durable recorder call or an explicit durable-write exception marker. G4E4A-2/-9 exclusion tests must synchronize at the actual join/acquire boundary, never infer exclusion from a short negative wait.

G4E4A-5/-6: the fsynced row is the durable ordering/acknowledgment authority. A counter-metadata sync failure after row persistence must not falsely report a failed row and trigger duplicate refusal recording; retained rows must recover ordering if counter metadata is lost.
G4E4A-5/-9: a short sequence-reservation write must refuse without appending a row, and its bounded pending file must permit a later healthy writer to recover.

Fix1b integration correction (D1849): G4E4A-5 sequence state is constant size: exactly one 33-byte counter and one empty lock, with no pending file after successful writes; current and rotated row files each remain <= max_bytes. The rotation-directory contract may allow exactly these two additional bounded files. Historical lifetime registry entries must remain byte-preserved against batch/0.8.114 (5f96502b8), including the existing _append body; register any added limit under a new helper site at the end of sites, without changing the pinned historical hash.

Fix round 2 (review 040-g4-e4a-confirm-run-20261218-170407): G4E4A-6 peer, CONNECT and forward RPCs acknowledge recording only after a successful durable recorder call or an explicit durable-write exception marker; missing/failed recorders must leave the listener's retry enabled. G4E4A-5 recovers unreadable, empty, garbage or truncated counter contents from retained rows and reserves strictly above their maximum sequence. Publish the counter by writing its bounded temporary file, fsyncing it, renaming it and fsyncing its directory before row append. G4E4A-5/-9 recovery opens retained paths with O_NONBLOCK|O_NOFOLLOW, checks fstat and skips non-regular files before reading; FIFOs must not block main or refusal persistence. Recovery ignores deeply nested JSON lines (RecursionError) so later healthy writes succeed. H-G4E4A-2 remains a named outgoing E4a2 caller-cleanup hand-off after F5.

G4E4A-6's durable-write exception marker also applies to ordinary main-record OSError fallback: RecordLog must mark a successful refusal append before propagating that error, so the existing owner recorder can relay durable proof without a second append. Failed fallback must never set the marker.

Acceptance correction (confirmation 040-g4-e4a-confirm2-run-20261218-191309): G4E4A-5/-9 require EVERY retained-row read, including completion lookup and read_records, to reuse one nonblocking/no-follow open with fstat and non-regular rejection before reading. All retained JSON scans tolerate RecursionError like ValueError. Completion-ID writes must succeed on both destinations despite an unsafe rotated FIFO or nested retained line. FIFO regressions are detected at the actual open/read boundary, never by elapsed waiting.
