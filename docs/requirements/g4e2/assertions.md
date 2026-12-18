# G4 E2 assertion changes

Incoming ID: UAB4 (activation register lines 12–13); requirement IDs
G4E2-ORDER and G4E2-REENTRANT. D1849 permits the pin change below.
The original round changed no existing test assertions. Fix-round strengthening
is listed below; no requirement is weakened. New witnesses live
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

## Fix round 1 (review 040-g4-e2-review-run-20261218-132618)

Incoming IDs: UAB4; G4E2-ORDER and G4E2-REENTRANT remain the requirement IDs.
G4E2-ORDER assertions old -> new (D1849):
- Literal policy-name/self-method inspection -> import/local/annotated/tuple
  aliases, bound acquire aliases, and recursive module-helper inspection;
  journal/custody paths reject direct earlier-lock acquisitions on every branch.
- Nine journal methods only -> same nine methods plus discovered module helpers;
  `_read_entry` must be discovered and executed under instrumentation.
- Owner stop with absent networks only -> absent and owned/present cases, exactly
  one release_run call and the held network/policy/owner order at that call.
The synthetic positive closure case compares dictionary keys as sets; it still
requires exactly entry/helper/leaf. Existing reentrant and reverse-order witnesses
are retained. No new production/inventory pin changes in this fix round.
Only G4E2-ORDER gains the new named static regression check in the catalogue.

## Fix round 2 (review 040-g4-e2-confirm-run-20261218-141932)

Incoming IDs: UAB4; G4E2-ORDER and G4E2-REENTRANT retained. D1849:
- Calls inspected without argument bindings -> conservatively reject any call
  passing a resolved earlier-lock-bearing argument (positional, keyword, alias,
  or nested expression), including unresolved external helpers and dead branches.
  The exact Journal.entry -> helper(NETWORK_LOCK), helper(lock): lock.acquire()
  fixture now fails inspection; the harmless helper/leaf closure still passes.
- `_read_entry` membership in executed helpers -> equality of discovered and
  executed helper sets. Retain `_read_entry` discovery assertion. Synthetic
  launched version-1, process-intent version-3 and runner identity records exercise
  `_identity`, `_checked_process_intent`, `_runner` through journal reads.
No requirement weakened, assertion removed without replacement, or production
pin changed. Fix1 and fix2 change no production code (fix1 delta checked against
a87270487; fix2 production files restored byte-for-byte after mutations).
