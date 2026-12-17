# G4C assertion changes

Existing assertions: **unchanged -> unchanged**. No existing test, expectation,
activation gate, inventory pin, runtime digest or lifetime cap was removed or weakened.

New witnesses are in `packages/codex-agents/tests/test_container_launch.py`, class
`ContainedPreparationLaunchTests` (G4C-1 and G4C-2). Initial red was the missing
production binder API. A subsequent machine-selection witness failed because
the cached preparation runtime overrode a newly selected launch machine; the
code now refuses before create. The settled-journal witness failed `cleaned !=
unknown` before the code recognized an existing positive launcher death proof.
Its paired negative still requires retained custody when only the journal is absent.

Fixture corrections during initial development supplied the private workspace
arguments and a synthetic trusted scratch base; the existing protected-root and
effective-mount checks remain real. Original production inputs/export decoding is
doubled in this class; binder, lane/worker handoff, contained custody allocation,
effective inspection, launcher, journal and stop paths are production code. No test
calls the contained verifier directly to establish closure. Native G2 proof is open
under H-G4C-1/2; global restart/orphan integration is H-G4C-4.
