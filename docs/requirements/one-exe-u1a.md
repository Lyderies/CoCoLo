# ONE-EXE U1a requirements

Authority: DESIGN-0.4.0-one-executable.md (sections 1, 6, 7). Owner decision 2026-12-03: setup and update run through one
long-lived Python engine. U1a covers the owner tools (attest.py), this clone's CLI operations and the path helper, in-process.

- ONE-4 (U1a part): they run in the wizard's own process with today's arguments, exit statuses, streams and replies.
- ONE-6: the project is durably marked unproven before any in-process operation that may persist bytecode; if the mark fails
  the operation does not start.
- ONE-9a: the engine's cancellation handler stays in force for the whole call; a tool's termination never becomes an
  ordinary return code or lets another step run.

Progress and test mapping: docs/requirements/one-exe-u1a/STATUS.md; changed assertions: docs/requirements/one-exe-u1a/assertions.md.
