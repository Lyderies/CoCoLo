# CoCoLo standard 0.1: conformance plan (for the C3 builder)

The C3 conformance suite checks an implementation against [COCOLO-STANDARD-0.1.md](COCOLO-STANDARD-0.1.md).
It passes on CoCoLo and fails on a seeded fault (PLAN-0.4.0-v2.md:745-747); it turns L20.1 in
`tests/e2e/requirements.json` green. This page says which check to build for each STD-n.

## How to build it

- **Shape.** A runner module `scripts/cocolo_conformance.py` with one check function per STD-n, each taking an
  *implementation adapter* and returning pass/fail with a content-free reason. Two adapters: `CoCoLoAdapter`
  (the shipped code: the in-process core `core_api.in_process` / `CoreService._handle_line`, `ControlService`
  with a `ProjectMonitor`, `contracts`, `bridge._fenced_result`) and `FaultyAdapter(fault)`, which wraps
  `CoCoLoAdapter` and changes one thing. No real project, install or provider launch.
- **local-routing's synthetic cases** (PLAN-0.4.0.md:1922) are not a disposable project "laid out like
  local-routing": they are the 17 cases local-routing proposed in its
  `research/cocolo-033-soak-0829-20261117/lr1-corrected/portable/scenarios.json` (a corrected candidate,
  not published or accepted upstream). Each is mapped below to the concrete 0.1 check that covers its CoCoLo
  side, or deferred with its reason. The suite names the case ID in each mapped check's report. It does not
  copy local-routing's files; case IDs stay local-routing's proposal IDs.
- **Validation.** Use `scripts/cocolo_standard.py` `validate()` and the published schemas in
  `docs/standard/schemas/`; never a second copy of a code list. Read the per-kind event fields, method scopes and
  confirm flags from the schemas' `x-` annotations.
- **Tests.** `tests.test_s40_conformance` (component layer, integration stage): one test per STD-n that runs
  its check on `CoCoLoAdapter` (passes) and on the STD's seeded fault below (fails, naming that STD only where
  possible), decorated with that STD-n; plus one test that runs the whole suite on CoCoLo and lists L20.1.
  Budget: under 30 s; no socket, process or real podman (component layer forbids them).
- **Already proved in S40** by `tests.test_s40_standard`: schema equality with the code and drift (STD-24,
  including the source-mutation tests), the spec and schema vocabularies (STD-1), the transition tables
  (STD-2, STD-4, STD-25), real records validating (STD-7, STD-12 to STD-14, STD-17, STD-18, STD-21, STD-28),
  the usage boundary records (STD-7), each result consistency rule's code (STD-8), the scope matrix (STD-15),
  same-major acceptance (STD-11, STD-23), the lifecycle command and input-schema inventory (STD-26, STD-27) and
  seeded wrong records failing. C3 MUST NOT duplicate those assertions; it adds the behaviour checks below and
  runs them through the adapter.
- **Seeded fault.** `FaultyAdapter` takes one fault name. The suite on CoCoLo MUST report every STD passing; with
  any one fault it MUST exit non-zero and name the STD in its report. A test runs every fault in the table.

## Checks per requirement

### STD-1
Drive a monitor through start, activity, quiet, stale, cancel, terminal, clean-up and a broken clock; every
reported `health` (attempt, liveness, `health_counts` keys) is in `run-states.schema.json` `$defs.health`.
Fault `health_word`: the adapter reports `idle` instead of `quiet`.

### STD-2
Record consecutive attempt observations over seeded operation sequences (as `explore_transitions`, through the
adapter); every change is in `x-transitions.health`; nothing leaves `cleaned`. Fault `revive`: after clean-up
the adapter reports `active`.

### STD-3
For every attempt reply with a liveness snapshot: `health == "stopping"` iff `liveness.stop_reason` is set;
`health == "terminal"` iff `liveness.terminal`. When `liveness` is null (cleaned or unavailable replies), do not
read it: check instead `health == "cleaned"` when `cleanup_confirmed`, else `health == "unavailable"` with
`stop_reason == "monitor_unavailable"`. For every attempt reply: `stop_requested == (stop_reason is not None)`
and `stop_reason` is null or in `$defs.stop_reason`. Drive replies with a broken clock and after clean-up so
both null-liveness cases occur. Fault `stop_flag`: `stop_requested` false while `stop_reason` is
`cancel_requested`.

### STD-4
For every attempt reply, `cancellation_state` equals the function of the three flags in 6.3; flags never turn
off across observations; changes are in `x-transitions.cancellation_state`. Fault `cancel_state`: report
`running` with `stop_requested` true.

### STD-5
Status of an orchestration with several attempts in different states: every health key present, sum equals
`tracked_attempts`, `cleaned == cleanup_confirmed`, `durable` false. Fault `summary_count`: one count off by one.

### STD-6
For each stop reason, fence a stopped result (`bridge_liveness` result path, or `bridge._fenced_result` with the
state the stop reason maps to in 3.2): execution state as mapped, verdict `not-applicable`, admission
`unverified`. Fault `stopped_success`: a cancelled run fenced as `completed`.

### STD-7
Validate the preflight template and fenced results against `result-envelope.schema.json`; add an unknown field,
drop `summary`, use an unknown `execution_state`: each fails. Fault `extra_field`: the adapter's results carry
`score`.

### STD-8
Through the adapter's validator, one result per row of the spec's `std:rules result_consistency` table
(read the table, not a copy): each is refused with that row's code, including a completed review without a
verdict (`missing_required_fields`), a completed result with no evidence (`missing_evidence`) and `pass` or
`ready` with `fail` or `not_run` evidence (`failed_completed_evidence`); a `not-ready` result with `fail`
evidence is accepted. Every code seen is in `x-result-validation-reason-codes`. Fault `lenient_results`: the
adapter's validator accepts `pass` with `not_run` evidence.

### STD-9
A bridged child with no usable output (unparseable stream, timeout) is recorded `failed` / `timed_out`, never
`completed`, with no evidence and a remaining risk. Fault `optimistic_bridge`: it is recorded `completed`.

### STD-10
Through the in-process line handler: `{not json` gives `parse_error`, then a valid call on the same session
answers; `{"jsonrpc":"1.0",...}` gives `invalid_request`; an over-long line gives `too_large`. Fault
`parse_closes`: after a parse error the session refuses further calls.

### STD-11
`units.list` before `initialize` gives `not_initialized`; `initialize` with `1.0`, `1.999` and `1` each
succeeds with `protocol == "1.0"` and validates against `initialize_result`; `2.0`, `0.9` and `01.0` each give
`version_mismatch` and `data.supported == "1.0"`. Fault `no_handshake_gate`: calls before `initialize` are
answered.

### STD-12
`schema.get` validates against `schema_get_result`; its method scopes equal `x-method-scopes`, confirm flags
equal `x-needs-confirm`, and its lists equal the published enums in order. Fault `missing_method`: `runs.list`
is left out of `methods`.

### STD-13
Every reply in the suite validates against `core-api.schema.json`; error numeric codes follow `x-rpc-codes`, else
`x-application-error-code`. Fault `no_seq_at`: one result without `seq_at`.

### STD-14
Emit one event of each kind with its allowed fields: each validates against `event`, `seq` runs without a gap,
and `data` keys are within `x-event-fields[kind]`. Fault `event_gap`: one sequence number skipped.

### STD-15
For each of the five scope tokens and every method in `core-api.schema.json` `x-scope-methods` (the whole
matrix, not one method per scope): allowed exactly when the method is listed for that scope, `forbidden`
otherwise. Include the non-hierarchical cells: `goal.propose` is allowed for `orchestrator` and forbidden for
`owner`; `query.reply` is forbidden for `confirm`. Each `x-needs-confirm` method first answers
`confirm_required`; each walled method answers `owner_terminal_only` with an owner token. Faults `open_wall`:
`token.mint` is allowed for the owner; `hierarchical_scopes`: the owner may call `goal.propose`.

### STD-16
No method name, event kind, error code or top-level field in any reply contains a provider or model family name
(read the names from the installed provider registry and model catalogue, not a fixed list). Fault
`provider_field`: a unit reply carries `codex_thread` at the top level.

### STD-17
Encode real control requests (attempt status, attempt cancel and orchestration status; the shipped v1 codec has no orchestration cancel): each validates against
`request`. Then send to the host a request with a missing field, an extra field, `protocol_version` 2,
operation `project.restart`, and a run handle without an attempt: each reply has `reason_code`
`control_invalid_request` and the monitor shows no stop. Fault `accept_v2`: the host answers version 2.

### STD-18
Every host reply (ready and refused) validates against `reply`; `ready == (reason_code is null)`; refused replies
have `result` null; `durable` false. Fault `ready_refusal`: a refused reply with `ready` true.

### STD-19
Run every attempt reply through `control_api.decode_control_response` with its request: it is accepted.
Fault `unavailable_without_reason`: no live snapshot, not cleaned, stop reason null.

### STD-20
Cancel, advance the clock, cancel again: `stop_reason` and `stop_requested` are unchanged,
`hard_deadline_remaining_ms` does not grow (a stopped attempt's liveness is frozen, `liveness_frozen` true),
and the monitor's pending stops still hold one entry (no second stop). Then observe the end and cancel again: the reply
may now report `terminal_observed` true (a newer observation) while the stop fields stay the same; after
clean-up a cancel reports `cleanup_confirmed`. After a cancel, `cancellation_state` is `stop_requested` until
clean-up is observed, and never `running`. Do not compare whole replies for equality: newer observations are
allowed. Fault `cancel_extends`: the second cancel rearms the deadline.

### STD-21
For each refusal code, the host's refusal is exactly one line, validates against `refusal`, and nothing follows
it. Fault `chatty_refusal`: a second line after the refusal.

### STD-22
The orchestration operations and states the host's codec accepts equal `x-orchestration` in
`host-control.schema.json`, and its protocol version is 1. Fault `extra_state`: the adapter reports an
orchestration state `archived`.

### STD-23
Every published schema has `x-cocolo-standard-version` `0.1` and its `$id`; the core accepts the same major
version and refuses another major (`version_mismatch`), as `x-protocol-acceptance` `same-major` says; the
host wire refuses `protocol_version` 2 with `control_invalid_request` and no monitor change, as `exact` says.
Fault `version_ignored`: the core accepts `initialize` with `9.0`.

### STD-24
`python3 -B scripts/cocolo_standard.py --check` exits 0 on the tree. Source mutation of a copy of the runtime
(an added result reason code, attempt reply field, unclassified code list, usage-recovery state, `initialize`
field, `schema.get` field or event field) makes it fail. Fault `stale_schema`: a copy of the schemas
folder with one added code makes `--check` report that file (already a test in S40; C3 calls it from the suite
run so the suite report includes it).

### STD-25
Drive a real `UsageRecovery` through refusal, cut-off, resend, a refused resend, a failed resend, an
interrupted resend and an owner cancel; read each view through the host's `_usage_view` (as the adapter's
`run.describe`): every state and change is in `consumer-lifecycle.schema.json` (`usage_recovery_state`,
`x-transitions`), `reason_code` is set exactly in the two waiting states, `begin_resend` before `reset_at_ms`
returns false, a third reset fails, a non-owner cancel raises. Fault `resend_early`: the adapter resends before
the reset time.

### STD-26
Validate the fixture task, assignment and parent grant with `contracts.validate_task`,
`validate_assignment` and `validate_parent_grant`; widen the assignment's `permissions.filesystem` beyond the
grant: refused (`exceeds parent grant`). Fault `grant_ignored`: the adapter accepts the wider assignment.
(local-routing SC-06.)

### STD-27
Read `x-steps` and `x-not-in-0.1-commands`: their union equals `host_commands.PRIMARY_HOST_COMMANDS` and the
spec's lifecycle table. Fault `unlisted_command`: the adapter reports an extra lifecycle command
`learning-retry`.

### STD-28
Build each reply kind the relay returns (live attempt and summary from `ControlService.handle` flattened as
`run_control_client` does; a usage-recovery view; `control_unavailable`; `run_lost`) and validate each against
`run_control_reply`. Fault `relay_extra_field`: a live reply carries `pid`.

### STD-29
Using the existing ledger fixtures (`tests.learning_support`, the record-host-result tests): record the
dispatched result: accepted; record it with one summary character changed, or with the terminal state dropped:
refused. Open a verifier whose `verification_for_outcome` names another digest: refused. Record operational QA
with one failing check or one unverified claim: `accepted` false. Fault `edited_result_recorded`: the adapter
accepts an edited result.

### STD-30
On the control fixture: send a request whose `project_id`, `primary_session_id`, `supervisor_generation` or
`runtime_digest` differs from the host's scope (well-formed values): `control_not_authorized`; an authorizer
that allows only `project.status` with a `project.cancel` request: `control_not_authorized` and the monitor
shows no stop; a target attempt of another binding: `control_binding_conflict` or `control_attempt_not_found`.
Each leaves `pending_stops()` empty. Fault `labels_trusted`: the adapter answers a request with another
`project_id`. (local-routing SC-12.)

### STD-31
`ProjectMonitor` with `max_tracked_attempts=1`: register, cancel, cancel again, advance past the hard deadline,
observe the end: `forget` raises `monitor_attempt_live` and registering a second binding raises
`monitor_capacity_exceeded`; observe clean-up: `forget` succeeds and the second binding registers. Repeat with
the end observed first (a completed run) and with clean-up confirmed first. Fault `release_on_deadline`: the
adapter frees the slot once the deadline passes. (local-routing SC-01, SC-17.)

### STD-32
Seed a unit row and state with keys `cost`, `usd_spent`, `billingStatus`, `api_token`, `transcript` and a
summary "the bill was 40 and cost $12.50"; read them through `units.list`, `units.get`, `state.get`, an error
reply and an emitted event: no such key at any depth, the amounts read `[amount removed]`.
Fault `money_leak`: the adapter's reply keeps `cost`.

### STD-33
Store a worker and a verifier result with `usage.latency_ms` 0.5 as a pre-round-2 writer did; then, with the
shipped code, admit the stored body, read the QA scope, commit operational QA, prepare the verifier and read
the worker result through the project host and the original open scope: each succeeds. A new result with 0.5 is
refused with `invalid_usage` (validator and bridge fence); a stored result with -1, true, "1" or infinity is
refused. Fault `stored_strict`: the adapter re-checks stored bytes with the new-write rule. (Already proved in
S40 by `StoredLegacyUsageTests` (now tests.test_s40_stored_legacy); C3 calls it.)

## local-routing's proposed scenarios

Source: local-routing `research/cocolo-033-soak-0829-20261117/lr1-corrected/portable/scenarios.json`, format
`local-routing-contribution-draft.v1`, status "corrected candidate awaiting independent review". Fourteen
describe existing local fake tests of local-routing's own executor; three (SC-15 to SC-17) are owner planning
cases. Their own README says they do not establish transport, deployment or live-provider behaviour, and that a
released lease is not proof of physical cleanup. A mapping here means: the CoCoLo side of the case's invariant
is checked by the named STD; it does not import local-routing's fixtures or claim local-routing conforms.

<!-- std:scenarios local_routing -->
| Case | Decision | STD | Check or reason | Evidence limit |
|---|---|---|---|---|
| `SC-01` | accepted | STD-31, STD-4 | A completed (end observed) attempt keeps its monitor slot until clean-up is observed; then it is freed. | Monitor slot bookkeeping only; not physical process-tree cleanup or account claim release. |
| `SC-02` | deferred | none | Durable unresolved state across a service restart needs a real service process (the scenario layer); CoCoLo's side is the `run_lost` / `run_lost_held` refusal of STD-28, whose shape only is checked in 0.1. | Shape of the refusal only; no restart is exercised. |
| `SC-03` | accepted | STD-30, STD-20 | Partial analogue. A second registration of the same attempt with another binding is `control_binding_conflict`; an identical one cannot rearm its timer. | Omits the scenario's own invariant, refusal of an identical durable duplicate (a second durable record of the same attempt); binding and timer checks stand in for it. In-process monitor; no concurrent race of account opens. |
| `SC-04` | accepted | STD-6, STD-20 | A cancelled run's fenced result is `cancelled`, `not-applicable`, `unverified`. | Fenced result built by `bridge._fenced_result`; no real child or unload. |
| `SC-05` | accepted | STD-20 | A repeated cancel starts no second stop and keeps the deadline; clean-up stays unconfirmed until observed. | Monitor stop bookkeeping; no physical signal count. |
| `SC-06` | accepted | STD-26 | An assignment wider than its parent grant is refused. | Contract validation only; no dispatch or attempt creation. |
| `SC-07` | deferred | none | CoCoLo 0.1 has no waiting acquisition queue for local leases; admission refuses instead. A waiting usage recovery that is cancelled is never resent (STD-25), which is the nearest CoCoLo behaviour. | Not a lease-queue check. |
| `SC-08` | deferred | none | Heavy-lease serialisation is local-routing's executor contract (6.7). | Out of 0.1. |
| `SC-09` | accepted | STD-25, STD-9 | Partial analogue. An interrupted resend fails and is never sent again; a fresh resend happens at most once; the original result is never rewritten as success. | Omits replay without a send (re-reading a recorded attempt must not send it again); only the recovery state machine is checked, no ledger replay. |
| `SC-10` | deferred | none | Foreign workload residency in a shared model daemon is local-routing's executor (6.7). | Out of 0.1. |
| `SC-11` | accepted | STD-1, STD-19, STD-3 | `unavailable` is not an outcome and not `cleaned`: with no live snapshot and a failed clock the attempt reads `unavailable` with `monitor_unavailable`. | Monitor view only; no residency observations. |
| `SC-12` | accepted | STD-30 | A request bound to another supervisor generation, scope or attempt is refused and changes nothing. | Control wire labels only; no recovery-proof records. |
| `SC-13` | deferred | none | Atomic durable terminal projection is a ledger transaction property; ledger contracts are not in 0.1. | Out of 0.1. |
| `SC-14` | accepted | STD-20, STD-25 | Partial analogue. No delay rearms a deadline (repeat cancel, identical re-register); a resend never starts before its reset time. | Omits refusal to start work whose deadline has already passed; only clock-driven rearm and resend timing are checked, no scheduler. |
| `SC-15` | accepted | STD-11, STD-17, STD-23 | Another major core version and any other host wire version are refused before any effect, with no fallback. | Version checks on the in-process core and host decoder. |
| `SC-16` | deferred | none | Local accounting against a project slot and a hardware grant is the future executor interface (6.7). | Owner planning case; out of 0.1. |
| `SC-17` | accepted | STD-31 | CoCoLo side: a passed deadline or a lost reply never frees an uncleaned attempt's slot. The local hardware eligibility part stays deferred (6.7). | Monitor slot only; physical reconciliation is not checked. |
<!-- std:end -->

## Open points for the C3 builder

- The plan text says the conformance flow is L19 (PLAN-0.4.0-v2.md:229, 746); `tests/e2e/requirements.json`
  names it L20 (L19 is the candidate pipeline). Register the suite's e2e check under L20.1.
- STD-16 needs the provider and model-family names from the installed registry; if they cannot be read without
  I/O at import time, read them inside the check.
