# Audit A4-D: project driver (live review path)

Code-writing builder exception (logged by the primary in NATIVE-LAUNCHES.md). Worktree cocolo-a4d, branch
fix/audit-a4-driver, base bab8d074 (batch 0.8.86). Source: the control project's
reviews/040-audit-a4-fix/REQUIREMENTS.md (decision 1043, LIFECYCLE path C: security / launch path), unit A4-D only;
findings in AUDIT-0.4.0-since-1124.md "Audit A4b result" and CoCoLo run
reviews/040-audit-a4b-driver-run-20261204-232627 (result.json, vresult.json). Every requirement gets a failing test first.
Merge bar (written before round 1): no HIGH open; MEDs below fixed; LOWs go to the follow-up list.

## Copied requirements (unit A4-D)
- A4D-1 (F1, HIGH). settle_on_exit reports a clean stop ONLY when the lost-run sweep enumerated every journal entry (complete),
  pending is empty, no version-3 process intent of this instance is outstanding, and every lost entry is released. _settle_lost
  returns completeness and pending; an unreadable entry or an unresolved intent makes the stop not clean (held), never success.
  Tests: unreadable journal entry; this instance's leftover intent; an older intent settling None / AccountError; empty mapping.
- A4D-2 (F2, MED). A usage cutoff resend is allowed only after the ORIGINAL preparation is durably confirmed retired (cleaned);
  'unknown' never authorises a resend; the gate survives a restart (identity stored in the recovery entry, not inferred from _runs).
- A4D-3 (MED). run.usage_cancel for a handle with no usage recovery is refused with a specific reason; it never falls through to
  the recorded path.
- A4D-4 (LOW-MED, same unit). _step_usage failures are contained per run (the step's sweep, settlement and fences still run);
  begin_resend persists before changing in-memory state; record_round writes a review record only after finish verified the bindings.
- A4D-5 (tests, MED). Restore the D1 crash-window test (interrupt between body commit and outcome record; exactly one recovered
  outcome after restart). test l6_2_a uses a committed context and asserts the specific route-resolution refusal. The redaction
  binding test exercises the real host refusal of a changed digested body. Claude-primary variants of the 24 inherited tests run
  again unless a test shows the primary is irrelevant to the code path.

## Observable form (how this unit reads each requirement)
| ID | Observable requirement |
|---|---|
| A4D-1 | `_settle_lost` returns a mapping (unchanged handle -> (host class, released/held)) that also carries `complete` (the journal listing reached every entry file: the folder was listed and held at most MAX_ENTRIES, no entry was unreadable, no entry or recovery step raised) and `pending` (handles not settled). In the own-exit sweep a version-3 process intent of this instance that is not `settled` is pending and `held`. `settle_on_exit` returns True only when `complete is True`, `pending` is empty and every value is `released`; a result without completeness (anything but this mapping) is not clean. |
| A4D-2 | A cutoff recovery stores the cut-off run's identity (`cut`: run handle, attempt) and whether its preparation was retired (`cut_retired`) in the usage journal. `cut_retired` becomes true only when the preparation's retirement succeeded (cleaned, or given back and retired once clean); `unknown` leaves it false. A mid-run resend starts only when `cut_retired` is true. A resent run cut off again gates on its own retirement only: `active_retired` stores the key (run handle, attempt) of the active run whose preparation was confirmed retired, and a cutoff counts it only when it is the cut-off run's own key, never an earlier active run's (fix round 1, review F1). A mid-run recovery restored without a confirmed retirement (older journal, or not yet retired at the stop) is never resent: it stops plainly with a fixed message. |
| A4D-3 | `run.usage_cancel` for a handle with no usage recovery is answered `refused` / `usage_recovery_not_found`; no run state (result_admitted, record_due) changes. |
| A4D-4 | One usage entry's failure (persist, submit) never stops the other entries or the rest of `step()` (sweep, settlement, fences); a resend reservation is persisted before the recovery reads `resending` in memory (a failed persist leaves it waiting, not `busy()` forever; a send that cannot be submitted after the reservation is `not_sent` (nothing opened: one of its two chances, waits for a measured reset, fails plainly after the second), persisted, never left `resending` with no send in flight (fix round 1, review F2)); `review_runner` writes the review record in `finish`, after both stage bindings verified and QA was recorded, never in `verify`. |
| A4D-5 | D1: the service's own recording is interrupted (publish-time record and backstop pass stopped) so the context stays `committed` across the stop; the next service records it by itself (context `recorded`, one recorder row, recorded_by `service`, within a bounded wait, before any explicit record request: fix round 1, review F3), the primary's record gives the same digest twice and exactly one outcome row exists. l6_2_a: the uncommitted path is refused with `read_path_not_committed` by the check after route resolution (the route was resolved first); the same supplied route over a committed context passes that check. Redaction binding: a real host dispatch whose child text names the home folder is digested already redacted (runner redaction changes nothing), and a changed body is refused by the real host (`recheck_result_mismatch`). The 25 Claude-primary variants dropped by `codex_primary_only` (19 + 1 + 5; the finding said 24) run again. |

## Follow-ups not in this unit (for the primary)
- Verifier extras not in A4-D: cleanup retrying forever blocks host replacement (no escape path); restored `originals` not
  re-validated against the inputs digest before an autonomous resend; usage re-run triggered by a locally parsed terminal state;
  settle_on_exit waits unbounded on usage helpers; review_runner captures full CLI output (F3, LOW).
- A mid-run recovery waiting on an unconfirmed retirement keeps `busy()` true (as `pending_cleanup()` already does for the
  same folder); the owner's cancel ends it.
