# S36f collector wire op for the goal runner's ledger outbox (S36F-WIRE, GL-20)

For S36e (runner side, `orch_goal_engine._deliver` / the runner's engine wiring). Built in S36f round 2 on
feat/s36f-goal-ledger. Goes live only with the next installed version (IP-E): an older collector answers
`operation_invalid` (op unknown) or `runtime_upgrade_required`, and the engine keeps the row queued.

## What the runner constructs

```python
from codex_agents.collector_client import CollectorClient, GoalLedgerWriter

writer = GoalLedgerWriter(CollectorClient(socket_path), project_root)   # project_root: the project's root Path
engine = GoalEngine(store, ..., ledger=writer, ...)
```

- `socket_path`: the same collector socket the runner's other collector calls use (`CollectorClient(...)` as today).
- `GoalLedgerWriter.write(record) -> {"state": "stored" | "duplicate" | "summary" | "rejected"}`.
- Any `collector_contracts.CollectorError` (or subclass: `CollectorTransportError`, `CollectorUpgradeRequired`) is
  RAISED, never turned into a receipt. `GoalEngine._deliver` already treats an exception as "keep this row and the rest,
  retry at a later iteration", and `{"state": "rejected"}` as "drop this one row with a log line, go on".
- Construction does no I/O; every call is one bounded request (the client's default 0.25 s timeout).

S36e's fake for its tests: any object with `write(record)` that returns the receipt dict above or raises.

## The request (one record per request)

```json
{"protocol": 1, "op": "ingest_goal", "project_root": "<absolute resolved root>", "record": {...},
 "runtime_digest": "<this build's COLLECTOR_RUNTIME_DIGEST>"}
```

`CollectorClient.ingest_goal(project_root, record)` builds it; `runtime_digest` is added by `_request` because
`ingest_goal` is in `COLLECTOR_MUTATING_OPERATIONS`. The request shape is closed (an extra key -> `operation_invalid`).

## Answers

| Answer | Meaning | Engine |
| --- | --- | --- |
| `{"ok": true, "state": "stored"}` | stored now | row leaves the outbox |
| `{"ok": true, "state": "duplicate"}` | the same record_id with the same content was stored before (a resend after a lost acknowledgement) | row leaves |
| `{"ok": true, "state": "summary"}` | an outbox summary row (`{record_type, record_id, summary: true, count}`); nothing stored | row leaves |
| `{"ok": true, "state": "rejected"}` | never storable: invalid or not a goal record type, over 4096 canonical bytes, or a changed record under a stored record_id | row dropped, log line |
| `{"ok": false, "code": "runtime_upgrade_required"}` | the collector runs another build (GL-21 territory) | raises `CollectorUpgradeRequired`; row kept |
| `{"ok": false, "code": "project_unregistered"}` | the root is not a registered active project | raises `CollectorError`; row kept |
| `{"ok": false, "code": "operation_rejected"}` | project binding not active, ledger busy, or a bad root type | raises `CollectorError`; row kept |
| `{"ok": false, "code": "operation_invalid"}` | an older collector that does not know the op, or a malformed request | raises `CollectorError`; row kept |
| transport failure | collector down | raises `CollectorTransportError`; row kept |

## Scope and authentication (the same trust as event ingestion)

- The same-runtime gate (decision 129.3) runs before anything else, as for `bind`/`ingest`.
- The project is the caller's registered, active project, looked up by `project_for_root` (never registers).
- Only `goal`, `goal_evidence`, `goal_decision` are accepted; the producer is fixed by the collector to `lifecycle`
  (never chosen by the caller), so the record lands with source `lifecycle`.
- Bounded: the request frame is capped by `MAX_REQUEST_BYTES`; the record itself by `GOAL_RECORD_MAX_BYTES` (4096
  canonical bytes) before validation; the closed validators bound every text field (summary 300, ref 80, effect 200).
- Dedupe on `record_id` (decision 591): the ledger stores a record_id once; the same content again is `duplicate`.
- Free text is labelled: the collector adds `"trust": "untrusted"` to a goal record that lacks it before storing it
  (S36F-UNTRUSTED); the runner's rows already carry it; any other trust value is `rejected`.
- Lineage (S36F-LINEAGE): `goal -> goal_evidence` ("evidence"), `goal -> goal_decision` ("decision"), and
  `source_record_id -> goal_evidence` ("derived_from") now or when the source record is stored later.

## Server side

`CollectorServer._dispatch` branch `op == "ingest_goal"` (learning_store.py) -> `LearningLedger.ingest_goal_record`.
Retention: `LearningLedger.sweep_goal_retention` in the collector sweep cycle (S36F-RETENTION).
