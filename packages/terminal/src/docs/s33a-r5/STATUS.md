# S33a fix round 5 (final, capped) — status

Worktree ~/Code/temp/cocolo-terminal-s33a, branch fix/s33a-r4, base 0f3dacf. Not merged.
Findings: ~/Code/temp/orchestrator-child-liveness/reviews/040-s33a-confirm/RESULT-codex-r4.md, scope as decided by the primary.

State: DONE (5b included), all green. `go test -count=1 ./...` 6.3 s (6.4 s wall); `go test -race ./...` clean (8.8 s).

Evidence: scaffold.patch (stubs: `makeHandoff`, `takeHandoff`, `appByBundle`, `spotlight`, `appDirs`, no behaviour
change); RED-base.log (round-5 tests on 0f3dacf + scaffold) and its per-item excerpts RED-1..6.log; MUTATION-5c-raise /
MUTATION-6-terminal with RED-5c-raise.log / RED-6-terminal.log; GREEN.log. Changed existing assertions:
docs/s33a-r4/assertions.md, "Round 5". Round-4 RED-base reproduction: docs/s33a-r4/RED-base-repro.log from
docs/s33a-r4/r4_test.base-snapshot.go.txt on a5ffe60 + docs/s33a-r4/scaffold.patch.

| # | Item | Tests | Red | Fix |
|---|---|---|---|---|
| 1 | Dotfiles links in the settings path | R4_1 (rewritten), R3_10 (fixture) | head | prefs.go `dirChain`: a link the person owns is accepted when it leads to a folder they own that group/others cannot change; both chains are checked (the path as given, and the real folders up from the deepest existing one and from each link's target); root-owned links as before; others' links refused. `prepareDir` returns the real folder; `writeFileAtomic` and `updatePrefs` (read, folder lock) work in it, so nothing is followed afterwards; a folder reached through the person's link is never chmod-ed. |
| 2 | Credential hand-off | R4_4 (rewritten) | head | launcher.go `makeHandoff`/`takeHandoff`: env-only token written to `<locks>/handoff/<random>.tok`, 0600 in a 0700 folder, with an expiry (30 s); only `--token-handoff <path>` is on the command line; the new window (main.go `dialFor`) reads and deletes it at start; wrong owner/mode, expired (deleted) or used files are refused; the launcher deletes it in every case and sweeps stale ones. |
| 3 | Terminal choice (corrected in 5b, TERM-34) | R5_3a, R5_3b, R5_7a, R5_7b, R4_6 (changed); T5Term34a/34d/35h and R4_9c restored | head (5b: RED-r5b.log on 44b5123) | Setup offers the four TERM-34 terminals with Terminal recommended. iTerm2 and Ghostty are found by bundle id (/Applications, ~/Applications, then Spotlight). iTerm2 is scripted by bundle id; Ghostty starts as a new instance, `open -nb com.mitchellh.ghostty --args -e /bin/sh -c <cmd>`, with the same launch-id readiness and 10 s deadline, and is raised through System Events only on a confirmed title match. Both are refused plainly only when not installed. The VS Code terminal stays offered and saved; until S33d its windows open in macOS Terminal, and setup and every window opened say "VS Code terminal windows come in a later update; using macOS Terminal for now." An unknown saved name is refused plainly. |
| 4 | Review model validation | R4_8b, R4_8d (extended) | head | setup.go `validateRows`: every Review model is a model a provider offers or one of the written rules ("top model there", "wait (needs a second provider)"). |
| 5 | Setup stuck after Esc during a save | R5_5 | head | setup.go `saveOp`: each step save has an id; its completion clears `saving` whatever step is showing, and moves on only if setup is still on that step and no newer save started. |
| 6 | Deadline over the whole open/raise | R5_6 | head | launcher.go: one deadline (`launchReadyWait`, 10 s) from the start of Show covers the osascript run or query (`byDeadline`) and the readiness wait; the real scripts run under `exec.CommandContext` with the same timeout so they are killed. |
| 7 | Isolated mutations; RED-base reproduction | R4_5c, R4_6 | mutation | RED-5c-raise.log fails at "reported raised although no window matched"; RED-6-terminal.log fails at "iTerm2 was chosen but the script is"; round-4 snapshot saved and re-run (19 fix tests red, 5 test-gap tests green as expected). |

## Named later work (residual, not built in S33a)

- S33e: real signed-in capability detection (needs the provider CLIs); today setup says "sign-in unknown".
- S33d: a real VS Code terminal launcher (today: macOS Terminal, said plainly); Ghostty raise needs Accessibility
  permission for System Events (a refusal is shown plainly); a stable
  window/session id instead of the title for raising; cross-process and crash tests for the project lock.
- Accepted (same-user boundary): another process of the same user can read the launch id from the command line and
  forge readiness; different users are kept out by owner-only folders.
- From round 4, still true: prefs checks are check, create, re-check (no openat); at 80 columns the profile details
  table cuts long cells.

## Round 5c (two MEDs from RESULT-codex-r5.md)

| Item | Test | Red | Fix |
|---|---|---|---|
| Source-chain ancestors of a link | R5_9 | head 702dc29 (RED-r5c.log) | prefs.go `dirChain`: every real folder on the path as given (above a link too) must belong to the user or root and not be changeable by group/others unless sticky, checked after the link scan, like the resolved chain. A link in a 0777 or 0775 folder is refused; a private ~/.config -> ~/dotfiles/config is accepted. |
| One deadline for the whole Show | R5_10 | head 702dc29 (RED-r5c.log) | launcher.go: Show makes one context at entry; the holder check (`holderLiveCtx` -> `startTime`, ps under `exec.CommandContext`), the raise query, the open script and the readiness wait all use it; `byDeadline` never starts a script after the deadline. The real scripts are `runIn`/`queryIn` under that context; a replaced `run`/`query` (tests) always wins. |

No assertion changed. `go test ./...` 7.0 s; `go test -race ./...` clean (9.6 s). GREEN-r5c.log.
During the 5c work one run of R4_4 used the real osascript `runIn` (before the "replaced run wins" order was fixed),
so one Terminal window may have opened on this Mac running the test binary; no stray process was found afterwards.
