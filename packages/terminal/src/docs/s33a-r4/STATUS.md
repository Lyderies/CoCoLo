# S33a fix round 4 — status

Worktree ~/Code/temp/cocolo-terminal-s33a, branch fix/s33a-r4, base a5ffe60. Not merged (Phase 6 run-ahead).
Findings: ~/Code/temp/orchestrator-child-liveness/reviews/040-s33a-confirm/RESULT-codex.md — every OPEN MED except
TERM-28 (completed-run access, run usage) and TERM-29 (touched files, git status, worktree identity), which S33b owns.

State: DONE, all green. `go test -count=1 ./...` 5.3 s (5.5 s wall); `go test -race` clean (7.7 s).

## Evidence

- scaffold.patch: test knobs added first, no behaviour change (`launchReadyWait`, `osLauncher.query/apps`,
  `Model.caps`, `prefsReadHook`). RED-base.log: every new test run on base + scaffold, before any fix.
- RED-<n>.log: the red excerpt per finding. Fix findings are red on base; test-gap findings (9a/9b/9d/9e/8e/fix1/
  fix11) are red under MUTATION-<n>.patch applied to the fixed code, while the old test they sharpen stays green.
- GREEN.log: every new test and every test whose setup changed, green on the round-4 code.
- assertions.md: no assertion changed; three fixture changes listed with reasons.

## Finding -> requirement -> tests -> fix

| # | Finding | Tests (r4_test.go) | Red | Fix |
|---|---|---|---|---|
| 1 | Preference ancestor links | R4_1 | base | prefs.go `checkDirChain`/`prepareDir`: every part of the path is checked before and after the folders are made: a link is refused unless root owns it (macOS /var, /tmp); a part that is a file is refused; every real folder must belong to the user or root and not be changeable by others (sticky /tmp is fine). |
| 2 | Read scheduling / diff order | R4_2a, R4_2b, R4_2c | base | model.go/live.go: the read slot is counted (`reads`, `muts`); a completion releases only its own hold; polls and detail reads start only when nothing is in flight; answers and asks run one at a time in order (`beginMutation`/`endMutation` queue); `loadDiff` keeps only the newest request (`diffReq`). |
| 3 | Project identity | R4_3 | base | launcher.go `realProjectPath`: absolute first, then resolved; a missing folder resolves through its deepest existing parent. |
| 4 | Env-only token hand-off | R4_4 | base | DECISION: refused, plainly. A token that came only from COCOLO_TOKEN is not given to new windows (argv and shared files can be read by others); the picker says to start CoCoLo with `--token-file` (owner-only file), whose name, never the token, is forwarded. main.go `dialFor` sets `tokenEnvOnly`; `osLauncher.Show` refuses before running anything. |
| 5 | Launch/raise acknowledgement, unique identity | R4_5a, R4_5b, R4_5c | base | Window title "CoCoLo — name [id]" (id from the real path). Open: the launcher passes `--launch-id <random>`; the new window takes the project lock and writes the id next to it (main.go `lockForStart` -> `reportReady`); Show waits up to 10 s for that id and a live holder, else a plain "did not report back" error. Raise: the AppleScript returns "raised" only when a window with the unique title was found; anything else is a plain error. The picker shows "Opening a window for …" while it waits. |
| 6 | Selected terminal | R4_6 | base | Terminal and iTerm2 are opened with their own scripts (raise uses the app the window was opened in, recorded next to the lock). Ghostty, VS Code terminal and anything else are refused plainly ("choose Terminal or iTerm2 in setup (F5)"); iTerm2 not installed is refused plainly. |
| 7 | Sign-in detection | R4_7 | base | Minimum, honestly: setup says "Installed; sign-in unknown (CoCoLo cannot check it yet)" and "CoCoLo does not check sign-in yet"; nothing claims a sign-in. No sign-in check exists yet (no provider CLI may be run here). |
| 8 | Review fallback, saved Custom, hard-coded models | R4_8a-8e | base (8e: mutation) | Review and Security review rows: only effort can change (fallback fixed too). `validateRows` checks a table on load (a saved Custom that breaks a rule starts from Recommended, with a plain notice) and before saving (refused with the reason). Models come from `capsNow()`: injected list, else `provider_models` in the settings file (validated), else the built-in list, and setup says which; `fitRow` limits rows and fallbacks to offered models; Security review gets the strongest offered model. |
| 9 | Named test gaps | R4_9a (setup_test:285), R4_9b (:314), R4_9c (:406), R4_9d (model_test:97), R4_9e (:354), R4_9f (Fix1 record) | mutation; 9c base | 9a: saved rows against the approved draft written out in the test. 9b: exact Custom transitions. 9c: every setup view (4 steps, details, Custom) at 80x24 and 130x44: exact height, width, keys, all options and full prose; fix: wrapped prose, the selected Custom row shown in full. 9d: Home/details/modal each checked as that view. 9e: forced CoBits overflow, no skip. Fix1/Fix11 mutation records: RED-fix1 (Fix1 cannot fail without the generation check; new R4_9f can), RED-fix11a/b. |
| 10 | Async saves lose choices | R4_10a, R4_10b, R4_10c | base | prefs.go: each read-change-write holds a process lock and a lock on the settings folder. async.go: saves run one at a time in order (queue in uiState). setup.go: steps 0 and 1 show "Saving..." and move on only when the save finished; the picker's window open saves first, then launches. |

## Left open (and why)

- TERM-28 and TERM-29: owned by S33b (PLAN-0.4.0-v2.md S33b), not touched.
- Sign-in is still not checked (finding 7 at its stated minimum): checking needs the provider CLIs or their
  credential stores, which this round may not run; the text is honest instead.
- Prefs path checks are check, create, re-check (no openat); a swap between the last check and the rename is not
  covered. A user whose ~/.config is their own link (dotfiles) now gets a plain refusal; root-owned links are allowed.
- Raise matches the window title set at start; a shell or program that retitles the window makes the raise report
  "did not find that window" (plainly, no false success).
- At 80 columns the profile details table still cuts long cells; the Custom view shows the selected row in full and
  130 columns shows every cell.

Round 5 (final) superseded decisions 1, 4 and 6 above and the R4_1/R4_4 policies: see docs/s33a-r5/STATUS.md.
