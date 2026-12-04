# G2 records and upgrade contract

## Round 4 catalogue policy and primary digest note

Installed configuration shape changed: **yes**, an additive optional
`provider_policy[provider].children_per_account` in catalogue JSON schema 1.
The loader accepts only positive integers (booleans, null and fractional values
are invalid); absence means no provider-specific limit. The shipped Claude policy
sets 1, preserving today's serial behavior; Codex omits it. The independent
unreadable-window bound of two children and goal ceiling still apply. Completed
children release policy slots on the next iteration, including after restart.
The lifetime-cap registry links the third-provider completion/release probe.

Goal records, backup/restore shapes, public replies and database schemas are
unchanged. Existing catalogue snapshots without the optional field still load;
ship the updated loader and configuration together. Review acceptance uses the
installed catalogue provider set and excludes the commit author, retaining
step/exact-commit/verdict checks. No catalogue I/O occurs during engine import
or construction.

Primary: `codex_agents/orch_goal_engine.py`, `codex_agents/model_catalogue.py`
and `config/model-catalogue.json` are already in RUNTIME_FILES. Include their new
bytes in the combined batch VERSION/digest refresh. This round deliberately
does not refresh runtime digest pins or VERSION. Evidence and assertion audit
are in round4-validation.json and round4-assertion-audit.json.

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

## Round 2 additions (supersedes the earlier no-new-file statement)

Schema remains 1; `ledger-outbox.jsonl` is the design's existing G5 destination,
now published by GoalStore in the same transaction journal as DONE. Its internal
key is `ledger-outbox`, defaulting to [] for legacy flat records and old journals.
It survives new-goal creation and is not public `load()`/core reply data. Each
DONE record has record_type, goal_id, step_id and stable record_id
`<goal>:<step>:done`. Delivery follows commit, retains exception/false/refused
outcomes, and acknowledges accepted IDs in a later transaction. A crash after
acceptance can replay that ID; S36f must supply its idempotent ingestion/envelope
adapter. Above 500 rows, oldest rows become counted summary records; total
transaction bytes remain bounded to 8 MiB. S36f must preserve this shared path
and transaction boundary, and format summary records for the collector.

Collected failure reports now use `_record_failure(data, ...)` inside the unit
result transaction; the public API delegates to the same helper. No post-commit
failure report can be lost or double-counted on restart.

Checks optionally store `rerun: {evidence, ok, ts}`. An absent marker requires a
rerun; a new evidence ID (even at the same commit/ref) requires another. Existing
`escalated` keeps its once-per-check meaning. Recurring steps optionally store
`analysis_retry_at` and `analysis_retries`: 60/120/240 second backoff, three
retries, then remain unresolved for judgement without blocking other steps.
Missing fields mean no pending retry and zero retries. Proposals preserve the
optional `heavy` flag and gate it on active reviews. `meta.pending_alerts` holds
plain alerts with their durable log until post-commit delivery; delivery is at
least once across a crash in the delivery/ack gap. Reserve recovery below 80%
resets the episode flag even if capacity prevents a launch.

Recursive backup/restore/upgrade probes now include an undelivered DONE outbox;
S36b/S32 record suites remain the scoped record enumerator/upgrade regression
lane. No SQLite schema, collector operation, public reply key or reason enum
changes. No installed-service or socket tests are run by this builder.

## Round 3 additions

`meta.pending_alerts` is capped at 500 entries at every GoalStore commit. Plain
strings remain valid. Above the cap, the oldest entries (including a prior
summary's count) fold into one `{summary: true, count, text}` entry followed by
the newest 499 alerts. Delivery exposes the summary's plain text and drains in
FIFO order; restart, backup, restore and upgrade preserve the queue. The 8 MiB
transaction bound also remains in force.

Reserve recovery requires known usage below 80% for both Codex and Claude,
even when slots are full. A queued unit optionally carries `reserve_waiting`
after its route was reserve-blocked. Only a successful launch of such a unit
resets the alert flag; unrelated launches and refused launches do not. Missing
fields mean false. This supersedes Round 2's broader recovery/reset wording.

S36f continues to own outbox redelivery deduplication by stable `record_id`.
The ledger write/acknowledgement gap and per-record commits are unchanged.
