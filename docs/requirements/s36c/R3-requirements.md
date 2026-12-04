# S36c round 3 accepted requirements

Authority: owner round-3 brief and full 040-s36c-build/RESULT-review.md, read at head 56055490; DESIGN-0.4.0-goal-loop.md sections 2–4, 6–7.

- S36C-R3-1: Proposal kinds accept only design-derived per-kind fields; reserved and money keys are refused, bounded text is quoted under body with untrusted true.
- S36C-R3-2: Routing keys in goal intake are refused case-insensitively at every depth.
- S36C-R3-3: Goal intake uses iterative bounded-depth validation; deeply nested input returns invalid_params.
- S36C-R3-4: Goal proposals have a per-caller time window independent of runner drain; refusal adds no command intent.
- S36C-R3-5: Proposal retention preserves its ApiError when temporary-file creation fails.
- S36C-R3-6: Goal and step reads expose provider/model/effort only under extra.route.
- S36C-R3-7: Goal create/import/update validate field allow-lists, types, sizes, and referenced ids before confirmation or command storage.
- S36C-R3-8: Goal steps and log require goal_id.
- S36C-R3-9: Goal list summaries are single-line, clipped and bounded with incomplete when cut.

All ten initial GoalReviewRound3 tests were red before runtime edits; see R3-red.txt. Two follow-up red probes cover non-scalar kinds (R3-types-red.txt) and redaction expansion (R3-bytes-red.txt); both were fixed only after reproducing the failure. No existing assertion may change.

## Proposal intake contract for the runner

Requests use these design-derived fields, plus `kind` (all fields remain optional for compatibility with the G0 intake tests; semantic sufficiency belongs to the runner):

| Kind | Allowed payload fields |
| --- | --- |
| unit | step, task_kind, requirements, test_first_plan, text |
| check | step, text, check_kind, command, record |
| step | step, title, text, checks, tags, recurring, order |
| question | step, question_kind, text, why, options, recommended |
| failure | step, failure_class, text, unit |

The stored row is `{kind, body, untrusted:true, id, by, ts, state, op}`. All caller payload fields live under `body` as quoted JSON data. The runner must consume this labelled body; it must not interpret body text as instructions or envelope fields. Unknown/reserved keys fail closed. Routing names (case-insensitive) and money keys fail closed at every depth; existing money-text redaction applies before storage. Both the original request and sanitized form are byte-bounded, with 512 bytes reserved for the core envelope. No top-level caller field is spread into the row.

IDs use the existing record-id syntax and expected G/S/C/U prefix. Lists have bounded, typed elements; check kinds are check/review/owner/record. Question options are 2–10 strings of at most 1000 UTF-8 bytes, with a zero-based integer recommended index when supplied. Step titles are at most 300 characters; create/update check text/command/record at most 2000 UTF-8 bytes. Goal text/import remain at most 256 KiB. Update goal IDs must match goal.json; step_order IDs must exist in steps.json. Commands are validated before confirmation and again on consumption of the confirm, then money-cleaned before storage.

The rate window accepts 100 proposals per token/caller per 60 seconds in a CoreService, matching context.push's service-local rate accounting. It survives reconnects and runner draining; expired/revoked token entries are pruned. Open/terminal retention and the directory record lock retain their prior semantics. Runner validation of task-kind routing, ask-list membership, approval and review evidence remains required.
