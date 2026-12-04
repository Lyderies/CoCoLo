# b0886r1 status (resume from here)

Worktree ~/Code/temp/cocolo-b0886r1, branch fix/b0886-r1, base batch/0886 1263498a. Brief:
reviews/040-batch0886-fix-r1/brief.md in the control project; verifier additions V1-V4 from vresult.json (primary message).

| Item | State | Evidence |
|---|---|---|
| R1 B0886R1-GATE | DROPPED (moved to the S53g round-2 builder) | probe findings in REQUIREMENTS.md |
| R2 B0886R1-HOOK-UPGRADE | done | root:test_publish_gate `test_an_older_installed_forwarding_hook_never_loops_with_the_new_tracked_hook` red (both subtests hung, killed by group at 10 s) -> green |
| R3 B0886R1-SEAL | done | codex:tests.test_audit_a3_records `SealCrashTests` (2 tests; interruption before and after the usage.json publish x restore/remove/unsealed, and the first sealed write) red (10 failing subtests: the restored lower record and removal authorised) -> green; spiral_records: pending record retained in the seal folder first, then usage.json, then the generation committed; a retained pending record is the current one; exact generation match otherwise |
| R4 B0886R1-GROUP | done | codex:tests.test_audit_a2 `LeaderlessGroupTests` (real setsid leader exits, its `sleep` keeps the group) red (claim finished service_ended at once) -> green; project_start `_child_alive`/`_proven`/`_stop_child`: an exited leader (reaped or zombie) with a live group keeps custody and the slot, never signalled, ends child_unverified once the group is gone; one existing assertion mapped (assertions.md). project_start_* modules: one TimeoutSlotTests failure in a loaded 7-module run, then 3/3 module passes alone |
| R5 B0886R1-HOME | done | codex:tests.test_result_diagnostics `AccountHomeAliasTests` red (alias spelling missing, stored summary kept it) -> green; host_paths.home_spellings adds the raw pw_dir |
| R6 B0886R1-UPGRADE | done | codex:tests.test_upgrade_0885_preservation (new, e2e stage, ~2.6 s): `git archive 7ef0adf5`, 0.8.85's own code and fixtures in a separate process make a ledger with an outstanding claim, a raw receipt with a literal private command and its sealed envelope, an unsealed usage record and a review history; this build backs the ledger up (check_inventory before and after), opens and migrates it and settles the claim (service_ended, no signal), shows the receipt redacted, loads, verifies and reuses it (no new run), reads the usage and seals it on the runner's next reading, reads and extends the reviews. Evidence journey: green at first run (no defect on this path). First attempt found that a receipt reuses only with the envelope it was made for (key binds envelope_digest), as designed. Plus the consistent A3 fixture (assertions.md). Not covered: a full setup World install of 0.8.85 (the D-UPD-1 journey stays on 0.8.84) |
| V1 CHANGELOG | done | CHANGELOG.md 0.8.86: EN-10, PG-18..21, A2-M1 and this round's fixes in plain words (codex:tests.test_b4m_compatibility OK) |
| V2 skipped legacy receipts | done (moved aside, not deleted: primary amendment) | codex:tests.test_audit_a3_records `test_an_older_receipt_the_upgrade_cannot_rewrite_is_moved_aside_whole_never_deleted` and `test_the_upgrade_marker_waits_until_the_move_is_confirmed_and_a_failed_move_is_retried` red against the delete version (3 errors, 1 failure) -> green; test_receipt `_keep_aside`: hard link into `<store parent>/kept-receipts/<YYYYMMDD>/` (never overwrites; `.N` name instead), chmod 0600, fsync both folders, then unlink from the store; one stderr line (home shown as ~); KeptAsideError leaves it in the store and skips the marker. These two tests replace this round's earlier delete tests (7ce7be06, never on the batch). Extended (primary): a receipt that fails its seal (`not found.ok`) is moved aside the same way instead of deleted: `test_an_older_receipt_that_fails_its_seal_is_moved_aside_whole_never_deleted` red (deleted) -> green |
| V3 reviews.jsonl lockout | done (proof + owner repair entry, no code) | see "V3 proof" below; docs/troubleshooting.md entry `spiral_input_invalid` (move the file aside, never delete) |
| V4 seal root | done | codex:tests.test_audit_a3_records `SealRootTests` red (a snapshot with another --state-root sealed first; the runner then answered USAGE LIMIT) -> green; write_project never starts the seal (only the runner, whose `run` requires --state-root); another root after the seal fails verification and writes no usage |

## R2: the owner's current installed copy (0c867d7b), read only
~/.config/codex-claude-agent-orchestration/publish-gate/hooks/pre-commit (installed 0c867d7b) runs the protected copy
`publish_gate_hook.py 0c867d7b... pre-commit` directly and never names `.githooks/pre-commit`. With this checkout: when
core.hooksPath is the installed folder, git runs it and the tracked hook is never involved; when core.hooksPath is
`.githooks`, the tracked hook forwards once (it sets COCOLO_PUBLISH_GATE_FORWARDED) to the installed hook, which runs the
protected scanner and does not come back. No loop, no refusal. Only the design-A format (cc964238 installer; the brief's
"0.8.85 format": 0.8.85 itself, 7ef0adf5, had no installer and its tracked hook ran the scanner directly) is refused.

## Not defects (no code)
- Runtime digest: the pin 60b7e148 (refreshed after A2-M1 on the batch) NO LONGER matches after this round: runtime files
  host_paths.py (R5), project_start.py (R4), spiral_records.py (R3/V4) and test_receipt.py (V2) changed, and
  codex:tests.test_runtime_release reports the current runtime as cf2039b339b5460a12b4a81ba5f3ed33d38127026a59d50c262a338f0d34cd10 (after the V2 move-aside changes).
  Not refreshed here (brief: the primary refreshes it, with test_runtime_release and test_verified_bytecode).
- Full run on 1263498a passed 812/0 (primary).

## V3 proof: no 0.8.85 (or earlier) CoCoLo writes a row the strict reader refuses
reviews.jsonl was introduced in e9eda0c8 (S35 round 2, 2026-12-03). Its only writer is `spiral_records.write_review`
(called only from review_runner.record_round). The bytes of `_review_row`, `write_review`, `MAX_REVIEW_*`, `_version`,
`_identifier` and `_publish` are identical at e9eda0c8 and 7ef0adf5 (0.8.85) (same md5 of the extracted functions), and
health_spiral_drift.py (STEP_ID, _is_ms, MAX_ROW_BYTES, _read_bounded) is unchanged from e9eda0c8 to HEAD.
write_review keeps only rows that `_review_row` accepted plus a new row that `_review_row` accepted, caps the file under
MAX_REVIEW_BYTES (so the reader never cuts it), and publishes the whole file by temp + fsync + rename under the lock.
The strict reader now uses the same `_review_row`. So every history any CoCoLo version wrote reads strictly; a refused
row can only come from an edit outside CoCoLo or disk damage, which A3-REVIEW-CORRUPT refuses by design. Also,
record_round never stops a review when its record cannot be written (it returns False); only the history stops growing
and the health check reports spiral_input_invalid. The owner repair (move aside, never delete) is in
docs/troubleshooting.md. B0886R1-REVIEW-REPAIR in tests/requirements/b0886r1.json is therefore removed (no code).

## Test runs (this round; named modules only, TMPDIR=/private/tmp/b0r1, COCOLO_SKIP_REAL_PODMAN=1)
- parallel_tests --module codex:tests.test_upgrade_0885_preservation codex:tests.test_audit_a3_records
  codex:tests.test_audit_a2 codex:tests.test_result_diagnostics root:test_publish_gate: 115 units, failed_units [],
  metadata_errors [], 18.7 s elapsed.
- unittest, each OK: codex test_review_runner (with result_diagnostics, 69), test_b4t_native_kill + test_b4t_takeover (57,
  46 s), test_project_start_stranded x3 alone, test_project_start_* 7 modules (32, 148 s; one TimeoutSlotTests failure in
  that loaded run, then 3/3 module passes alone), test_s35_health_spiral + test_s35_spiral_git (with a3_records 67),
  receipt modules test_test_receipt, test_cleanup_receipt_lifetime, test_launch_receipts_layout,
  test_project_qa_check_receipts (83, 52 s), test_b4m_compatibility. ruff clean.
- Expected failure left for the primary: codex:tests.test_runtime_release (digest pin, above).
- Not run (primary): `--affected 1263498a` and the audits list.

## For the 0.8.87 merge (done on batch/0887, see docs/requirements/batch0887/STATUS.md "Merge of batch/0886")
0.8.87's A3X4-2 `cli.py kept-receipts` owner command (lists/moves kept receipts after "yes") must be reconciled with this
round's layout at the 0.8.87 merge: test_receipt moves unusable or seal-failing older receipts to
`<receipt store parent>/kept-receipts/<YYYYMMDD>/<key>.json` (a taken name gets `.N`), folders 0700, files 0600
(`KEPT_FOLDER`, `ReceiptStore._kept_folder` / `_keep_aside`).

## Seam round (fix/b0886-seams from batch/0886 60968952)
- codex:tests.test_lifetime_cap_guard: the seal change moved/added limit checks. `_retained` is one range check again
  (`MAX_GENERATION - (1 if pending else 0)`); registry keys follow the moved checks (`_usage_record` -> `_checked_providers`,
  `_verified_generation` -> `_check_seal`, same checks); new `spiral_records.py::_publish_usage` (bytes) with its
  past-the-limit test `test_a_usage_record_over_its_size_limit_is_refused_before_anything_is_written` (nothing written:
  neither usage.json nor the pending copy); the `_kept_folder` hit was a docstring `<YYYYMMDD>` (reworded). Guard unchanged.
- codex:tests.test_health_monitor HM_0_5: expected checks gain `enforcement` (D1064), mapped in docs/requirements/s53g/assertions.md.
- Runtime changed (spiral_records.py, test_receipt.py docstring): digest refreshed in place, ed6105d8 -> c62db00c
  (runtime-releases.json 0.8.86; 0.8.86 installed nowhere); test_runtime_release + test_verified_bytecode OK.
