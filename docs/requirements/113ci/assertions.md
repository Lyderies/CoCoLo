# 113ci-1 assertion record (D1849)

The existing equality assertion `self.assertEqual(stored.spec(), container_launch.machine_for(self.state, system="darwin"))` is preserved verbatim inside the inspection patch. The test now also asserts that the resolver inspects the stored spec exactly once.

## Round 2 (D1849; G4F6-OWNER)

Changed assertions old -> new: **none**. All 173 health, 138 goal and 8 socket
assert/fail calls are AST-identical to dd11015d1, including the seven previously
failing assertions. Only their fixtures change: legacy/outside-run construction
-> registered disposable owner stores and actual Runner.run authority.

The health fixture executes its existing assertions from run's load-state callback,
after real registration resolution, flock acquisition and run-thread publication.
It unwinds through real shutdown before the automatic first session. Fake adapter
metering and liveness have concrete values so shutdown can serialize state.
The goal fixture removes its owner-store lookup mock. The socket core and runner
share the registered store; all core-death, continuation and status assertions remain.
