# G1 records and integration contract

`codex_agents.orch_goal.GoalStore(root, clock, caps=None)` owns the design's
`goal.json`, `steps.json`, `units.jsonl`, `evidence.jsonl`, `failures.json`,
`questions.jsonl`, `decisions.jsonl`, `log.jsonl`, and `ended.jsonl` files.
Questions/decisions here are bounded goal-local mirrors, not replacements for the
core's decisions. G3 will bridge the core decision and command streams.

`load()` returns the seven fields fixed by `tests/goal_support.py`. The public
record methods implement creation, draft approval, basic goal updates, step state,
blocks, evidence, answers, logs, failure counts, end retention, import and export.
`transaction()` is the locked read/modify/write boundary for G2/G3; its detached
mapping also contains `log`, `ended`, and `meta`. Do not call store methods from
inside it. Engine policy, command intake, stopping active children, routing,
check execution, ledger writes/outbox, sessions, events and scopes remain future
parts. `finish()` archives only after no running/opening units remain; it is not
the owner-facing stop command. `update()` currently covers the fixture contract's
text, ask-list and ceiling; later approved check/order changes use the transaction
boundary and enforce the same caps.

## Atomicity and versions

Two auxiliary local record shapes are new, both version 1:

- `meta.json`: `schema_version`, per-prefix monotonic `ids`, `ended_at` timestamps,
  and tracked generated `exports`. Goal ids never reset; other ids are goal-local.
- `transaction.json`: `{schema_version: 1, data: <complete bounded state>}`.
  Its durable rename is the logical commit. Flat-file publication follows; the
  journal is removed only after publication. Interrupted publication is replayed.

`load()` takes the shared `.records.lock` and reads a committed journal if present.
It never repairs/migrates records (creating a lock file is its only possible write).
The runner must call `recover()` before exposing raw flat-file readers after a
crash; during normal publication raw readers should use the same goal lock or a
single `load()` snapshot. S36c's file fields remain the G0/G4 contract; this unit
does not change core API code or its command protocol. A failed disk publication
raises with the committed journal available for replay; G3 must hold launches on
that error. An oversized transaction can still durably pause the previous state.

`upgrade()` explicitly adopts legacy unversioned flat files, takes an immutable
`<goal-directory>-before-s36b.json` backup, continues all existing id counters, and
rejects future versions. It is idempotent. `runner_archive` already recursively
backs up every regular runner file under byte/count limits; its upgrade/restore
now validates and upgrades goal directories too. Restore replays journals in its
private staging directory before publishing. Archive envelope/runner state
versions and ledger schema remain unchanged (ledger schema 15 in the authority;
this unit adds no ledger tables, columns, types or operations).

## Bounds and retention

Design caps: 40 steps, 40 checks total, 10 checks per step, 300-character titles,
5 blocks per step, 400 evidence, 200 decisions, 10 open questions, 50 failure
classes, 200 full units and 2000 log rows. Evidence/decision overflow pauses with
the previous records intact. Answered questions remain in decisions; callers
must consult both for ask-once policy. Failure counts use exact timestamp/count
bins over 14 days, coalescing equal timestamps without saturating counts.

Log overflow rolls the oldest quarter to count summaries per step. Finished
units become one-line rows beyond 200 full records. Additional lifetime bounds:
2000 total unit rows, with older summaries coalesced and evidence source units
protected; 128 ended rows, with five full goals and older one-line summaries that
expire at 90 days. Metadata tracks only retained goals. Whole state/journal size
is bounded to 8 MiB, including nested text and retained goals. Cap overrides may
lower accepted caps but cannot raise them. New count/byte/time sites are audited
in `tests/lifetime_caps.json`.

Imports are bounded to 128 KiB, parse the LOOP goal/step table, retain historical
statuses and done-when text, and create only a draft without fabricated evidence.
G2 must validate historical DONE claims against evidence before running an
approved imported goal. Markdown exports are generated beside the goal directory,
tracked for retention, and never read back. Only tracked generated exports are
deleted when their summaries expire or exceed the lifetime bound.

## Gate handoff

No provider CLI, Podman, network, socket listener, install, commit or .git write
is authorized here. The base already has a stale 0.8.77 runtime digest from S32
and S34; the primary must bump the version and record the combined S36b/S36c
runtime digest at the batch gate. Do not repin this worktree's partial runtime.

Primary socket reruns: `codex:tests.test_s32_runner_socket`,
`codex:tests.test_host_commands`, and `codex:tests.test_collector_stale`.
S36c owns its additional core API socket regression list. This worktree runs the
goal core tests in process (`GoalCase.start_service = False`).
