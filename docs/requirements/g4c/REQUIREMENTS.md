# G4 lane C, sub-gate 4.2

Source: PLAN-G4-UNITS.md lane C; n094-activation-register.md H-U21C2-WS,
independent decision AB3 and AB4. Runner and containers stay OFF.

- **G4C-1 (AB3):** The trusted `ProjectRuntime.bind_preparation` entry accepts explicit
  contained preparation only with the existing activation switch open, no blockers,
  and the launcher's approved runtime. Preparation and launch use that same runtime
  and the launcher's exact trusted ContainerLaunchConfig, including Linux root precedence.
  Production launch mounts only prepared.export, keeps prepared.workspace private,
  performs effective mount inspection, then calls verify_contained_mount after create
  and before start. Identity mismatch removes that created container and refuses with
  preparation_not_authorized. Removal failure also prevents start and retains custody.
  Provider and caller environment never establish contained admission.
- **G4C-2 (AB4):** All children associated with a contained preparation must be stopped
  and proven gone before the lane invokes tree cleanup, including discard, shutdown,
  cleanup retry and failed launches. Uncertain stop retains private/shared custody.
  The production driver's settled-journal pruning before discard must not prevent
  cleanup when the launcher already holds positive child-death proof; missing
  journal state alone never authorizes cleanup.

Merge bar: production-entry unit witnesses red then green; all affected named modules,
lifetime/activation guards, catalogue regenerated twice identically and empty metadata_errors.
AB2 mounted-object identity through start and production native proof require the G2 machine
and remain outgoing hand-offs; this unit does not enable activation.

Fix round 1 (review 20261218-004052; G4C-1/2): reject noncanonical or alternate
export inputs and derive mounts only from registration; require a bound owner for
contained starts and construction; never remove an ownerless contained lane.
Use the runner off-state guard at construction, registration, start and immediately
before engine start. Serialize independent stops/retries with creation and retain
child-generation death proof, including refused launches after journal pruning.
Cleanup exceptions remain retryable. Failed identity handoff withdraws the worker
using an intact snapshot and preserves cleanup custody.

Fix round 2 (confirmed review 20261218-024030; G4C-1/2, S19b-2c):
Authorize and mount one resolved source against the actual launch runtime; unresolved
contained namespaces fail closed. Each preparation has an exclusive creator owner,
retained through removal. Trusted new preparations may refresh to the configured
available machine without restarting; old exports and old children retain their
original runtime. Preserve precise missing/unreadable machine refusals. Proven
pre-create runner refusals retire sessions; uncertain post-create effects retain
them. Child death alone cannot report full stop completion; queued stops use full
started metadata.
