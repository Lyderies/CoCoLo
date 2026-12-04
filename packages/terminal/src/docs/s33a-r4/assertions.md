# S33a round 4 — changes to existing tests

No existing assertion was changed or removed. Three existing tests had their setup (fixtures) changed because the
behaviour they drive changed on purpose; each assertion is the same text with the same expected value.

| Test | Old setup | New setup | Reason (finding) |
|---|---|---|---|
| setup_test.go `TestT5Term35h_BackAndMouse` (second click) | `n, _ = m.click(10, y); if n.(Model).su.step != 1` | `n, _ = m.click(10, y); if nm := n.(Model); settle(nm, nm.drain()).su.step != 1` | Finding 10: setup now moves to the next step only after the save has finished, so the test runs the queued save before checking the same step number. |
| window_test.go `TestWin3_RealLauncherCommands` | `run` fake only records the osascript call | `run` fake records it and plays the new window (`childStarts`: takes the project lock with the `--launch-id` it was given); a `query` fake records the raise script and answers `raised` | Finding 5: an open counts only once the new window reports back, a raise only once the terminal found the window. All three assertions (open, raise, stale lock opens) unchanged. |
| r3_test.go `TestR3_7_NewWindowGetsConnectionFlags` | `run` fake only records; `alive` always false | `run` fake records and plays the new window (pid 4242); `alive` true for 4242 | Finding 5, as above. The forwarded-flag assertions are unchanged. |

Shared test setting: r4_test.go `init` sets `launchReadyWait` to 300 ms for the whole package, so a fake window that
never reports back fails fast. `TestR3_7b_TitleNotAFormat` and `TestFix7_TokenNotInChildEnv` ignore Show's error and
keep their assertions; each now waits 300 ms.

## New tests adjusted after their first red run (before any commit)

- `childStarts` (r4_test.go): the launch-id pattern expected `'--launch-id' '<id>'`; the launcher quotes only the
  value (`--launch-id '<id>'`). Pattern loosened; the requirement (an id is passed and the child reports it) is
  unchanged. On base the tests were red for the right reason too: base passes no launch id at all.
- `TestR4_8b_SavedCustomValidated`: the navigation pressed Down three times from the saved profile (Custom), which
  wrapped to Max quality; it now presses Enter on the saved Custom. RED-base.log was re-run after this.
- `TestR4_9d_LayoutChecksTheIntendedView`: the Home marker "CoBits" also appears outside the CoBits box, so a
  mutation that removed the box passed; the marker is now the box title "╭─ CoBits ". RED-9d.log is from the
  strengthened test.

# Round 5 — changes to existing tests (owner/primary decisions in the round-5 brief)

| Test | Old | New | Reason |
|---|---|---|---|
| r4_test.go `TestR4_1_PrefsAncestorLinkRefused` | own link `cfg -> dotfiles` (0755): `writeFileAtomic(cfg/cocolo/prefs.json)` must fail ("wrote through a link two folders up"); `updatePrefs(cfg/a/b/prefs.json)` must fail; nothing may appear in the target | the same own link must be **accepted**: the file lands in the target, the save lands in target/a/b, target stays 0755; added: settings folder that is itself an own link is accepted and stays a link; a link to a 0777 folder is refused and nothing appears there; the same link seen from another uid (`checkDirChain(..., uid+1)`) is refused with a reason naming the link. Kept unchanged: mode preserved, shared 0777 folder refused, ordinary path works | Decision 1 (owner rule user-friendly first): dotfiles links owned by the person, to a folder only they can change, are allowed. |
| r3_test.go `TestR3_10_PrefsDirSymlinkRefused` | link target `base/elsewhere` (0755) | link target `base/shared/elsewhere`, where `shared` is 0777 (other users can change it); assertions (refused, mode 0755 kept, no files in target) unchanged | Decision 1: an own link to a private folder is now accepted, so the refused case needs an unsafe target. |
| r4_test.go `TestR4_4_EnvOnlyTokenRefusedPlainly` -> renamed `TestR4_4_EnvOnlyTokenHandedOffPrivately` | an env-only token makes Show fail with a reason naming `--token-file`, and no script runs | Show opens the window; the token is not in the script; the hand-off file is 0600 in a 0700 folder; the window gets the token; the file is gone and cannot be read twice; a window started with `--token-handoff` takes the file at once; expired, others-readable and foreign files are refused (expired is deleted); a window that never reports back leaves no hand-off. Kept: with `--token-file` the window is started | Decision 2: a private one-shot hand-off instead of refusal. |
| r4_test.go `TestR4_6_SelectedTerminalHonoured` | iTerm2 script contains `application "iTerm`; Ghostty, VS Code terminal and Kitty must be refused | iTerm2 script contains `application id "com.googlecode.iterm2"`; only Kitty (unknown) must be refused (r5b: Ghostty opens, checked in R5_7a; VS Code terminal opens in macOS Terminal, checked in R5_7b). iTerm2-missing refusal and the Terminal default unchanged | Decision 3 (bundle id) and the r5b correction (TERM-34). |

Extended (assertions added, none changed): `TestR4_8b_SavedCustomValidated` and `TestR4_8d_FinishRefusesBrokenTable`
now also refuse a Review row with an unknown model (decision 4).

## Round 5b — primary correction (TERM-34)

- Reverted, TERM-34: `TestT5Term34a_FirstRunTerminalStep`, `TestT5Term34d_DoneAndReopen`, `TestT5Term35h_BackAndMouse`
  (setup_test.go restored byte for byte from 0f3dacf) and the terminal check of `TestR4_9c_EverySetupViewFitsAndIsReadable`
  ("Terminal (macOS)", "iTerm2", "Ghostty", "VS Code terminal", "1 of 4"). Their round-5 entries were removed above.
- Changed (own round-5 test): r5_test.go `TestR5_3a_OnlyWorkingTerminalsOffered` -> `TestR5_3a_OfferedTerminalsAllOpen`:
  old "Ghostty and VS Code terminal absent, 2 offered" -> new "all four TERM-34 terminals present, 4 offered"; the check
  that every offered terminal is one the launcher opens is unchanged.
- Changed: `TestR4_6` refusal loop, see its row above.
