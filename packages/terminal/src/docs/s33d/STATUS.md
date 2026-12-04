# S33d T4 — in progress
Authority: PLAN-0.4.0-terminal TERM-1/34/39; PLAN-0.4.0-v2 SW-12 and S33d; inherited decisions 561/564.
Requirements before implementation: verified catalogue-only binary install and entry; stdlib --plain with no Go; pinned static macOS/Linux release builds; stable native window identity for raise; process/crash proofs for prefs and project locks. All test launches are fake. Leave uncommitted.
VS Code: retain the explicit macOS Terminal fallback. The stock `code` CLI has no supported operation to create an integrated terminal, send a project command and return its stable terminal identity. `--command` / command URIs do not supply an acknowledged terminal creation+execution protocol. A reliable implementation needs an installed VS Code extension (Terminal API + acknowledgement bridge), outside this unit; UI keystrokes/tasks would depend on focus, workspace trust and user settings and cannot prove the requested launch-id/deadline contract.

## Result / handoff
Uncommitted implementation and evidence ready for review. No .git writes, provider CLIs, network,
installs, pushes or native terminal launches. .gocache/ ignored; GOCACHE/GOTMPDIR set inside it.

- TERM-1 / TERM-39 / SW-12: package worktree contains stdlib entry, catalogue-checked atomic
  installer, deterministic four-target catalogue generator and manual release workflow. See package
  docs/requirements/s33d/STATUS.md for red/green, registry, lint, workflow dry-check and owner commands.
- Stable raise: Terminal/iTerm2 opening scripts return the app's numeric window ID, saved only after
  the matching launch-id readiness. Raise uses `id of w`, not the display title, and reports success
  only on explicit confirmation. A fresh project holder clears old identity/app metadata; release
  clears it too. Both native open and raise share Show's existing deadline. Tests replace native
  hooks; injected run always wins, including newOSLauncher-based inherited tests.
- Missing native identity (old sessions and Ghostty): real launchers refuse raise plainly, with the
  terminal app named so the owner can select it. Ghostty open/readiness is retained. Ghostty's `open`
  launcher returns no window ID; its existing Accessibility title search cannot establish a stable
  identity. This is a residual functional limitation, not a claim that stable Ghostty raise is built.
  Injected legacy launch adapters retain title-based behavior for existing contracts/assertions.
- VS Code: the permitted explicit fallback remains. Exact unsupported-protocol reason above; no
  keystroke automation, unacknowledged command URI or untrusted workspace task was introduced.
- Process lock proofs: separate test processes serialize prefs writes without losing keys; killing
  a writer leaves the previous complete JSON and frees its OS lock. A second live project holder
  is refused; killing it permits takeover. Killing a process while inside the project guard releases
  flock and a waiting contender acquires. Every child is the test binary; no native launcher path.

Evidence: baseline RED.log plus behavioral RED-native-id-mutation.log; GREEN-targeted.log
(0.737 s, all S33d tests); GREEN-socket-free.log (68 tests, 4.542 s / 4.725 s wall).
Required `go test -timeout 4m ./...` ran in 4.407 s: 83 socket-bind failures only, individually listed
in SOCKET-RERUN.md; no tests/old assertions edited. Native primary rerun required. Cross-build dry
check: all four macOS/Linux x arm64/amd64 binaries built CGO_ENABLED=0 offline in 8.95 s; BUILD.json.

Owner/primary: review/commit both worktrees; rerun sockets natively, smoke-test native numeric ID
scripts (including a title change) without changing assertions, dispatch release CI at that reviewed
full commit. Sign/notarize if required before final digest catalogue; publish final binaries and
catalogue together. VS Code extension bridge and stable Ghostty raise remain explicit follow-ups.

Round 2 accepted subrequirements (before new red tests): TERM-34.MED-5 takes the ID
from the tab actually returned by do script and confirms the saved ID on raise.
TERM-34.LOW-1 refuses real sessions without IDs without any tool call; Ghostty
open and attempted raise plainly say raise is unsupported. TERM-34.LOW-2 binds
window metadata to launch-id readiness under the project guard. TERM-34.LOW-3
kills a prefs writer mid temporary-file write and probes contention explicitly
across processes rather than inferring it only from a short no-output interval.

## Round 2 implementation and evidence
MED-5: Terminal takes the ID from the window containing the returned do-script tab,
not the current front window. TestS33dMED5CreatedWindowAndConfirmedRaise is red then
green and checks both "none" refusal and explicit "raised" confirmation through fakes.
LOW-1: real missing-ID refusal is now tested with traps on every tool. Ghostty open
and attempted raise say raise is unsupported; adding that note does not change the
actual Ghostty opener. VS Code and Ghostty residuals are recorded in this tree's
OWNER-DECISIONS-0.4.0.md; no claim of owner approval is made.
LOW-2: window ID has a matching .window-launch readiness ID. Metadata check/write is
under the project guard, preventing an old opener from writing into a new holder.
A real raise checks the launch marker against current .ready. Guard waiting uses
nonblocking flock and Show's context to retain the whole-operation deadline.
TestS33dLOW2WindowLaunchIdentity and TestS33dLOW2GuardDeadline are red -> green;
the latter caught a deadline regression in the first guard implementation.
LOW-3: a separate test process pauses after half a prefs temporary file is written.
The parent verifies partial size and the unchanged complete published JSON, kills
the writer, and proves a subsequent writer preserves the old keys. Explicit child
LOCK_NB probes confirm prefs/project guard contention; no inference solely from a
75 ms silence is needed. Original tests/assertions remain intact.

Round 2 logs: RED-round2.log, RED-partial-write.log, RED-guard-deadline.log;
GREEN-round2.log (all S33d tests); FULL-round2.log (required complete run) and
SOCKET-FREE-round2.log. Native socket rerun list: SOCKET-RERUN-round2.md.
All launcher hooks are fake/trapped, child processes are only this Go test binary,
and tests never reach osascript/open/provider/terminal tools. No commits or .git writes.
Package catalogue remains disabled pending a real repository pin and final reviewed
terminal commit/build/signing digests; see the package STATUS.md. No fabricated release.

Final run: required go test -timeout 4m ./... reports 83 socket-related failures
(81 sandbox permission-denied binds, 2 overlong Unix paths), with the complete
list in SOCKET-RERUN-round2.md. Every remaining test passes (6.119 s test / 6.367 s
wall); all S33d tests pass together (1.337 s). git diff --check passes in both trees.
