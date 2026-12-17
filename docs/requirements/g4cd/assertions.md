# Cd assertion changes (D1884; pre-approved in the unit brief)

No assertion is weakened. Runner/container switches, release pins and process call
expressions are unchanged. New tests strengthen existing G4C-1/G4C-2.

- H-G4C-4 / S19b-2c: machine-set membership (`assertIn('cocolo', used)`) ->
  exact set equality (`{'cocolo'} == used`), plus restored post-start journal
  `machine == 'cocolo'`. Existing successful start/state assertions remain.
- H-G4C-4 / S19b-2c/G4C-1: plain PreparationError -> exact
  `preparation_not_authorized`, plus restored journal machine `cocolo` and state
  `intent`; zero-call/zero-container assertions remain.
- H-G4C-4 / G4C-1: actual-runtime classification source foreign registered export
  -> unregistered sibling inside the actual workspace namespace; still exactly one
  runtime resolution and zero creates. Ownership cannot supply this refusal.
- H-G4C-4 / G4C-2: interleaving stop-thread exceptions previously uncollected ->
  collected alongside launch-thread exceptions and asserted empty.
- Separate ordinary read-only compatibility witness uses an unregistered
  `bridge-inputs/ordinary` leaf inside the machine's shared root (outside the
  contained `workspaces` namespace). It starts on exactly cocolo, with matching
  started journal/machine and no preparation registration. An unregistered source
  in the contained workspace namespace retains the independent negative witness.

## Runtime inventory pins

Only module AST digests below change in golive_spawn_inventory.json, including
that module's existing process-site rows. Every site key and call expression was
compared unchanged before updating. No historical release or engine pin changes.

| Module | Old -> new AST SHA256 | Rows |
| --- | --- | --- |
| `codex_agents/container_launch.py` | `363e7a083c3e7dba023f78dd8b5977750d5b7d52bc9b8c3cf1870b4e7f638862` -> `bacffccc83541c8e377e2baa2bc22e3254856719d89bd8eb16e03e9757471592` | 1 |
| `codex_agents/container_runtime.py` | `70bf399b390189563642e6452255630d15cb712d82d18c3bfa7d38045dca41c6` -> `f87d144c704b8286fad09d1651e69a2fc2c8f667639d34a909c5ded248742a61` | 3 |

## Primary at commit (D1849)
- container_launch.py: the dotted threading thread-local call -> `from threading import local as _thread_state` / `_thread_state()` (same object; the
  identifier scanner reads the dotted form as a hostname). Inventory container_launch.py bacffccc -> 287f976c.
- golive_spawn_inventory.json also takes the batch 0.8.113 merged-head re-pin (05dcbea46: 11 entries of other units' modules), since this
  branch starts at 3ddb2e6bd, before that re-pin.
