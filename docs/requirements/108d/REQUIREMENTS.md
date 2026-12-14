# 108d requirements (fix/108-ll-owner-state, D1726)

## LL-1: the linux-limits probe has its own private owner state
`scripts/linux_limits_check.py` runs outside the test worker, so on a CI runner (no owner state folder) the probe copy's
spawn guard refused with NativeLaunchRefused "cannot rule out a session" (PR #12 run 2, after the D1707 digest fix).
The probe now runs `main` inside `private_owner_state()`: a temporary HOME with a private 0700
`.local/state/codex-agents` (the same pattern as `own_owner_state` in tests/test_install.py), HOME and XDG_STATE_HOME
pointed at it for the run and restored afterwards. Never the real owner's state; no product change; no environment bypass
of a product check (the guard itself runs unchanged and finds a real private root).

Evidence (registered under S29a-8): `test_linux_limits_check.RealEnvLogicTests.test_LL_1_probe_runs_with_its_own_private_owner_state_not_the_absent_real_one`
(no podman). RED before the change (guard answer "cannot rule out a session: the owner state root is unsafe or
unreadable"), GREEN after. The probe's real Linux run happens only in CI.
