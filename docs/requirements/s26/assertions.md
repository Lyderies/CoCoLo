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
