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
