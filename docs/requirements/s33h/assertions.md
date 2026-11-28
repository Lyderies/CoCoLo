# Assertions and fixtures

Existing assertion expressions changed or removed: none.
Authorized exhaustive fixtures, old -> new (S33H-READ, decisions 568/621):
- test_core_api_round4.READS: prior set -> prior set plus `settings.get`.
- CoverageRound4.CALLS: prior mapping -> prior mapping plus `settings.get: ({}, "settings")`.
Every equality, allowed/refused scope expectation and record-effect assertion is preserved.
