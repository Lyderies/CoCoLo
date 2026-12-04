# S36g G6 — round 3 complete, uncommitted

## Round 3 (head 17c8309, 2026-11-29)

Read and confirmed RESULT-review.md's `## Round 2 confirm`. The primary's stop-hook
clarification is authoritative: it appends a stop history row and does not stop the
orchestrator or running work. Scope and test mapping: round3-requirements.md.

- MED-1: the draft-cancel confirmation includes exactly "The draft is kept in the
  goal history as stopped; nothing has run." before the confirmation keys.
- MED-2: first-run unavailable/missing/not_found goal replies show exactly "No goal
  yet. Press n for a new goal or i to import one." alongside the core's plain reason.
  Timeouts and malformed replies retain their read-failure message without that
  invitation; a previous good goal remains visible with "Showing last data."
- LOW: removed the runner-status evidence shortcut. Both renderers use the same
  goalState/evidenceComplete rule, requiring a nonempty evidence reference for every
  check. Opened detail replaces the corresponding Goal row, so contradictory bulk
  and detail data cannot show different states in the same snapshot. Goal still
  takes two RPCs; Step takes at most five. No per-step polling was reintroduced.
- LOW: removed the terminal's 40-step read rejection. Complete 41- and 100-step
  replies load and every row is reachable via page scrolling, including End/Home.
  Incomplete replies and the 40-item reorder write guard retain their protections.

Four new tests in s36g_round3_test.go were shown red before implementation in
ROUND3-RED.log, then green in ROUND3-AFFECTED.log. No existing assertion or snapshot
changed. One fixture in TestS36gR2CoreBulkCheckStatus supplies actual evidence now;
its DONE and two-call assertions are unchanged. audit_round3.py checks the exact
fixture-only substitution and all other tracked test/snapshot bytes against HEAD.
ROUND3-METADATA.json: 41 registered tests, metadata_errors: [].

Contract limits: this terminal cannot reconstruct steps omitted by a core. The
current S36e `_goal_steps` caps at 40 and marks larger replies incomplete; that
read-only external core was not changed. The 41/100 tests cover complete core
replies. The captured bulk reply also omits evidence references: status alone now
stays RUNNING until references are available, rather than acquiring false green.

Final checks (all finished):
- Affected tests: 0.609 s Go / 1.166 s wall, ROUND3-AFFECTED.log.
- Socket-free `go test ./...`: 5.068 s Go / 5.605 s wall, ROUND3-TEST.log.
- Socket-free `go test -race ./...`: 12.770 s Go / 14.255 s wall, ROUND3-RACE.log.
- Both full checks used check_go.py's failure shims; Host-tool shim attempts: [];
  0 real-tool calls. Same 84 socket tests excluded, listed in socket-tests.txt for
  the primary. No provider/network, socket, .git, commit or other-worktree writes.
- gofmt, git diff --check, pinned ruff on audit_round3.py and metadata audit pass.
  No further review round requested; the primary checks this uncommitted diff.

## Round 2 (head 3426082, 2026-11-29)

Accepted sub-IDs and observable criteria: round2-requirements.md; registered in
requirements.json. Thirteen new tests in s36g_round2_test.go were shown red before
implementation (ROUND2-RED.log and ROUND2-INCOMPLETE-RED.log), then green in
ROUND2-AFFECTED.log. No existing assertion or snapshot changed.

- GL-25.MED-1: draft displays separate Approve (recommended), Change, Cancel rows.
  Tab focuses the choices, arrows select, Enter acts; Tab returns to step browsing.
  Existing Enter-to-inspect and a/e shortcuts remain. Cancel/x sends goal.stop for
  this draft with the reason "Owner cancelled the draft", then the core's bound
  confirmation. Esc at confirmation sends nothing further. The UI reports requested,
  waiting for the runner; it never claims the draft is gone before acknowledgement.
  Read-only core inspection confirms goal.stop accepts a draft; the runner marks
  stop_requested and finishes the stop. No separate draft-cancel method is needed.
- TERM-17.MED-2: Goal uses goal.get + one goal.steps (2 goal RPCs). Step adds only
  its opened goal.step and at most two bounded log pages (5 goal RPCs maximum).
  TestS36gR2BoundedPollAndEvidence counts calls with 40 steps. Bulk status uses the
  core goal.get checks' status=evidence and any evidence carried in goal.steps;
  check IDs alone or a claimed DONE never suffice. Opened Step uses actual evidence
  records, with no synthetic references. The captured core bulk reply lacks separate
  evidence/unit records; detailed references/CoBits come from the opened step.
  Failed reads, deadlines and core incomplete replies publish no partial goal/step;
  the model retains the complete last state and says it is showing last data.
- GL-25.LOW-1..7 and TERM-17.LOW-8: plain read errors with no new-goal invitation;
  integer recommendation indexes (including zero/duplicate labels); UTF-8-safe
  2000-byte stop reasons on paste/typing/submit; trimmed comma-separated evidence
  with no false empty tick; selected row marker; newline word separation; successful
  empty inbox clears stale open questions while preserving session answers. Incomplete
  or over-cap step data cannot submit a partial reorder.

Actual core contract recaptured with run_capture.py: all sockets/processes blocked,
all called methods retained; core_sha256 matches S36e. Only generated command and
confirmation IDs changed in the fixture. audit_round2.py checks registration, red
proof for every new test, unchanged HEAD tests/snapshots and core hash:
ROUND2-METADATA.json reports metadata_errors: [], 37 registered tests (13 new).
The earlier audit.py remains an unchanged historical decision-620/623 audit against
its old baseline; use audit_round2.py for this head.

Final checks (no checks left running):
- check_go.py --run '^(TestS36gR2|TestS36g|TestGL25_)': 0.346 s Go / 0.892 s wall.
- check_go.py: go test ./... socket-free, 4.759 s Go / 5.099 s wall (ROUND2-TEST.log).
- check_go.py --race: 8.995 s Go / 10.636 s wall (ROUND2-RACE.log).
- Both full passes: Host-tool shim attempts: []; 0 real-tool calls. gofmt,
  git diff --check and pinned ruff on audit_round2.py passed.
- Same 84 OS-socket tests excluded under the brief, listed in socket-tests.txt for
  the primary. Primary command outside this sandbox: python3 docs/s36g/check_go.py
  --sockets, then python3 docs/s36g/check_go.py --sockets --race.
- No other-worktree writes, .git writes, commits, provider/network commands, real
  terminal/viewer/osascript/open calls, wizard or installer. No primary decision needed.

## Prior accepted build (historical)

Branch feat/s36g-goal-screens, base 8ab9928. Work stayed in this worktree; no .git writes.
Authority: brief.md, BUILDER-RULES-0.4.0.md, full goal-loop design, PLAN v2 S36g,
and primary decisions 619/620/623. Accepted restart requirements are in accepted-restart.md.

## Implementation and evidence

- Brought all eight G0 tests from c0c71fd. The Home g test remains byte-identical.
  Decision 620: g opens Goal from Home; c opens Changes on Home and stays Changes
  on Runs, cancel in details. Legacy g aliases outside Home and diff-top survive.
  The Step test removes only the required model token; the existing no-money/no-choice
  test additionally forbids model names. Every other G0 assertion is preserved.
- Goal/Step/Decisions are integrated full-screen views using theme tokens, evidence-only
  green, state labels, wrapped text, selection and page scrolling. Incoming content is
  sanitized and labelled; models/money are hidden. Nine exact snapshots cover all
  three screens in truecolour, 16 colours and no colour.
- New goal text (draft), pasted Markdown import, draft preview, approval, goal text edit,
  step reordering, pause/resume/stop all go through the actual core API. Confirmation
  binds the unchanged payload. Queued is shown as requested, never completed. Sent
  writes losing their replies become uncertain and are never automatically retried.
- Step checks/evidence, provider/role/effort/state, blocks and bounded log tail come
  from the core. File evidence refs use the existing trusted viewer/copy path; Step
  CoBits use existing details with return to Step. Inbox uses the existing decision
  modal; selected questions survive polls and acknowledged answers remain for the session.
- Decision 619: unsupported routing opens with a plain next step and readable saved
  rows; technical raw data requires Enter details. Damaged/recovered preferences keep
  SetupDone false. An explicit setup_deferred marker preserves the existing assertion
  that recovery does not force setup. Unreadable files offer Retry and defaults for
  this session, preserving unreadable bytes and disabling saves in session-only mode.

RED.log preserves the original seven G0 renderer failures. RESTART-RED.log shows the
resumed renderer/API/619 requirements red. FOLLOWUP-RED.log shows the lost-write and
inbox-poll failures; INTERACTION-RED.log shows reorder red; EVIDENCE-RED.log shows file
refs red. These requirements now pass in AFFECTED.log and RACE.log.

## Actual core contract

`python3 -I -B -S -X pycache_prefix=/dev/null docs/s36g/run_capture.py`
invokes docs/s33b/capture_core_replies.py --goals against the read-only S36e core.
All socket creation, subprocesses and system commands are blocked. It reuses prior
report inputs and recaptures core dispatch replies into docs/s36g/core-replies.json;
it does not rewrite any prior fixture. Goal get/steps/step/log, decisions.list and all
seven goal writes are captured, including text and step_order updates. Tests replay
these actual replies over net.Pipe, with no OS sockets.

The actual core queues owner create (including draft) directly; other goal writes
require confirmation. The core rejects step-title edits (goal.update change currently
allows text/checks/step_order/ask_list/ceiling). The terminal supports confirmed step
reordering and gives a plain next step for title edits; it does not invent a writer.
The existing terminal has no --plain event-stream mode; that broader design item is
not implemented by these GL-25 screen changes.

## Assertion boundary — decisions 620/623

Applied old -> new entries are exhaustively in assertions.md under decisions 620/623.
Decision 623 authorizes exactly TestRound3KeysWithoutMouse,
TestRound3ShortcutBarsAndGuards and TestRound4CoBitsTab in the prepared proposal.
Home g now expects Goal; Changes labels use c; all other existing assertions remain.
The Runs key bar advertises c changes once, using the global hint.
snapshot-refresh.diff proves exactly four cumulative key-bar line changes against
HEAD; decision 623 changes only the Runs bar beyond decision 620. All other snapshot
bytes are unchanged. audit.py checks the exact authorized G0, S33b and round3/round4
edits and the unchanged G0 key test. TestRound4BackBars retains every assertion.
METADATA.json: 8 G0 + 16 new registered tests, 9 snapshots, metadata_errors: [].

## Final validation

- `python3 docs/s36g/check_go.py --run '^(TestGL25_|TestS36g|TestS33b|TestS33f|TestT5)'`:
  passed 0.805 s Go / 1.357 s wall (AFFECTED.log).
- `python3 docs/s36g/check_go.py`: full socket-free package passed, 4.777 s Go /
  5.312 s wall (TEST.log).
- `python3 docs/s36g/check_go.py --race`: full socket-free package passed,
  8.673 s Go / 10.289 s wall (RACE.log).
- Pinned ruff on modified Python files, gofmt and git diff --check pass.
- `python3 -B docs/s36g/audit.py`: metadata_errors: []; decisions 620/623 assertion boundaries
  and source test registration proven. No Python metadata registry exists in this Go repo.
- Host-tool shim attempts: [] throughout. No network/provider/real terminal tool,
  wizard, installer, socket or other-worktree write. No background check remains.

84 OS-socket tests are listed in socket-tests.txt and were NOT run, including G0's
TestGL25_GKeyOpensTheGoalViewFromHome. Its behavior is additionally covered green by
socket-free TestS36gCoreGoalFlow and typing/Changes tests. The new check_go.py excludes
all 84; the inherited S33f harness only excludes 83 and must not be run unrestricted.
For the primary, with a short TMPDIR outside this sandbox:
`python3 docs/s36g/check_go.py --sockets --run '^TestGL25_'`
then the package checks with sockets enabled. Socket-free package and race results are above.
