# Batch 0.8.87 integration seams (builder, COCOLO-EXCEPTION, logged in NATIVE-LAUNCHES.md)

Worktree ~/Code/temp/cocolo-0887, branch batch/0887, base 54ac9760. Brief: control project
reviews/040-batch0887-seams/brief.md. No new requirement IDs: each seam is resolved against the accepted requirements
of the units that meet in `child_launch.py` (A2M1-1 from 0.8.86, A4R-1 from A4-R, A2M2-1 from the A2/A3 follow-ups).

## Seam S1: runner children lost the custody markers (A4R-1 x A2M1-1)
- A2M1-1 keeps exactly `child_launch.CHILD_COCOLO_VARIABLES` (COCOLO_RUN_TAG, COCOLO_TEST_CUSTODY,
  COCOLO_TEST_UNIT_TOKEN) in every child: stop, cleanup and the test leak check find descendants by them; each grants
  nothing.
- A4R-1 allowlists the runner child environment and its canaries (COCOLO_TOKEN, SSH_AUTH_SOCK, tokens, the other
  provider's home) are all credentials or homes; the custody markers are neither.
- Resolution: `runner_transport.CHILD_ENV_COMMON` (the one A4R-1 allowlist) includes the custody markers, taken from
  `child_launch.CHILD_COCOLO_VARIABLES` so the list is still named once. No other COCOLO_* name passes; `extra_env`
  still passes the same rule (a COCOLO_TOKEN there is still refused).
- Evidence: codex:tests.test_s1_child_launch
  `CredentialEnvironmentTests.test_A2M1_1_production_builders_bind_no_cocolo_credential` (codex, runner) and
  (claude, runner): red on 54ac9760 (markers None) -> green; A4R-1 tests in codex:tests.test_audit_a4r_runner stay green.

## Seam S2: the A2M1-1 sweep and the A2M2-1 Codex child boundary
Two facts from A2M2-1 meet the A2M1-1 sweep (written on the 0.8.86 base, before A2M2-1 existed):
- (b) A Codex app-server model child runs only on the gate path with an isolated absolute CODEX_HOME. The sweep's
  synthetic caller had no CODEX_HOME, so `child_launch` refused (codex, model, gate) before any environment check:
  both sweep tests errored. Resolution (fixture input, no assertion): the (codex, model, gate) row's caller carries an
  isolated CODEX_HOME, as every real gate caller does (codex_gate.open_session passes one).
- (a) Every non-primary Codex model child (paths restricted, bridge, container, gate, billing) carries
  `COCOLO_CHILD_SESSION=1`, set by `child_launch` AFTER the credential filter.
  A2M1-1's written rule is "no COCOLO_* other than the listed markers", and its table lists each kept variable with a
  written, tested reason that it grants nothing. COCOLO_CHILD_SESSION grants nothing either: it is a constant `1`,
  carries no secret or endpoint, and its only effect is that the protected runtime copy REFUSES the primary-host
  commands to that child (A2M2-1). So it is a listed marker with a reason, under these limits:
  - only the exact value `1`, only on the Codex model children A2M2-1 names (never on Claude, diagnostics, login,
    runner or observation; the production-builder check stays strict: no marker on the runner or the Claude gate);
  - a caller-supplied COCOLO_CHILD_SESSION is still removed by the filter (it is not a pass-through custody marker),
    and `CHILD_COCOLO_VARIABLES` is unchanged;
  - the credential/endpoint checks (COCOLO_TOKEN, COCOLO_CORE_SOCKET, a later COCOLO_* name, the lower-case spelling,
    the token value anywhere) and every negative control are unchanged; new negative controls prove the exemption is
    exact (the marker on a row A2M2-1 does not name, or with another value, is caught).
- Evidence: codex:tests.test_s1_child_launch `CredentialEnvironmentTests` sweep and negative-control tests: red (2
  errors) on 54ac9760 -> green. Assertion map: assertions.md.

## Seam S2b: the disabled-filter negative control and the A4R-1 allowlist
- A2M1-1's negative control "a disabled filter is caught" patched only `child_launch.without_cocolo_variables`. Since
  A4-R the runner rows pass two barriers (the A4R-1 allowlist, then that filter), so with only the filter disabled the
  runner rows stay clean and the control failed (found once the sweep errors above were cleared).
- Resolution: the control disables both barriers and still requires every production row to leak; a new assertion
  records the defence in depth (only the filter disabled: the runner rows stay clean, the runner's version diagnostic
  and the Claude gate leak). Assertion map: assertions.md.

## Seam S3: S26 launcher workspace base x the S19b machine-wiring fixture (native only)
- S26 (`container_launch.launcher_for`) checks run workspaces against `ContainerLaunchConfig.workspace_base`, else the
  host scratch base (S26 STATUS: "`workspace_base` can explicitly name the approved scratch base. The factory otherwise
  uses the existing host scratch authority"); production bridge workspaces live in the host scratch base.
- codex:tests.test_container_machine_wiring `MachineLaunchCase` keeps its run folder in the machine's workspace base and
  its config named no base. In the S26 builder's sandbox the host scratch base was unavailable (None), so the machine's
  base was used and the module passed; natively it is the per-user cache folder and 9 tests errored ("the workspace or
  login path is unsafe or unreadable"), on 54ac9760 as well.
- Resolution (fixture configuration, no assertion): the fixture's config names its base (`workspace_base=self.base`),
  the documented S26 way; no product change. Red 9 errors on 54ac9760 -> green 36/36.
