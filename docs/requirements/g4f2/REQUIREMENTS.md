# G4 F2 — GL-ID-4 / BLK-13 (sub-gate 4.6)

Accepted requirement: a login whose writer marker recovery skips must show in
learning-status what happened and what the owner does next. CoCoLo must never
automatically release, rebind or delete that skipped marker. The owner must
establish that no run still uses the login before removing its exact lock file.
Runner activation is outside this unit; the runner stays OFF.

Authority: `docs/requirements/s26/GO-LIVE-REQUIREMENTS.md:67` and the F2 brief.

Verify before building. The required existing test is
`tests.test_golive_identity_markers.SkippedMarkerTests.test_skipped_marker_shows_owner_reconciliation_step`.
It enters `LoginStore.recover_container` with an unsafe on-disk marker and reads
the production `client_runtime.status_client` report used by learning-status.
It asserts the container, reason, exact lock path, plain owner step and health
attention; preserves marker bytes, refusal and repeated read-only status; and
checks a later recovery cannot clear it. Only explicit owner removal ends refusal.

Production caller: `ContainerRecovery._settle_gone` invokes the selected runtime's
`recover_login`, which calls `LoginStore.recover_container`. The CLI's
learning-status branch calls `status_client`, which reads `reconciliation_steps`.
Round 1 also forces a reconciliation note write to fail through `_settle_gone`: status
must still explain the unsafe marker and the owner step, while refusal persists.
This unit must not replace those paths with a direct reconciliation helper test.

Merge bar: if existing behavior meets the requirement, prove the existing test
fails under a temporary loss-of-note mutation, restore the exact source, rerun
green, regenerate the catalogue twice identically, and leave product code alone.
Record baseline environment failures separately; they are not requirement reds.

Fix round 2 (last): the authoritative confirmation found two product gaps for an
initially safe lock whose read and note write both fail through `_settle_gone`.
Status and health attention must still show the owner step. When the read error
clears, later recovery must preserve the original marker bytes and reservation
must remain refused until explicit owner removal. Cover bound and empty skipped
locks, including repeated note-write failure, using a real ContainerRuntime.
The unsafe/unnoted case retains its behavior. The no-gap condition above did not
hold: this brief authorizes the unit's first product change after showing each
new regression red on `13e3d7108`. No runner activation is authorized.
