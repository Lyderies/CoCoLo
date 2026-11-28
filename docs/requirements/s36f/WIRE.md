# S36f collector wire op for the goal runner's ledger outbox (S36F-WIRE, GL-20)

For S36e (runner side, `orch_goal_engine._deliver` / the runner's engine wiring). Built in S36f round 2 on
feat/s36f-goal-ledger. Goes live only with the next installed version (IP-E): an older collector answers
`operation_invalid` (op unknown) or `runtime_upgrade_required`, and the engine keeps the row queued.

## What the runner constructs

```python
from codex_agents.collector_client import CollectorClient, GoalLedgerWriter

writer = GoalLedgerWriter(CollectorClient(socket_path), project_root, host_client)
engine = GoalEngine(store, ..., ledger=writer, ...)
```

- `socket_path`: the collector socket (`<state root>/...`); its parent folder is the state root the credential lives in.
- `project_root`: the project's root Path; `host_client`: the runner's host class, a value of `hosts.HOST_CLIENTS`
  (the runner already knows which host drives it; the writer never chooses one).
- `GoalLedgerWriter.write(record) -> {"state": "stored" | "duplicate" | "summary" | "rejected"}`.
- Any `collector_contracts.CollectorError` (or subclass: `CollectorTransportError`, `CollectorUpgradeRequired`) is
  RAISED, never turned into a receipt. `GoalEngine._deliver` treats an exception as "keep this row and the rest, retry
  at a later iteration", and `{"state": "rejected"}` as "drop this one row with a log line, go on".
- Construction does no I/O. Each `write` reads the project's goal delivery key, writes one proof file, sends one
  bounded request (the client's default 0.25 s timeout); a request that was never delivered withdraws its proof.

S36e's fake for its tests: any object with `write(record)` that returns the receipt dict above or raises.

## Authentication (S36F-WIRE-AUTH, round 3)

The runner proves it is THIS project's goal runner; the request's `project_root` never chooses the project.

- Credential: `<state root>/client-runtimes/<keyed digest of the root>.goal.cap` (32 bytes, 0600, owner-only folder),
  one per active project. The collector issues a fresh one per active project at its start
  (`CollectorServer._start_goal_delivery`) and keeps a valid one at `register` (`keep_goal_capability`); its verifier
  holds the keys in memory only, each bound to the project id it was issued for (the wake key pattern, E2a-5, with its
  own files and registry: no host, account, owner or wake key can stand in for it).
- Proof: like every enrollment here (decision: keep the 0.2.x capability-enrollment trust level), a single-use proof
  file in `<state root>/collector-goal/proofs/`. Only a process that can WRITE the state root can make one; a sandboxed
  child that can only read it (and so read the key) cannot deliver. Not a process identity; another unsandboxed program
  of the same user is the documented limit.
- Preamble: `service_enrollment.goal_delivery_preamble(paths, root, host_client, message)`, role `project`,
  generation 1, subject = the canonical root (`goal_subject(root)`), `message` = `canonical_json({"op": "ingest_goal",
  "project_root": <canonical root>, "record": <record>})`. Sent as the request field `runner` (ASCII string).
- Server check, before anything is looked up: the preamble verifies under a goal key (MAC, freshness 30 s, nonce
  once, proof consumed), its bound project id equals `project_for_root(project_root)`, its subject equals the request's
  `project_root`, and its request digest covers exactly op, project_root and record. Any failure: `operation_rejected`.
- Owner fields: a `goal_decision` is stored only with `answered_by: "owner"` (the runner records owner answers only;
  `GoalStore.answer` is owner-gated); any other value is `rejected`.

## The request (one record per request)

```json
{"protocol": 1, "op": "ingest_goal", "project_root": "<canonical root>", "record": {...}, "runner": "<preamble>",
 "runtime_digest": "<this build's COLLECTOR_RUNTIME_DIGEST>"}
```

`CollectorClient.ingest_goal(project_root, record, host_client)` builds and signs it; `runtime_digest` is added by
`_request` because `ingest_goal` is in `COLLECTOR_MUTATING_OPERATIONS`. The shape is closed (an extra or missing key,
`runner` included -> `operation_invalid`).

## Answers

| Answer | Meaning | Engine |
| --- | --- | --- |
| `{"ok": true, "state": "stored"}` | stored now | row leaves the outbox |
| `{"ok": true, "state": "duplicate"}` | the same record_id with the same content was stored before (a resend after a lost acknowledgement) | row leaves |
| `{"ok": true, "state": "summary"}` | an outbox summary row (`{record_type, record_id, summary: true, count}`); nothing stored | row leaves |
| `{"ok": true, "state": "rejected"}` | never storable: invalid or not a goal record type, over 4096 canonical bytes, or a changed record under a stored record_id | row dropped, log line |
| `{"ok": false, "code": "runtime_upgrade_required"}` | the collector runs another build (GL-21 territory) | raises `CollectorUpgradeRequired`; row kept |
| `{"ok": false, "code": "project_unregistered"}` | a valid credential whose project was retired since (rare) | raises `CollectorError`; row kept |
| `{"ok": false, "code": "operation_rejected"}` | the goal delivery credential failed (missing, other project, other key, no proof, replay, stale), project binding not active, or ledger busy; also raised by the client itself when it cannot read the key or write the proof | raises `CollectorError`; row kept |
| `{"ok": false, "code": "operation_invalid"}` | an older collector that does not know the op, or a malformed request | raises `CollectorError`; row kept |
| transport failure | collector down | raises `CollectorTransportError`; row kept |

## Scope

- The same-runtime gate (decision 129.3) runs before anything else, then the authentication above.
- Only `goal`, `goal_evidence`, `goal_decision` are accepted; the producer is fixed by the collector to `lifecycle`.
- Bounded: the request frame is capped by `MAX_REQUEST_BYTES`; the record itself by `GOAL_RECORD_MAX_BYTES` (4096
  canonical bytes) before validation; the closed validators bound every text field (summary 300, ref 80, effect 200).
- Dedupe on `record_id` (decision 591): the ledger stores a record_id once; the same content again is `duplicate`
  (each resend is signed afresh: a preamble is spent once).
- Free text is labelled: the collector adds `"trust": "untrusted"` to a goal record that lacks it (S36F-UNTRUSTED).
- Lineage (S36F-LINEAGE): `goal -> goal_evidence` ("evidence"), `goal -> goal_decision` ("decision"), and
  `source_record_id -> goal_evidence` ("derived_from") now or when the source record is stored later.

## Server side

`CollectorServer._dispatch` branch `op == "ingest_goal"` (learning_store.py): `_goal_runner_project` (authentication)
-> `LearningLedger.ingest_goal_record`. Credential helpers: `service_enrollment.py` (goal_capability_path, issue/keep_goal_capability,
issue_collector_goal_verifier, goal_delivery_preamble, goal_subject).
Retention: `LearningLedger.sweep_goal_retention` in the collector sweep cycle (S36F-RETENTION).
