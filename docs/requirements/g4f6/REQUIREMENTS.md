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

Fix round 2 protocol (accepted fix brief, 2026-12-18): runner.lock is advisory;
no Python mutex can make an external unlock or pathname replacement atomic with
factory invocation. Factories must therefore allocate only inert memory state:
no writer/custody reservation, persistent writes, process/thread starts or sends.
The runner checks authority before invocation and after the factory returns,
before publishing or using its result. A failed post-check discards the inert
adapter without invoking cleanup or any other adapter method. A later effect is
admitted by its own current check; this does not claim immunity to an arbitrary
external unlock after that check. Cooperative shutdown is stronger: its cleanup
and authority release serialize with session publication, reservation and startup,
and its announced stop intent is checked under that same mutex before starting.
The dispatch gate also refuses retired/shutting-down authority.
