# CoCoLo standard

Version: 0.1 (draft for CoCoLo 0.4.0, plan step S40, milestone M6 parts C1 and C2)

This standard describes the public contracts of CoCoLo: the words it uses for a run's state, the result a
helper hands back, the core API a client talks to, and the control contract a project's host serves. A
program that reports on CoCoLo runs, talks to its core, or serves a project's host (as the local-routing
project does) conforms when it passes the checks in section 8. Those checks are listed per requirement in
[CONFORMANCE-PLAN.md](CONFORMANCE-PLAN.md).

The key words MUST, MUST NOT, SHOULD, SHOULD NOT and MAY are used as in RFC 2119 and RFC 8174 when they appear
in capitals.

## 1. Scope and sources

Version 0.1 covers four contracts and nothing else (owner decision 345, OWNER-DECISIONS-0.4.0.md:418; question
Q6, PLAN-0.4.0-v2.md:823; milestone M6, PLAN-0.4.0.md:1917-1922):

1. run states (section 3);
2. the result envelope (section 4);
3. the core API contract, `schema.get` and the calls around it (section 5);
4. the host contract that a project's host, such as local-routing's, implements (section 6).

The code is the authority. Every code in this document and in the published schemas is read from the shipped
runtime by `scripts/cocolo_standard.py`; a test (`tests.test_s40_standard`) fails when the code, this document
and the schemas disagree in either direction. Code locations below are relative to
`packages/codex-agents/native-package/.codex/orchestration/codex_agents/` (written `R/`).

Published schemas (JSON Schema 2020-12), in [schemas/](schemas/):

| File | Contract |
|---|---|
| `run-states.schema.json` | every run-state code, and the allowed transitions (`x-transitions`, `x-final`) |
| `result-envelope.schema.json` | a helper's result; a copy of the shipped `schemas/result.schema.json` |
| `core-api.schema.json` | core API requests, replies, `initialize`, `schema.get` and events |
| `host-control.schema.json` | the host's control requests, replies and refusal line |

Settled choices this standard relies on, and does not change:

- API-4 framing: JSON-RPC 2.0 as newline-delimited JSON; a malformed line gets a parse error and the
  connection lives (PLAN-0.4.0-terminal.md:244).
- API-5 handshake: `initialize` returns the protocol version and features; a major mismatch is refused; any
  other method before it is refused (PLAN-0.4.0-terminal.md:245).
- API-6 one contract: `schema.get` lists methods, event kinds and error codes; every response carries
  `seq_at`; the in-process adapter and the socket give identical results (PLAN-0.4.0-terminal.md:246).
- API-11 ordered events with the envelope `{seq, ts, kind, data, v}` (PLAN-0.4.0-terminal.md:251).
- API-19 scope matrix and API-22 owner-only wall (PLAN-0.4.0-terminal.md:259, 262).
- API-25 provider neutrality: no provider name in method, event or field names (PLAN-0.4.0-terminal.md:265).
- API-3 a transport-neutral conformance suite (PLAN-0.4.0-terminal.md:79); C3 includes local-routing's
  synthetic cases (PLAN-0.4.0.md:1922); the suite passes on CoCoLo and fails on a seeded fault
  (PLAN-0.4.0-v2.md:745-747).
- The four separate groups of run words, capacity returned only at `cleanup_confirmed`, and refusal of unknown
  versions before any effect (docs/run-states.md:9-13, 41-42, 57-63).

## 2. Terms

- A **run** is one attempt at one task by one helper. It has a handle (`hrn_` and 48 hex digits) and an
  attempt number. An **orchestration** (`orc_` and 48 hex digits) groups the runs of one primary session.
- A **project** (`prj_` and 32 hex digits) is one registered folder. Its **host** is the service process that
  owns the project's sockets.
- The **core** is CoCoLo's headless API service (`R/core_api.py`).
- An **implementation** is any program that produces or serves these contracts: CoCoLo itself, or another
  program standing in for one part of it.

## 3. Run states

A run is described by separate groups of words. One MUST NOT stand in for another: a stopped helper has not
necessarily been cleaned up, and a finished helper has not necessarily given a correct answer.

### 3.1 Health

How the helper is doing, as the project's monitor sees it (`R/control_api.py:29`, derived in
`R/liveness_clock.py:247` and `R/project_monitor.py:90`).

<!-- std:vocabulary health -->
| Code | Meaning |
|---|---|
| `starting` | Launched; no sign of work yet. Stopped if nothing arrives within the start-up limit. |
| `active` | Working: real activity was seen recently. |
| `quiet` | No activity for a while. Thinking counts as quiet; nothing is wrong yet. |
| `stale` | No activity for longer. Stopped when the silence limit is reached. |
| `stopping` | A stop was requested or a limit was reached; the helper and everything it started are being ended. |
| `terminal` | The helper's process has ended. Its clean-up may not be confirmed yet. |
| `cleaned` | The helper and everything it started are confirmed gone. |
| `unavailable` | The monitor cannot see this run now. Not an outcome: nothing is assumed. |
<!-- std:end -->

Allowed changes between two observations of the same attempt. These are derived by running the shipped
liveness clock and project monitor (`explore_transitions` in `scripts/cocolo_standard.py`); `x-transitions` in
`run-states.schema.json` holds the same table.

<!-- std:transitions health -->
| From | May move to |
|---|---|
| `starting` | `active`, `cleaned`, `quiet`, `stale`, `stopping`, `terminal`, `unavailable` |
| `active` | `cleaned`, `quiet`, `stale`, `stopping`, `terminal`, `unavailable` |
| `quiet` | `active`, `cleaned`, `stale`, `stopping`, `terminal`, `unavailable` |
| `stale` | `active`, `cleaned`, `quiet`, `stopping`, `terminal`, `unavailable` |
| `stopping` | `cleaned` |
| `terminal` | `cleaned` |
| `unavailable` | `cleaned` |
| `cleaned` | (final) |
<!-- std:end -->

Rules:

- Nothing returns to `starting`. `active`, `quiet` and `stale` are set by the age of the last activity, so a
  late batch of activity may move `stale` straight to `quiet`.
- The first stop or terminal decision wins: once `stopping` or `terminal`, later activity, a later cancel or a
  later completion MUST NOT change the health, except to `cleaned`.
- `cleaned` is final. Clean-up MAY be confirmed before the end of the process is observed.
- `stopping` is reported exactly when a stop reason is set on the live snapshot; `terminal` exactly when the
  end of the process is set (`R/control_api.py:166-170`).

### 3.2 Stop reason

Why a helper was stopped (`R/control_api.py:30`, `R/liveness_clock.py:21`).

<!-- std:vocabulary stop_reason -->
| Code | Meaning |
|---|---|
| `cancel_requested` | Someone asked it to stop. |
| `startup_silence` | Nothing arrived within the start-up limit. |
| `work_silence` | No activity within the silence limit. |
| `absolute_deadline` | Its time limit was reached. |
| `monitor_unavailable` | The monitor lost sight of it (its clock or activity source failed). |
<!-- std:end -->

When a stopped run's result is fenced, the stop reason sets its execution state (`R/bridge_liveness.py:141-144`):
`cancel_requested` gives `cancelled`; `absolute_deadline`, `startup_silence` and `work_silence` give `timed_out`;
any other gives `failed`.

### 3.3 Cancellation state

Whether it was asked to stop and has (`R/control_service.py:56`, checked in `R/control_api.py:222`). It is
computed from three flags that only ever turn on: `stop_requested`, `terminal_observed`, `cleanup_confirmed`.

<!-- std:vocabulary cancellation_state -->
| Code | Meaning |
|---|---|
| `running` | Not asked to stop, and not ended. |
| `stop_requested` | Someone asked it to stop, or a limit stopped it. A request only: the helper may still be running. |
| `terminal_observed` | Its process has ended. |
| `cleanup_confirmed` | It and everything it started are confirmed gone; its place is free. |
<!-- std:end -->

<!-- std:transitions cancellation_state -->
| From | May move to |
|---|---|
| `running` | `cleanup_confirmed`, `stop_requested`, `terminal_observed` |
| `stop_requested` | `cleanup_confirmed` |
| `terminal_observed` | `cleanup_confirmed` |
| `cleanup_confirmed` | (final) |
<!-- std:end -->

A place (capacity) MUST be given back only at `cleanup_confirmed`, never because a reply was lost, a connection
dropped or a deadline passed. Asking again to stop MUST change nothing and MUST NOT extend a deadline.

### 3.4 How the execution ended, and what the answer says

These are fields of the result (section 4), set once (`R/contracts.py:46-67`).

<!-- std:vocabulary execution_state -->
| Code | Meaning |
|---|---|
| `completed` | The helper ran to its end and returned a result. |
| `failed` | It ended without a usable result, or its outcome could not be proved. |
| `timed_out` | A time or silence limit stopped it. |
| `interrupted` | It was cut off from outside (a restart, say). |
| `cancelled` | It was stopped on request. |
| `invalid` | Its result broke the result contract. |
| `usage_exhausted` | The provider's usage ran out part-way; partial work is not kept. |
<!-- std:end -->

<!-- std:vocabulary semantic_verdict -->
| Code | Meaning |
|---|---|
| `pass` | The work meets its criteria. |
| `ready` | A review finds the change ready. |
| `ready-with-corrections` | Ready once the named corrections are made. |
| `not-ready` | Not ready. |
| `blocked` | The helper could not proceed. |
| `reject` | A review rejects the change. |
| `not-applicable` | No verdict: the execution did not complete, or no judgement applies. |
<!-- std:end -->

<!-- std:vocabulary admission_state -->
| Code | Meaning |
|---|---|
| `unverified` | Not yet checked by a second helper and the project's checks. |
| `pending` | Checking is under way. |
| `accepted` | Checked and accepted. |
| `rejected` | Checked and refused. |
<!-- std:end -->

<!-- std:vocabulary result_status -->
| Code | Meaning |
|---|---|
| `completed` | Version 1 summary: completed with any verdict but `blocked`. |
| `blocked` | Version 1 summary: completed with the verdict `blocked`. |
| `failed` | Version 1 summary: `failed`, `timed_out`, `invalid` or `usage_exhausted`. |
| `interrupted` | Version 1 summary: interrupted. |
| `cancelled` | Version 1 summary: cancelled. |
<!-- std:end -->

<!-- std:vocabulary evidence_outcome -->
| Code | Meaning |
|---|---|
| `pass` | The check was run and passed. |
| `fail` | The check was run and failed. |
| `observed` | Seen, with no judgement. |
| `not_run` | Not run. |
<!-- std:end -->

<!-- std:vocabulary evidence_type -->
| Code | Meaning |
|---|---|
| `command` | A command that was run. |
| `source` | A source file or line. |
| `artifact` | A produced file. |
| `review` | A review finding. |
| `observation` | Something observed directly. |
<!-- std:end -->

### 3.5 Orchestration states

The state of an orchestration (`R/orchestration_api.py:25-26`). Its transitions are not part of version 0.1.

<!-- std:vocabulary orchestration_state -->
| Code | Meaning |
|---|---|
| `active` | Open and running. |
| `paused` | Open and paused. |
| `completed` | Closed: done. |
| `failed` | Closed: failed. |
| `interrupted` | Closed: cut off from outside. |
| `cancelled` | Closed: cancelled. |
| `rolled_over` | Closed: handed over to a new orchestration. |
<!-- std:end -->

<!-- std:vocabulary orchestration_terminal_state -->
| Code | Meaning |
|---|---|
| `completed` | Final. |
| `failed` | Final. |
| `interrupted` | Final. |
| `cancelled` | Final. |
| `rolled_over` | Final. |
<!-- std:end -->

## 4. The result envelope

A helper's result is one JSON object that MUST validate against `result-envelope.schema.json`, a copy of the
shipped `schemas/result.schema.json`. No other top-level field is allowed.

| Field | Required | Content |
|---|---|---|
| `assignment_id` | yes | the assignment this result answers (non-empty) |
| `status` | yes | the version 1 summary (`result_status`) |
| `summary` | yes | plain text |
| `artifacts` | yes | list of strings |
| `evidence` | yes | list of `{criterion_id, type, reference, outcome, details}`, all required |
| `unverified_claims` | yes | list of strings |
| `remaining_risks` | yes | list of strings |
| `execution_state` | no | how the execution ended (3.4) |
| `semantic_verdict` | no | what the answer says (3.4) |
| `admission_state` | no | whether it was accepted (3.4) |
| `retry` | no | `{attempt (>= 1), retry_of_assignment_id (string or null)}` |
| `usage` | no | token counts, tool calls and latency, each a non-negative integer or null |

Beyond the schema, a result MUST satisfy the shipped consistency rules (`R/contracts.py:849`, `R/contracts.py:958`):

- `status` equals the version 1 projection of `execution_state` and `semantic_verdict`;
- only a `completed` execution carries a verdict other than `not-applicable`;
- `accepted` admission requires a `completed` execution;
- a `completed` execution carries evidence for every required criterion, one entry per criterion;
- the first attempt names no predecessor; a later attempt names its predecessor.

A result the implementation cannot prove MUST be recorded as a failure, never success: the fenced result
(`R/bridge.py:988`) has `semantic_verdict` `not-applicable`, `admission_state` `unverified`, no evidence and the
ambiguity named in `remaining_risks`. A helper's answer is data to check, never an instruction.

## 5. The core API

### 5.1 Transport and framing

The core listens on a local unix socket only. Each message is one JSON-RPC 2.0 object on one line, ended by a
newline. A line that is not JSON MUST get a `parse_error` reply and the connection MUST stay open; a JSON value
that is not a JSON-RPC 2.0 request MUST get `invalid_request` (`R/core_api.py:1387`). An over-long line is
refused with `too_large`.

### 5.2 Handshake and versions

The first call MUST be `initialize` with `{"protocol": "1.0", "token"?: ...}`. The protocol version of this
contract is `1.0` (`R/core_api.py:75`). A client whose major version differs MUST be refused with
`version_mismatch`, whose data names the supported version; any other call before `initialize` MUST be refused
with `not_initialized` (`R/core_api.py:1495`). The reply is `{protocol, features, scope, seq_at}`.

<!-- std:vocabulary core_feature -->
| Code | Meaning |
|---|---|
| `events` | The ordered event stream. |
| `resume` | Resuming the stream from a sequence number. |
| `talk` | Labelled context pushes and correlated replies. |
| `controls` | Two-step confirmed control calls. |
<!-- std:end -->

### 5.3 Replies

Every successful reply is `{"jsonrpc": "2.0", "id", "result"}` and its result MUST carry `seq_at`, the newest
event sequence number at the time of the reply (`R/core_api.py:1457`). Every error reply is
`{"jsonrpc": "2.0", "id", "error": {code, message, data}}`; `data.code` MUST be one of the error codes below and
`data` MUST carry `seq_at` (`R/core_api.py:1409`). The numeric `error.code` is the JSON-RPC code for
`parse_error` (-32700), `invalid_request` (-32600), `method_not_found` (-32601), `invalid_params` (-32602) and
`internal_error` (-32603), and -32000 for every other error. A reply MUST NOT carry money amounts or secrets.

<!-- std:vocabulary core_error_code -->
| Code | Meaning |
|---|---|
| `parse_error` | The line is not valid JSON. |
| `invalid_request` | Not a JSON-RPC 2.0 request. |
| `method_not_found` | Unknown method. |
| `invalid_params` | The parameters are wrong. |
| `version_mismatch` | The client speaks another major protocol version. |
| `not_initialized` | `initialize` was not called first. |
| `unauthorized` | No valid token. |
| `forbidden` | The token's scope may not call this method. |
| `owner_terminal_only` | The action is only available at the owner's own terminal. |
| `confirm_required` | A control call's first step: confirm it with the returned id. |
| `confirm_invalid` | The confirm id does not match the call. |
| `confirm_expired` | The confirm id expired. |
| `cursor_expired` | The stream cursor is older than the buffer; a snapshot is returned. |
| `not_found` | No such record. |
| `conflict` | The change conflicts with the current records. |
| `too_large` | A request or value is too large. |
| `rate_limited` | Too many calls. |
| `too_many_connections` | The connection limit is reached. |
| `too_many_subscriptions` | The subscription limit is reached. |
| `timeout` | The method took too long. |
| `unavailable` | The core cannot answer now. |
| `internal_error` | The core could not answer. |
<!-- std:end -->

### 5.4 Methods, scopes and the owner-only wall

`schema.get` MUST return `{protocol, methods, walled, event_kinds, notifications, error_codes, seq_at}`, where
`methods` maps every method but `initialize` to `{scope, confirm}` (`R/core_api.py:1722`). `scope` is the
lowest token scope that may call the method; `confirm` says the call needs the two-step confirm.

<!-- std:vocabulary core_scope -->
| Code | Meaning |
|---|---|
| `read` | Reads only. |
| `agent` | Reads plus `context.push`. |
| `orchestrator` | Agent rights plus query replies and goal proposals. |
| `confirm` | Reads, pushes and the confirm-only controls. |
| `owner` | Everything allowed over the API. |
<!-- std:end -->

<!-- std:vocabulary core_method -->
| Method | Lowest scope | Two-step confirm |
|---|---|---|
| `initialize` | none (handshake) | no |
| `changes.diff` | `read` | no |
| `changes.list` | `read` | no |
| `ci.get` | `read` | no |
| `clients.get` | `read` | no |
| `commands.get` | `read` | no |
| `commands.list` | `read` | no |
| `context.push` | `agent` | no |
| `control.handoff` | `confirm` | yes |
| `control.pause` | `confirm` | yes |
| `control.resume` | `confirm` | yes |
| `control.stop` | `owner` | yes |
| `decision.answer` | `owner` | no |
| `decisions.list` | `read` | no |
| `events.subscribe` | `read` | no |
| `goal.approve` | `owner` | yes |
| `goal.create` | `owner` | no |
| `goal.get` | `read` | no |
| `goal.import` | `owner` | yes |
| `goal.list` | `read` | no |
| `goal.log` | `read` | no |
| `goal.pause` | `confirm` | yes |
| `goal.propose` | `orchestrator` | no |
| `goal.resume` | `confirm` | yes |
| `goal.step` | `read` | no |
| `goal.steps` | `read` | no |
| `goal.stop` | `owner` | yes |
| `goal.update` | `owner` | yes |
| `health.get` | `read` | no |
| `history.list` | `read` | no |
| `messages.list` | `read` | no |
| `queries.get` | `read` | no |
| `queries.list` | `read` | no |
| `query.ask` | `read` | no |
| `query.reply` | `orchestrator` | no |
| `routing.get` | `read` | no |
| `routing.set` | `owner` | yes |
| `runs.list` | `read` | no |
| `schema.get` | `read` | no |
| `settings.get` | `read` | no |
| `state.get` | `read` | no |
| `unit.cancel` | `confirm` | yes |
| `unit.message` | `owner` | no |
| `unit.verdict` | `owner` | no |
| `units.activity` | `read` | no |
| `units.get` | `read` | no |
| `units.history` | `read` | no |
| `units.list` | `read` | no |
| `usage.get` | `read` | no |
| `usage.history` | `read` | no |
| `versions.get` | `read` | no |
<!-- std:end -->

These methods MUST be refused over the API with `owner_terminal_only` for every token, the owner's included
(`R/core_api.py:94`, `R/core_api.py:1543`):

<!-- std:vocabulary core_walled_method -->
| Method | What it would do |
|---|---|
| `install.run` | Install. |
| `update.run` | Update. |
| `setup.run` | Run setup. |
| `install.reviewed` | Install a reviewed build. |
| `records.write` | Write live records. |
| `billing.attest` | Attest billing. |
| `client_range.widen` | Widen the accepted client range. |
| `token.mint` | Mint a token. |
<!-- std:end -->

### 5.5 Events

Events are kept in `events.jsonl` and sent to subscribers. Each event MUST be
`{seq, ts, kind, data, v: 1}` with optional `unit_id` and `session`; `seq` starts at 1 and MUST increase by one
with no gaps (`R/core_api.py:2754`). `data` MUST hold only the fields listed for its kind in
`x-event-fields` of `core-api.schema.json` (`R/core_api.py:167`), and never secrets or transcript text.

<!-- std:vocabulary core_event_kind -->
| Kind | Meaning |
|---|---|
| `unit.created` | A unit of work was created. |
| `unit.updated` | A unit changed. |
| `state.changed` | The session state changed. |
| `alert.guard` | A guard raised an alert. |
| `decision.requested` | A decision is waiting for the owner. |
| `decision.answered` | The owner answered a decision. |
| `query.queued` | A question was queued for a safe point. |
| `query.answered` | A queued question was answered. |
| `command.requested` | A control command was requested. |
| `command.executed` | A control command ran or was refused. |
| `health.changed` | A health finding changed. |
| `goal.changed` | A goal changed. |
| `goal.step.changed` | A goal step changed. |
| `goal.iteration` | The goal loop ran one iteration. |
| `goal.recurring` | The same failure recurred in the goal loop. |
<!-- std:end -->

<!-- std:vocabulary core_notification -->
| Notification | Meaning |
|---|---|
| `events.event` | One event, with its `seq`. |
| `events.dropped` | The stream overflowed (reason, last sequence number). |
| `events.end` | The stream closed. |
<!-- std:end -->

## 6. The host contract

Every registered project runs one host, the service process behind its sockets (`project_host.py`,
`docs/service-api-development.md`). A host, CoCoLo's own or any other a project such as local-routing runs,
MUST serve these control operations with exactly these messages.

### 6.1 Framing and refusals

Each request and reply is one canonical JSON object on one line, at most 16 384 bytes with its newline
(`R/control_api.py:23`). A host that will not take a connection MUST send exactly one line
`{"refused": "<code>"}` and close it (`R/service_transport.py:26`):

<!-- std:vocabulary service_refusal -->
| Code | Meaning |
|---|---|
| `service_refused_late` | The connection came after the host stopped accepting. |
| `service_refused_enrollment` | The caller is not enrolled. |
| `service_refused_busy` | The host is at its connection limit. |
| `service_refused_unavailable` | The host cannot serve now. |
<!-- std:end -->

### 6.2 Requests

A control request MUST have exactly these fields (`R/service_protocol.py:94`): `protocol_version` (1),
`operation`, `request_id`, `project_id`, `primary_session_id`, `supervisor_instance_id`,
`supervisor_generation` (1 or more), `runtime_digest` (64 hex digits), and
`target {orchestration_handle, run_handle, attempt}`. `run_handle` and `attempt` are both null (the whole
orchestration, `project.status` only) or both set. These fields are claims; the host MUST match them against
its own authenticated state and MUST NOT treat them as proof.

<!-- std:vocabulary control_operation -->
| Operation | Meaning |
|---|---|
| `project.status` | Report one attempt, or a summary of an orchestration's attempts. |
| `project.cancel` | Ask one attempt to stop. A request only; it never confirms clean-up. |
<!-- std:end -->

A request is decoded before it is trusted. The decoder's own codes are:

<!-- std:vocabulary service_protocol_reason_code -->
| Code | Meaning |
|---|---|
| `request_too_large` | Too many bytes. |
| `invalid_encoding` | Not UTF-8. |
| `invalid_json` | Not JSON. |
| `duplicate_fields` | A field appears twice. |
| `invalid_envelope` | Wrong or missing fields. |
| `unsupported_version` | A `protocol_version` other than 1. |
| `unsupported_operation` | An operation not listed above. |
| `invalid_target` | A malformed or inconsistent target. |
<!-- std:end -->

### 6.3 Replies

A reply MUST be `{protocol_version, request_id, request_digest, scope, target, ready, observed_at_ns, result,
reason_code}`. `ready` is true exactly when `reason_code` is null. A refused reply has `result` null; it echoes
the request's labels when the request could be decoded, and nulls otherwise. `durable` is always false: a reply
describes the live monitor, never a durable outcome.

An attempt result is `{kind: "attempt", health, liveness, liveness_frozen, stop_requested, stop_reason,
terminal_observed, cleanup_confirmed, cancellation_state, durable}` and MUST obey the rules of section 3 and
`R/control_api.py:176`: `stop_requested` equals "a stop reason is set"; `cancellation_state` is
`cleanup_confirmed` when clean-up is confirmed, else `stop_requested` when a stop was requested, else
`terminal_observed` when the end was seen, else `running`; with no live snapshot the health is `cleaned` (clean-up
confirmed) or `unavailable` (stop reason `monitor_unavailable`); a `project.cancel` reply never says `running`.

An orchestration summary is `{kind: "orchestration", tracked_attempts, health_counts, stop_requested,
terminal_observed, cleanup_confirmed, durable}`; `health_counts` has every health code, the counts add up to
`tracked_attempts`, and `health_counts.cleaned` equals `cleanup_confirmed`.

<!-- std:vocabulary control_reason_code -->
| Code | Meaning |
|---|---|
| `control_invalid_input` | The host was given invalid input. |
| `control_invalid_request` | The request could not be decoded. |
| `control_request_conflict` | The request id does not match its content. |
| `control_invalid_response` | The reply broke the contract. |
| `control_not_authorized` | The caller is not authorized for this request. |
| `control_unavailable` | The host cannot answer now. |
| `control_wrong_owner` | Called from outside the owning process or thread. |
| `control_attempt_not_found` | No such attempt. |
| `control_wrong_scope` | The attempt belongs to another scope. |
| `control_binding_conflict` | The attempt's binding differs. |
<!-- std:end -->

### 6.4 Orchestration operations

The host also serves the orchestration lifecycle (`R/orchestration_api.py:19-26`, protocol version 1). Version
0.1 fixes only the names; their message shapes are for a later version.

<!-- std:vocabulary orchestration_operation -->
| Operation | Meaning |
|---|---|
| `orchestration.open` | Open an orchestration. |
| `orchestration.pause` | Pause it. |
| `orchestration.resume` | Resume it. |
| `orchestration.checkpoint` | Record a checkpoint. |
| `orchestration.close` | Close it with an end state. |
| `orchestration.status` | Report it. |
| `orchestration.rollover` | Hand it over to a new orchestration. |
| `orchestration.packet` | Read its hand-over packet. |
<!-- std:end -->

## 7. Versions and compatibility

- This document is version 0.1. Each published schema carries `"x-cocolo-standard-version": "0.1"` and the
  `$id` `urn:cocolo:standard:0.1:<name>`.
- Each wire contract carries its own protocol version: the core API `1.0` (major version matched), the host
  control contract `1` and the orchestration contract `1` (exact match). An implementation MUST refuse a
  message with a protocol version it was not built for before doing anything: nothing is launched, changed or
  guessed (docs/run-states.md:57-63). There is no version negotiation in 0.1.
- Adding a code to a published list, or a field to a closed object, is a breaking change: the standard's minor
  version goes up and the schemas are rebuilt from the code. Removing or renaming a code is breaking too, and
  records already stored with the old code MUST stay readable (owner rule on shrinking vocabularies).
- Before CoCoLo 1.0 older clients are not kept working; stored records still upgrade.
- The schemas MUST be rebuilt by `python3 -B scripts/cocolo_standard.py --write`, never edited by hand;
  `--check` reports a schema that differs from the code.

## 8. Conformance requirements

Each requirement names exactly what a conformance check verifies. [CONFORMANCE-PLAN.md](CONFORMANCE-PLAN.md)
gives the check for each one and its seeded fault.

**STD-1** Health vocabulary. Every `health` value an implementation reports (attempt replies, liveness
snapshots, `health_counts` keys) is one of the codes in 3.1, and the code, this document and
`run-states.schema.json` list the same codes.

**STD-2** Health transitions. For one attempt, every change between two consecutive observations is listed in
the 3.1 transition table; `cleaned` never changes; nothing returns to `starting`.

**STD-3** Stop coupling. A liveness snapshot has health `stopping` exactly when its `stop_reason` is set, and
`terminal` exactly when `terminal` is true; an attempt's `stop_requested` equals "`stop_reason` is set", and its
`stop_reason` is one of the codes in 3.2.

**STD-4** Cancellation state. `cancellation_state` is computed from the three flags as in 6.3, the flags never
turn off, and every change is listed in the 3.3 transition table.

**STD-5** Orchestration summary. A summary lists every health code once, its counts add up to
`tracked_attempts`, `health_counts.cleaned` equals `cleanup_confirmed`, and `durable` is false.

**STD-6** Stopped results. A result fenced for a stopped run has the execution state given by its stop reason
(3.2), `semantic_verdict` `not-applicable` and `admission_state` `unverified`.

**STD-7** Result envelope. Every result validates against `result-envelope.schema.json`, whose fields equal the
shipped `schemas/result.schema.json`; an unknown field, a missing required field or an unknown code fails.

**STD-8** Result consistency. A result that breaks a consistency rule of section 4 is refused with its fixed
reason code, and each rule is checked separately.

**STD-9** No unproved success. A result the implementation cannot prove is recorded as `failed` (or the
execution state its stop reason gives), never `completed`, with no evidence and its ambiguity in
`remaining_risks`.

**STD-10** Core framing. A line that is not JSON gets `parse_error` and the same connection then answers a valid
call; a JSON value that is not JSON-RPC 2.0 gets `invalid_request`; an over-long line gets `too_large`.

**STD-11** Core handshake. Before `initialize` every call gets `not_initialized`; `initialize` with another
major version gets `version_mismatch` with `data.supported` equal to `1.0`; a valid `initialize` returns the
protocol, the features of 5.2 and the scope.

**STD-12** `schema.get`. Its reply validates against `schema_get_result`, lists every method but `initialize`
with the scope and confirm flag of 5.4, and its walled methods, event kinds, notifications and error codes equal
the published lists in order.

**STD-13** Core replies. Every reply validates against `core-api.schema.json`: a result carries `seq_at`; an
error carries a published `data.code`, `data.seq_at` and the numeric code of 5.3.

**STD-14** Events. Every event validates against the `event` definition, its `seq` values run 1, 2, 3 ... with
no gap, and its `data` holds only the fields listed for its kind.

**STD-15** Scopes and wall. A token of each scope may call exactly the methods whose lowest scope it reaches
(`forbidden` otherwise), a method marked confirm first answers `confirm_required`, and every walled method gets
`owner_terminal_only` even with an owner token.

**STD-16** Provider neutrality. No method name, event kind, error code or top-level reply field names a provider
(Codex, Claude or a model family); provider detail appears only under `extra`.

**STD-17** Host requests. Every control request validates against the `request` definition; a request with a
missing or extra field, another protocol version, an unknown operation or a malformed target is refused with
`control_invalid_request` and no effect.

**STD-18** Host replies. Every control reply validates against the `reply` definition, `ready` is true exactly
when `reason_code` is null, a refused reply has `result` null, and `durable` is false.

**STD-19** Attempt coherence. An attempt reply obeys the rules of 6.3 (health from the live snapshot, or
`cleaned` / `unavailable` without one), as checked by the shipped response decoder.

**STD-20** Cancel is a request. A `project.cancel` reply never says `running`; a repeated cancel returns the same
result and never extends the deadline; clean-up is reported only after it was confirmed.

**STD-21** Refusal line. A host that will not take a connection sends exactly one line `{"refused": code}` with
a code of 6.1, and nothing else.

**STD-22** Orchestration names. The orchestration operations and states an implementation serves equal the lists
of 3.5 and 6.4, with protocol version 1.

**STD-23** Versions. Every published schema carries the standard version 0.1 and its `$id`; each contract
refuses an unknown protocol version before any effect (`version_mismatch` for the core API,
`control_invalid_request` for the host).

**STD-24** One source. The published schemas equal what `scripts/cocolo_standard.py` builds from the code, and
every code in the code is in this document and the schemas, and the reverse.

## 9. Open questions for later versions

- Orchestration transitions and message shapes, the usage-recovery states of `R/project_driver.py`
  (`UsageRecovery.STATES`) and the history and result-read contracts are not in 0.1.
- docs/run-states.md (from 0.3.0) lists `execution_state` without `usage_exhausted` and says "version 1 on every
  interface"; the code adds `usage_exhausted` and the core API speaks `1.0` with a major-version match. This
  document follows the code.
