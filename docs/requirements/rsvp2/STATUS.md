# RSV-P2, RSV-P5 and RSV-P7 status

COCOLO-EXCEPTION on `fix/114-rsvp2` at `a9ae7c96e`. The R9 correction remains uncommitted. Its red test module is `packages/codex-agents/tests/test_rsv_p2_capacity_reasons.py`.

## R9 correction

- The primary's 1,268-test native run found one failure in `test_034_R9_status_shows_each_project_limit_with_its_live_count`. Learning-status now reports `admission_room` and `result_blockers` under the sibling key `capacity_diagnostics` when the service supplies the diagnostics. Every `project_capacity` entry has `limit` and `live`. Recovery details remain at `recovery_pending.runs`. The original R9 test is intact.
- The nine-test RSV module showed four red assertions on `a9ae7c96e`, including both non-dictionary entries, and passed after the correction. The focused fake-only batch passed 94 tests in 1.759 s, including the RSV module, reply-shape compatibility, review refusal and provenance coverage, and the lifetime cap guard. The wrapper writes raw logs, so these tests ran directly with an empty fake home and `COCOLO_SKIP_REAL_PODMAN=1`.
- Root metadata and launch tests passed all 9 cases in 29.968 s and reported `metadata_errors: []`. The additional 51-test run passed 42 cases, including spawn inventory, replay lanes, and review verdict requirements. All 8 lifetime B cases stopped at collector endpoint setup, including R9. One activation case could not read macOS boot identity. The approval mechanism rejected the native retry. Ruff and `git diff --check` passed.

## Implementation

- RSV-P2 reports pending lost runs with the fixed code last observed by the settlement sweep. The diagnostic lists the `hrn_` prefix and 12 hex digits. A successful or aged-out observation no longer reports a pending reason.
- RSV-P5 reports room for new full-size reservations after accounting for the live entry limit, charged reservations and leases, and bytes kept for verifiers. A full snapshot identifies charged holders with their hold state, eight-digit request digest prefix when available, and a fixed reason. A retiring reservation without a body still counts as in flight.
- D1916 carries the additions over `history.capacity_diagnostics`. Learning-status and busy dispatch refusals use the new fields when the enrolled project service supports the operation. The older-service fallback uses the legacy CLI fields. Tests enforce the frozen account and history reply catalogue.
- The review wrapper recognizes and checks the diagnostics pair on a busy dispatch refusal. It continues to return the fixed reason and review guidance.
- The RSV-P7 restart result retains its read-only post-stop counts and describes why reservations remain charged when stop released no holds. Restart reuses the durable recovery count query.

## Verification before the R9 correction

- Red baseline reproduced ten missing reporting assertions in 0.123 s. The inherited RSV-P7 and retiring NULL-body corrections passed on that baseline. The new review-refusal consumer test also reproduced an invalid envelope before its fix and passed afterward.
- The final focused fake-only run passed 252 tests in 22.703 s. It covered eight RSV tests, frozen reply shapes, replay lane contract, B4s, holds, takeover owner, recovery, refusal codes, result leases, lifetime caps, spawn inventory and S14g query audit.
- Operation inventory and verdict catalogue passed 66 tests in 58.802 s. Root metadata and launch metadata passed 9 tests in 29.555 s. The broader root run passed 97 tests in 35.537 s. The catalogue reported `metadata_errors: []`. Two disposable installed-package checks passed in 3.844 s. Ruff and `git diff --check` passed.
- The RSV-only replay produced the real diagnostics reply with eight passing cases and no attribution issues. A combined lane with account and holds producers verified 90 real reply associations with zero unexplained replies. Its native account socket cases were blocked.
- `test_golive_activation` passed 17 of 18 tests in 9.813 s. The custody check could not read the macOS boot identity. `test_reply_shape_lanes_process` passed 3 of 4 in 8.543 s. Its account wire test and the holds and recovery terminal modules could not bind their temporary Unix sockets. The review process tests could not confirm native child exit. Broader refusal, recovery and backup/migration runs also hit native process or fixture errors. The focused backup and transfer rerun passed 146 of 147 in 37.025 s, with one fixture cleanup failure.
- Native attempts outside the sandbox for activation and the socket suites were rejected by the approval mechanism.
- Pinned operation sets, replay proof, query plan, runtime inventory and lifetime-cap changes are in [assertions.md](assertions.md).
- The named runs used the pinned interpreter, an empty fake home, short scratch paths and `COCOLO_SKIP_REAL_PODMAN=1`. The wrapping test runners persist raw logs or run records, so the named tests and catalogue validation ran directly.
