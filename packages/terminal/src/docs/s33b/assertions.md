# Existing assertions — round 3 / decision 579

No existing Go assertion was changed or removed. All expected strings, conditions,
counts, failure messages and assertion calls remain byte-identical. The prior
round-2 FakeCore and new test files are untouched. `ROUND3-INPUT-PROOF.log`
verifies every tracked test (except the unchanged round-2 FakeCore) equals HEAD
with exactly 21 enumerated shortcut-input replacements. `shortcut-inputs.diff`
lists every changed input, including context needed to leave text focus.

## Shortcut inputs only

| Existing input (HEAD -> round 2) | Round 3 input | Locations |
|---|---|---|
| F1 -> Ctrl+H help | Tab, `?` | projects_test.go: TestNoMoneyAndNoSprites |
| F2 -> Ctrl+G Changes | Tab, `g` from Home input | cobit_test.go: TestChangesAndDiff (2), TestChangesClick; projects_test.go: TestNoMoneyAndNoSprites; s33b_test.go: TestS33bWorktreeDiff, TestS33bMissingReads, TestS33bChangeSelectionSurvivesRefresh, TestS33bChangesAt80Columns; term_test.go: TestT1Chg1_ChangesAndDiffFromCore, TestT1Chg2_NoChangesMethod |
| F2 -> Ctrl+G Changes | `g` from details | term_test.go: TestT1Copy1_CopyKey |
| F3 -> Ctrl+P picker | Esc, Tab, Tab (Esc establishes input focus, first Tab leaves it) | fixes_test.go: TestFix1_LateSnapshotFromOldProjectIgnored; projects_test.go: TestPickerRenderAndSelect, TestPickerSingleNoneAndFlag; r4_test.go: TestR4_9f_OldReadBeforeNewProjectsFirstRead; term_test.go: TestT1Pick1_ProjectConnects (2); window_test.go: TestWin5_LockedHasNoSwitching |
| F5 -> Ctrl+S setup | Tab, `a` from Home input | setup_test.go: TestT5Term34d_DoneAndReopen |
| F5 -> Ctrl+S setup | `a` (existing explicit openSetup still supplies the setup flow) | r3_test.go: TestR3_22_NoFileIOOnUIGoroutine |

Tab leaves Home input for CoBits; the next Tab opens the picker. `g` opens Changes
outside input, except in diff where it remains top. `a` opens setup. `c` remains
Changes on Home/Runs and cancel in details/CoBit. `?` and `q` are text while typing;
outside input they open help and quit. No Ctrl+H/I/J/M/Q/S shortcut is bound.

## Approved golden refresh: old -> new

Decision 579 expressly approves bar-only changes to the five official snapshots.
Every file still has 40 lines; only line 6 and 40 of Home, or line 2 and 40 of the
other four, differ. The other 38 lines in each file are byte-identical to HEAD.
`snapshot-refresh.diff` is the exact zero-context git diff, and
`ROUND3-SNAPSHOT-PROOF.log` records the byte comparison. No body/status lines changed.

### home.txt

Line 6, old -> new:

```text
 1 Home  2 Runs  3 Usage  4 Install  5 Settings  (Alt+number)
->
 F1 Home  F2 Runs & data  F3 Usage & health  F4 Install & update  F5 Settings  ? help  q quit
```

Line 40, old -> new:

```text
 Enter send   Tab CoBits   Ctrl+T density: comfy   Ctrl+O mouse: on   Ctrl+D decision   F2 changes   Ctrl+C quit
->
 Enter send   Tab CoBits   Ctrl+T density: comfy   Ctrl+O mouse: on   Ctrl+D decision   Ctrl+C quit
```

### install.txt

Line 2, old -> new:

```text
 1 Home  2 Runs  3 Usage  4 Install  5 Settings  (Alt+number)
->
 F1 Home  F2 Runs & data  F3 Usage & health  F4 Install & update  F5 Settings  ? help  q quit
```

Line 40, old -> new:

```text
 Alt+1–5 screens   Esc Home   Ctrl+C quit
->
 ? help   Tab pick   a setup   g changes   F1–F5 / 1–5 screens   Esc Home   q quit / Ctrl+C
```

### runs.txt

Line 2, old -> new:

```text
 1 Home  2 Runs  3 Usage  4 Install  5 Settings  (Alt+number)
->
 F1 Home  F2 Runs & data  F3 Usage & health  F4 Install & update  F5 Settings  ? help  q quit
```

Line 40, old -> new:

```text
 ↑↓ select   Enter details   c changes   Esc Home   Ctrl+C quit
->
 ? help   Tab pick   a setup   g changes   ↑↓ select   Enter details   c changes   Esc Home   q quit / Ctrl+C
```

### settings.txt

Line 2, old -> new:

```text
 1 Home  2 Runs  3 Usage  4 Install  5 Settings  (Alt+number)
->
 F1 Home  F2 Runs & data  F3 Usage & health  F4 Install & update  F5 Settings  ? help  q quit
```

Line 40, old -> new:

```text
 Alt+1–5 screens   Esc Home   Ctrl+C quit
->
 ? help   Tab pick   a setup   g changes   F1–F5 / 1–5 screens   Esc Home   q quit / Ctrl+C
```

### usage.txt

Line 2, old -> new:

```text
 1 Home  2 Runs  3 Usage  4 Install  5 Settings  (Alt+number)
->
 F1 Home  F2 Runs & data  F3 Usage & health  F4 Install & update  F5 Settings  ? help  q quit
```

Line 40, old -> new:

```text
 Alt+1–5 screens   Esc Home   Ctrl+C quit
->
 ? help   Tab pick   a setup   g changes   F1–F5 / 1–5 screens   Esc Home   q quit / Ctrl+C
```

Round 2 retained the original snapshots while approval was pending. Decision
579 supersedes that hold; `round2-snapshots/` remains historical evidence.
New round-3 assertions are isolated in `round3_test.go`; their initial red runs
are `ROUND3-RED.log` and `ROUND3-RED-plan-bar.log`.
