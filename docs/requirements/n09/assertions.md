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
