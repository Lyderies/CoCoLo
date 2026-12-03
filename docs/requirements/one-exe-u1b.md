# ONE-EXE U1b requirements

Authority: DESIGN-0.4.0-one-executable.md sections 1, 6, 7 (ONE-3, ONE-4, ONE-9b). U1b moves the installer steps (install.py,
both nested package installers, the installer's own owner-CLI calls, prepare-bytecode, rollback), the commit and the billing
hand-offs into the setup process. The fresh-process bytecode proof stays the only second start.

Protected scopes and bounds (scripts/setup_wizard/inproc.py `SCOPES`): installer transaction 900 s, commit and index
reconciliation 120 s, records/service hand-over 600 s, all end-to-end monotonic from the start of the call. Cancellation is latched
inside a scope and delivered after it. The deadline is checked between steps (install.py `_deadline_passed`); on expiry the
installer fails and rolls back through its journal. A single step is bounded by its own timeouts, so the worst case is the deadline
plus the longest step.
