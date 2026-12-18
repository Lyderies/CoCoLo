# PR #18 CI round 1

- 113ci-1 (catalogued as CI113-1, covering S19b-4 + A0) requires the VM-flow tests to avoid real Podman and machine access on every host and verify that Darwin resolves the stored spec when the named machine is running.

## PR #18 CI round 2 (accepted builder brief, 2026-12-18)

Diagnose the seven runner-start regressions against G4F6-OWNER. When only fixtures lack
production authority, register disposable owner stores and enter actual Runner.run
with its real runner.lock acquisition; never bypass or mock the authority checks.
Preserve every existing assertion. Verify the three regression modules and the
named F6, runner, lifetime, audit and routing modules through the named wrapper,
plus root test_generate_test_metadata. Activation remains off. This applies the
existing requirement IDs; it introduces no new catalogue IDs.

## PR #18 CI round 3

- CI113-3 requires the F4 result matrices to preserve every case, subtest label and assertion, use a 60-second attachment deadline on both matrices, and fit the existing CI time limits on loaded runners.
