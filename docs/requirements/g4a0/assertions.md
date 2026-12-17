# G4 A0 fix-round assertion changes

No existing assertion was changed or removed. T1/R2 adds independent non-protected
alias-boundary coverage and asserts folder identity/opening, custody marking and
shared allocation are never entered. T2 requires replacing the global synthesized-machine
fixture with resolver-scoped synthesis after the blocked tests-first commit; new assertions forbid extra inspection
and direct-run calls. All existing runtime-engine assertions remain unchanged.
R1 adds a plain podman_missing refusal with empty PATH and no engine execution.
