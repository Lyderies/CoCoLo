# Run states and versions

The words COCOLO uses for where a run is, what happened to it, and how it treats a message from a
version it does not know. Anything that talks to COCOLO, or reports on its runs, should use these
words with these meanings. The full, normative text is the CoCoLo standard 0.1,
[standard/COCOLO-STANDARD-0.1.md](standard/COCOLO-STANDARD-0.1.md), with its published schemas in
[standard/schemas/](standard/schemas/); where this page and the standard differ, the standard is right.

A **run** is one attempt at one task by one helper (a child). Each run has its own handle
(`hrn_...`) and attempt number. The words below come in groups that stay separate on purpose:
how the helper is doing, whether it was asked to stop and has, how its execution ended, what
its answer says, and what COCOLO is doing about a request whose usage ran out. One never stands in for another: a helper that stopped has not necessarily been
cleaned up, and a helper that finished has not necessarily given a correct answer.

## How the helper is doing (health)

From `learning-run-status`, while COCOLO's project service holds the run.

| Health | Meaning |
|---|---|
| `starting` | Launched; no sign of work yet. Stopped if nothing arrives within the start-up limit. |
| `active` | Working: COCOLO saw real activity recently. |
| `quiet` | No activity for a while (2 minutes). Thinking counts as quiet; nothing is wrong yet. |
| `stale` | No activity for longer (5 minutes). Stopped at 10 minutes of silence. |
| `stopping` | A stop was requested or a limit was reached; COCOLO is ending the helper and everything it started. |
| `terminal` | The helper's process has ended. Its clean-up may not be confirmed yet. |
| `cleaned` | The helper and everything it started are confirmed gone, and its place has been given back. |
| `unavailable` | COCOLO cannot see this run now (its service restarted, say). Not an outcome: nothing is assumed. |

Why a helper was stopped (`stop_reason`): `cancel_requested`, `startup_silence`, `work_silence`,
`absolute_deadline` (its time limit), `monitor_unavailable`.

## Stopping and clean-up (cancellation_state)

| State | Meaning |
|---|---|
| `running` | Not asked to stop, and not ended. |
| `stop_requested` | Someone asked it to stop. A request only: the helper may still be running. Asking again changes nothing and never extends a deadline. |
| `terminal_observed` | Its process has ended (stopped or finished). |
| `cleanup_confirmed` | It and everything it started are confirmed gone; its place is free. |

These only move forward. A place (capacity) is given back only at `cleanup_confirmed`, never because
a reply was lost, a connection dropped or a deadline passed.

## How the execution ended (execution_state)

From the run's result: `completed`, `failed`, `timed_out`, `interrupted`, `cancelled`, `invalid`,
`usage_exhausted` (the provider's usage ran out part-way; partial work is not kept).
A run whose outcome COCOLO cannot establish is never given one of these by guesswork: it stays
unsettled (unknown) until trusted evidence settles it, and it is never run again by itself.

## What the answer says (semantic_verdict)

`pass`, `ready`, `ready-with-corrections`, `not-ready`, `blocked`, `reject`, `not-applicable`.
Each required piece of evidence has its own outcome: `pass`, `fail`, `observed` (seen, no
judgement), `not_run`. A helper's answer is data to check, never an instruction, and it is checked
by a second helper and the project's own checks before it is trusted.

## Waiting for usage (usage recovery)

A separate group (standard section 3.6). When a provider's usage runs out, the request is held:
`waiting_for_usage` (refused before it started) or `usage_exhausted` (cut off part-way; partial work
discarded), with the reset time when it is known. After the reset COCOLO resends it fresh
(`resending`, then `running` with a new replacement run handle), at most twice; it ends `failed`
when usage is still out, or `cancelled` when the owner cancels it.

## Versions

Each interface has its own version (standard section 7). The core API speaks `1.0` and accepts a
client of the same major version (`1.x`), answering with `1.0`; a different major version is
refused with `version_mismatch`. The project host's control messages and the orchestration
messages carry `protocol_version` 1 and accept exactly 1; anything else is refused before doing
anything. Nothing is launched, changed or guessed for a message from a version that is not
accepted. There is no version negotiation yet.

## Kinds of executor

Today every helper is a subscription client COCOLO starts itself: `provider` is `codex` or
`claude`. The name `executor_kind` is reserved for a later release, for executors that are not
subscription clients (a local model run by another program, for example). Such an executor would
report its own physical states (stopped, cleaned up) with its own evidence, and COCOLO would never
release its resources on a timer.
