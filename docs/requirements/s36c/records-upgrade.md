## Round 3 intake correction

Proposal requests now use per-kind field allow-lists and store caller payload only in `body` with `untrusted:true`. The core assigns every envelope field. Original and money-cleaned request sizes are bounded before any intent (512 bytes reserved for the envelope). See R3-requirements.md for exact fields, types and caps. Existing rows are retained byte-for-byte until ordinary terminal retirement; no migration or command-enum change is introduced. The runner must handle the labelled body contract and validate proposal semantics before applying anything. The existing archive/upgrade round-trip test still covers all intake bytes and ID continuity.

# Goal intake record rules

S36c implements the G0/design shapes, without changing a database schema or the
runner's canonical goal/step/evidence records. Newly written intake:

| Record | Shape and ownership | Bounds and retirement |
| --- | --- | --- |
| `goal/proposals.jsonl` | `{id:P-n,kind,by:orchestrator,ts,state:open,op,...proposal}`; core accepts, runner applies/refuses | 100 open, each request ≤8192 serialized UTF-8 bytes; intake retains at most 100 terminal rows. Applied/refused rows release capacity. Nothing drops an open proposal. |
| `commands.jsonl` | Existing v1 command envelope; goal actions keep the full `goal.*` method in `action` and request body in `params` | Existing runner command generation retirement applies; core never rewrites this stream. `goal.import` markdown ≤256 KiB; other request bodies bounded too. |
| `ids.json` | Existing C/P/Q high-water counters; proposals share P with context pushes | Fixed key set; atomic monotonic allocation under the records-directory lock; retention never reuses a proposal id. |
| `events.jsonl` | Existing v1 envelope with four new allow-listed kinds | Existing event retention; core accepts no additional arbitrary event data. |

All proposal admission/retirement is serialized with the existing exclusive flock
on the records directory. **Runner contract:** when applying/refusing proposals,
use that same directory lock as well as the append file lock. The runner remains
responsible for goal transitions, command acknowledgements, ended-goal retention
(5 full plus 90-day summaries), and rolling goal logs (2000). Core reads enforce
40 goal checks/steps, 10 step checks, 5 blocks, 300-character step titles, 200 units,
400 evidence rows, and 200 log rows per page from the newest 2000-row tail.

No migration is necessary for projects without goal intake: absence is supported,
commands append normally, a first proposal creates its leaf file in a runner-created
goal directory. Readers report unavailable when canonical goal files are missing.
Malformed/cut proposal intake fails closed without truncation. Existing unversioned
runner state still uses the S32 backed-up upgrade to version 1; it does not rewrite
goal intake. Future runner versions are refused by the existing archive code.

`runner_archive.backup/restore` recursively preserve goal intake, commands, events,
and ids byte for byte, with existing per-file/archive bounds, digest verification,
private staging, no-replace publication, and symlink refusal. No goal-specific file
allow-list is needed. The archive is an explicit owner artifact; its retention is
owner-controlled, as before. Upgrade creates its pre-upgrade archive before writing.

Evidence: `GoalIntakeBoundaries.test_goal_intake_backup_restore_upgrade_preserves_bytes_and_ids`,
`test_proposals_continue_after_runner_applies_more_than_three_caps`,
`test_two_services_share_the_open_cap_and_ids`, plus all `test_s32_runner_records`
checks and `test_lifetime_cap_guard`. Record-family search found the S32 archive
tests are the file-record backup/restore/upgrade enumerator. SQLite/project/ledger
backup families do not read these files; no SQLite record type, reason enum, or
collector operation changes in this unit.
