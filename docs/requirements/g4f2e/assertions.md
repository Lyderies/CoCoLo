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

## Fix round 2 (2026-12-18; tests/docs only)

Incoming IDs: H-G4F2D-1 (OPEN for primary/native at G4 4.6), GL-ID-4 /
F2e-1, F2e-2, F2e-3, F2e-4; D1896 and D1849. Confirmation HIGH coverage
finding: reviews/040-g4-f2e-confirm-run-* (no separate supplied finding ID).
F2e-2/F2e-3, DeathProof pins and production/inventory hashes are unchanged.

Authorized assertion changes for F2e-1/F2e-4 (D1849), all in
RecoveryIntentTests in test_g4_f2e_recovery_intent.py:

- test_completion_directory_sync_failure_retains_intent: first directory-fsync
  fault only -> separate first-directory and successor-file fsync subtests;
  exact injected failure sequence, empty marker, no intent unlink, original
  intent retained, fallback record/note/fchmod failures all asserted.
- test_completion_directory_open_failure_retains_intent: injected directory open
  without reach proof -> exact reached-open and fallback failure counts, empty
  marker, zero unlink calls and original intent retained.
- test_intent_removal_failure_retains_intent: blanket _persist_refusal failure
  prevented unlink -> real successor file + directory fsync success before
  exactly one injected unlink failure; original intent AND successor retained.
- test_post_unlink_sync_failure_restores_intent: blanket publication failure
  prevented post-unlink fsync -> exactly one successful unlink AFTER successor
  durability, exactly one injected post-unlink directory fsync failure and
  exactly one restoration create; real replacement file + directory fsync
  succeed, original intent and successor both remain private/refusing.
- test_replacement_intent_create_failure_retains_durable_refusal: unreachable
  create fault plus unconditional assertEqual([], unlinks) -> exact sequence
  post-unlink directory-fsync failure, restoration-create failure, fallback
  record failure; exactly one unlink with real successor file + directory fsync
  completed BEFORE it; absent replacement and private durable successor asserted.
- test_persistent_replacement_fsync_failure_retains_durable_refusal: unreachable
  fsync fault plus unconditional assertEqual([], unlinks) -> same durable-before-
  unlink ordering, exactly one post-unlink directory-fsync failure, one reached
  restoration-create and one reached restoration-file fsync failure. All fsyncs
  after unlink fail persistently; zero successful restoration syncs asserted.
  Unsynchronized replacement existence is never used as durability proof.

Shared verify_retained assertions: unconditional .recovering existence/mode/
read-only-status payload -> required phase-specific durable custody (.recovering
before unlink, already-synchronized .refused after unlink), same private mode,
read-only-status/payload assertions, PLUS every surviving intent/refusal mode and
payload unchanged. Restoration success/failure has explicit existence assertions.
The old no-unlink safety assertion is retained before successor durability and
strengthened to file AND directory fsync ordering at every reached unlink.
This implements the unchanged requirement, never removal of the last durable
refusal. No requirement is weakened.

All six completion tests now assert the record failure was reached exactly once,
exactly one note failure for this marker, exactly one sticky-fchmod failure,
empty marker unchanged, held journal, fresh-store LoginBusy, and later real
ContainerRecovery -> ContainerRuntime -> LoginStore refusal/settlement followed
by LoginBusy. The two unavailable-marker tests retain their original assertions.
No test names, decorators, registered IDs, stages, layers or catalogue entries
changed. Historical fix1 red-to-green claims above do not establish phase reach;
this round's counter-based red-to-green proof supersedes those coverage claims.
