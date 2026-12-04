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
