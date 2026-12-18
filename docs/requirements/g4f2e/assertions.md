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

## Fix round 1 (2026-12-18)

Incoming IDs: H-G4F2D-1 (native obligation stays OPEN), GL-ID-4 / F2e-1,
F2e-2, F2e-3 and F2e-4; authorities D1896 and D1849. Incoming verifier HIGH
from reviews/040-g4-f2e-review-run-* has no separate finding ID in the brief.
F2e-1/F2e-4 have two additional deterministic red -> green tests; F2e-2
and F2e-3 assertions are unchanged. No assertion was weakened, removed or
edited this round. Original unlink test: base-green control (five initial
reds, one control), not a sixth red.

Authorized D1849 generated pin, only
`packages/codex-agents/tests/golive_spawn_inventory.json`, entry
`codex_agents/login_store.py.module_ast_sha256`:
`4ce04d4bd1494ffb2bafbd8118a4147794bdb914903b163456dc692e3dba4044`
-> `4fe2bad1ca05e95f7de47d3079a80228d43940a9dbb60b98906b518c88a9a675`.
Requirement: GL-ID-4 / F2e-1, durable refusal successor before intent unlink.
Both hash assertions were red before re-pinning; all four inventory tests
pass afterward. Only two own GL-ID-4 check entries were added to the shared
catalogue; no other inventory entry or registry source changed.
