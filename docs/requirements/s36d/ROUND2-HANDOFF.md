# S36e/S36f round-2 handoff

S36e GL-23: launcher.launch, checker.run and core.stop remain transactional
external effects. Implement durable launch intent/reattachment and poll replay;
current mid-launch crash proof remains pending. Keep long checks out of the
record lock when implementing that lane. No double-start fix was built here.
`iterate()['messaged']` now reports new results; G3 still sends the digest.
Silent review dead ends carry a committed plain alert plus pending delivery.

S36f: GoalStore owns `ledger-outbox.jsonl` via the same transaction.json journal
as DONE. `_done` queues goal_evidence with stable record_id `<goal>:<step>:done`.
`_deliver` runs after commit; exceptions, False or `{ok: false}` / state refused
keep the record. Successful delivery acknowledges by record_id in a separate
transaction. Lost acknowledgement permits replay; the ingestion adapter must
preserve idempotence. Summary rows contain record_type, record_id, summary and
count; envelope/collector formatting remains G5. Above 500 rows the oldest
coalesce; across new goals the pending outbox persists. Failure reports need no
second delivery: `_record_failure(data, ...)` commits with the collected result.

The original GL-20 refusal/drain test submits evidence before launching; this
round queues DONE milestones only, so that evidence-level test stays pending.
The original capacity fixture hits the evidence cap instead of the outbox cap.
Do not change either assertion: primary decision on the fixture replacement in
assertions.md is pending. `round2-pending.json` explicitly flags that defect;
its verified raw failure is not outbox-cap proof. The separate round-2 capacity
probe exercises 1500 queued delivery records without evidence growth.

Read records-upgrade.md before adapting envelopes or changing record storage.
Recursive backup/restore/upgrade of the pending outbox is tested. Public load()
keys and schema version are unchanged. Runtime release pins and socket checks
remain the primary's gate (STATUS.md).
