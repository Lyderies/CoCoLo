# S26 go-live U1 accepted, corrections C1-C3: no existing assertion changed or removed

New helper `runner_start_sites` + `REVIEWED_RUNNER_SITES` and two new tests in `test_golive_activation.py`
(`OrchSubcommandTests.test_u1c1_runner_start_pin_reports_module_imports_and_non_call_references`,
`test_u1c1_runner_is_reached_only_through_the_reviewed_sites`; GL-ACT-3, RUNNER-OFF-1). The round-2 test
`test_u1r2_run_is_the_only_start_and_passes_runner_refused` is byte-for-byte unchanged; the new pin allows exactly its
two reviewed sites. C2/C3 are STATUS.md text only. No product file changed.

# S26 go-live U1 acceptance corrections (K1, K2): no existing assertion changed or removed

New tests: `DefaultTests.test_u1k1_seam_pin_reports_namespace_and_star_imports_from_the_launch_module` (GL-ACT-2,
`test_s26_container_dispatch.py`); `ActivationGateTests.test_u1k1_gate_scan_reports_namespace_and_star_imports_from_the_launch_module`
(GL-ACT-1) and `OrchSubcommandTests.test_u1k2_each_control_route_succeeds_with_its_effect_and_starts_nothing`
(GL-ACT-3, RUNNER-OFF-1) in `test_golive_activation.py`. New helpers `launch_module_definitions` and
`launch_namespace_imports` (`test_golive_activation.py`). Two existing helpers now report MORE (a strengthening; no
existing test body edited): `computed_gate_access` and `seam_dynamic_access` add the `namespace-import` hits, and
`seam_dynamic_access` reports as `module-use` a read of a name off the launch module that the module does not define
itself (before: any public name passed, e.g. `container_launch.sys`). The pinned lists `REVIEWED_COMPUTED_WRITES` and
`REVIEWED_COMPUTED_ACCESS` are unchanged (no existing site hits the new forms). No product file changed.

# S26 go-live U1 fix round 2 (M2, L2, L3, Q): no existing assertion changed or removed

Only new helpers and new tests: `launch_module_seam_sites` + `REVIEWED_LAUNCH_MODULE_SITES` and
`DefaultTests.test_u1r2_launch_module_has_only_the_reviewed_seam_sites`,
`test_u1r2_launch_module_scan_reports_reexports_and_wrappers` (GL-ACT-2, `test_s26_container_dispatch.py`);
`computed_gate_access` + `REVIEWED_COMPUTED_WRITES` and `ActivationGateTests.test_u1r2_no_computed_name_or_namespace_write_can_close_a_gate`,
`test_u1r2_gate_scan_reports_computed_names_and_namespace_writes` (GL-ACT-1),
`RunnerGateTests.test_u1r2_runner_refused_fails_closed_when_gates_are_open_unreadable_or_malformed` and
`OrchSubcommandTests` (three tests; GL-ACT-3, RUNNER-OFF-1) in `test_golive_activation.py`. Every existing test body is
byte-for-byte unchanged. Product behaviour changed for one path, covered by the new L3 test rather than an edited one:
`runner.runner_refused` now also refuses when `SETTINGS` is not a `ContainerLaunchConfig` or the gates are not exactly an
empty tuple (before: any non-None switch with falsy gates turned the runner on). No existing test asserted the old
behaviour for such values.

# S26 go-live U1 fix round 1 (M1, L1): no existing assertion changed or removed

`tests/test_s26_container_dispatch.py` `DefaultTests.test_r1_production_launcher_call_never_passes_explicit_settings`:
both original `assertEqual`s are unchanged (`[('project_driver.py', 2, [])]` and
`[('codex_agents/project_driver.py', 'call', 2, [])]`). The scanned file list moved into `seam_pin_sources`, which is
STRICTER: it fails when either root is missing or the probe is not at `scripts/probe_s26_container.py`, and exempts only
that exact path (before: any file named `probe_s26_container.py`). Added: `assertIn(scripts/setup_wizard/effects.py)`,
`assertNotIn(scripts/probe_s26_container.py)`, and `assertEqual(REVIEWED_COMPUTED_ACCESS, <seam_dynamic_access hits>)`.
New tests: `test_u1r1_seam_pin_reports_computed_access_to_the_launch_module`,
`test_u1r1_seam_pin_exempts_only_the_exact_probe_and_needs_the_scripts_root` (GL-ACT-2).

`tests/test_golive_activation.py` `ActivationGateTests.test_no_flag_environment_or_setting_closes_a_gate`: unchanged
assertions; added `assertTrue(ORCHESTRATION.is_dir() and SCRIPTS.is_dir())`, `assertIn(SOURCE, sources)` and
`assertIn(SCRIPTS/setup_wizard/effects.py, sources)` before the scan.

# S26 go-live U1 (GL-ACT-1..3): one existing assertion changed, none removed

`tests/test_s26_container_dispatch.py` `DefaultTests.test_each_open_ipc_blocker_refuses_activation_before_state_or_engine_access`:

- Old: `assertEqual({'vm_share_layout', 'identity_login_binding', 's20_low_d', 's20_low_b', 's20_low_c',
  'choice6_seccomp_review', 'reviewed_image', 's29a'}, {keys of ACTIVATION_BLOCKERS})`.
- New: the same exact-set `assertEqual` with the five GL-ACT-1 runner gates added: `runner_write_profile`,
  `runner_store`, `independent_deadline`, `runner_transport`, `login_confidentiality` (13 keys).
- Reason: GL-ACT-1 adds these gates; the pin stays an exact set (stronger, nothing dropped).
- Added (not changed): a second loop over EVERY shipped gate, each alone, refusing `launcher_for` before
  `journal_state_root`, `machine_for` and `runtime_for` are called. The original three-gate loop is byte-identical.
  Requirement tag `GL-ACT-1` added to the decorator.

`DefaultTests.test_r1_production_launcher_call_never_passes_explicit_settings`: the original
`assertEqual([('project_driver.py', 2, [])], calls)` is unchanged. Added (GL-ACT-2): the scan covers the whole installed
orchestration tree and the repository `scripts/` (only `probe_s26_container.py` excepted), asserts the runner modules
are in it, and also reports aliased imports, non-call references, getattr-style strings and direct `ContainerLauncher`
construction; the only allowed hit is `('codex_agents/project_driver.py', 'call', 2, [])`. Tag `GL-ACT-2` added.

# Fix round 2: no existing assertion changed or removed

- `test_container_recovery.py:674`: fixture-only `login_names=(('codex', 'reader'),)` supplies the selected
  CoCoLo login required for the initial new run, before the recovery scenario starts.
- Existing S26 MED-1 concurrency/registration/open fixtures now inject `cocolo_login_busy` in place of
  `invalid_spec` or `history_service_unavailable`; the asserted message and all original no-slot/no-child checks
  are unchanged. New assertions check the correct reason, real concurrent reservation reason and stored-read
  compatibility. The inherited C3 assertion is unchanged, with its pre-existing product defect reported in STATUS.
- AST comparison against `7a68c185` (`r2-assertion-audit.json`): all 142 recovery and all 132 existing S26
  assertion calls remain unchanged; S26 adds 17 assertion calls.

# Existing assertions changed in fix round 1 (historical)

`DispatchTests.test_primary_probe_cleans_effects_when_start_reply_is_lost`:

- Old: `assertRaisesRegex(RuntimeError, 'lost start reply')`.
- New: `assertRaisesRegex(RuntimeError, 'cleanup still needs OS death proof')`, plus
  `assertEqual(1, len(created))` after recording the successfully created handle in the injected lost-reply wrapper.
- Reason: MED-3 now takes the real owned-spawn / `start_dispatch` route. That custody boundary converts a lost
  reply to a conservative container refusal rather than exposing the injected transport exception. The new
  check proves the effect occurred before the reply was lost. All original empty-container, empty-proxy and
  default-network-only cleanup assertions are retained exactly.

No other assertion present at `da330645` was changed or removed. The additional assertions are new regression coverage.

## Decision 996 (primary): C4 fixture network wiring
tests/test_container_recovery.py ContainerRecoveryHoldTests.setUp: no assertion changed. The fixture now wires the same FakeNetPodman
run-network engine the S26 tests use, because S26 makes every contained dispatch prepare its per-run network (production always has
one). Root cause (Opus): the fixture's fake podman answered `network create` with "unknown command", so the first container never
started; round 1 had hidden this by refusing earlier at admission.

# S26 corrections round 1 (review 040-s26-review-run-20261205-093608, branch fix/s26-r1)

`DefaultTests.test_each_open_ipc_blocker_refuses_activation_before_state_or_engine_access`:

- Old: `assertEqual({'vm_share_layout', 'identity_login_binding', 's20_low_d'}, {key for key, _ in ACTIVATION_BLOCKERS})`.
- New: the same equality over the enlarged set `{'vm_share_layout', 'identity_login_binding', 's20_low_d', 's20_low_b',
  's20_low_c', 'choice6_seccomp_review', 'reviewed_image', 's29a'}`.
- Reason: the verifier asked that S20 LOW-B/C, the Choice 6 seccomp review, the reviewed image and S29a are refused IN
  CODE as ACTIVATION_BLOCKERS entries. This strengthens the check (a superset, still exact equality); the per-blocker
  refusal loop and its `machine_for`/`runtime_for` not-called assertions are unchanged.

`DefaultTests.test_default_stays_off_even_with_child_environment_switches`:

- Old: `importlib.reload(container_launch)`, then `assertIsNone(container_launch.SETTINGS)` and
  `assertIsNone(container_launch.launcher_for('project', None))`.
- New: the shipped source is executed as a fresh module (`codex_agents._s26_fresh_container_launch`, only in a patched
  `sys.modules`) under the same environment; `assertIsNone(fresh.SETTINGS)` and
  `assertIsNone(fresh.launcher_for('project', None))`, plus `assertIs(sys.modules['codex_agents.container_launch'],
  container_launch)`.
- Reason: verifier LOW test hazard: `reload` replaced `ContainerLaunchRefused` and `NETWORK_LOCK` for every later test
  in the process (order-dependent isinstance/lock-identity failures). Both original assertions are kept on the same
  freshly executed source; one assertion is added.

No other existing assertion was changed or removed. Product behaviour changed for three existing paths, each
covered by new tests rather than edited ones: `LoginStore.recover_container` now skips (and returns the names of)
unsafe or vanished lock files instead of raising `ValueError`/`OSError`; `ContainerRuntime.stop` fixes a gone result
before login custody work and appends a note to its `detail` when that work fails; `network_policy` raises
`NetworkPolicyBusy` after its bound instead of blocking. No existing test asserted the old raising or blocking.

## GL-CON-4 simulated command admission

The command, mount and owner-field tests called the Codex adapter without a login home. The personal instruction check stopped the calls before the command assertions. These tests now supply a private empty directory alongside the synthetic workspace to Codex only. The Claude adapter receives its original request. No existing assertions changed or were removed. The same tests still require approved commands to map, prohibited bridge arguments to fail for the expected reason, and invalid requests to leave the engine untouched. A new control proves that omitting the home or adding personal instructions still prevents admission. No engine or real login is used by this control.

## D1651 (GL-STORE-12): real container launch tests

- No assertion changed, weakened or removed.
- Fixture added: `RealContainerLaunchTests.setUp` now calls `tests.helper_pins.pin_helpers(self)` as `fake_launcher`
  does, so the production watchdog finds a trusted protected runtime copy (without it the bridge aborts with
  `watchdog_unavailable` caused by `ValueError('no trusted protected runtime copy')`). `setUpClass` skip behaviour is
  untouched (the class is still skipped before any `setUp` when no real engine is present).
- Diagnostic print added: `test_real_bridge_launch_runs_in_a_container` and `test_real_bridge_deadline_stops_the_container`
  call the bridge through `run_child_recorded`, which prints `[D1651 cause] ` plus the `type:str` chain of the exception
  and its `__cause__`/`__context__` (or the outcome dict on an abort) to stderr, then returns/raises unchanged.
