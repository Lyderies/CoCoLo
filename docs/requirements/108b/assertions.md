# Assertions changed in batch 0.8.108 fix round 1

None changed. Test setup only: test_container_machine_wiring.py LauncherTests.setUp and MachineLaunchCase.setUp now patch
`container_launch.ACTIVATION_BLOCKERS` to () (the tests build a launcher with explicit settings, which M1 now refuses while a gate is open).

Needs an owner decision (not done): removing "0.8.87" from runner.RUNNER_OFF would change the existing assertions in
test_golive_activation.py (RUNNER_OFF constant, lines 25, 475, 766), test_audit_a4r_runner.py (LINE) and docs/troubleshooting.md.

# Assertions changed in batch 0.8.108 fix round 2

None changed or removed. Added tests only (test_runner_check_authority.ProtectedOwnerRootEntryTests, test_golive_activation.DirectLauncherGateTests,
test_bytecode_update.WizardPublicationMessageTests). install.py text: the hedged non-publication message is new; the definitive message is
unchanged. The earlier owner decision on RUNNER_OFF "0.8.87" is still open.

## D1701 primary-decided (expectations written in this unit, never accepted; changed old -> new)
- test_runner_check_authority.ProtectedOwnerRootEntryTests.test_ac_b_*: admission_authority entries `[foreign root]` -> `[None]` (all refusal and no-work assertions kept).
- test_ac_c_* (renamed ..._gets_none_and_stops_at_the_real_collector_authorization): entries `[foreign root]` -> `[None]`; the mocked LearningState and
  collector gate are removed: the real LearningState and require_authorized_collector_runtime run on a disposable unauthorized root, rc != 0, os.execv and
  collector_startup never called.
No other assertion changed.

# D1717 real-container test helpers (fix/108-real-tests)

No existing assertion changed or removed. Test-side only; no product code touched. New tests: tests.test_real_probe_helpers (unit).
