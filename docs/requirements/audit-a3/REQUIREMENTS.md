# Audit A3: stored records and privacy (AUDIT-0.4.0-since-1124.md part 2)

Code-writing builder exception (logged by the primary in NATIVE-LAUNCHES.md). Worktree cocolo-audita3, branch
fix/audit-a3, base 7ef0adf5 (installed 0.8.85). Source: the CoCoLo audit packet reviews/040-audit-a3-records
(worker result.json and verifier vresult.json of run 20261204-222402). Lifecycle path C (stored formats).

| ID | Severity | Finding (file:line at base) | Observable requirement |
|---|---|---|---|
| A3-RECEIPT-PRIVACY | HIGH | test_receipt.py:1144-1150, 1222-1227, 932-933: raw stdout/stderr tail and literal command stored and exported | A new receipt's `output_tail` holds only fixed-shape runner summary lines (unittest `Ran N tests`, `OK`, `FAILED (...)`, pytest `== N passed in Xs ==`); its `command` has credential-shaped text (the shared `bridge.scrub_child_answer` rules) and the home folder redacted; the binding key still covers the exact command. A receipt without `redaction` (0.8.85) is refused by `verify` (`receipt_not_redacted`), rewritten redacted by `load`, and every older receipt is rewritten by the first save after upgrade (marker `receipt.redacted`). Review bundles published before the audit are shown with a redacted receipt. |
| A3-USAGE-SEAL | HIGH | spiral_records.py:145-155, 179-190, 489-519: schema-valid usage.json authorises launches; edits or replays flip stop to allow | With the account state folder (`seal_root`, the runner's `--state-root`), usage.json carries `seal` {g, project, mac}: HMAC-SHA256 under `<state>/usage-seal/usage.key` (0600, outside the project) over every launch-authorising field, bound to the records folder's real path, with generation `g` retained in `<state>/usage-seal/gen-<project>.json`. An edited, replayed (older g), removed, unsealed-after-sealing or other-project record raises, so `launch_block` answers USAGE LIMIT (stop). Without the seal, `note_usage` refuses to overwrite a sealed record and `write_project` changes only the (unsealed) hand-off plan; with the seal a snapshot may raise usage, never lower it. |
| A3-LITERAL-CAP | HIGH (verifier: MED) | test_receipt.py:260-283: decompression to the declared size before the cap check | `literal N` with N > patch_out.MAX_FILE_BYTES is refused right after the header, before any decompression. |
| A3-REVIEW-CORRUPT | MED | spiral_records.py:193-206, 229-248, 544: malformed/unknown-version review rows dropped, then rewritten away | `read_reviews` raises on any malformed or unknown-version retained row; the spiral health check reports `spiral_input_invalid`; `write_review` refuses and leaves the file as it is. |
| A3-RECORDER-UNKNOWN | MED | service_record.py:470-476, 504-506, 521-529: missing attribution guessed as primary; unknown counted as primary | A receipt whose own record row is missing reads `unknown` (not `primary (before B2)`); status lines count `unknown` separately ("recorded by an unknown recorder"), never as the primary's. |
| A3-RECEIPT-LEFTOVERS | MED | test_receipt.py:1033-1040, 1076-1088: `.tmp-*` crash leftovers outside the cap | Under the store lock every `.tmp-<16 hex>` regular file is a crash leftover: at most MAX_LEFTOVERS_SWEPT (64) are removed per save; more than that refuses the save (`receipt_not_stored`) and the next save continues. |
| A3-UPGRADE | path C | stored formats | 0.8.85 receipts (no `redaction`), unsealed usage.json (read until the first sealed write) and existing review rows still read; the new fields (`redaction`, `seal`) are optional. |

Threat model (stated, verifier note): the seal protects against writers of the project tree (children, the
primary's snapshot command, a restored backup). A process running as the same user with access to the account state
folder can also edit user-settings.json and the key; that boundary is the account service's (follow-up below).

## Follow-ups not in this unit (verifier extras, for the primary)
- Receipt verdict from in-container output (diff 1811-1827): count/status should come from a runner-owned channel.
- Receipt HMAC key stored beside the receipts (diff 2096-2119): move under the service or state the limit.
- write_project future `checked_ms` lock-in (diff 913, 1024): bound to now + skew (existing tests use a future NOW).
- read_launches / read_runner_state / recording_status skipping corrupt rows; `_room` evicting a provider at stop.
- test_run_refused repeats up to 400 characters of runtime text (diff 2325); receipt age-based expiry.
- Authenticated recorder attribution / a trusted step-20 boundary (see assertions.md proposal P1).
