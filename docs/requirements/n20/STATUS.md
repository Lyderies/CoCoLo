# H-N20 / H-U21-B-1 (provider-independent part): owner VM sign-in entry wiring

Branch fix/111-n20 from af4adf031, builder b-n20. Brief: control project reviews/040-g2-build-plan/brief-n20.md.

## Requirements (tests/requirements/n20.json)
- N20-1 entry calls VMLoginController.sign_in for the selected login; success binds once through the existing binder; the
  production default identity source is unobservable and the entry says the login is unbound.
- N20-2 switched off: no provider persistence ships, so the entry refuses before any reservation and changes nothing.
- N20-3 re-sign-in, crash after persistence, stale completion and busy login through the entry.
- N20-4 refusal from a child session or container marker, and for bad provider/name, before any state; no settings or
  container route reaches the entry.

## Progress
- Red tests committed (tests.test_golive_u21_binding.OwnerSignInEntryTests, 8 tests, all failing: entry missing).
