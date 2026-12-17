# G4 A0 fix-round assertion changes

No existing assertion was changed or removed. T1/R2 adds independent non-protected
alias-boundary coverage and asserts folder identity/opening, custody marking and
shared allocation are never entered. T2 requires replacing the global synthesized-machine
fixture with resolver-scoped synthesis after the blocked tests-first commit; new assertions forbid extra inspection
and direct-run calls. All existing runtime-engine assertions remain unchanged.
R1 adds a plain podman_missing refusal with empty PATH and no engine execution.

## Fix round 2 — T2 (user-authorized confirmation correction)

Requirement: allow only the ONE expected resolver inspection of `cocolo`, with
exact forwarded arguments, and reject duplicate inspections or direct runs.

In ResolverTests.test_running_machine_fixture_never_masks_extra_inspect_or_direct_run:
`assertEqual('cocolo', machine_for(...).name)` ->
`assertEqual(expected, machine_for(...))`, where expected is the complete stored
MachineSpec; `assertEqual('cocolo', expected.name)` preserves the name assertion.
Added `assertEqual(1, resolver_inspection.call_count)` and
`assert_called_once_with(runner, expected)`; the fixture also checks count == 1,
the expected spec and empty extra args/kwargs before synthesizing a machine.
Existing out-of-resolver inspection and direct-run refusal assertions remain.
This strengthens coverage; no assertion is weakened or removed. The temporary
duplicate production inspection makes this regression red; byte-identical
restoration makes it green. See STATUS.md for the required-suite baseline limits.
