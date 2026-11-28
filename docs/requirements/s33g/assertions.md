# Existing assertions
No existing assertion expression or snapshot changed or removed.
Conformance fixture extensions required by S33G-READ:
- test_core_api_round4.READ(S)/CoverageRound4.CALLS: prior read methods -> prior methods plus clients.get ({}, clients).
  This preserves the exhaustive scope matrix and handler-table equality assertions, and exercises the new approved read.
Terminal round2 FakeCore fixture setup copies the new captured clients.get reply; the fake handler returns that supplied
reply. All existing comparisons remain unchanged. Existing terminal captures preserved; one real in-process reply added.

## Round 2
No existing assertion was changed or removed. New requirement-linked regressions were appended.
The terminal F4 fixture assignment changed from `install.Lines = <client diagnostics>` to
`install.Clients = <same client diagnostics>`; the assertion expressions and expected strings
are unchanged. Client diagnostics belong to Clients; install Lines retain S33e's details toggle.
