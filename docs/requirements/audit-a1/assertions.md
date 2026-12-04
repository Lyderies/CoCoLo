# Audit A1: assertion and fixture changes

No existing assertion was changed or removed.

## Fixture setup changed (assertions unchanged)

AUDA1-R3 makes a version 1 write-workspace marker (no child id, allocation or identities) readable but never
ownership proof. Two existing HM-2b fixtures built such legacy markers by hand and expect removal, so their setup now
writes a version 2 marker bound to the fixture wrapper and container (`bind_write_marker` in
`tests/test_health_workspaces.py`). Every assertion in these tests is byte-identical.

| Test | Old setup | New setup | Reason |
|---|---|---|---|
| `WriteWorkspaceTests.folder` (used by all `test_S21_9_*`, `test_S21_10_*`) | marker kind rewritten to `cocolo_write_workspace`, version 1, 5 fields | `bind_write_marker(path, self.container)`: version 2 with child id, allocation, container and wrapper device + inode | legacy markers are no longer proof (AUDA1-R3); the old fixture is exactly the copyable record the audit found |
| `MountBoundaryTests.test_S21_10a_mount_device_refused_and_reported` (write=True) | same legacy rewrite inline | `bind_write_marker(path, self.container)`, then the same aging | same |

Legacy behaviour is pinned by the new `AuditA1RemovalTests.test_AUDA1_R3_version_1_write_marker_is_read_but_never_proof`.

## New test adjusted before it went green (not an existing assertion)

`test_AUDA1_R2_folder_moved_away_mid_removal_keeps_its_files` first also asserted that no `orphan_removed` finding is
reported. That contradicts the existing HM-2a rule "only the folder's observed absence in the pinned container is
proof" (the moved folder really is gone from the container). It now asserts one finding and that the four remaining
user files and the marker survive in the moved folder. Re-checked red against the old remover: the moved folder's
`export` directory was deleted entirely (FileNotFoundError).

## Proposal for the owner (not applied)

Verifier miss (c): `register_write_workspace` accepts any container path. Requiring an absolute
`<project>/.cocolo/staging` container would change the fixture container of every existing HM-2b test
(`codex-agents-scratch`), so it is left as a 0.4.x follow-up: proposal = validate the container name chain in
`register_write_workspace` only and move those fixtures under a `.cocolo/staging` folder.
