# G4C assertion changes

Round-a existing assertions: **unchanged -> unchanged**. No existing test, expectation,
activation gate, inventory pin, runtime digest or lifetime cap was removed or weakened.

New witnesses are in `packages/codex-agents/tests/test_container_launch.py`, class
`ContainedPreparationLaunchTests` (G4C-1 and G4C-2). Initial red was the missing
production binder API. A subsequent machine-selection witness failed because
the cached preparation runtime overrode a newly selected launch machine; the
code now refuses before create. The settled-journal witness failed `cleaned !=
unknown` before the code recognized an existing positive launcher death proof.
Its paired negative still requires retained custody when only the journal is absent.

Fixture corrections during initial development supplied the private workspace
arguments and a synthetic trusted scratch base; the existing protected-root and
effective-mount checks remain real. Original production inputs/export decoding is
doubled in this class; binder, lane/worker handoff, contained custody allocation,
effective inspection, launcher, journal and stop paths are production code. No test
calls the contained verifier directly to establish closure. Native G2 proof is open
under H-G4C-1/2; global restart/orphan integration is H-G4C-4.

## Build round b — authorized runtime pins (b)

Requirement: GL-STORE-9 C1/Y7/Z8, following G4C-1/2 runtime changes. The primary's
round-b brief authorizes these pin updates; no call expression, spawn boundary,
activation assertion, seal/profile assertion or test body changed. R1 and the two
profile assertions were fixed in code. Each hash below is the enclosing module's
`module_ast_sha256` in `packages/codex-agents/tests/golive_spawn_inventory.json`.

| Module | Old | New |
| --- | --- | --- |
| `codex_agents/codex_preparation.py` | `c22e4fc76be1c9ffca7787496f151c9e01a42c0d4f27029ba1316a842aaf9f69` | `2685bc3436837a94d85a47c4a1c5397850c12b4e93fd004643d92026fc535f4b` |
| `codex_agents/container_launch.py` | `046b850702d2c94fe7ffbc0028c0baa33020a91d849db6ae643442878576f389` | `dc39e734b732dd8f84938d1240ecc6bd08ef42af85ce7ca602f1c199cdc94a14` |
| `codex_agents/container_runtime.py` | `2fd9954a5473107da82caf0eebcee7b81a8352bef56f86c7db15738571c5d6b7` | `70bf399b390189563642e6452255630d15cb712d82d18c3bfa7d38045dca41c6` |
| `codex_agents/project_runtime.py` | `acb5d99c9b204d1f04f344577b7f3de150ab28b769b0a8a78bc483074f660383` | `44269c0a6229ce6e098a85df0d182a1c0e6ad0bfb5aaabf81726e4bb1c5de4dc` |

The container_runtime old -> new hash also changes on its two existing rows
`codex_agents/container_runtime.py:<python-string-659>.<module>:subprocess.Popen:0`
and `codex_agents/container_runtime.py:run_guarded:subprocess.Popen:0`.
Both `call` values are byte-for-byte unchanged. All other inventory bytes are
unchanged. This is six hash replacements, four distinct module hashes.

Release pin disposition (b, deferred): `runtime-releases.json['0.8.112']` remains
`741b71a994034dc59e82696f356619ef09d54567c606da7e2d047def99b15066` (also the
computed base 731b59aab identity). It is never replaced by the new runtime identity.
Primary's 0.8.113 release bump must add the final integrated digest and update the
version-sensitive assertion, with previous Claude release record per builder rules.
No release/version assertion was edited here.

## Fix round 1 — review 20261218-004052

G4C-1/2 require owner-bound contained lanes and constructor off-state refusal.
`test_contained_preparation.test_runner_off_creates_no_contained_custody`: old
construct/submit and assert job `failed` -> new assert constructor raises
`preparation_not_authorized`. The original no-allocation and unchanged-tree
assertions remain. The two on-state lane fixtures now supply the real bound
launcher; their custody/identity/removal assertions are unchanged. No other
existing assertion changed. New regressions are in test_container_launch.py.

GL-STORE-9 C1/Y7/Z8: authorized re-pins of enclosing module AST hashes only;
no process site/call expression, seal/profile assertion or release record changes.

| Inventory key | Old | New |
| --- | --- | --- |
| `codex_agents/codex_preparation.py` | `2685bc3436837a94d85a47c4a1c5397850c12b4e93fd004643d92026fc535f4b` | `98f3dccc4ae4d2f36fbe4eda9883510e1a43c9330c9ef29a972ea840282e814e` |
| `codex_agents/container_launch.py` | `dc39e734b732dd8f84938d1240ecc6bd08ef42af85ce7ca602f1c199cdc94a14` | `9d6b85498934d10b4621513a87614f0a6ebef30dec31e02e5efc3c76abcb8091` |

## Fix round 1 completion — machine fixture alignment (D1849)

Requirement: G4C-1/2 contained starts require the runtime's bound owner and a
registered export. S19b-2c/d/e machine transition, isolation and fault assertions
continue to exercise the real launcher and recovery paths. Product code is unchanged.

- `test_container_machine_wiring.TransitionTests.test_a_setting_removed_or_corrupted_after_the_service_started_refuses_with_no_podman_call`:
  old `ContainerLaunchRefused` with `machine_not_set` / `machine_setting_unreadable`
  -> new `PreparationError('preparation_not_authorized')` because the prepared
  runtime is no longer the approved current runtime. Both removal and corruption
  still assert zero additional engine calls and zero containers.
- `test_container_machine_wiring.TransitionTests.test_a_machine_set_after_the_service_started_is_used_without_a_restart`:
  old successful start on newly configured machine / journal `started`
  -> new refusal `preparation_not_authorized` / journal remains `intent`, zero
  additional engine calls and zero containers. The original unavailable runtime
  cannot allocate a contained export. The test still proves that intent resolves
  and records the new machine without restarting; that setting does not authorize
  an unregistered workspace to start. This is the D1849 pre-approved refusal
  adaptation, not permission to bypass owner/custody checks.

All other existing assertions are unchanged, including `machine_changed`,
recorded-machine stop/watchdog routing, legacy-record holds, independent backoff,
malformed listings and injected recovery exceptions. The shared fixture now uses
`bind_preparation_launcher` (the binder called by `ProjectRuntime.bind_preparation`),
real private/shared custody allocation and `register_preparation`; no owner fields,
verifier, machine guard or launch check are mocked. Fixture-only switch patches
restore automatically; the shipped runner remains OFF.

## Fix round 2 — confirmed review 20261218-024030

S19b-2c regression restored (supersedes the two Fix round 1 completion adaptations):
- Removed/corrupt setting: PreparationError('preparation_not_authorized') ->
  ContainerLaunchRefused with exact machine_not_set / machine_setting_unreadable;
  zero additional engine calls and zero containers remain asserted.
- Machine set after service start: refused / journal intent -> trusted fresh
  preparation, successful launch on cocolo and journal started without restart.
  Unregistered-workspace refusal remains a separate G4C-1/S19b-2c test with
  unchanged no-create assertions. A second witness rejects the old export, starts
  fresh on cocolo-b and stops both children on their recorded machines. The
  two-machine fake exposes process/monitor files on both available machines;
  production mount, start, deadline and stop verification remain enabled.

G4C-1/2 and GL-STORE-9 authorize the following AST inventory re-pins. No process
call, spawn site, release digest, activation gate or stop-success assertion changed.

| Inventory key | Old | New |
| --- | --- | --- |
| `codex_agents/codex_preparation.py` | `98f3dccc4ae4d2f36fbe4eda9883510e1a43c9330c9ef29a972ea840282e814e` | `e87d40a54e4fcb25f068e664dac494c1b53f0c9c48a9625c422a259e89a6f6cd` |
| `codex_agents/container_launch.py` | `9d6b85498934d10b4621513a87614f0a6ebef30dec31e02e5efc3c76abcb8091` | `363e7a083c3e7dba023f78dd8b5977750d5b7d52bc9b8c3cf1870b4e7f638862` |
