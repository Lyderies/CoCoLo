# UNFREEZE: proof-gated restart of a frozen project service (owner 1065 yes, 2026-12-06; path C: launch path + service control)

## Why
Twice CoCoLo "froze": a review run came back with no usable result and kept holding a result slot (and, on 0.8.85, a dispatch was then
refused for every new review) until the OWNER restarted the project service (2026-12-05 09:06 and 2026-12-06 11:40). The owner wants the
primary to clear this without them. Background: ~/Code/temp/orchestrator-child-liveness/ANALYSIS-0.4.0-cocolo-freezes.md (read it).
0.8.87 already has D-CAP-1 (failed dispatch settled and released by the same service once it proves no child is left); this unit is the
backstop for anything D-CAP-1 does not settle.

## Requirements
- UNF-1 One owner-host CLI command (name it consistently with the learning-* commands, e.g. `learning-restart-service --project-root P`)
  that stops THIS project's service through its own authenticated stop path. Reuse the verified idle-stop path the update hand-over already
  uses (docs/troubleshooting.md "Update hand-over": service answers on the project's owner-only runtime folder as this account, command line
  names this project and state folder). Never a raw signal by pid or pattern, never an install, never touches the collector.
- UNF-2 Proof before stop: for every run/result slot the service holds, CoCoLo proves no child process is alive (launch journal + process
  identity checks, the same evidence D-CAP-1 uses). Any proof missing or uncertain (process check failed, journal unreadable, identity
  mismatch) -> refused with a named reason code, nothing changed (fail closed).
- UNF-3 After the stop, the service is started fresh on the next request as today, and the slots the old service held are released by the
  existing rules; a held-slot freeze is cleared. Prove it end to end: a test reproduces a frozen service (a held result slot with no child,
  new reviews refused) -> the command -> a new review is admitted.
- UNF-4 Refusal tests: a live child (refused, child keeps running), a failed process check (refused), a service that is not this project's
  (refused), a stop that does not complete (reported, nothing else changed), a command from a non-owner host class (refused).
- UNF-5 Each use (stopped or refused, reason, held slots released) is recorded and shown in learning-status; the reply says in plain words
  what happened.
- UNF-6 Do NOT bump the version (the primary sets it at merge: 0.8.88 is taken by UPD-0888 on another branch).

## Rules
Follow ~/Code/temp/orchestrator-child-liveness/BUILDER-RULES-0.4.0.md fully. Work ONLY in ~/Code/temp/cocolo-unfreeze (branch
feat/0889-self-unfreeze, from batch/0887 10e556ca). Never touch the control project, its services or the live state root
(~/.local/state/codex-agents). Requirements -> failing tests (red shown) -> code -> green. No existing assertion weakened (list any change
in docs/requirements/unfreeze/assertions.md). New account/collector op or reason code: run the op-set pin / reply-shape / refusal_steps
modules too. Register tests + requirement IDs (tests/requirements/unfreeze.json); metadata_errors []. ruff check . before commit. Keep
docs/requirements/unfreeze/STATUS.md current. Commit when green. Report under 10 lines.
