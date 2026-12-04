# S33f T6 F5 Settings — in progress, uncommitted

Requirements recorded before tests/code; authority: S33f T6 in PLAN-0.4.0-v2.md;
TERM-17/20/30/34/35 and F5 mockup in PLAN-0.4.0-terminal.md; decisions 561/564;
BUILDER-RULES-0.4.0.md. Work only in this worktree, no .git writes.

- TERM-20: refuse unknown user setting keys and invalid values before any write; preserve unrelated legacy keys.
- TERM-20 atomic: use the existing serialized read/change/atomic-rename path, private modes and dotfiles checks;
  malformed/unreadable existing preferences must refuse a save without replacing the original.
- TERM-30: F5 pick-lists add/remove Home panes, CoBit columns and status items, choose density, colour and birds
  per role; each choice persists per user and affects rendering after restart.
- TERM-34: F5 offers Terminal/iTerm2/Ghostty/VS Code terminal, viewer per text/Markdown/diff type, mouse,
  density and colour; the existing VS Code terminal fallback is explained. Built-in reader is selectable.
- TERM-17/35: routing is read through routing.get and changed through owner-scoped routing.set with the core's
  two-step confirmation, never by writing core records or an authoritative routing choice in terminal prefs.
  F5 exposes models/effort per phase via the existing Custom table. No retry after a lost write reply.
- F5 policy: limits/bottleneck read through the existing capacity API; owner-ask rules and budgets show unknown
  with plain reasons until the core supplies them. No invented writer/scope or terminal-side policy fallback.
- FIX-4: model names remain confined to routing/setup screens (and the accepted F3 usage exception).

Safety: offline Go cache/temp under .gocache; no socket, real host tool, wizard/installer, provider or network.
Socket tests reserved for the primary are in socket-tests.txt. No existing assertion may change.

## Result — ready for primary review, changes uncommitted

Implemented an allowlisted personal-settings entry point and F5 keyboard/mouse pick-lists. Preferences
cover Home panes, CoBit columns, status items, role birds, terminal app (all four TERM-34 choices), viewer
per text/Markdown/diff type, mouse, density and colour. Empty selections persist as empty, distinct from
defaults. Runtime startup restores appearance. Ctrl+O, Ctrl+T and CoBits density shortcuts save too.
First-run setup offers F5 personal choices and returns to the same setup step. The VS Code terminal
fallback remains the existing explicit macOS Terminal notice (decisions 564/572).

The original 0700/0600 atomic writer, directory checks, accepted private dotfiles links and serial save
queue remain in use. Malformed/null/unreadable existing files now refuse replacement. Aggregate edits
are computed under the serialized read/change/write operation, so quick pane and bird changes keep
every choice. Existing unrelated keys are preserved. Atomic concurrent-reader/error checks stay green.

F5 and runtime first-run routing use routing.get/routing.set with owner scope + core-bound confirmation;
no terminal routing record write or local authoritative fallback. The nine-row Custom table retains
per-phase model/effort choices. First configuration is possible when the core has no saved table.
F5 reads capacity/bottleneck through health.get {include_capacity:true}; policy writers remain absent.
Details are in API-GAPS.md. Model names still stay out of Home, details and CoBit rendering.

Requirement -> evidence (15 new tests, registered in requirements.json; METADATA.json has metadata_errors: []):
- TERM-20: TestS33fAllowlist and TestS33fBrokenPrefsPreserved RED.log -> GREEN.log. Unknown/core keys and
  invalid options refuse without writes; damaged files retain their original bytes.
- TERM-20 atomic/serialization: TestS33fAtomicReadersAndFailure (existing atomic guarantees already green)
  plus TestS33fQueuedCustomisationsKeepEveryChoice RED-queued.log -> GREEN.log. The initial queued edit
  lost the first pane choice; the locked aggregate edit closes that defect.
- TERM-30: TestS33fCustomisationsRoundTrip, SettingsPickLists, AllCustomisationChoicesAffectRendering;
  RED.log -> GREEN.log. TestS33fQuickTogglesPersist RED-followups.log -> GREEN.log.
- TERM-34: TestS33fViewerDispatch RED-followups.log -> GREEN.log; FirstRunPersonalPreferences
  RED-first-run.log -> GREEN.log. Files are verified, copied privately and sanitized for the built-in reader.
- TERM-17/35: TestS33fRoutingWireContract RED.log -> GREEN.log; RoutingEditorCoreOnly; runtime setup's
  TestS33fRuntimeSetupRoutingUsesCore RED-setup-routing.log -> GREEN.log; NewRoutingCanBeConfigured
  RED-first-run.log -> GREEN.log. No local routing choice is written in those runtime/F5 paths.
- F5 limits: TestS33fLimitsReadThroughCore RED-capacity.log -> GREEN.log proves F5 requests the real
  capacity projection, including its bottleneck, rather than reusing unrelated local state.

Verification on final source:
- GREEN.log: all 15 TestS33f tests pass, 0.684 s, zero host-tool shim attempts.
- RACE.log: the affected standalone Go package's socket-free checks pass under -race, 8.316 s,
  zero host-tool shim attempts. The pre-final-capacity socket-free regression was green in 4.348 s.
- BUILD.json: offline CGO-off Darwin/Linux × amd64/arm64 builds all pass, 7.499 s total; binaries removed.
- CORE-CAPTURE.log: actual core rejects routing.set for read/agent/orchestrator/confirm scopes, requires
  confirmation for owner, and saves only after matching confirmation. No socket or service was started.
- Python handoff scripts pass the pinned ruff. gofmt and git diff --check pass. This standalone repository
  has no Python parallel_tests.py/registry scripts; local registration follows docs/s33b/requirements.json.

Existing assertion/snapshot changes: NONE (assertions.md). Existing FakeCore gains routing handlers and
its saved response matches the actual core's op_id; testdata/core-replies.json only appends new routing
cases. Every previous assertion and captured case is retained; no golden snapshot was rewritten.

Primary checks: the 83 inherited socket tests are listed in socket-tests.txt and were NOT run here.
Native commands, with a short TMPDIR: `python3 docs/s33f/check_go.py --sockets` and
`python3 docs/s33f/check_go.py --sockets --race`. New tests use in-memory net.Pipe, never OS sockets.
Missing reads/writers: settings.get, structured owner-ask rules/budgets; no supported limit/policy writer.
No network/provider CLI, real host launch tool, wizard/installer, .git write or other-worktree mutation.
No background check remains in flight. Changes are deliberately uncommitted.


## Round 2 — MED-1, MED-2 and LOW corrections complete, uncommitted

Accepted sub-IDs were recorded first in round2-requirements.md. New assertions are entirely in
s33f_round2_test.go; no existing test/assertion/snapshot/fixture was changed. requirements.json registers
all 17 new tests (32 total); ROUND2-METADATA.json reports metadata_errors: [].

- TERM-35.R2.MED1: saved routing keeps its raw table, including future shapes/fields, and is validated
  for editing against capsNow. Unsupported tables show the requested plain reason and a scrollable
  read-only saved value; Enter/Space/setup shortcuts cannot turn it into a blank replacement. Registered
  providers and model lists work without a fixed provider allowlist; provenance fields remain readable.
  Evidence: SavedRoutingReadOnly, RoutingCurrentModels, RoutingReadFailure (ROUND2-RED.log -> ROUND2-TEST.log),
  plus NineRowUnsupportedModelsRetained and PluginTableAndProvenance (plugin red in ROUND2-RED-PLUGINS-PICKS.log).
- TERM-20.R2.MED2: malformed/null/wrong-shaped preferences open a plain recovery choice instead of setup.
  Loading and saves before that choice preserve the file. “Open the file” uses the built-in reader,
  without launching a tool. “Keep defaults now and save” locks the folder, rejects links/foreign files,
  renames the damaged original aside at 0600, and atomically saves defaults with setup complete. Later
  saves work. Runtime damage also opens recovery. Evidence: PrefsRecovery (ROUND2-RED.log),
  RecoveryCannotSaveBeforeChoice (ROUND2-RED-FOLLOWUPS.log), DamageDuringSessionRecovery
  (ROUND2-RED-RUNTIME.log) -> ROUND2-TEST.log.
- TERM-20.R2.LOAD: personal stored lists/maps/scalars are filtered; invalid-only nonempty lists fall
  back to defaults, intentional empty lists remain empty. Cached map replacements drop removed keys.
  Evidence: LoadAllowlist, ROUND2-RED.log -> ROUND2-TEST.log.
- TERM-21.R2.TOAST: every toast render sanitizes control codes; plainReason stays sanitized.
  Evidence: SafeToasts, ROUND2-RED.log -> ROUND2-TEST.log.
- TERM-34.R2.PICKS: F5 shows reasons, installed state, recommendations and current legacy/per-type
  viewer choices. Options wrap at 80 columns and keep the selection visible; wrapped rows are clickable.
  Evidence: HelpfulPickLists (ROUND2-RED.log), PickReasonsAt80Columns (ROUND2-RED-PLUGINS-PICKS.log)
  -> ROUND2-TEST.log.
- Routing timeouts/errors are optional, happen after the remaining F5 reads and block blank replacement.
  Evidence: RoutingDeadlineKeepsSettings and ReadonlyIgnoresSetupShortcut,
  ROUND2-RED-FOLLOWUPS.log -> ROUND2-TEST.log. Deadline coverage actually stalls a net.Pipe response.
- TERM-30.R2.THEME: Render no longer applies/reconstructs the theme. Startup, background and preference
  changes apply appearance; an unchanged colour choice does not construct another theme.
  Evidence: ThemeOnlyOnChange, ROUND2-RED.log -> ROUND2-TEST.log.
- TERM-17.R2.CAPTURE: TerminalPayload exports the actual nine-row RPC request; capture_round2.py passes
  that full payload (effort/fallback text included) through the actual core validator, owner confirmation,
  save and read-back in a temporary directory. Socket/process/system-command calls are blocked throughout
  core import/execution. Evidence: CompleteCoreCapture, ROUND2-RED.log -> ROUND2-TEST.log;
  round2-core-contract.json and ROUND2-CORE-CAPTURE.log. Existing captures were not rewritten.

Final validation (offline, GOCACHE/GOTMPDIR under .gocache):
- `python3 docs/s33f/check_go.py`: go test ./... with the inherited 83 socket exclusions;
  passed 4.743 s (5.26 s wall), ROUND2-TEST.log, Host-tool shim attempts: [].
- `python3 docs/s33f/check_go.py --race`: same checks with -race;
  passed 8.653 s (10.20 s wall), ROUND2-RACE.log, Host-tool shim attempts: [].
- Pinned ruff check of capture_round2.py, gofmt and git diff --check pass.
- No sockets, real tools, providers, network, wizard, installer, other-worktree edits or .git writes.
  No background test remains in flight. The 83 OS-socket tests remain reserved for the primary in
  socket-tests.txt; commands: `python3 docs/s33f/check_go.py --sockets` and the same with `--race`.

Remaining core integration: PLAN-0.4.0-v2.md now explicitly owns settings.get/read-only owner-ask rules
and budgets in S33h (decision 616, after S33g/S36c). Limit/policy writers remain TERM-19/backlog-050.
This terminal continues to show unknown rather than invent policy data or writers.
