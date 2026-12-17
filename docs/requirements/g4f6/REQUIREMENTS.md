# G4 F6 — H-N19 / D1252 (sub-gate 4.8)

Authority: `docs/requirements/s26/U21-CHECKLIST.md:27`, citing
`docs/requirements/s26/STATUS-u17g.md:475` (the cited source is absent from this checkout).

- G4F6-OWNER: Runner provider-session construction must be refused before invoking
  the factory unless inside Runner.run on its registered owner store, in the run's
  thread, holding the selected runner.lock. Legacy .orch, an idle Runner with an
  acquired lock, and a released/replaced lock confer no contained construction authority.
  Direct ContainedTransport construction must enforce the same boundary before
  initializing adapter state, even when no Runner factory was used.
- G4F6-RELEASE: Through runner.main release-custody, billing record removal must
  wait or refuse while a registered runner holds runner.lock. Prove this with real
  threads and OS locks, then prove release succeeds after runner shutdown.

The runner activation gates remain closed. No commits in this builder; the primary
records red and green commits. No existing assertion is weakened.

Initial verification: runner.py:703 constructs before the owner check at :705;
begin_session constructs at :1639 and :1681 without that check. The existing
_require_contained_owner (:684) checks only descriptor/inode identity, not run
scope or OS lock ownership. release_billing_record (:2999, :3025-3027) already
serializes registration and takes nonblocking project runner locks. Existing
test_golive_routing.py:255 invokes release directly in the runner thread, so it
does not supply the requested production-entry concurrency proof.
