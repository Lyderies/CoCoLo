# Runner records and upgrade rules

S32 introduces file records under `<project>/.orch`; the project database's
existing S3 orchestration checkpoint, continuation, and handoff formats are reused.
No database table, column, schema version, operation or reason enum is added.
`orchestration.checkpoint` now accepts null counters, which snapshots already
support: recording resume state must preserve unknown usage instead of inventing zero.
Existing known monotonic totals are preserved by the writer when null is supplied.

| Record | Version / ownership | Bound and end |
|---|---|---|
| `.orch/state.json` | `runner_schema_version: 1`; runner lock | Current state replaces itself. At most 200 pending owner messages of 4000 characters; they leave when their delivered turn ends. Held text, inbox inode/offset, command fingerprint/offset and owed acknowledgements are saved together. Handoff timestamps keep 24h; crash timestamps keep the policy window. |
| `.orch/lifetime.json` | `schema_version: 1`; same runner lock | 65536 bytes; one current S3 cursor/session identity and one exact pending request. Save before exchange, clear after adoption. Restart replays the exact saved request. |
| `.orch/records/state.json` | Existing RT-18 state; additive `run_counts` and `usage` projections | Step/activity fields 500 chars; 50 units, 50 questions, 20 decisions; children 2000 chars. Reports use the same product orchestration and read-only usage-report readers. Missing reports overwrite the projection with `unknown`. |
| S3 `resume_state` | Existing sealed checkpoint record | 2048 canonical UTF-8 bytes, checked by S3. Runner bounds per-field summaries and sheds old summary decisions/activity if necessary; full pending owner text stays in runner state. Successor packets carry the current handle/sequence and sealed state. |
| `.orch/records/handoffs/h-N.json` | Existing RT-18 `version`, `kind` | 128 records total; last 3 full by default, older records become 400-character summaries and then retire. Latest numeric version is preserved. Packet <=12000 UTF-8 bytes, rebuilt without the export. |
| `.orch/handoffs/handoff-N.md` | Optional export, never resume authority | Latest 128 exports. Allocate by greatest retained numeric name, so retention cannot reuse an existing name. |
| activity/messages/acks/history/diffs | Ported RT-18 core records | Atomic append then retention: default 500 rows; stop history 2000; text 500, messages 2000, diff 60000 bytes; 20 diffs, 200 files, 10 commits, 8 worktrees. |
| `.orch/events.jsonl` | Diagnostic, not authoritative | At 1MiB, retain the newest 500 rows. |
| owner inbox / command stream | Producer directory lock + saved intake | Owner inbox retires saved consumed bytes and persists inode identity so interruption after rename cannot skip unread text. commands.jsonl is the append-only API-23 audit trail and is never rewritten or retired. Intake advances a durable offset and fingerprint, retires only logical id windows, and retains two id generations after durable acknowledgements. Every audit append holds the producer directory lock. |
| core inbox/deliveries/events/queries/tokens | Existing core API formats | Existing core limits/read bounds and TTL apply. Runner delivery records only accepted blocks; API messages remain JSON-quoted untrusted data and never become owner decisions. |

`runner_archive.backup(directory, target)` takes the stopped-runner lock and
writes a private, digest-checked format-1 JSON snapshot. Locks, pid files and stray
temporary files are excluded. Bounds: 2048 files, 32MiB each, 64MiB total raw data, 128MiB serialized envelope. The writer checks the same envelope bound the reader accepts; UTF-8 is preserved without ASCII expansion.
Symlinks/special files and overflow are refused before publication. Backups are
explicit owner artifacts; retention is the owner's choice, not an accumulating
runtime table. Back up the project database through its existing backup path as
well: a runner archive does not replace the S3 database backup.

`runner_archive.upgrade(directory)` accepts legacy unversioned a92d479/5ecceb0
runner state, takes a sibling `<directory>-before-s32.json` copy before editing,
and migrates command ids, offsets, held owner text and pending acknowledgements.
Unknown versions refuse unchanged. The normal `orch run` invokes this before
acquiring its lifetime process lock; an active runner is refused.

`runner_archive.restore(source, destination)` accepts only a checked version-1
archive, stages in a private sibling, upgrades legacy state there, rebinds the
owner inbox's inode identity while preserving its offset, then publishes with
no-replace rename. Destination must not exist. Restore a matching project
store separately; a stale S3 cursor conflicts rather than forging a new sequence.
Tests: `tests.test_s32_runner_records`, the lifetime byte-bound and capacity tests,
and `tests.test_s32_runner.test_consumed_owner_inbox_is_retired_and_restart_keeps_held_text`.
