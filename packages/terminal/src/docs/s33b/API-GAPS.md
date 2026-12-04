# S33b core read handoff (round 2)

The shipped core is read-only at
`~/Code/temp/cocolo-s36c/packages/codex-agents/native-package/.codex/orchestration/codex_agents/core_api.py`.
`testdata/core-replies.json` captures its actual `CoreService.handle` results/errors in-process against temporary
records. The exact isolated Python command is in `capture_core_replies.py`; no server, socket, provider CLI,
local project inspection or real app is used. `TestRound2FakeCoreContract` compares actual FakeCore wire frames
with the fixture's recursive keys/types for every called method, including unknown/empty lists and controls.
`TestRound2RealReplyShapes` drives terminal parsing directly from the captured replies, independently of FakeCore.

## Corrected client shape mismatches (existing reads, not API gaps)

- `units.list` already includes completed child/native/command records; the terminal retains them for Runs.
  `units: "unknown"` or any non-list is displayed as plain `unknown` on Home and Runs. A real empty list remains
  a known zero count. Completed IDs already work with `units.activity` through the core's latest-unit lookup.
- `units.activity {id}` returns `{id, as_of, calls, tail}`. Both lists contain `{ts, kind, text}` rows (optional
  `name`); either may be `"unknown"`. Calls become timestamped activity; tail row text becomes output. Each
  unknown side is shown as plain `unknown`, independently of the other. It does not return `activity`/`output`.
- `changes.list` returns `worktrees: [{name, branch, files: [{path,status}], commits: [{id,summary}]}]`, or
  `worktrees: "unknown"`. The terminal parses nested commits and preserves unknown separately from `[]`.
  It does not return `groups` or top-level `commits`.
- `changes.diff {path}` returns `{path, diff: <single string>, truncated}`. The terminal splits the string into
  display lines. It does not return `lines`. The shipped core selects by path and ignores worktree scope.
- `messages.list`, `unit.message`, `units.history`, `runs.list`, `usage.history`, `commands.get/list` and
  health reads already exist. Integrating unused existing reads is client work, not a missing-method request.

## True missing fields/reads for later slices

- S33c: opaque worktree identity and worktree-scoped diff selection. Duplicate relative paths without IDs are
  refused locally; the UI must not guess which tree supplied a path-only diff. The client retains optional IDs
  when supplied by an extended core, but the shipped core provides none.
- S33c: touched-file evidence, file attribution (`who`/`when`), added/deleted counts and commit attribution.
  The shipped core only exposes file path/status and commit id/summary. Optional extension fixtures exercise
  future fields; they are not evidence that the shipped core supplies them.
- S33c: per-unit usage and richer requirement/parent/session details. Missing usage stays `this run: unknown`;
  project usage never substitutes for run usage. Completed-run access/activity themselves are not gaps.
- S33e/S33f: `install.get` and `settings.get` are missing (captured `method_not_found`), so these screens show
  plain unavailable notices. Fake summaries are explicit optional fixtures; no install or settings write is added.

## Controls and navigation

UI-12 controls are core-first: `unit.cancel` and `control.pause/resume/handoff/stop` return `confirm_required`
with a `confirm_id`. The same method/target is sent with that ID after confirmation; stop requires two Enters.
A lost reply is uncertain and is never automatically retried. Success says requested, awaiting the runner.
Native cancellation is refused locally with the reason. Runner acknowledgement integration remains client work.

TERM-2 uses F1 Home, F2 Runs & data, F3 Usage & health, F4 Install & update, F5 Settings. Plain 1–5 work without
text focus; Alt+1–5 remain extra shortcuts. Picker/setup and confirmations own their keys. On macOS use fn for
F-keys. Auxiliary shortcuts are Ctrl+G Changes, Ctrl+P project picker, Ctrl+S setup, Ctrl+H help. On Home/Runs,
`c` means Changes; inside details/CoBit, `c` means cancel, explicitly labelled in each screen's key bar.

## S33c T3 resolution

F2 reads existing runs.list.counts (the runner's learning-orchestration-report.runs projection), separately from
CoBits; legacy unit-state counts are not represented as an orchestration report. F3 reads usage.get.usage.extra,
the real learning-usage-report result including window, provider/model rows, completeness, caches and truncation.
Unreadable stores and absent values remain unknown.

The missing read is an opt-in health.get extension, {include_capacity:true}, under its unchanged read scope
(all five scopes). It adds capacity, bottlenecks and warnings from learning-status's capacity reader. Bind the
core with --project and optionally --state-root; callers cannot change this binding. Unbound/unavailable is unknown.
Pending preparation removal comes from run_slots.cleanup_pending; only the existing service owns retries/backoff.
The no-parameter health reply and exact method-set contract are unchanged.

The capture imports the real package core, builds disposable real project records, invokes both report functions
(and compares usage with the actual read-only CLI), and captures CoreService.handle replies in-process. Only the
project-service capacity boundary is replaced to capture pending/cleared cleanup without sockets. Capacity counts
come from the real project-capacity report. Changes/worktree and per-CoBit usage gaps remain outside T3.
