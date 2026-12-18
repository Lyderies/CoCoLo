# A2/A3 follow-ups (batch 0.8.87, decision 1047, lifecycle path C)

Code-writing builder exception (logged by the primary in NATIVE-LAUNCHES.md). Worktree cocolo-a23f, branch
fix/a2a3-followups, base afc8c409. Source: the CoCoLo review reviews/040-verifier-extras-run-20261205-001024
(worker result.json and verifier vresult.json; the verifier's corrections and additions are requirements here).
Out of scope: the COCOLO_TOKEN removal (A2-M1, its own unit) and the runner (A4-R/A4-T).

| ID | Severity | Finding (file:line at base) | Observable requirement |
|---|---|---|---|
| A2M2-1 | MED | host_commands.py:73-102, 808-815 (every PRIMARY_HOST_COMMANDS entry allowed user-wide); cli.py:1385-1423 (no primary-versus-child check); child_launch.py:104-108 (non-bridge app-server children get neither isolation switch) | (a) A CoCoLo child session cannot run any PRIMARY_HOST_COMMANDS entry (learning-review, learning-cancel-run, learning-record-host-result and the rest) through the protected runtime copy the owner's rule runs: every Codex model child that is not the primary carries the marker `COCOLO_CHILD_SESSION=1` (set by `child_launch`, the sole child boundary), and the protected copy refuses a primary-host command whose environment carries the marker, before any work. The runner path is the primary itself and is not marked; account observation (app-server, rate-limit read only, no turn) keeps its exact launch contract. (b) Non-bridge app-server Codex children never load the owner's config or execpolicy rules. |
| A3X3-1 | MED | spiral_records.py:653-665 (note_usage takes a future `observed`), :546-552 (write_project takes a future `checked_ms`), :676-682 (freshness skipped with a future reset) | A usage reading whose time is more than USAGE_CLOCK_SKEW_MS (60 s) after the caller's `now_ms` is refused: `note_usage` treats it as an unusable (unknown) reading, and `write_project(now_ms=...)` keeps the recorded reading. A stored reading dated beyond now + skew never outranks a genuine reading (it is replaced by it), so a future snapshot can never freeze later readings. When consumed, a future-dated entry is `stop` at the stop percentage and otherwise `unknown`, whatever its reset time. Fix round r1: the runner's `record project` (the only product writer) passes the real clock; a future-dated entry is judged before its reset, so a passed reset never turns a future stop into unknown. |
| A3X4-1 | MED (+ LOW verifier addition) | spiral_records.py:343-358 (malformed/duplicate launch rows dropped), :580-590 and :612-619 (the filtered history rewritten), :406-415 (corrupt state.json read as absent); service_record.py:463-466 (lease-binding failure hides the run); test_receipt.py:1304 (a tampered stored receipt is overwritten silently) | `read_launches` raises on any malformed retained row, a bad optional field or a duplicate launch id (strict, as the fixed review reader); `write_launch` and `close_orphans` then refuse and leave the file byte-for-byte; the spiral health check reports `spiral_input_invalid`. Intentional bounded-history truncation stays. `read_runner_state` returns None only when state.json is absent and raises for a corrupt one. `recording_status` counts a context whose lease binding cannot be read under `unrecordable["binding_unreadable"]` with a plain line, instead of skipping it. A stored receipt whose load is refused (tampered or unsafe) is kept aside as evidence (`<key>.unsound-<16 hex>`, at most MAX_UNSOUND_KEPT = 8; beyond that the save is refused and nothing is overwritten) and the fresh receipt reports it (`replaced_unsound` = the refusal reason). |
| A3X4-2 | LOW (batch 0.8.87 round 3, decision 1055) | test_receipt.py `_set_aside_locked`: past MAX_UNSOUND_KEPT kept receipts a further tampered receipt is refused until files are removed by hand | The owner's CLI command `cli.py kept-receipts --store <receipt folder>` lists every kept receipt with why it was kept (unsafe: a link or not a private regular file; tampered: not what was sealed here) and changes nothing; with `--move` it moves them (never deletes, never overwrites: a name the destination has stays in the store) into `--to FOLDER` or a dated folder `<owner state>/kept-receipts/<YYYY-MM-DD-HHMMSS>` only after the owner types yes (or passes --yes). The full-store refusal (`receipt_not_stored`) names the command (without any path). Nothing is removed automatically. Tests: tests/test_a2a3_followups.py KeptReceiptsCommandTests. Batch 0.8.87 merge with b0886r1 (one rule: nothing is ever deleted): the command also lists every receipt kept outside the store in `<store parent>/kept-receipts/<dated>/` (where the 0.8.86 upgrade moves an unusable or seal-failing older receipt whole; at most MAX_KEPT_LISTED named, the rest counted) and `--move` leaves those where they are; the default `--move` folder is created through the same private layout (`kept-receipts` and its dated folder 0700, owned, not links). Test: tests/test_audit_a3_records.py `test_the_owner_command_lists_a_receipt_the_upgrade_moved_aside`. Part B fix: the move is no-replace (hard link under the same name, which fails on any existing name, even one created during the move; the destination folder synced before the store name goes), and a destination on another disk (EXDEV) refuses in one plain line before anything moves. Tests: `test_a_file_created_in_the_destination_during_the_move_is_never_overwritten`, `test_a_destination_on_another_disk_stops_plainly_and_moves_nothing`. |
| A3X5-1 | LOW-MED | test_receipt.py:1312-1313 (up to 400 characters of runner refusal text copied) | A runner refusal becomes `test_run_refused` with a fixed message plus the runner's reason code only when it is in the allowlist RUNNER_REFUSAL_CODES (otherwise `other`); no runner-supplied text is copied. |

## Choices and why

- A2M2-1 (a): a narrow caller check in the CLI, not a rule change. The primary needs learning-review,
  learning-cancel-run and learning-record-host-result outside the sandbox (they reach the collector), so removing them
  from the user-wide rule would break the primary's own lifecycle, and tests/test_host_commands.py:478-479 pins that
  every PRIMARY_HOST_COMMANDS entry is allowed. A command the rule runs is a fresh process whose environment the model
  cannot change (session_guard.py:16-17); a compound command that unsets the variable is not matched by the prefix
  rule and runs sandboxed. Claude children never use the Codex execpolicy rule (and the copy already refuses a caller
  without CODEX_THREAD_ID), so the marker is set on Codex children only.
- A2M2-1 (b): `codex app-server` 0.169.0 rejects both switches (probe 2026-12-05: `error: unexpected argument
  '--ignore-rules' found`, same for `--ignore-user-config`; see also docs/requirements/0885-s1/CODEX-0.169-HELP.md),
  so adding them would stop every app-server launch. The equivalent is enforced at the boundary instead:
  `child_launch` accepts a Codex app-server model child only on the `gate` path with an isolated CODEX_HOME (set,
  absolute, not the account's `~/.codex`; the gate's own check refuses a `rules` or config layer there,
  codex_gate.py:513-543) or on the `observation` path (no turn: initialize and account/rateLimits/read only), and
  refuses app-server on every other path.
- A3X3-1: `write_project` gains `now_ms=None`; None keeps the earlier merge for direct library callers whose fixtures
  use a fixed future clock, and the consumption check plus the replacement rule keep any such entry from freezing
  later readings. The only product writer is the runner's `record project` (runner.py:2131); runner.py belongs to
  the A4-R/A4-T units, so passing `now_ms=int(time.time() * 1000)` there is left to the primary after A4-R merges.
- A3X4-1 receipts: tests/test_test_receipt.py:693-697 pins that a tampered receipt is retested and a fresh receipt
  issued, so the tampered bytes are kept aside rather than refusing the run. The one-time privacy migration's removal
  of unverifiable legacy receipts is a deliberate policy (review and verifier agree) and is unchanged.

## Not in this unit
A3-X1 (receipt verdict from candidate-controlled output) and A3-X2 (seal key beside the receipts): documented limits
/ 0.5.0 per the review. A2-M1 (COCOLO_TOKEN in child environments): separate unit.
