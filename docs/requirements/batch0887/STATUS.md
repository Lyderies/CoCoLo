# Batch 0.8.87 seams: status

State: round 1 (seams S1-S3), round 2 (brief-r2.md: 11 failed units of the affected run on 1263498a, then the
0.8.87 bump) and round 3 (brief-r3.md: A4T-5, A3X4-2) DONE, committed on batch/0887. Not pushed, not installed.
Rounds 2 and 3 are at the end of this file.
(runner_transport.py and a child_launch.py comment changed: the primary refreshes it at merge).

## Changes
- S1 product: adapters/runner_transport.py `CHILD_ENV_COMMON` includes `child_launch.CHILD_COCOLO_VARIABLES`.
- S2/S2b tests: test_s1_child_launch sweep fixture (gate CODEX_HOME), exact child-session exemption, both-barrier
  disabled-filter control + defence-in-depth assertion, new child-session negative controls (assertions.md A1-A4).
- S3 test fixture: test_container_machine_wiring config names its workspace base (assertions.md A5).
- Docs: child_launch.py marker comment; a2m1/REQUIREMENTS.md kept-variable row for COCOLO_CHILD_SESSION.

## Red on 54ac9760 -> green
- codex:tests.test_s1_child_launch: 2 failures + 2 errors -> 12/12 OK (after S2 fixture: 1 failure, the disabled-filter
  control, seam S2b, then green).
- codex:tests.test_container_machine_wiring: 9 errors (native; on base too) -> 36/36 OK.

## Module runs (scripts/parallel_tests.py --module, COCOLO_SKIP_REAL_PODMAN=1, metadata_errors [] each), all green
test_s1_child_launch, test_s1_launch_inventory, test_a2a3_followups, test_audit_a4r_runner, test_a4t_custody,
test_audit_a4d_driver, test_container_launch_journal, test_host_commands, test_host_commands_cli, _cli_2,
_own_root_a, _own_root_b, test_s26_container_dispatch, test_container_recovery, test_container_machine_wiring,
test_container_runtime, _2, _3, test_container_stop, test_container_machine, test_health_containers, test_s32_runner,
_git, _lifetime, _records, _socket, _usage, test_s32_round2, _round3, _round4, test_owned_execution,
test_bridge_contract_boundary, test_s17c_installed_catalogue, test_audit_a2, root:test_s1_launch_metadata,
root:test_generate_test_metadata. Catalogue regenerated twice: byte-identical and unchanged (sha256 0ffe0e45...bf6e).
ruff clean.

## For the primary
- `--affected 54ac9760` before merge/install (runner_transport and child_launch are widely imported).
- The S26 builder's module runs were sandboxed (host scratch base None); natively test_container_machine_wiring
  differed. Other S26 sandbox-only greens may hide the same host dependency: the affected run will show them.

# Round 2 (brief-r2.md) and the 0.8.87 bump

Base a6dd376b. Each failed unit of the affected run (scrubbed logs: control project reviews/040-batch0887-seams/fail2/)
was resolved by requirement; assertion changes are mapped in assertions.md A6-A13.

| Log | Unit | Cause (confirmed) | Fix | Commit |
|---|---|---|---|---|
| 69, 211 | test_hold_lifecycle C3 | S26 S20-6 admission needs the selected login; the C3 fixture had none (nor the run network production always has) | fixture: login_names + the C4 fake network engine (A6) | afd70d2d |
| 230, 256 | settlement driver B4-4, recovery r1_M2 | not A4-D: S26 MED-2 recovers the gone container's login by `entry['container_name']` before settling; the minimal fixture entry had no name (KeyError -> back-off). Product right on both sides | fixture entries name their container (A7) | afd70d2d |
| 231 | b2 round 2 altered delivery | A3X4-1 counts `binding_unreadable` instead of hiding the run | expectation mapped old -> new (A8) | afd70d2d |
| 545 | publish gate PG-4 | the S26 line committed 56 raw evidence files | backed up to ~/CoCoLo-backups/2026-12-05-s26-raw (MANIFEST.sha256; cmp and shasum -c, 56/56), git rm by name, summaries in s26/STATUS.md; known_exceptions unchanged | 205f6f1e |
| 688 | test_s26_container_dispatch | S26 component module imports two scenario modules whose import probes real podman; the worker refuses the process (S26 builder ran with COCOLO_SKIP_REAL_PODMAN=1) | real_probe.process_free_worker(): no probe in unit/component workers (A9) | f08e5c06 |
| 692 | test_run_driver_retries M11 | S26 read the route's provider at registration even in process mode | product: admission only in container mode (S26-OFF) (A10) | f08e5c06 |
| 624 | test_lifetime_cap_guard | 9 new limit sites (A4-R, A4-T, A4-D, A3X4-1) and one moved | registry entries; A4R-8 re-send count now ends with its answered question (new test red -> green); A4R-5 events-log test (A11) | c173159a |
| 628 | test_s35_health_spiral R2-H3 | A4D-4 writes the review record in `finish`, not `verify` | fixture runs `finish` (A12) | c173159a |
| 728 | test_runtime_release | batch not bumped | 0.8.87 bump below | bump commit |

## 0.8.87 bump (mirrors 852ea2bd)
- VERSION 0.8.87. runtime-releases.json: new 0.8.87 entry `58e31e13f763ddb36a541df80fe4e0645b6c30799a12887b9f35556ce988520c`
  (COLLECTOR_RUNTIME_DIGEST computed from packages/codex-agents with PYTHONPATH=tests:../../scripts after `import tests.support`,
  as batch0886/STATUS.md describes); the 0.8.86 entry is byte-identical to 1263498a (`60b7e148...`).
  To refresh after a later runtime change (0.8.87 is installed nowhere): recompute the same way, replace the 0.8.87 entry,
  rerun tests.test_runtime_release and tests.test_verified_bytecode.
- Claude previous-releases.json gains 0.8.86 (source 1263498a); its files equal the HEAD bundle (Claude package unchanged
  since 1263498a), so bundle_sha256 stays eb34209d...; packaging.py provenance note and the catalogue count 46 -> 47 (A13).
- Floor pins 0.8.86 -> 0.8.87: test_b4t_native_p69, test_b4t_takeover_store (FloorTests test renamed to add 0886; the
  stale check name removed from the catalogue by hand, as GEN-1 keeps committed names), tests/fixtures/b4t/README.md.
- CHANGELOG 0.8.87: S26 (off), A4-D, A4-R, A4-T custody, A2/A3 follow-ups.

## Module runs (scripts/parallel_tests.py --module, one at a time, COCOLO_SKIP_REAL_PODMAN=1 unless noted; all green, metadata_errors [])
test_hold_lifecycle 9, test_account_settlement_driver 19, test_account_settlement_recovery 12,
test_b2_service_outcome_round2 45, test_s26_container_dispatch 33 (also WITHOUT the skip variable: the 688 case),
test_run_driver_retries 34, test_container_runtime 64, test_run_network 49, test_container_launch_journal 32,
test_container_recovery 31, root:test_publish_gate 37, test_audit_a4r_runner 40, test_lifetime_cap_guard 7,
test_s35_health_spiral 51, test_a2a3_followups 13, test_audit_a4d_driver 13, test_runtime_release 3,
test_verified_bytecode 47, test_s17c_installed_catalogue 31, claude:test_previous_release_catalogue 14,
test_b4t_takeover_store 52, test_b4t_native_p69 3, test_s14g_hold_queries 11, root:test_generate_test_metadata 8,
root:test_test_framework 45, root:test_s33d_terminal_release 17. Each 13-27 s wall. Catalogue regenerated twice
byte-identical after the bump (sha256 1fff62e4...f299). ruff clean. No affected or full run (the primary runs it):
test_project_driver (project_driver.py changed; ~664 s) was not run.

## For the primary / owner
- A3X4-1 `_set_aside_locked` and A4-T `snapshot()` slicing: both resolved in round 3 (A3X4-2, A4T-5) below.

# Round 3 (brief-r3.md, decision 1055): A4T-5 and A3X4-2

## A4T-5 (runner_proc.py)
- `snapshot()` past CUSTODY_GROUPS_MAX writes `truncated: {limit, groups}`; `outstanding()` then adds an unknown entry
  (pid 0, plain reason "... records at most N ..."), so begin_session/_replacement_allowed block (cleanup_failed) until
  the record is whole again. `restore()` turns a cut record into an unknown entry for good (first, written back as
  `unverified`, survives the next restart); `release_check()` refuses a cut record ("... was cut at N process groups ...").
- Tests (tests/test_a4t_custody.py TruncatedCustody, limit patched to 2, real groups ended by the test):
  `test_a_snapshot_past_the_group_limit_says_so_and_custody_is_unknown` and
  `test_a_restored_cut_record_blocks_every_session_and_release_custody_refuses`: both red on 11392eda (no `truncated`;
  release-custody released a cut record) -> green.
- Not covered: descendants per group stay capped at CUSTODY_DESCENDANTS_MAX (1024) without a marker (a4t-custody/REQUIREMENTS.md).

## A3X4-2 (test_receipt.py, cli.py)
- `cli.py kept-receipts --store <folder>` lists each kept `.unsound-*` file with why (unsafe / tampered, rechecked
  without following links) and changes nothing; `--move [--to FOLDER] [--yes]` moves them (rename; never deletes, never
  overwrites, refuses a folder inside the store) into FOLDER or `<owner state>/kept-receipts/<YYYY-MM-DD-HHMMSS>` after
  the owner types yes. Full-store refusal keeps `receipt_not_stored` and now names the command (no path in the message).
- Tests (tests/test_a2a3_followups.py KeptReceiptsCommandTests, 4): red on 11392eda (unknown subcommand; generic
  refusal) -> green.

## Registrations
- Requirement IDs A4T-5 (tests/requirements/a4t-custody.json) and A3X4-2 (a2a3-followups.json); catalogue regenerated
  twice byte-identical (sha256 8a5ca565...a594). lifetime_caps.json: snapshot, _why_kept, _set_aside_locked end (A15).
  test_host_commands OWNER_COMMANDS + kept-receipts (A14). 0.8.87 runtime digest refreshed in place to
  `65dade3306f46ddbf037e6a9e33ee86fc066b975356ef0575df966d24b285527` (0.8.86 entry unchanged from 1263498a).

## Module runs (scripts/parallel_tests.py --module, one at a time, COCOLO_SKIP_REAL_PODMAN=1; all rc 0, metadata_errors [])
test_a4t_custody 21 s, test_a2a3_followups 16, test_test_receipt 24, test_audit_a3_records 15, test_lifetime_cap_guard 15,
test_runtime_release 14, test_verified_bytecode 23, test_host_commands 27, _cli 23, _cli_2 34, _own_root_a 33,
_own_root_b 37, test_hg_cleanup 14, test_rsf_s6_classify 22, test_s32_runner 15, _git 16, _lifetime 19, _records 14,
_socket 15, _usage 14, test_s14g_hold_queries 16, test_s17c_installed_catalogue 14, root:test_generate_test_metadata 21,
root:test_test_framework 15, root:test_s33d_terminal_release 13. ruff clean. cli.py, runner_proc.py and
test_receipt.py are runtime files: the primary's `--affected 11392eda` run is still needed.

# Round 3b (primary, A4T-6): the per-group descendant cap
- ProcGroup.record past CUSTODY_DESCENDANTS_MAX marks the group (`descendants_truncated`); outstanding() adds an unknown
  entry for it; RecordedGroup keeps the mark (unknown for good, written back); release_check refuses it.
- Tests tests/test_a4t_custody.py TruncatedDescendants (cap patched to 1, a real leader with two children reaped by
  verified identity): red on 63ba4003 (no mark; release-custody released) -> green. assertions.md A16.
- 0.8.87 runtime digest refreshed in place to f56c24484cbc8873710391a4417937a20ec80bc03f8666744de55bd12c4306e2 (0.8.86
  unchanged). Catalogue twice byte-identical (33797a06...e6ab). ruff clean.
- Module runs (foreground, one at a time, rc 0, metadata_errors []): test_a4t_custody 21 s, test_runtime_release 13,
  test_verified_bytecode 23, test_lifetime_cap_guard 15, test_s32_runner 15, _git 16, _lifetime 19, _records 14,
  _socket 16, _usage 14, root:test_generate_test_metadata 21. --affected left to the primary.

# Merge of batch/0886 (fix round 1 + S53g round 2, 60968952) into batch/0887 (brief reviews/040-batch0887-int2)
- Merge commit cb9800ac. Conflicts: catalogue JSON by tools/jsonmerge3.py (test-requirements.json regenerated twice,
  byte-identical); runtime-releases.json 0.8.86 = batch/0886's value exactly, 0.8.87 refreshed in place;
  lifetime_caps.json and docs/troubleshooting.md keep every entry/section of both sides; test_receipt.py keeps both
  sides' constants and classes.
- Reconcile (one rule: nothing is ever deleted): `cli.py kept-receipts` lists the A3X4-1 `.unsound-*` receipts in the
  store AND every file kept outside it in `<store parent>/kept-receipts/<dated>/` (b0886r1's upgrade moves;
  `ReceiptStore.moved_aside`, at most MAX_KEPT_LISTED named, the rest counted; lifetime_caps `test_receipt.py::moved_aside`
  read_only). `--move` moves only the in-store ones; the default destination `<owner state>/kept-receipts/<date-time>/`
  is created by the same `private_kept_folder` helper as b0886r1's `_kept_folder` (both levels 0700, owned, not links).
  The dated folder NAMES still differ (b0886r1 `YYYYMMDD` beside the store; A3X4-2 `YYYY-MM-DD-HHMMSS` under the owner
  state): both are pinned by existing tests (test_audit_a3_records `^[0-9]{8}$`, test_a2a3_followups
  `^\d{4}-\d{2}-\d{2}-\d{6}$`), so unifying the name format would change an existing assertion: left for the primary.
  DECIDED (primary): keep both formats, no assertion changed. They name different moves: the upgrade's automatic move
  beside the store (`YYYYMMDD`) and the owner's manual `--move` under the owner state (`YYYY-MM-DD-HHMMSS`); the
  command lists both.
- New test (tests first, c45dfea0): test_audit_a3_records
  `test_the_owner_command_lists_a_receipt_the_upgrade_moved_aside`. No existing assertion changed or removed.
- 0.8.87 runtime digest refreshed in place (0.8.86 unchanged).
- Red -> green: the new test on the merge's test_receipt.py: ValueError (the moved receipt is not listed) -> OK.
  First green attempt failed test_a2a3_followups `..._moves_them_only_after_confirmation_...` (the owner state did not
  exist; the old makedirs created it): the command now creates a missing owner state 0700 as before -> green.
- Module runs (parallel_tests.py --module, one at a time, COCOLO_SKIP_REAL_PODMAN=1, rc 0, metadata_errors []):
  test_audit_a3_records 19 s, test_a2a3_followups 17, root:test_s53g_enforce 21, _install 35, _lifecycle 34.
  After the primary's release: root:test_s53g_enforce_r2 35 s, root:test_publish_gate 34, codex:tests.test_runtime_release 14
  (rerun 14 after the last digest refresh), codex:tests.test_verified_bytecode 25, root:test_generate_test_metadata 22:
  rc 0, metadata_errors [].
- codex:tests.test_lifetime_cap_guard FAILS (16 s), 9 registry problems, none from this reconcile:
  - spiral_records.py `_retained`, `_usage_record`, `_verified_generation`, `_check_seal`, `_checked_providers`,
    `_publish_usage`: batch/0886's own seam commit 2bb817c0 registers them; it comes in with the primary's next merge.
  - runner_proc.py `record` (2 checks, 1 listed), `release_check` (2, 1 listed) and a new `__init__` site (2): already on
    the pre-merge head 83be330f (A4-T custody fix round 1, 547a9b6f, lines 895/906/1287 and 185/1160): the A4-T owner or
    the primary registers them (ends + past-limit tests).
    DONE (primary asked this builder): `record` restructured into one helper `_listed_descendants` (both record
    methods), `release_check` 2 checks and RecordedGroup `__init__` 2 checks listed as validation (assertions.md A17).
    test_lifetime_cap_guard now fails only on the six spiral_records entries (2bb817c0); test_a4t_custody 23 s and
    test_runtime_release 15 s rc 0, metadata_errors []. 0.8.87 digest refreshed in place.
  - test_receipt.py `_kept_folder`: its docstring's `<YYYYMMDD>` matched the guard's pattern; fixed here with the exact
    text of 2bb817c0 (so that merge is clean). 0.8.87 digest refreshed in place again.

# Merge of the published 0.8.86 (batch/0886 0f80f0d8, after the decision-1069 history rewrite) into batch/0887
- Merge commit c28632f9: seams (spiral_records lifetime-cap entries), round 2 (S53g switched off, decision 1067; 0.8.87
  never touched the S53g files since the merge base, so it is off here too), doc correction. Conflicts: test_receipt.py
  keeps 0.8.87's `_kept_folder` (private_kept_folder) and `moved_aside` (0.8.86's crash-durable `_keep_aside`, N1,
  merged cleanly); test_audit_a3_records.py keeps both sides' tests; runtime-releases 0.8.86 = 9d0d760f (batch/0886),
  0.8.87 refreshed in place. test-requirements.json regenerated twice, byte-identical.
- Module runs, one at a time (rc 0, metadata_errors []): test_lifetime_cap_guard 15 s (now fully green),
  root:test_s53g_enforce 18, _r2 34, _install 34, _lifecycle 33, root:test_publish_gate 32, test_audit_a3_records,
  test_runtime_release 14, test_verified_bytecode 23, root:test_generate_test_metadata 22. ruff clean.
