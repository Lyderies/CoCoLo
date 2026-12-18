# CoCoLo standard

Version: 0.1 (draft for CoCoLo 0.4.0, plan step S40, milestone M6 parts C1 and C2; round 3)

This standard describes the public contracts of CoCoLo: the words it uses for a run's state, the result a
helper hands back, the core API a client talks to, and the host contract: the shipped lifecycle a project such
as local-routing runs as a client of CoCoLo. A program that reports on CoCoLo runs, talks to its core, or
drives CoCoLo as a client conforms when it passes the checks in section 8. Those checks are listed per
requirement in [CONFORMANCE-PLAN.md](CONFORMANCE-PLAN.md).

## Round 3 changes (decision 739, answering the second Codex spec review)

Where each finding is closed: [REVIEW-r2-RESPONSE.md](REVIEW-r2-RESPONSE.md).

- **Stored results stay readable (HIGH, STD-33).** New writers MUST send whole-number usage counts; readers
  MUST accept a legacy fractional count (for example `latency_ms` 0.5) in a result an older version already
  stored. The strict check runs only where a new result is admitted or written; every stored-read path re-checks
  the retained bytes with the legacy rule (4).
- **Drift (MED, STD-24).** The core's `initialize`, `schema.get` and event objects are now compared with the
  keys the shipped code really returns; STD-24 names exactly which objects the generator compares.
- **Scenarios (LOW).** SC-03, SC-09 and SC-14 are labelled partial analogues, each saying what it omits.

## Round 2 changes (decision 737, answering the Codex spec review)

Where each finding is closed: [REVIEW-r1-RESPONSE.md](REVIEW-r1-RESPONSE.md).

- **Host contract (HIGH).** Section 6 is now the shipped consumer lifecycle local-routing uses as a client of
  CoCoLo: task, assignment and parent-grant inputs, open and dispatch, status and cancel, result recording,
  verification and operational QA, described with the existing shipped schemas (`consumer-lifecycle.schema.json`
  names them by digest). `project.status` / `project.cancel` are CoCoLo's own project host wire (6.6), served by
  CoCoLo only. Future application and executor interfaces are out of 0.1 (1, 6.7). STD-26 to STD-29 are new.
- **Usage recovery** is a separate public state axis (3.6): `waiting_for_usage`, `usage_exhausted`, the reset
  time and the replacement handle, with transitions derived from the shipped S38 code (STD-25).
- **Usage numbers.** The result schema is right: token counts, tool calls and `latency_ms` are integers. The
  runtime accepted `latency_ms` 0.5; `contracts.validate_result` now refuses it (`invalid_usage`), red first;
  boundary records prove the schema and the runtime agree (4, STD-7). `cost` is listed.
- **Result consistency** (4): the completed-review verdict, `missing_evidence` and `fail`/`not_run` evidence
  under `pass`/`ready` are added; the result reason codes are published (4.1, STD-8).
- **Scopes** (5.4): the full scope/method matrix is published (`x-scope-methods`); scopes are sets, not levels.
- **Versions** (5.2, 7): the core accepts the same major version and answers `1.0`; another major is refused;
  the host and orchestration contracts match exactly. docs/run-states.md now points here and agrees.
- **Cancellation** (3.3, STD-20): a repeated cancel leaves the stop and the deadline unchanged; newer
  observations (end seen, clean-up) may differ.
- **New checks**: STD-3 handles a null `liveness`; label binding (STD-30), capacity release (STD-31) and the
  money, secret and transcript rules (STD-32) have their own requirements and checks.
- **Drift** (7): `--check` now also fails on an unclassified runtime code list, a field that differs from the
  runtime's field inventory or real keys, and an unclassified lifecycle command; source-mutation tests prove an
  added code or field fails it.
- **local-routing's 17 proposed scenarios** are mapped to checks or deferred, with their evidence limits
  (CONFORMANCE-PLAN.md).

The key words MUST, MUST NOT, SHOULD, SHOULD NOT and MAY are used as in RFC 2119 and RFC 8174 when they appear
in capitals.

## 1. Scope and sources

Version 0.1 covers four contracts and nothing else (owner decision 345, OWNER-DECISIONS-0.4.0.md:418; question
Q6, PLAN-0.4.0-v2.md:823; milestone M6, PLAN-0.4.0.md:1917-1922):

1. run states, including the usage-recovery axis (section 3);
2. the result envelope (section 4);
3. the core API contract, `schema.get` and the calls around it (section 5);
4. the host contract local-routing implements: the shipped lifecycle it runs as a client of CoCoLo (section 6).

Not part of version 0.1: a CoCoLo application interface for a program that owns its own lifecycle, an executor
interface for helpers CoCoLo does not start (a local model run by another program, `executor_kind`), and the
shared boundary local-routing's docs/architecture.md describes as a future integration (its "future COCOLO
contract boundary", accepted provisionally on 14 November 2026). local-routing's own executor, leases and
hardware residency stay local-routing's product contracts.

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
| `host-control.schema.json` | CoCoLo's own project host wire: control requests, replies and refusal line |
| `consumer-lifecycle.schema.json` | the consumer lifecycle: steps, input schemas by digest, status/cancel replies, usage recovery |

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
- The four separate groups of run words and capacity returned only at `cleanup_confirmed`
  (docs/run-states.md). That page's version rule is now this standard's section 7.
- S38 usage recovery (decision 344 Q5; decisions 691, 696): a refused run waits as `waiting_for_usage` with its
  reset time, a mid-run cut-off ends `usage_exhausted` with no partial work kept, at most two resets, the owner
  may cancel.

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
dropped or a deadline passed (STD-31: the project monitor frees an attempt's slot only once its end and its
clean-up are both observed). Asking again to stop MUST be idempotent in its effects: the stop reason, the stop
request and the hard deadline stay as the first stop set them, and no second stop starts. A repeated cancel MAY
still report newer observations: `terminal_observed` or `cleanup_confirmed` may have turned on, and ages and
remaining times move with the clock (STD-20).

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

### 3.6 Usage recovery

A separate axis: what CoCoLo is doing about a request whose provider usage ran out (S38,
`R/project_driver.py` `UsageRecovery`). It is not a health, cancellation or execution state: a run cut off
mid-way has execution state `usage_exhausted` in its result, and its logical request has its own recovery
state here. Recovery belongs to one logical request; a resend is a fresh run with a new handle.

<!-- std:vocabulary usage_recovery_state -->
| Code | Meaning |
|---|---|
| `registered` | Held by the host; nothing has happened yet. |
| `waiting_for_usage` | Refused before it started: waiting for the provider's usage to reset. |
| `usage_exhausted` | Cut off part-way; its partial work was discarded; waiting for the reset to resend fresh. |
| `resending` | A fresh resend is being made. It is never sent twice by itself if its end is not known. |
| `running` | The resend was accepted; the replacement run is going. |
| `failed` | Stopped for good: usage was still out after two resets, ran out again after the fresh resend, or a resend could not be made or did not finish. |
| `cancelled` | The owner cancelled it. |
<!-- std:end -->

The host's view (`run.describe`, relayed by `learning-run-status` and `learning-cancel-run`) is
`usage_recovery_view` in `consumer-lifecycle.schema.json`: `state`, `reason_code`, `run_handle` (the original),
`reset_at_ms` (the reset time in milliseconds since the Unix epoch, or null when unknown), `message` (a plain
line), `resets` (0 to 2), `orchestration_handle` and `replacement_run_handle` (the fresh run, once there is one).

<!-- std:vocabulary usage_recovery_reason_code -->
| Code | Meaning |
|---|---|
| `waiting_for_usage` | Given with state `waiting_for_usage`. |
| `usage_exhausted` | Given with state `usage_exhausted`. |
<!-- std:end -->

Every other state gives `reason_code` null. Allowed changes, derived by running the shipped `UsageRecovery`
(`explore_usage_recovery`); `x-transitions` in `consumer-lifecycle.schema.json` holds the same table:

<!-- std:recovery-transitions usage_recovery_state -->
| From | May move to |
|---|---|
| `registered` | `cancelled`, `usage_exhausted`, `waiting_for_usage` |
| `waiting_for_usage` | `cancelled`, `resending`, `usage_exhausted` |
| `usage_exhausted` | `cancelled`, `failed`, `resending` |
| `resending` | `cancelled`, `failed`, `running`, `usage_exhausted`, `waiting_for_usage` |
| `running` | `cancelled`, `failed`, `usage_exhausted`, `waiting_for_usage` |
| `failed` | `cancelled` |
| `cancelled` | (final) |
<!-- std:end -->

Rules: a resend starts only after the reset time has passed, only by CoCoLo or the owner, and after a mid-run
cut-off only once clean-up is confirmed; at most two resets and one fresh resend after a cut-off; only the
owner cancels; a cancelled recovery is never resent; partial work is discarded before anything is recorded or
sent.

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
| `usage` | no | `input_tokens`, `cached_tokens`, `output_tokens`, `reasoning_tokens`, `tool_calls`, `latency_ms`: each a non-negative integer or null; `cost`: a non-negative number or null (the helper's own figure; never shown, see 5.3) |

The schema and the runtime agree on usage numbers (round 2): a fractional or boolean count is refused by both
(`invalid_usage`). That is the rule for a new result: a writer MUST send integers for counts and `latency_ms`.
A reader MUST accept a legacy fractional count in a stored record (round 3, STD-33): versions before round 2
admitted any non-negative number, and a result they kept is still read and settled after an upgrade. Only the
integer rule is relaxed there; a negative, boolean, text or non-finite value is refused on every read. In the
shipped code, `contracts.validate_result(..., stored=True)` and `result_contracts.checked_result_body(...,
stored=True)` are the stored-read forms; the default is the strict new-write form. One known difference stays: an integer too large for a float (over about 1.8e308) is
refused by the runtime and not by the schema; no provider reports such a number.

Beyond the schema, a result MUST satisfy the shipped consistency rules (`R/contracts.py` `validate_result`). Each
is refused with its own fixed reason code:

<!-- std:rules result_consistency -->
| Code | Rule broken |
|---|---|
| `axes_status_verdict_mismatch` | `status` equals the version 1 projection of `execution_state` and `semantic_verdict`. |
| `axes_verdict_without_completion` | Only a `completed` execution carries a verdict other than `not-applicable`. |
| `axes_admission_without_completion` | `accepted` admission requires a `completed` execution. |
| `axes_retry_lineage` | The first attempt names no predecessor; a later attempt names its predecessor. |
| `missing_required_fields` | A completed review (a security reviewer or verification worker) states its `semantic_verdict` explicitly; a missing or null one is never filled in. |
| `missing_evidence` | A `completed` execution carries evidence. |
| `missing_required_evidence` | A `completed` execution covers every required criterion. |
| `duplicate_criterion` | One evidence entry per criterion. |
| `failed_completed_evidence` | A `completed` result with verdict `pass` or `ready` has no `fail` or `not_run` evidence. A negative verdict may carry them. |
<!-- std:end -->

### 4.1 Result reason codes

The codes a refused result is given (`RESULT_VALIDATION_REASON_CODES`, `x-result-validation-reason-codes` in
`result-envelope.schema.json`). Each is fixed and content-free:

<!-- std:vocabulary result_validation_reason_code -->
| Code | Meaning |
|---|---|
| `assignment_mismatch` | The result, attempt or predecessor does not match the assignment. |
| `axes_admission_without_completion` | Accepted without a completed execution. |
| `axes_retry_lineage` | Wrong predecessor for the attempt number. |
| `axes_status_verdict_mismatch` | `status` disagrees with the axes. |
| `axes_verdict_without_completion` | A verdict without a completed execution. |
| `child_set_admission` | A set of children's results broke the admission rule. |
| `child_set_timeout` | A set of children's results broke the timeout rule. |
| `duplicate_criterion` | Two evidence entries for one criterion. |
| `evidence_details_not_text` | An evidence entry's details are not text. |
| `evidence_empty_criterion` | An evidence entry has no criterion. |
| `evidence_empty_reference` | An evidence entry has no reference. |
| `evidence_missing_fields` | An evidence entry lacks a field. |
| `evidence_unknown_fields` | An evidence entry has an extra field. |
| `evidence_unsupported_outcome` | An unknown evidence outcome. |
| `evidence_unsupported_type` | An unknown evidence type. |
| `failed_completed_evidence` | `pass` or `ready` with `fail` or `not_run` evidence. |
| `invalid_evidence` | Evidence is not a list of objects. |
| `invalid_shape` | A field has the wrong shape. |
| `invalid_status` | An unknown status, execution state, verdict or admission state. |
| `invalid_usage` | A usage value is not allowed. |
| `missing_evidence` | A completed result without evidence. |
| `missing_required_evidence` | A required criterion is not covered. |
| `missing_required_fields` | A required field, or a completed review's verdict, is missing. |
| `structured_output_missing` | The helper's client gave no schema-valid result. |
| `unknown_criterion` | Evidence for a criterion the assignment does not require. |
| `unknown_fields` | A field the result may not have. |
<!-- std:end -->

Stored diagnostics may also carry these older or catch-all codes; they are read, never produced for a new
result (`RESULT_DIAGNOSTIC_REASON_CODES`):

<!-- std:vocabulary result_diagnostic_only_reason_code -->
| Code | Meaning |
|---|---|
| `contract_validation_failed` | A validator failed without a typed reason. |
| `inconsistent_axes` | The older single code for the `axes_*` rules; readable in older ledgers. |
<!-- std:end -->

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
contract is `1.0` (`R/core_api.py:75`). A client of the same major version (the text before the first dot
equals `1`: `1.0`, `1.999`, `1`) MUST be accepted, and the reply names the core's own version `1.0`
(`x-protocol-acceptance` `same-major`). A client whose major version differs (`2.0`, `0.9`, `01.0`) MUST be
refused with `version_mismatch`, whose data names the supported version; any other call before `initialize`
MUST be refused with `not_initialized` (`R/core_api.py` `_initialize`). The reply is
`{protocol, features, scope, seq_at}`.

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
`internal_error` (-32603), and -32000 for every other error. A reply, an error and an event MUST NOT carry a
money key or amount, a secret-looking key or transcript text: CoCoLo's one filter (`R/core_api.py` `_clean`)
drops keys matching `MONEY_KEY`, `MONEY_WORDS` or `SECRET_KEY` at every depth and replaces amounts in text with
`[amount removed]` (STD-32; owner rule: subscription-only, no money shown).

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
`methods` maps every method but `initialize` to `{scope, confirm}` (`R/core_api.py:1722`). Its `scope` is a
label: the first scope, in the order `read`, `agent`, `orchestrator`, `confirm`, `owner`, that may call the
method. Scopes are sets of methods, not levels: a later scope does not include an earlier one's methods
(`orchestrator` may call `goal.propose` and `owner` may not; `confirm` may not call `query.reply`). Which
scopes may call a method is the matrix below and `x-scope-methods` in `core-api.schema.json`; `confirm` says the
call needs the two-step confirm.

<!-- std:vocabulary core_scope -->
| Code | Meaning |
|---|---|
| `read` | The read methods. |
| `agent` | The read methods and `context.push`. |
| `orchestrator` | The read methods, `context.push`, `query.reply` and `goal.propose`. |
| `confirm` | The read methods, `context.push` and the confirm-only controls. |
| `owner` | The read methods, `context.push`, the confirm-only controls, `query.reply` and the owner-only methods; not `goal.propose`. |
<!-- std:end -->

<!-- std:vocabulary core_method -->
| Method | Scopes that may call it | `schema.get` scope | Two-step confirm |
|---|---|---|---|
| `initialize` | none (the handshake; no token needed) | none | no |
| `changes.diff` | `read`, `agent`, `orchestrator`, `confirm`, `owner` | `read` | no |
| `changes.list` | `read`, `agent`, `orchestrator`, `confirm`, `owner` | `read` | no |
| `ci.get` | `read`, `agent`, `orchestrator`, `confirm`, `owner` | `read` | no |
| `clients.get` | `read`, `agent`, `orchestrator`, `confirm`, `owner` | `read` | no |
| `commands.get` | `read`, `agent`, `orchestrator`, `confirm`, `owner` | `read` | no |
| `commands.list` | `read`, `agent`, `orchestrator`, `confirm`, `owner` | `read` | no |
| `context.push` | `agent`, `orchestrator`, `confirm`, `owner` | `agent` | no |
| `control.handoff` | `confirm`, `owner` | `confirm` | yes |
| `control.pause` | `confirm`, `owner` | `confirm` | yes |
| `control.resume` | `confirm`, `owner` | `confirm` | yes |
| `control.stop` | `owner` | `owner` | yes |
| `decision.answer` | `owner` | `owner` | no |
| `decisions.list` | `read`, `agent`, `orchestrator`, `confirm`, `owner` | `read` | no |
| `events.subscribe` | `read`, `agent`, `orchestrator`, `confirm`, `owner` | `read` | no |
| `goal.approve` | `owner` | `owner` | yes |
| `goal.create` | `owner` | `owner` | no |
| `goal.get` | `read`, `agent`, `orchestrator`, `confirm`, `owner` | `read` | no |
| `goal.import` | `owner` | `owner` | yes |
| `goal.list` | `read`, `agent`, `orchestrator`, `confirm`, `owner` | `read` | no |
| `goal.log` | `read`, `agent`, `orchestrator`, `confirm`, `owner` | `read` | no |
| `goal.pause` | `confirm`, `owner` | `confirm` | yes |
| `goal.propose` | `orchestrator` | `orchestrator` | no |
| `goal.resume` | `confirm`, `owner` | `confirm` | yes |
| `goal.step` | `read`, `agent`, `orchestrator`, `confirm`, `owner` | `read` | no |
| `goal.steps` | `read`, `agent`, `orchestrator`, `confirm`, `owner` | `read` | no |
| `goal.stop` | `owner` | `owner` | yes |
| `goal.update` | `owner` | `owner` | yes |
| `health.get` | `read`, `agent`, `orchestrator`, `confirm`, `owner` | `read` | no |
| `history.list` | `read`, `agent`, `orchestrator`, `confirm`, `owner` | `read` | no |
| `messages.list` | `read`, `agent`, `orchestrator`, `confirm`, `owner` | `read` | no |
| `queries.get` | `read`, `agent`, `orchestrator`, `confirm`, `owner` | `read` | no |
| `queries.list` | `read`, `agent`, `orchestrator`, `confirm`, `owner` | `read` | no |
| `query.ask` | `read`, `agent`, `orchestrator`, `confirm`, `owner` | `read` | no |
| `query.reply` | `orchestrator`, `owner` | `orchestrator` | no |
| `routing.get` | `read`, `agent`, `orchestrator`, `confirm`, `owner` | `read` | no |
| `routing.set` | `owner` | `owner` | yes |
| `runs.list` | `read`, `agent`, `orchestrator`, `confirm`, `owner` | `read` | no |
| `schema.get` | `read`, `agent`, `orchestrator`, `confirm`, `owner` | `read` | no |
| `settings.get` | `read`, `agent`, `orchestrator`, `confirm`, `owner` | `read` | no |
| `state.get` | `read`, `agent`, `orchestrator`, `confirm`, `owner` | `read` | no |
| `unit.cancel` | `confirm`, `owner` | `confirm` | yes |
| `unit.message` | `owner` | `owner` | no |
| `unit.verdict` | `owner` | `owner` | no |
| `units.activity` | `read`, `agent`, `orchestrator`, `confirm`, `owner` | `read` | no |
| `units.get` | `read`, `agent`, `orchestrator`, `confirm`, `owner` | `read` | no |
| `units.history` | `read`, `agent`, `orchestrator`, `confirm`, `owner` | `read` | no |
| `units.list` | `read`, `agent`, `orchestrator`, `confirm`, `owner` | `read` | no |
| `usage.get` | `read`, `agent`, `orchestrator`, `confirm`, `owner` | `read` | no |
| `usage.history` | `read`, `agent`, `orchestrator`, `confirm`, `owner` | `read` | no |
| `versions.get` | `read`, `agent`, `orchestrator`, `confirm`, `owner` | `read` | no |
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

## 6. The host contract: the consumer lifecycle

The host contract local-routing implements is the shipped lifecycle it runs as a client of CoCoLo, with the
CLI CoCoLo installs into the project (`.codex/orchestration/cli.py`, run through the protected copy the
`host-command` check names). CoCoLo serves every step; the consumer builds the inputs, calls the steps in
order and records what they return. This was checked against local-routing's own calls
(research/cocolo-033-soak-0829-20261117: `tool-orchestration.js`, `cocolo-handoff.md`, the `lr1-corrected`
records) and its skill `.agents/skills/orchestrate-agents/SKILL.md`; its docs/architecture.md keeps the
shared executor boundary as future work (section 1). Future application and executor interfaces are not part
of version 0.1 (6.7).

### 6.1 Inputs: the existing shipped schemas

Every input is a file the consumer writes and CoCoLo checks with its existing schema and validator. 0.1 does
not copy or change them; `x-input-schemas` in `consumer-lifecycle.schema.json` names each by path and SHA-256,
so a changed shipped schema makes `--check` fail.

| Input | Shipped schema | Runtime check |
|---|---|---|
| task | `schemas/task.schema.json` | `contracts.validate_task` |
| assignment | `schemas/assignment.schema.json` | `contracts.validate_assignment` (within the parent grant and the route) |
| parent grant | `schemas/parent-grant.schema.json` | `contracts.validate_parent_grant` |
| result | `schemas/result.schema.json` (section 4) | `contracts.validate_result` |
| operational checks | `schemas/operational-checks.schema.json` | the committed, clean project file `.codex/orchestration/operational-checks.json` |

The route is `learning-route`'s reply, passed back unchanged to `validate-assignment`, `learning-open-host-run`
and `dispatch`; its shape is not fixed in 0.1. An assignment's permissions MUST lie within the parent grant
(`permissions.<field> exceeds parent grant` otherwise); a consumer MUST NOT choose or edit the route's
provider, model or effort.

### 6.2 Steps

<!-- std:lifecycle consumer -->
| Step | Commands | Inputs | Output |
|---|---|---|---|
| `check` | `validate`, `learning-status` | none | readiness: `package_ready`, `project_ready`, collector |
| `open_orchestration` | `learning-open-orchestration` | none | an `orc_` handle |
| `route` | `learning-route` | task | the route |
| `assign` | `validate-assignment`, `result-preflight` | task, assignment, parent grant | the validated assignment; the literal result template and its consistency rules |
| `open` | `provider-observe`, `learning-open-host-run` | task, assignment, parent grant (and the route) | an `hrn_` run handle, or a refusal; a usage refusal waits as `waiting_for_usage` (3.6) |
| `dispatch` | `dispatch` | the same inputs and the run handle | the fenced `result` and its `bridge_report` |
| `status_cancel` | `learning-run-status`, `learning-cancel-run` | the handles | `run_control_reply` (6.4) |
| `record` | `validate-result`, `learning-record-host-result`, `learning-classify-host-run-abandoned` | result | `host_outcome_digest` |
| `verify_qa` | `learning-run-operational-checks`, `learning-record-operational-qa`, `learning-review` | operational checks, results | operational QA, accepted or not |
| `checkpoint_close` | `learning-checkpoint-orchestration`, `learning-pause-orchestration`, `learning-resume-orchestration`, `learning-close-orchestration`, `learning-orchestration-status`, `learning-orchestration-report` | the counters | the orchestration's state and report |
<!-- std:end -->

Every command is one of CoCoLo's primary host commands (`host_commands.PRIMARY_HOST_COMMANDS`). Each shipped
one is either in a step above or listed as not in 0.1:

<!-- std:vocabulary consumer_command -->
| Command | In 0.1 |
|---|---|
| `validate` | `check` |
| `learning-status` | `check` |
| `learning-open-orchestration` | `open_orchestration` |
| `learning-route` | `route` |
| `validate-assignment` | `assign` |
| `result-preflight` | `assign` |
| `provider-observe` | `open` |
| `learning-open-host-run` | `open` |
| `dispatch` | `dispatch` |
| `learning-run-status` | `status_cancel` |
| `learning-cancel-run` | `status_cancel` |
| `validate-result` | `record` |
| `learning-record-host-result` | `record` |
| `learning-classify-host-run-abandoned` | `record` (a run that never took a lease) |
| `learning-run-operational-checks` | `verify_qa` |
| `learning-record-operational-qa` | `verify_qa` |
| `learning-review` | `verify_qa` (worker, verifier and QA in order) |
| `learning-checkpoint-orchestration` | `checkpoint_close` |
| `learning-pause-orchestration` | `checkpoint_close` |
| `learning-resume-orchestration` | `checkpoint_close` |
| `learning-close-orchestration` | `checkpoint_close` |
| `learning-orchestration-status` | `checkpoint_close` |
| `learning-orchestration-report` | `checkpoint_close` |
| `inventory` | not in 0.1: a package listing, not a lifecycle step |
| `route` | not in 0.1: the static router; a consumer uses `learning-route` |
| `dispatch-preflight` | not in 0.1: a dry check, not a lifecycle step |
| `learning-bind-host-agent` | not in 0.1: native (non-bridged) children only |
| `learning-observe-host-run` | not in 0.1: native (non-bridged) children only |
| `learning-restart-service` | not in 0.1: recovery of a frozen project service, not a lifecycle step |
<!-- std:end -->

### 6.3 Open, dispatch and recording

- `learning-open-orchestration` runs once per objective; every run is opened inside it.
- `learning-open-host-run` runs provider admission. A refusal returns a `reason_code` and opens nothing; a
  consumer MUST NOT retry it by itself or set a provider key to get past it. A usage refusal is held by the
  project host as a `waiting_for_usage` recovery (3.6) and resent by CoCoLo, never by the consumer.
- `dispatch` runs once per run handle. It builds the child's prompt, runs the child bridged and read-only, and
  returns the result already validated, or fenced as a failure (STD-9). A lost reply MAY be fetched once more
  with the same handle while the project's service runs: it returns the same fenced result. A consumer MUST
  NOT dispatch a handle twice for new work, repair a result, or reconstruct a missing one.
- `learning-record-host-result` records exactly the dispatched `result`, unedited, with
  `bridge_report.terminal_state` (when set) as its terminal state; any other result, or a dropped or added
  terminal state, is refused, because the ledger binds a keyed digest of both to the run. It prints the
  `host_outcome_digest`, the only outcome identifier verification and QA accept.

### 6.4 Status and cancel

`learning-run-status` and `learning-cancel-run` relay one live observation from CoCoLo's project host. Their
reply is `run_control_reply` in `consumer-lifecycle.schema.json`, exactly one of:

- a live attempt: `{ready: true, observed_at_ns}` plus the attempt fields of 6.6 (health, liveness,
  stop and clean-up flags, `cancellation_state`, `durable: false`);
- a live orchestration summary: `{ready: true, observed_at_ns}` plus the summary fields of 6.6;
- a usage-recovery view (3.6): S38 routes status and cancel to the recovery first, so a cancel always reaches a
  pending resend; a cancel of a recovery is confirmed (`state` `cancelled`) or reported unconfirmed;
- a refusal `{ready: false, reason_code, error}`, with `terminal_state` `abandoned`, `outcome` `unknown` and
  `capacity_state` (`released` or `held`) for a run of an earlier, stopped service (`run_lost`).

A cancellation reply is a request, not confirmed clean-up; a lost reply never proves that no stop was
requested. `dispatch` then returns the fenced `cancelled` result, which the consumer records unchanged.

### 6.5 Verification and operational QA

- A verifier is a separate task routed normally whose `verification_for_family`, `verification_for_provider`
  and `verification_for_outcome` name the worker's family, provider and `host_outcome_digest`; its assignment's
  `context` is exactly that digest. The worker's result reaches it only from the project's own service. The
  router refuses an outcome that is unknown, from another provider or family, or from another orchestration.
- `learning-run-operational-checks` runs only the exact commands in the committed, clean
  `.codex/orchestration/operational-checks.json`, with no shell and no model-chosen command; it returns a
  `check_receipt`.
- `learning-record-operational-qa` takes the worker and verifier digests, the receipt and the exact
  assignments and results. QA is accepted only when both results satisfy the same named criteria without
  unverified claims, every check passes and both runs have durable provenance. QA never approves a canary,
  promotion, release or authority change.

### 6.6 CoCoLo's project host wire (served by CoCoLo only)

`learning-run-status` and `learning-cancel-run` reach CoCoLo's own project host (`project_host.py`) over this
wire. A consumer does not serve it and does not speak it directly; it is published so its replies can be
checked (STD-17 to STD-21) and so 6.4 can name its fields.

Framing and refusals. Each request and reply is one canonical JSON object on one line, at most 16 384 bytes
with its newline (`R/control_api.py:23`). A host that will not take a connection sends exactly one line
`{"refused": "<code>"}` and closes it (`R/service_transport.py:26`):

<!-- std:vocabulary service_refusal -->
| Code | Meaning |
|---|---|
| `service_refused_late` | The connection came after the host stopped accepting. |
| `service_refused_enrollment` | The caller is not enrolled. |
| `service_refused_busy` | The host is at its connection limit. |
| `service_refused_unavailable` | The host cannot serve now. |
<!-- std:end -->

Requests. A control request has exactly these fields (`R/service_protocol.py:94`): `protocol_version` (1),
`operation`, `request_id`, `project_id`, `primary_session_id`, `supervisor_instance_id`,
`supervisor_generation` (1 or more), `runtime_digest` (64 hex digits), and
`target {orchestration_handle, run_handle, attempt}`. `run_handle` and `attempt` are both null (the whole
orchestration, `project.status` only) or both set. These fields are claims: the host MUST match them against its
own authenticated state and MUST NOT treat them as proof. Its scope labels must equal the host's own scope, and
its authenticated caller's authorization must name the same scope, target, request digest and an allowed
operation; otherwise the reply is `control_not_authorized` and nothing happens. An attempt whose binding
differs is `control_binding_conflict`; one of another scope is `control_wrong_scope` (STD-30).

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

Replies. A reply is `{protocol_version, request_id, request_digest, scope, target, ready, observed_at_ns, result,
reason_code}`. `ready` is true exactly when `reason_code` is null. A refused reply has `result` null; it echoes
the request's labels when the request could be decoded, and nulls otherwise. `durable` is always false: a reply
describes the live monitor, never a durable outcome.

An attempt result is `{kind: "attempt", health, liveness, liveness_frozen, stop_requested, stop_reason,
terminal_observed, cleanup_confirmed, cancellation_state, durable}` and obeys the rules of section 3 and
`R/control_api.py:176`: `stop_requested` equals "a stop reason is set"; `cancellation_state` is
`cleanup_confirmed` when clean-up is confirmed, else `stop_requested` when a stop was requested, else
`terminal_observed` when the end was seen, else `running`; `liveness` is null when there is no live snapshot,
and then the health is `cleaned` (clean-up confirmed) or `unavailable` (stop reason `monitor_unavailable`); a
`project.cancel` reply never says `running`.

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

The orchestration lifecycle the consumer drives through the `learning-*-orchestration` commands has these
operation names on CoCoLo's side (`R/orchestration_api.py:19-26`, protocol version 1). Version 0.1 fixes only
the names; their message shapes are for a later version.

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

### 6.7 Not part of version 0.1

These are named so nobody mistakes them for 0.1 contracts: an application interface for a program that runs
its own lifecycle and hands CoCoLo only executions; an executor interface (`executor_kind`) for helpers CoCoLo
does not start, which would report their own physical states with their own evidence; local-routing's local
executor, hardware leases, model residency and unload; the orchestration message shapes and transitions; read
and history reply shapes; version negotiation. local-routing's proposed future cases SC-15 to SC-17 belong here
except where CONFORMANCE-PLAN.md maps them to a 0.1 check.

## 7. Versions and compatibility

- This document is version 0.1. Each published schema carries `"x-cocolo-standard-version": "0.1"` and the
  `$id` `urn:cocolo:standard:0.1:<name>`.
- Each wire contract carries its own protocol version, with its own acceptance rule (`x-protocol-acceptance`):
  - the core API speaks `1.0` and accepts the same major version: `initialize` with `1.999` or `1` succeeds and
    is answered `1.0`; another major (`2.0`, `0.9`) is refused with `version_mismatch` before anything else;
  - CoCoLo's project host wire speaks `1` and accepts exactly `1`; anything else is refused
    (`unsupported_version` inside the decoder, `control_invalid_request` on the wire) with no effect;
  - the orchestration contract speaks `1`, exactly.
  A refused message changes nothing: nothing is launched, changed or guessed. There is no version negotiation
  in 0.1. docs/run-states.md states the same rule and points here.
- Adding a code to a published list, or a field to a closed object, is a breaking change: the standard's minor
  version goes up and the schemas are rebuilt from the code. Removing or renaming a code is breaking too, and
  records already stored with the old code MUST stay readable (owner rule on shrinking vocabularies).
- Before CoCoLo 1.0 older clients are not kept working; stored records still upgrade.
- The schemas MUST be rebuilt by `python3 -B scripts/cocolo_standard.py --write`, never edited by hand.
  `--check` reports a schema that differs from the code, and drift the schemas alone cannot show: a string-code
  constant in a public runtime module that is neither published nor excluded by name (`PUBLISHED_CONSTANTS`,
  `EXCLUDED_CONSTANTS`), a closed object whose published fields differ from the runtime's field inventory
  (`control_api._ATTEMPT_FIELDS` and the like) or from the keys the runtime really produces, a result template
  field the result schema lacks, and a shipped primary host command the lifecycle does not classify.

## 8. Conformance requirements

Each requirement names exactly what a conformance check verifies. [CONFORMANCE-PLAN.md](CONFORMANCE-PLAN.md)
gives the check for each one and its seeded fault.

**STD-1** Health vocabulary. Every `health` value an implementation reports (attempt replies, liveness
snapshots, `health_counts` keys) is one of the codes in 3.1, and the code, this document and
`run-states.schema.json` list the same codes.

**STD-2** Health transitions. For one attempt, every change between two consecutive observations is listed in
the 3.1 transition table; `cleaned` never changes; nothing returns to `starting`.

**STD-3** Stop coupling. When `liveness` is present, it has health `stopping` exactly when its `stop_reason` is
set and `terminal` exactly when `terminal` is true; when `liveness` is null, the attempt's health is `cleaned`
(clean-up confirmed) or `unavailable` (stop reason `monitor_unavailable`). In every attempt reply
`stop_requested` equals "`stop_reason` is set", and `stop_reason` is null or one of the codes in 3.2.

**STD-4** Cancellation state. `cancellation_state` is computed from the three flags as in 6.6, the flags never
turn off, and every change is listed in the 3.3 transition table.

**STD-5** Orchestration summary. A summary lists every health code once, its counts add up to
`tracked_attempts`, `health_counts.cleaned` equals `cleanup_confirmed`, and `durable` is false.

**STD-6** Stopped results. A result fenced for a stopped run has the execution state given by its stop reason
(3.2), `semantic_verdict` `not-applicable` and `admission_state` `unverified`.

**STD-7** Result envelope. Every result validates against `result-envelope.schema.json`, whose fields equal the
shipped `schemas/result.schema.json`; an unknown field, a missing required field or an unknown code fails; and
for every usage field the schema and `contracts.validate_result` accept and refuse the same boundary values
(integers for counts and `latency_ms`, any non-negative number for `cost`).

**STD-8** Result consistency. A result that breaks a rule of the section 4 table is refused with that rule's
code, each rule checked separately; a negative verdict may carry `fail` or `not_run` evidence; every code a
refusal carries is one of the published result reason codes (4.1), which equal the code's
`RESULT_VALIDATION_REASON_CODES`.

**STD-9** No unproved success. A result the implementation cannot prove is recorded as `failed` (or the
execution state its stop reason gives), never `completed`, with no evidence and its ambiguity in
`remaining_risks`.

**STD-10** Core framing. A line that is not JSON gets `parse_error` and the same connection then answers a valid
call; a JSON value that is not JSON-RPC 2.0 gets `invalid_request`; an over-long line gets `too_large`.

**STD-11** Core handshake. Before `initialize` every call gets `not_initialized`; `initialize` with the same
major version (`1.0`, `1.999`, `1`) succeeds and returns protocol `1.0`, the features of 5.2 and the scope;
another major version (`2.0`, `0.9`, `01.0`) gets `version_mismatch` with `data.supported` equal to `1.0`.

**STD-12** `schema.get`. Its reply validates against `schema_get_result`, lists every method but `initialize`
with the `schema.get` scope label and confirm flag of 5.4, and its walled methods, event kinds, notifications
and error codes equal the published lists in order.

**STD-13** Core replies. Every reply validates against `core-api.schema.json`: a result carries `seq_at`; an
error carries a published `data.code`, `data.seq_at` and the numeric code of 5.3.

**STD-14** Events. Every event validates against the `event` definition, its `seq` values run 1, 2, 3 ... with
no gap, and its `data` holds only the fields listed for its kind.

**STD-15** Scopes and wall. A token of each scope may call exactly the methods `x-scope-methods` lists for that
scope (`forbidden` otherwise; scopes are not levels), a method marked confirm first answers
`confirm_required`, and every walled method gets `owner_terminal_only` even with an owner token.

**STD-16** Provider neutrality. No method name, event kind, error code or top-level reply field names a provider
(Codex, Claude or a model family); provider detail appears only under `extra`.

**STD-17** Host wire requests. Every request to CoCoLo's project host validates against the `request`
definition; a request with a missing or extra field, another protocol version, an unknown operation or a
malformed target is refused with `control_invalid_request` and no effect.

**STD-18** Host wire replies. Every reply of CoCoLo's project host validates against the `reply` definition,
`ready` is true exactly when `reason_code` is null, a refused reply has `result` null, and `durable` is false.

**STD-19** Attempt coherence. An attempt reply obeys the rules of 6.6 (health from the live snapshot, or
`cleaned` / `unavailable` without one), as checked by the shipped response decoder.

**STD-20** Cancel is a request, and idempotent in its effects. A `project.cancel` reply never says `running`; a
repeated cancel leaves `stop_reason`, `stop_requested` and the hard deadline as the first stop set them (the
remaining time never grows) and starts no second stop, while it may report newer observations
(`terminal_observed`, `cleanup_confirmed`, ages); clean-up is reported only after it was confirmed.

**STD-21** Refusal line. CoCoLo's project host, when it will not take a connection, sends exactly one line
`{"refused": code}` with a code of 6.6, and nothing else.

**STD-22** Orchestration names. The orchestration operations and states an implementation serves equal the lists
of 3.5 and 6.6, with protocol version 1.

**STD-23** Versions. Every published schema carries the standard version 0.1 and its `$id`; the core accepts the
same major version and refuses another (`version_mismatch`); CoCoLo's project host accepts exactly version 1 and
refuses another with `control_invalid_request` and no effect; docs/run-states.md states the same rule.

**STD-24** One source. The published schemas equal what `scripts/cocolo_standard.py` builds from the code;
every code in the code is in this document and the schemas, and the reverse; every string-code constant of a
public runtime module is published or excluded by name. These closed objects' fields equal the runtime's field
inventory or the keys the shipped code really returns: the host wire `request`, `target`, `scope`, `reply`,
`liveness`, `attempt_result` and `orchestration_result`; the consumer `usage_recovery_view`; the core
`initialize_result`, `schema_get_result` (and each method entry) and `event`; and the result fields of the
shipped preflight template. An added code, or an added field in one of those objects, in a copy of the runtime
makes `--check` fail. The other closed objects (the core request, success and error envelopes, the host `refusal`,
the consumer `refused` reply and the consumer views built from the host-wire definitions) are checked by validating real records, not by
`--check`.

**STD-25** Usage recovery. Every usage-recovery state an implementation reports is one of 3.6, every change is
in the 3.6 transition table, `reason_code` is `waiting_for_usage` or `usage_exhausted` exactly in those states
(null otherwise), `reset_at_ms` is a non-negative integer or null, `replacement_run_handle` is an `hrn_` handle
or null, a resend never starts before the reset time, at most two resets happen, and only the owner cancels.

**STD-26** Consumer inputs. A consumer's task, assignment, parent grant and result are checked by the shipped
validators named in 6.1; an assignment whose permissions exceed its parent grant is refused; the
`x-input-schemas` digests equal the shipped schema files.

**STD-27** Consumer lifecycle. Every lifecycle command is a shipped primary host command, every shipped primary
host command is in a 6.2 step or listed as not in 0.1, and the steps and their commands equal `x-steps`.

**STD-28** Status and cancel relay. Every `learning-run-status` and `learning-cancel-run` reply validates against
`run_control_reply`: a live attempt, a live summary, a usage-recovery view or a refusal, and nothing else.

**STD-29** Recording and QA. `learning-record-host-result` accepts exactly the dispatched result with its
bridge terminal state and refuses an edited result or a changed terminal state; a verifier is accepted only
when opened with `verification_for_outcome` naming the worker's `host_outcome_digest`; operational QA is
accepted only when both results meet the same criteria, all checks pass and neither has unverified claims.

**STD-30** Label binding. A host wire request whose scope labels differ from the host's own scope, whose
caller's authorization names another scope, target, digest or operation, or whose attempt binding differs, is
refused (`control_not_authorized`, `control_wrong_scope` or `control_binding_conflict`) and changes nothing.

**STD-31** Capacity release. An attempt's monitor slot is freed only once its end and its clean-up are both
observed: before that, forgetting it is refused (`monitor_attempt_live`) and a new attempt beyond the limit is
refused (`monitor_capacity_exceeded`), whatever the clock says or however often it was cancelled.

**STD-32** No money, secrets or transcripts. No core reply, error or event carries a key matching the money or
secret patterns of 5.3, a money amount in text (replaced with `[amount removed]`), or transcript text.

**STD-33** Stored results stay readable. A new result with a fractional usage count (other than `cost`) is
refused with `invalid_usage`; a result an older version already stored with such a count is still read and
settled on every stored-read path (admission of the stored body, operational QA scope and commit, verifier
preparation, the project host's worker read and the original open scope); other usage rules hold on every read.

## 9. Open questions for later versions

- Orchestration transitions and message shapes, the history and result-read contracts, read-reply shapes, the
  route's shape, and the application and executor interfaces (6.7) are not in 0.1.
- Version negotiation.
