# Assertions changed in batch 0.8.108 fix round 1

None changed. Test setup only: test_container_machine_wiring.py LauncherTests.setUp and MachineLaunchCase.setUp now patch
`container_launch.ACTIVATION_BLOCKERS` to () (the tests build a launcher with explicit settings, which M1 now refuses while a gate is open).

Needs an owner decision (not done): removing "0.8.87" from runner.RUNNER_OFF would change the existing assertions in
test_golive_activation.py (RUNNER_OFF constant, lines 25, 475, 766), test_audit_a4r_runner.py (LINE) and docs/troubleshooting.md.
