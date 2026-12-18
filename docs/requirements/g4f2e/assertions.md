# F2e assertion accounting — D1849 / D1896 / GL-ID-4

Incoming ID: H-G4F2D-1, native obligation retained by primary at G4 4.6.

Completed authorized pin in DeathProofTests.test_failed_or_missing_death_proof_writes_no_note:
`noting.assert_called_once()` -> exactly one call with nonempty `c.args[3]`
(skipped mapping), plus exactly one real `_write_note` and its expected payload.
The earlier `noting.assert_not_called()` remains unchanged. Empty-skipped
cleanup calls are allowed; the real note and final status assertions remain.
No requirement is weakened. New failure tests are additive.

Authorized generated pin (D1849), only
`packages/codex-agents/tests/golive_spawn_inventory.json` entry
`codex_agents/login_store.py.module_ast_sha256`:
`00929d27d69034b487dd74a87ed24a7803f80ca2a1417ef8eb43eb29ba30347c`
-> `4ce04d4bd1494ffb2bafbd8118a4147794bdb914903b163456dc692e3dba4044`.
The two inventory assertions were red on the changed source before this pin;
all four inventory tests pass afterward. No other hash or process-site entry
changed. Only this unit's new module was added to layer/stage/timing registries;
six new GL-ID-4 checks were added to the generated requirement catalogue.
