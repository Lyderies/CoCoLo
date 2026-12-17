# G4 A0 — AB1 / AB11 (sub-gate 4.2)

Authority: user builder brief and docs/requirements/n094/STATUS.md activation
blockers AB1 and AB11. Runner remains OFF; no real engine, install or commit.

- G4A0-AB1: On Darwin, machine_for(state_root) returns a Refusal with a plain
  reason when the stored CoCoLo machine is missing or stopped, or settings are
  unreadable. It never selects Podman's default machine or direct execution.
  Linux resolution keeps its existing behavior.
- G4A0-AB11: contained_export checks the resolved shared machine root for a
  name-only machine, never the machine name or unrelated Linux workspace base.
  A root aliasing a protected/state path refuses before shared allocation; a
  non-aliasing root passes even with an unrelated aliased workspace base.

Merge bar: matching red regressions before product edits, named affected green
tests where the sandbox permits, custody structural guard audit green, identical
double catalogue regeneration, and explicit native socket/process replay hand-off.
Only machine_for may change in container_launch.py. Primary owns red/green commits.
