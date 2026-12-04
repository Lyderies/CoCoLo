# Audit A2 fixes: local API, host commands, project start (AUDIT-0.4.0-since-1124.md part 2)

Source: the CoCoLo audit of 2026-12-04 (worker result and independent verifier corrections in the control project,
reviews/040-audit-a2-local-api-run-20261204-221102). Path C (security / launch path / stored format).
Base: 7ef0adf5 (installed 0.8.85). Severity as corrected by the verifier.

| ID | Finding | Requirement (observable) |
|---|---|---|
| A2-P1 | HIGH: restart recovery SIGKILLs a process group by a persisted pid alone (project_start.py `_reconcile_claim`, `_watch_reserved`, `_kill_group`) | The starter records its child's identity (pid and kernel birth time, `process_tree.process_record`) with the claim (`project_starts.child_birth`, additive column). Before ANY signal to a stranded child's group it re-reads the claim from the ledger (same project, attempt, pid and birth: project ownership) and the kernel record (same birth, still alive, still leading its own group). A pid now held by a later process is the original child gone: it is never signalled, and the claim ends as `service_ended`. When identity cannot be proven (no recorded birth, unreadable record) the process is left alone and the claim ends plainly as `failed` / `child_unverified`. A verified group first gets SIGTERM; SIGKILL follows only after STOP_GRACE_SECONDS and a fresh identity check. |
| A2-I1 | MED: wire decoder accepts NaN/Infinity; control.* and other state-changing methods ignore unknown or nested fields | The wire decoder refuses non-standard constants (`parse_constant=_no_constant`) with `parse_error`. Every method's parameters pass one bounded tree check before any effect (depth <= GOAL_INPUT_DEPTH, <= 4096 nodes, string keys, JSON values, finite numbers) -> `invalid_params`. Every state-changing method refuses fields it does not take (`invalid_params`) before its confirmation step, its intent row and its effect; control.pause/resume/handoff/stop take no fields besides confirm_id. Exception kept: context.push (an existing assertion sends extra secret-named fields and expects success; proposal in assertions.md). |
| A2-A2 | MED: units.activity (and messages.list) return secret-shaped text to read clients | Free text served by units.activity (text, name) and messages.list (text) has secret-shaped runs replaced by `[removed]` with the existing SECRET_VALUE pattern used for event text. Ids, timestamps and other fields are unchanged. |
| A2-P2 | LOW (verifier): recovery hint interpolates the project root unquoted | `recovery_line` quotes the root as one shell word (shlex.quote); a root with `;`, `$()` or spaces stays one word. |
| A2-P3 | LOW: host_commands error text carries exception text (paths) | `launch_target_problem`, the runtime-copy directory error and the bytecode launch record error return fixed, path-free reasons. |
| A2-A1 | HIGH (worker) / pre-existing, documented: same-user owner authority | Owner's known boundary for 0.4.0: NOT changed. docs/security-model.md states the boundary and cites this audit. |

Not in this unit (verifier "missed" items, for the primary/owner): COCOLO_TOKEN env fallback scope (core_api.py
resolve_token), the user-wide Codex prefix rule for host commands (host_commands.py PRIMARY_HOST_COMMANDS).

Amended by b0886r1 (B0886R1-GROUP, decision 243 HIGH 3): an unprovable or leaderless child keeps its claim and its start
slot, unsignalled, while any process of its group still runs; the claim ends as `failed` / `child_unverified` only once
the group is gone. An exited leader (reaped or not) never proves the group. See docs/requirements/b0886r1/.
