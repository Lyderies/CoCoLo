# S33b round 4 — decision 583

Implemented and uncommitted on 2f60b09. Confirmed all four LOWs in the review's
“Rounds 2-3 confirm” section. The three behavior/coverage items are addressed:
q restores the original sub-view back destinations, Tab toggles Home focus,
and a real FakeCore confirmed-write reply is lost in the new RPC/UI test.
Sub-view key and screen bars say q back; Ctrl+C remains unconditional quit.
The S36c fixture recapture remains due when S36c merges; no live core ran.

`round4-requirements.md` and `requirements.json` map the new tests.
`ROUND4-RED.log` records new tests against the pre-fix production sources;
`ROUND4-GREEN.log` records focused round-2/3/4 and official snapshot validation.
All existing assertion calls remain unchanged (`ROUND4-ASSERTIONS.log`).
Six existing picker inputs use Esc/F2/Tab; only contradictory round-3 cases
are explicitly skipped, with replacement coverage in round4_test.go.
All five official snapshots remain byte-identical to HEAD.

| Validation | Result |
|---|---|
| go test ./... | 83 sandbox Unix-socket bind failures only, 4.270s |
| go test -race ./... | Same 83 bind failures, no races, 5.838s |
| Existing pipe overlay, non-transport suite | PASS, 4.922s |
| Same pipe suite with race | PASS, 8.789s |

The full suites still need a native rerun for socket/security/reconnect tests;
the pipe overlay is supplemental. Commands: `round4-commands.txt`.
Zero tool-shim attempts and zero real-tool calls; no commits or real services.

---

# S33b round 3 — decision 579

Complete and uncommitted on 66580d4, preserving all round-2 work. Only this
worktree changed; no core service, network, provider, app, or terminal was run.
`round3-requirements.md` records accepted requirements before red tests;
`requirements.json` registers the tests locally (this Go repo has no Python registries).

- TERM-2.R3.KEYS / SAFE: `TestRound3KeysWithoutMouse`,
  `TestRound3TypingOwnsShortcuts`, `TestRound3UnsafeControlKeys`, and
  `TestRound3ShortcutBarsAndGuards` go red -> green (`ROUND3-RED.log` ->
  `ROUND3-GREEN.log`). Keys: `?` help, `q` quit, Tab picker outside input,
  `g` Changes, `a` setup. In diff `g` remains top. `c` retains its round-2
  per-screen meaning. Typed letters remain input; Tab first moves to CoBits,
  then opens the picker. Ctrl+H/S are inert; Ctrl+I/J/M/Q are unbound.
- The plan bar also shows `? help` / `q quit` with working clicks that preserve
  a draft: `TestRound3PlanBarHelpQuitClicks`, `ROUND3-RED-plan-bar.log` -> green.
  Existing screen navigation/click/confirmation tests still pass.
- TERM-2.R3.GOLDEN: all five official snapshot tests pass (0.139s).
  `snapshot-refresh.diff` shows only two bar lines per file changed. The other
  38 lines per file are byte-identical to HEAD (`ROUND3-SNAPSHOT-PROOF.log`).
  Every old -> new line is recorded in `assertions.md`.
- Exactly 21 existing shortcut INPUTS changed, zero existing Go assertions.
  `assertions.md`, `shortcut-inputs.diff`, and `ROUND3-INPUT-PROOF.log` list/prove
  them. Round-2 FakeCore, contract tests, and renderer assertions are unchanged.

Validation after the final code changes (package seconds, timeout 240s each):

| Run | Result |
|---|---|
| Round 2 + 3 focused tests | PASS, 0.428s |
| Five official snapshots | PASS, 0.139s |
| `go test ./...` | 4.090s; only 83 existing socket failures |
| `go test -race ./...` | 5.453s; same 83 socket failures, no races |
| Existing pipe-fixture overlay, all non-transport tests including official snapshots | PASS, 5.002s |
| Same overlay with race | PASS, 8.563s, no races |

81 socket failures are sandbox bind `operation not permitted`; two direct
fixtures exceed Unix pathname length. Exact names: `round3-socket-tests.txt`.
The primary must run the two full commands natively to cover transport/security/
reconnect. Overlay results are supplemental, not claims that native transport
passed. Commands: `round3-commands.txt`; logs: `ROUND3-*.log`.

All runs retained launcher run/query and opener fakes and now also fake default
process/Spotlight discovery. Zero safety-shim attempts and zero real-tool calls
(`ROUND3-TOOL-SAFETY.log`). Gofmt and git diff --check clean. No tests remain running.
API gaps are unchanged from round 2 (`API-GAPS.md`). No decision or snapshot
approval is pending; the historical round-2 account below predates decision 579.

---

# Historical round 2

Implementation complete, intentionally uncommitted. Authority: owner round-2 request and fully read
040-s33b-build/RESULT-review.md, plus round-one brief/builder rules. Requirement sub-IDs were recorded
before new tests in `round2-requirements.md`; registered locally in `requirements.json` (this Go repository
has no upstream Python metadata registries). No core/server source or other worktree was modified.

## Evidence

| Requirement sub-ID | Red -> green evidence |
|---|---|
| TERM-28.H1 / TERM-29.H1 | `TestRound2RealReplyShapes`: captured real calls/tail, completed-unit activity, worktrees/nested commits and diff string; ROUND2-RED.log -> ROUND2-GREEN.log |
| TERM-3.H1b / TERM-28.H1b / TERM-29.H1b | `TestRound2UnknownLists`: string/null/number/object are plain unknown, not zero/empty; `TestRound2EmptyListsStayKnown` distinguishes [] |
| TERM-17.CONTRACT | `TestRound2FakeCoreContract`: actual FakeCore JSON-RPC frames recursively match fixture keys/types for every terminal method, unknown/empty lists, missing reads, initial/confirmed controls; red -> green. `TestRound2ContractMethodCoverage` pins method coverage |
| TERM-2.M1 / TERM-2.L2 | `TestRound2ScreenKeys`: real F1–F5, plain digits with no text focus and --no-mouse state reach all screens; typed digits stay text; picker/setup guard all variants; plan labels; red -> green |
| UI-12.M2 / TERM-2.L3 | `TestRound2ControlsAndBarClicks`: pause/resume/handoff, exactly two Enter stop, core-first confirmation/call counts, every bar click, per-screen c label and Home control labels; red -> green. `TestRound2LostControlReply` pins uncertainty and no UI retry |
| TERM-17.L1 | `TestRound2RenderBoundaryAdversaries`: receiver collisions, non-m/chained receivers, aliased Glob/EvalSymlinks/io/fs/ioutil; ROUND2-RED-boundary.log -> green. `TestRound2APIOnlyRendering` scans real render graph |

The renderer check preserves each receiver declaration and conservatively follows all local methods with a
matching selector. This can over-report an unrelated same-name method, but cannot silently overwrite a
receiver or skip a non-m/chained receiver as the earlier check did. Pure filepath formatting is permitted.
The old checker and every existing Go assertion remain intact. See `assertions.md` for shortcut input changes.

## Contract capture and API gaps

`capture_core_replies.py` contains its exact isolated Python command. It ran `CoreService.handle` in-process
against a temporary records directory, without service start/sockets/tools. `testdata/core-replies.json`
includes the source SHA-256 and populated/unknown/empty replies plus errors/confirmations. Capture covers
initialize, state/usage/units/decisions/queries/health, activity, changes/diff, install/settings, query.ask,
decision.answer and all five controls. The core file remained read-only. Pre-existing core bytecode files
were observed (core_api.pyc modified 01:02:27 NZDT, before this capture script's 01:03:53 creation); the
isolated -B -S /dev/null-pycache capture did not create or change them; no external cleanup was attempted.

`API-GAPS.md` now separates corrected reply mismatches from true missing reads/fields. Completed-unit
activity, messages, history and control acknowledgements already have core methods. Worktree IDs/scoped
diffs, touched/attribution/counts and per-unit usage remain S33c gaps; install/settings reads remain S33e/f.
Old future-field FakeCore fixtures remain explicitly extensions, not claims about shipped fields.

## Validation (package seconds)

All Go runs used GOCACHE="$PWD/.gocache", GOTMPDIR="$PWD/.gocache/tmp/var", GOPROXY=off,
GOTOOLCHAIN=local, timeout 240s; full/legacy runs also set TMPDIR there. External tool names were intercepted
by local failure shims for osascript/open/mdfind/ps/Terminal/iTerm2/Ghostty/provider CLIs/podman/xdg-open.
Existing opener/start and launcher run/query fakes were retained. No real tool, app, provider, or window ran.
Only ps/mdfind reached the extra failure shims; neither osascript nor open was attempted.

- ROUND2-GREEN.log: all new tests pass, 0.413s.
- ROUND2-PIPE-ALL.log: all non-transport/non-golden tests through the existing pipe-only fixture overlay pass,
  5.140s. ROUND2-PIPE-ALL-RACE.log: same with -race, 8.212s, no races.
- Required `go test ./...`: ROUND2-FULL.log, 4.158s; 83 socket setup failures plus five unchanged old key-bar
  golden failures. Required `go test -race ./...`: ROUND2-FULL-RACE.log, 5.134s, same failures, no races.
  81 socket failures are sandbox `operation not permitted`; two direct fixtures exceed Unix pathname length.
  Exact names: `round2-socket-tests.txt`. Full native transport/security/reconnect coverage needs primary rerun.
- Separate updated screen candidates pass unchanged screen semantic/size assertions in 0.342s:
  ROUND2-SCREEN-CANDIDATES.log, `round2-snapshots/`. Original `snapshots/` are unchanged.
- gofmt clean; git diff --check clean. All work is uncommitted; no tests remain running.

The full suite is not green: refreshing the five original golden snapshots conflicts with the owner's explicit
immutable-assertion rule. Permission was requested asynchronously and remains unanswered. Candidates are
concrete/reviewable; nothing silently updates or skips the official golden assertions. Native socket failures
are the same sandbox limitation as round one. Exact commands are in `round2-commands.txt`.
