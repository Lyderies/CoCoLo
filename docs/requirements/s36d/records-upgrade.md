# G2 records and upgrade contract

The engine uses `GoalStore.transaction()`, `add_evidence()`, `record_failure()`,
`finish()`, `import_markdown()` and `export()`. It never writes canonical goal
files itself. All I/O is method-time; importing the engine has no I/O.

G2 populates the existing G0/schema-1 records and adds optional policy fields.
There is no new file, SQLite schema, collector operation, API action or closed
reason-code enumeration. Provider/model/effort values are table-derived;
`extra.route` mirrors the G0 unit's route for the existing core projection.

| Record | G2 data | Bounds and retirement |
| --- | --- | --- |
| goal | Existing iteration counter; optional reserve_alerted and stop_requested booleans | Once per goal; stop drains results while paused, then uses finish(). Ended retention applies. |
| step | Recurring failure_class/failure_signature, existing recurring/order/state/blocks/checks | 40 steps/checks; recurring analysis has a record-kind resolution check, one open analysis per class, and a failure signature prevents replay of an already resolved occurrence. 50 retained failure classes. |
| unit | Existing G0 id, step, kind, state, route, author, commit/result; native, orchestration_id, merge, fixes_evidence, escalated_check, escalation_reason, test_first_plan, requirements | 200 full, 2000 coalesced rows, 8 MiB store. All strings and proposal fields are bounded at intake or by transaction bytes. Finished rows compact through the existing records writer. |
| check | Optional escalated boolean | One fix unit at the next routing effort setting per failed executable check; survives restart. At most 40 goal checks. No model literal in engine. |
| evidence | Existing source/check/kind/ref/provider/commit/verdict/ts | 400; live evidence is never evicted. Overflow pauses prior records. Kind must match to derive DONE; checks run with a 300-second bound. |
| failure seen bin | Existing ts/count; ts now means latest event in the bin | 100 bins/class, 14 days from latest event. Older events can extend by at most one bin (~3h24m); recent repeats no longer disappear early. Legacy timestamps coalesce on the next report. |
| ended | Existing full goal or id/text/state/summary | Full payloads expire at 90 days or beyond five. Five latest identity-only tombstones remain to preserve the existing count/ID/export contract; other summaries expire at 90 days. The current ended projection is cleared too, so it cannot retain a duplicate evidence payload. |

Missing optional fields mean false/absent, so pre-G2 schema-1 records need no
rewrite or version bump. `GoalStore.upgrade()` still explicitly adopts legacy
unversioned files with its immutable pre-upgrade archive and refuses future
versions. Backup/restore recursively preserves the optional fields and routes;
`test_engine_policy_records_survive_backup_restore_upgrade` exercises an
escalated check, active routes, evidence, restore and subsequent iteration.
The existing S36b and S32 record suites exercise legacy adoption, future-version
refusal, interrupted publication, IDs, byte bounds, restore and archive paths.

The inherited retention resolution preserves all prior assertions: at 91 days,
ended() still returns five identities and five tracked exports remain; full
steps, evidence, units, questions and decisions have aged out. This deliberately
keeps bounded identity tombstones, not evidence beyond its retention window.

The engine supports direct in-step proposals and returns judgement readiness.
G3 still owns event scheduling, digest delivery, hand-off integration, proposal
intake draining, refusal backoff and crash reattachment; G5 owns ledger envelopes,
outbox delivery and stale-collector checks. Their remaining test fingerprints
are unchanged. After the engine appeared, the pending audit was advanced from
missing import to exact observed exception type/message for each remaining
runner test; no arbitrary failure qualifies. Ledger missing-type guards remain.
