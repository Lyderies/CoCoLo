# F2e — recovery intent activation blockers

Authority: D1896, D1849, GL-ID-4 and G4 sub-gate 4.6. Runner and containers
remain OFF; all fixtures are synthetic and every run disables real Podman.

1. GL-ID-4 / F2e-1: intent completion must synchronize its directory before
   unlinking the intent. Failure to open/synchronize that directory or remove
   the intent must retain refusal. A failed post-unlink synchronization must
   retain durable independent custody without depending on replacement creation
   or replacement synchronization. Never unlink the last durable refusal before
   its successor is durable. Combined permanent-record, note and fchmod failure,
   plus replacement-create or persistent replacement-fsync failure, must leave
   an initially empty marker refused by a fresh store and later real recovery.
2. GL-ID-4 / F2e-2: marker open and operational flock errors must synchronize
   independent intent custody before attempting permanent refusal publication.
   Combined record and note failure must leave that intent; later recovery
   must not clear the marker or grant a lease. Contended flock remains a live
   writer and must not create a refusal. Other markers continue recovery.
3. GL-ID-4 / F2e-3 (D1849): preserve DeathProofTests' negative note-call proof;
   after proven death inspect skipped at call.args[3] and verify exactly one
   actual explanatory note write and its resulting status.
4. GL-ID-4 / F2e-4: deterministic intent-removal and combined open/flock plus
   publication failures exercise production ContainerRecovery -> runtime ->
   LoginStore, preserving journal custody until durable refusal is confirmed.

Incoming H-G4F2D-1: primary/native proof at G4 4.6 remains required on the
frozen candidate, including the F2d socket/process, metadata and Linux lists.
Unit evidence here does not close that native obligation.

Merge bar: requirements then deterministic red tests then product fixes;
named wrappers, catalogue/metadata validation, lint and exact assertion pins.
Codex sandbox leaves changes uncommitted for primary red/green commits.
