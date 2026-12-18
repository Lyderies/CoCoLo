# G4 E2 assertion changes

Incoming ID: UAB4 (activation register lines 12–13); requirement IDs
G4E2-ORDER and G4E2-REENTRANT. D1849 permits the pin change below.
No existing test assertions changed or requirements weakened. New witnesses live
only in packages/codex-agents/tests/test_g4_e2_lock_order.py.
D1897 Cd alias/stop-preparation logic is unchanged.

## Runtime inventory pin, old -> new

`packages/codex-agents/tests/golive_spawn_inventory.json`, sole changed row
`codex_agents/container_launch.py.module_ast_sha256`:
`5fcb9d8366caa2cb044b08df8d65a2ed170bafb515c447df078ed8420779049b` ->
`f400ea3d3e98a1d44100eab6c943bfeffad3d07bf83cc8e2055029f7a74ff208`.
The expanded network_policy docstring changes the AST digest. All executable
launcher statements, inventory keys and process-call expressions are unchanged.
No release/engine pin or lifetime-cap entry changes.
