# Assertion changes (batch 0.8.87 seams)

Nothing removed; no credential/endpoint check or negative control weakened. All in
packages/codex-agents/tests/test_s1_child_launch.py unless named.

## A1 (A2M1-1 x A2M2-1): `cocolo_leaks` allows the child-session marker only where A2M2-1 sets it
- old: `cocolo_leaks(environment)`: any COCOLO_* name (any case) other than MARKERS, or the synthetic token's value
  anywhere, is a leak.
- new: `cocolo_leaks(environment, child_session=False)`: the same, except that `COCOLO_CHILD_SESSION` with the exact
  value `1` is not a leak on a row A2M2-1 marks (codex, model, path in restricted/bridge/container/gate/billing). The
  sweep passes `child_session` only for those rows; the production-builder test passes nothing (runner, runner
  version, Claude gate stay strict).
- why: A2M2-1 (accepted, decision 1047) sets this marker after the A2M1-1 filter; A2M1-1 keeps only listed markers that
  grant nothing, each with a written reason, and this one grants nothing (its only effect is a refusal). Reason added to
  docs/requirements/a2m1/REQUIREMENTS.md and batch0887/REQUIREMENTS.md (seam S2).

## A2 (A2M2-1 (b)): the sweep's (codex, model, gate) caller carries an isolated CODEX_HOME
- old: every sweep caller = {HOME, PATH, credentials, markers}.
- new: the gate-path caller also has `CODEX_HOME=/fixture/isolated-codex-home` (input only; assertions unchanged).
- why: A2M2-1 (b) refuses a Codex app-server model child on the gate path without an isolated absolute CODEX_HOME,
  so the sweep errored before reaching the environment check; every real gate caller passes one.

## A3 (A2M1-1 x A4R-1): the disabled-filter negative control
- old: with `without_cocolo_variables` patched to a plain copy, every production row leaks.
- new: with that filter AND `runner_transport.child_environment` (the A4R-1 allowlist) patched to plain copies, every
  production row leaks (same assertion); plus, with only the filter disabled, the rows are exactly
  {codex runner: clean, claude runner: clean, codex runner-version: leaks, claude gate: leaks}.
- why: since A4-R the runner rows pass two independent barriers, so disabling one no longer exposes them; the control
  must disable both to prove the check can see a leak, and the added assertion pins the defence in depth.

## A4 (new negative controls, additive)
- `COCOLO_CHILD_SESSION` reintroduced with value `2` is caught on every row; with value `1` it is caught on every row
  A2M2-1 does not mark (2*3*7-5 = 37 rows, each leaking exactly that name).

## A5 (S26 x S19b): tests/test_container_machine_wiring.py `MachineLaunchCase` fixture config
- old: `ContainerLaunchConfig(image, seccomp_profile, grace_seconds=1)`.
- new: the same plus `workspace_base=str(self.base)` (configuration only; no assertion changed).
- why: S26's launcher checks run workspaces against the config's base, else the host scratch base; the fixture's run
  folder is in the machine's base, so the host-dependent default (None in the S26 builder sandbox, the per-user cache
  folder natively) made 9 tests error natively.
