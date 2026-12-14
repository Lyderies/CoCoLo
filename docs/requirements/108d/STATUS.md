# 108d STATUS (fix/108-ll-owner-state)
- LL-1 implemented: `private_owner_state()` wraps the body of `main` in scripts/linux_limits_check.py. Test added in
  tests/test_linux_limits_check.py (RED then GREEN); scripts/test-requirements.json regenerated (one new S29a-8 check).
- No product change, no existing assertion changed or removed (no assertions.md needed).
- Remaining: the real run happens only in the linux-limits CI job on the next push (primary).

## D1738 fix round 1 (test-side; no product change, no accepted assertion changed)
- MED-A lifecycle: `RealEnv._run` now holds `admission_authority(state_root)` around the whole run (launch, wait, stop, rm,
  workspace cleanup), not only `runtime.launch`. Host call site mirrored: `project_service.py:278-280` `serve_project` binds
  `with admission_authority(state.root):` around the whole `_serve_project` lifetime (git_admission.py:30-37 docstring:
  "Keep it installed through teardown and owner reconciliation").
- MED-B no silent fallback: `admission_binding(cr, state_root)` (scripts/linux_limits_check.py) imports
  `<package>.git_admission`; missing/empty `__package__` raises RuntimeError before any engine call. A test double supplies its
  own `admission_authority` context explicitly (FakeRuntimeModule).
- MED-C: LL-2 now asserts the fake Podman got the run/create call, the active authority equals the state root at launch and at
  cleanup (rm), is released afterwards, plus the unbound negative (exact "the workspace or login path is unsafe or unreadable",
  no run call) and the lifecycle-order test with the double.
- Cause source lines: runtime construction `scripts/linux_limits_check.py` RealEnv._run (ContainerRuntime(... state_root=<private
  folder>/state)); `container_runtime.py:1805-1806` `_workspace_plan` calls `require_authority(self.state_root)` for writable
  workspaces; `git_admission.py:61-74` `authority_root()` falls back to `host_paths.default_state_root()` (host_paths.py:308) when
  nothing is bound, `require_authority` raises ValueError on inequality; `container_runtime.py:1771-1772` maps
  `(ValueError, TypeError, OSError)` to "the workspace or login path is unsafe or unreadable" (the `launch` refusal, ~1878-1880).

## LL-5 (fix/108-ll5 from 265188ccd)
- Implemented in scripts/linux_limits_check.py (`_through_init`, `_init_in`, `probe_hosts`, `cgroup_of`, `pid_namespace`;
  `CgroupEvidence.probe_hosts` / `first_cgroup`). Tests added in tests/test_linux_limits_check.py, RED then GREEN;
  catalogue regenerated twice byte-identical (7 new S29a-1/S29a-2 checks). No product change, no assertion changed.
- Remaining: CI run 7 linux-limits job is the real proof (primary pushes).

## LL-6 (fix/108-ll6 from fe31a1172)
- Product finding: the effective start check in container_runtime.py takes the tightest limit on every level from C
  (State.CgroupPath) down to the first process's cgroup, so it already verifies the cap on C's child; no product defect,
  no product change.
- Implemented in scripts/linux_limits_check.py (`_holder`, `_identity` returns the capped side and path, `_memory` /
  `_pids` read that cgroup's own events and counters, `CgroupEvidence.usage_cgroup`; the watch also reads K's
  `memory.events.local oom`, `pids.current`, `pids.events.local` and measures usage on the capped cgroup). Tests added in
  tests/test_linux_limits_check.py, RED (3) then GREEN; catalogue regenerated twice byte-identical (8 new S29a-1/S29a-2
  checks). No assertion changed.
- Remaining: the next CI linux-limits run is the real proof (primary pushes).

## LL-7 (fix/108-ll6, after 99b1829c6)
- Implemented in scripts/linux_limits_check.py (`_holder` returns "both" for equal memory caps, `_equal_caps` sums C's and
  K's own oom / oom_kill, usage on K or C; the watch reads C's memory.events.local oom_kill and resets memory.peak on K,
  falling back to C only when C's reset works). Tests added (RED 4, GREEN). No product change.
- Open for the owner: the LL-6 assertion in `test_LL_6_cap_on_both_or_a_lower_competing_limit_is_not_attributed`
  (`both = {"C memory.max": MEMORY_CAP_BYTES}` -> unknown, comment "the same cap on both: which one fired is not known")
  still passes unchanged, but now only because that fixture has no C oom_kill counter. Its intent contradicts LL-7;
  proposed change (not made, needs approval): drop that memory equal-caps line (LL-7 tests cover equal caps) or add
  `"C memory.events.local oom_kill": 0` to its fixture and expect `enforced`.
- Remaining: the next CI linux-limits run is the real proof.
