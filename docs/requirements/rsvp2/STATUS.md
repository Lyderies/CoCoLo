# RSV-P2, RSV-P5 and RSV-P7 status

## Review 3 correction

- A stopped instance's observed pending run awaiting process evidence previously produced an empty `recovery_pending.runs` list. Learning-status now lists its abbreviated handle with `reason_unknown`. Known codes take precedence, and confirmed settlements still disappear even after an incomplete sweep. The 256-row limit and release, retirement and retry behavior remain intact.
- On `5e3971b90`, `test_learning_status_lists_pending_lost_run_without_known_reason` failed at the empty-list assertion in `packages/codex-agents/tests/test_rsv_p2_capacity_reasons.py` (0.027 s). The final focused run passed all 40 tests in 9.566 s, including the existing settlement regression, reply-shape compatibility, B7b recovery, lifetime cap guard and spawn inventory.
- The RSV-only reply replay passed 13 cases. The additional audit batch passed 122 cases in 79.796 s, and root metadata and launch checks passed nine cases in 35.814 s. The catalogue reported `metadata_errors: []`. Ruff and `git diff --check` passed.
- All eight `test_result_lifetime_b` cases failed during collector endpoint setup in the sandbox (9.851 s). Automatic approval review rejected the native retry with `approval request failed`. The named tests ran directly with a clean fake home and `COCOLO_SKIP_REAL_PODMAN=1` because `tools/run-tests.sh` writes raw logs. The changes are uncommitted.

## Primary native results (authoritative; builder figures below are sandbox runs)

- Red 49010f46e: 8 tests, 14 failures + 2 errors (contracts module copied in uncommitted so the module imports).
- a9ae7c96e: 52 modules, 1268 tests, only R9 failed -> correction red d6b97909c (5 failures), green dd055539e 213 tests OK.
- Review-1 correction red 979f591c0 (2 failures), green 054bebe1c: 35 modules, 598 tests; two holds_report_socket failures reproduced
  by a control run on the pre-correction product (lane interference: an s15 module installs a process-wide no-socket audit hook) and
  green in their own lane; b7b budgets green.
- 054bebe1c: reply-shape (lanes, lanes_process, live, compatibility), S14g hold queries, spawn guard, git inventory, activation,
  lifetime caps, verdict and contained-preparation modules: 132 tests OK in 11 lanes (same command on the base batch: 132 OK). In 4
  lanes the live replay timed out (lane packing; the live module alone passes, 5 tests in 662 s). Root metadata 9 OK.

COCOLO-EXCEPTION on `fix/114-rsvp2` at `dd055539e`, with the review corrections in the worktree. The red test module is `packages/codex-agents/tests/test_rsv_p2_capacity_reasons.py`.

## R9 correction

- The primary's 1,268-test native run found one failure in `test_034_R9_status_shows_each_project_limit_with_its_live_count`. Learning-status now reports `admission_room` and `result_blockers` under the sibling key `capacity_diagnostics` when the service supplies the diagnostics. Every `project_capacity` entry has `limit` and `live`. Recovery details remain at `recovery_pending.runs`. The original R9 test is intact.
- The nine-test RSV module showed four red assertions on `a9ae7c96e`, including both non-dictionary entries, and passed after the correction. The focused fake-only batch passed 94 tests in 1.759 s, including the RSV module, reply-shape compatibility, review refusal and provenance coverage, and the lifetime cap guard. The wrapper writes raw logs, so these tests ran directly with an empty fake home and `COCOLO_SKIP_REAL_PODMAN=1`.
- Root metadata and launch tests passed all 9 cases in 29.968 s and reported `metadata_errors: []`. The additional 51-test run passed 42 cases, including spawn inventory, replay lanes, and review verdict requirements. All 8 lifetime B cases stopped at collector endpoint setup, including R9. One activation case could not read macOS boot identity. The approval mechanism rejected the native retry. Ruff and `git diff --check` passed.
- The primary's later native runs at `dd055539e` passed 213 codex tests across 13 modules in 68.101 s and 9 root tests in 19.154 s. The codex list includes lifetime B, reply-shape compatibility, spawn inventory, holds reporting and unfreeze refusals. The holds socket, reply-shape process and live lanes, and restart integration modules were outside that run.

## Implementation

- RSV-P2 reports pending lost runs with the fixed code last observed by the settlement sweep. The diagnostic lists the `hrn_` prefix and 12 hex digits. A successful or aged-out observation no longer reports a pending reason.
- RSV-P5 reports room for new full-size reservations after accounting for the live entry limit, charged reservations and leases, and bytes kept for verifiers. A full snapshot identifies charged holders with their hold state, eight-digit request digest prefix when available, and a fixed reason. A retiring reservation without a body still counts as in flight.
- D1916 carries the additions over `history.capacity_diagnostics`. Learning-status and busy dispatch refusals use the new fields when the enrolled project service supports the operation. The older-service fallback uses the legacy CLI fields. Tests enforce the frozen account and history reply catalogue.
- The review wrapper recognizes and checks the diagnostics pair on a busy dispatch refusal. It continues to return the fixed reason and review guidance.
- The RSV-P7 restart result retains its read-only post-stop counts and describes why reservations remain charged when stop released no holds. Restart reuses the durable recovery count query.

## Review 1 corrections

- RSV-P5 blocker identities come from the same verified lease pass that calculates admission room. RSV-P7 restart uses that count on its read-only snapshot. An unverifiable lease makes the snapshot counts unavailable.
- RSV-P2 clears a confirmed settlement's per-run reason even when a different entry prevents publication of the sweep. Existing back-off timing still governs when settlement is attempted.
- The 11-test red run at `dd055539e` plus the new tests reproduced two failures in 0.607 s. Both passed after the corrections.
- A further restart test reproduced a missing count when verification followed a bound lease to its kept result. It failed in the 12-test run in 0.661 s, then passed with the snapshot reader using the normal read guard.
- The final focused Codex run passed 222 tests across 14 modules in 94.549 s, including all 12 RSV tests, reply compatibility, spawn inventory, the S14g query audit, holds reporting and stop-journal coverage. It reported `metadata_errors: []`. Ruff and `git diff --check` passed.
- The root audit passed 73 tests in 119.579 s with `metadata_errors: []`. The expanded Codex pass hit sandbox failures in collector endpoint, Unix socket and process fixtures, and the live reply replay timed out. The approval mechanism rejected the direct native retry. The named wrapper writes raw logs, so verification used the pinned interpreter with an empty fake home and `COCOLO_SKIP_REAL_PODMAN=1`.

## Verification before the R9 correction

- The primary's native red run at `49010f46e` ran 8 tests with 14 failures and 2 errors in 0.181 s. The failures included the RSV-P7 restart report and the RSV-P5 retiring NULL-body holder. The new review-refusal consumer test also reproduced an invalid envelope before its fix and passed afterward.
- The final focused fake-only run passed 252 tests in 22.703 s. It covered eight RSV tests, frozen reply shapes, replay lane contract, B4s, holds, takeover owner, recovery, refusal codes, result leases, lifetime caps, spawn inventory and S14g query audit.
- Operation inventory and verdict catalogue passed 66 tests in 58.802 s. Root metadata and launch metadata passed 9 tests in 29.555 s. The broader root run passed 97 tests in 35.537 s. The catalogue reported `metadata_errors: []`. Two disposable installed-package checks passed in 3.844 s. Ruff and `git diff --check` passed.
- The RSV-only replay produced the real diagnostics reply with eight passing cases and no attribution issues. A combined lane with account and holds producers verified 90 real reply associations with zero unexplained replies. Its native account socket cases were blocked.
- `test_golive_activation` passed 17 of 18 tests in 9.813 s. The custody check could not read the macOS boot identity. `test_reply_shape_lanes_process` passed 3 of 4 in 8.543 s. Its account wire test and the holds and recovery terminal modules could not bind their temporary Unix sockets. The review process tests could not confirm native child exit. Broader refusal, recovery and backup/migration runs also hit native process or fixture errors. The focused backup and transfer rerun passed 146 of 147 in 37.025 s, with one fixture cleanup failure.
- Native attempts outside the sandbox for activation and the socket suites were rejected by the approval mechanism.
- Pinned operation sets, replay proof, query plan, runtime inventory and lifetime-cap changes are in [assertions.md](assertions.md).
- The named runs used the pinned interpreter, an empty fake home, short scratch paths and `COCOLO_SKIP_REAL_PODMAN=1`. The wrapping test runners persist raw logs or run records, so the named tests and catalogue validation ran directly.
