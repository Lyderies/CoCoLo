# UPD-0888-7: does the update hand-over's idle-service stop really work? (found by the UNFREEZE builder, unverified)

Report (UNFREEZE builder, 2026-12-06): `takeover_owner.stop_service` enrolls with a `LearningState`, which `capability_path` rejects, so
its `service.stop_for_update` is probably refused `service_refused_enrollment` on a real service. The UNFREEZE command hit exactly this
until it used `client_paths(state)`. test_dupd1_idle_handover mocks the enrollment, so it cannot see it.
Real-world hint: the owner's first 0.8.85 -> 0.8.87 update stalled at hand-over phase hint_withdrawn with service_stop_failed (D1121): the
old service was not stopped. (It had a stuck run, so that may also be the cause; find out.)
Why it matters now: the owner's next update (0.8.87 -> 0.8.88) must stop the running 0.8.87 service through this path.

## Requirements
- UPD-0888-7a: a test that drives the REAL hand-over idle stop against a REAL running project service (own temporary state root and
  project, no mocked enrollment), from an installed earlier version where practical (0.8.87-shaped, or 0.8.85 like the existing
  0.8.85-installer tests). Show whether it is refused today (red) -- report the exact reason.
- UPD-0888-7b: if red, fix it (the same way the stop is authorised elsewhere, e.g. client_paths), keeping every check of the idle stop
  (no child counted, owner-only runtime folder, command line names the project and state folder). Green after.
- UPD-0888-7c: if it is NOT red, say so with the evidence and do not change code (the test stays as a guard).
Also check the e2e upgrade journeys (root test_e2e_dupd1_upgrade_journey*): do they exercise the real enrollment or not.
Work only in ~/Code/temp/cocolo-0888upd (fix/0888-update-bytecode, head 46f68a83). BUILDER-RULES apply. No version change (stays 0.8.88).
No assertion weakened. Register tests. ruff. Commit. Report <10 lines.
