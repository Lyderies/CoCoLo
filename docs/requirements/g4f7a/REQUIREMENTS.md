# F7a — H-N21 production after-observation (G4 4.6)

Incoming IDs: H-N21; prerequisite H-U21-B-1 / H-N20 (F8b, D1895).
Authority: reviews/040-g4-briefs-b/U21-CHECKLIST-table.md.txt:29,
U21-CHECKLIST-HN21-HN25.md.txt:334-342 and PLAN-S26-GATES.md.txt:23-24
in the control worktree; review 040-g4-briefs-b-run-20261218-130303.

- G4F7A-UNCERTAIN: through RunDriver's production completion/recovery entry,
  restart without usable before-observation evidence, or a child lost before
  observation, leaves a persisted uncertain run. ValueError from observe_after
  decides nothing. No account or project settlement may charge the admitted
  identity; death-proof capacity release is permitted and is not settlement.
- G4F7A-IDENTITY: through the same production entries with the real driver,
  launcher, journal, account ledger and project settlement store, mismatched
  identity never settles as admitted; a matching identity settles normally.
  Providers/engine/transport use synthetic fixtures only. Existing trustworthy
  durable before bindings remain recoverable; lack of evidence is never inferred
  to mean admitted. Persist uncertainty when restoration is unavailable/fails.

Tests enter via RunDriver._settle_lost or RunDriver._advance, never by directly
calling observe_after. Final production callers (all under
packages/codex-agents/native-package/.codex/orchestration/codex_agents/):
project_driver.py:3089 calls containers.observe_after; project_driver.py:3621
registers _observe_recovered_after (definition project_driver.py:3041), invoked
by container_recovery.py:323 after custody closes. Missing before evidence is
persisted by project_driver.py:3055; the real ledger settlement path is
RunDriver._settle_entry, including its existing identity-reconciliation guard.
Runner and containers remain OFF. Do not modify container_launch.py, owner login,
runner, proxies, H-N25 overlap (F7b), or BLK-8 dispatch recovery settlement.

Merge bar: demonstrate baseline failures before runtime edits; preserve already
passing controls without inventing regressions; named wrapper/metadata checks;
primary native/security review and post-G3 live proof remain separate obligations.

Fix round 1 is documentation only: reconcile the recorded red/green commits and
applied D1849 assertion, inventory restore_observation's exception/transient
paths without changing behavior, and record any retry limitation as a hand-off.
Native scope is 36 existing codex modules plus test_g4_f7a_observe_after; root
scope is test_generate_test_metadata and tests.test_s1_launch_metadata.
