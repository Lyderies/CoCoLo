# H-N09 assertion and fixture changes (old -> new)

No existing assertion was changed or removed. Existing tests were edited only where the policy lock's
folder moved (fixture paths; the assertions themselves are unchanged). These need the primary's read
against the originals (BUILDER-RULES: owner approval for test edits):

| File:line (before) | Old | New | Why |
| --- | --- | --- | --- |
| tests/test_s26_container_dispatch.py:623 | `manager.records_dir = str(path)` (Mock manager for HM-1) | `manager.authority_dir = str(path)` | `network_policy` now locks `manager.authority_dir` (the protected state folder); same folder `<state>/projects/<id>/egress`, assertion `[True, True]` unchanged |
| tests/test_s26_container_dispatch.py:633 | opens `records_dir / 'policy.lock'` | opens `authority_dir / 'policy.lock'` | same lock, new folder; `BlockingIOError` assertion unchanged |
| tests/test_s26_container_dispatch.py:1143 (`held_policy`) | creates `records_dir / 'policy.lock'` | creates the authority folder if missing, then `authority_dir / 'policy.lock'` | another process holding the lock must hold the lock the launcher takes; busy/bounded assertions unchanged |

Registry edit (not a test): tests/lifetime_caps.json gains `container_runtime.py::engine_mount_refusal`
(MAX_ENGINE_MOUNTS 64, validation, past-the-limit test `test_engine_mount_table_refuses_extra_aliased_writable_and_unreadable_mounts`).

Pins still to re-pin by the primary (not done here): tests/golive_spawn_inventory.json module hashes and the
runtime digest (see STATUS.md).

## Fix round 1 (review A1-A5)

No existing assertion was changed or removed in fix round 1. Only new tests were added (tests/test_golive_mounts.py:
five SharedRootLayoutTests methods and the new EffectiveMountReadbackTests class; tests/test_golive_profiles.py:
one RunnerWriteMountPlanTests method). Product behaviour that existing tests now meet unchanged:

| Existing test | Behaviour change it now passes through | Assertion |
| --- | --- | --- |
| test_golive_s20d OrdinaryRepositoryTests.test_a_missing_git_mount_or_mask_is_refused_by_the_start_check (DropsMask) | a dropped mask is now refused before start by the new read-back (still `start_check_failed`, message still names the mounts, container removed) | unchanged |
| test_golive_mounts test_engine_mount_table_refuses_extra_aliased_writable_and_unreadable_mounts | `engine_mount_refusal` gained a keyword-only `intended` and refuses an empty table; its table still passes the one-run rule | unchanged |

Known failures not caused by this round (both fail at the base 01f35090f; primary's): codex
test_s47d_claude VersionRecordTests (runtime digest differs from 0.8.110, H-N09-3 version bump) and
test_golive_transport test_lifetime_registry_existing_entries_are_byte_preserved (pins the sha256 of
tests/lifetime_caps.json up to the adapters/contained_transport.py entry: the first N09 round inserted
`container_runtime.py::engine_mount_refusal` inside that pinned prefix; hash at af4adf031 0ea85c8f.. = pinned, at
01f35090f 84413e2a..). Fix for the primary: move that one entry after the pinned prefix (not done here: registry order
is pinned by other guards too).

## Primary correction (before confirmation)
- lifetime_caps.json: the engine_mount_refusal entry (unchanged text) moved from inside the pinned pre-U10 prefix to the end
  of `sites`; test_golive_transport registry-hash test was red on the branch since 798745a3d, green now with
  test_lifetime_cap_guard and test_golive_mounts (111 OK). No assertion changed.

## Fix round 2 (confirm review B1-B5)
No existing assertion was changed or removed. New tests only: tests/test_golive_mounts.py (four
EffectiveMountReadbackTests methods, the new LaunchPathReadbackPinTests and ProtectedRootsCallerTests classes) and
tests/test_golive_profiles.py (the new ProtectedRootsLauncherTests class). Product behaviour that existing tests now
meet unchanged:

| Existing test | Behaviour change it now passes through | Assertion |
| --- | --- | --- |
| test_golive_mounts EffectiveMountReadbackTests.assert_refused_before_start (all callers) | the read-back refusal message now says "refused before it started ... it was removed." (or "could not be proven removed, so its slot is held") instead of "refused and removed before it started" | unchanged (`'before it started'` still asserted) |
| test_golive_mounts test_the_machine_layout_names_the_shared_root_roles | the read-back passes the machine's layout to `engine_mount_refusal` (B4) | unchanged |

## Decision correction (fixture-only, option a)
Reason: fix round 2's B4 (the pre-start read-back requires every planned machine source to lie inside a child role of the
share layout) refused launches that existing tests expected to succeed, because their run workspace was outside the
layout roles. Change: ONLY the machine-launch fixtures. test_container_machine.py (new helper `isolated_share`; used by
MachineCheckTests, MachineBindingTests and MountCompareTests launch cases) and test_container_machine_wiring.py
(MachineLaunchCase run workspace) now use a temporary share strictly inside the workspace base with a fresh 0700 run
folder under `<share>/workspaces/`; the fake machine's advertised share, the MachineSpec workspace_root/workspace_base
and the runtime workspace_base are consistent. No assertion, expected reason, RuntimeCase, product file or
ACTIVATION_BLOCKERS changed (the share assertions compare with the temporary share where they compared with ROOT_DIR;
the trailing-slash test still gives the root with a trailing slash). B4 coverage shown intact: with the role check
removed, three test_golive_mounts tests go red. Production workspace placement inside the roles is still H-N09-4 (open,
blocks activation).
