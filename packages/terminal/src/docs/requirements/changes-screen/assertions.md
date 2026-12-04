# CH-U3 Go Changes screen (CH-10, decision 697): existing tests changed, old -> new (rule 670)

Reason for all: decision 697 removed the diff; the core serves changes.list format 2 (per agent) and changes.diff is off.

Listed by the design (DESIGN-0.4.0-changes-files-only.md section 3):
- TestChangesAndDiff (cobit_test.go): worktrees, "+88", "Recent commits", branch, Enter opens diff, scroll keys -> agents, kinds, no git text, Enter stays on the list and shows the note; Esc goes home (one Esc).
- TestT1Chg1_ChangesAndDiffFromCore (term_test.go): "2 worktrees", "+88", diff lines, `changes.diff` called -> "5 files, 2 agents", kinds, notes, Enter shows the note, `changes.diff` NOT called.
- TestS33bWorktreeDiff (s33b_test.go): per-worktree diffs of one path -> TestChAgentsSamePath: one path changed by two agents = two groups, Enter shows the note, no diff call.
- TestR4_2c_SupersededDiffDropped (r4_test.go): removed (no diff fetch exists); mapped to TestChEnterShowsNote (Enter/click/refresh never call changes.diff).
- TestS33bChangeSelectionSurvivesRefresh: worktree fixtures, "+alpha content" -> agent fixtures (unit_id); same agent stays selected after a reorder (asserted through changeGroup).
- TestS33bChangesAt80Columns: "??", "touched", "feature" -> "edited", "builder", "work", "Also ran 2 commands"; 80x24 fit kept.
- TestChangesClick: unchanged (agent fixtures from the shared seed; selection, click-to-open assertions kept).

Also changed because the diff view, git fields and worktree reply keys are gone (not on the design list):
- TestRound2RealReplyShapes (round2_test.go): "feature", "abc123", "Contract commit", "+contract diff" -> counts/groups from the recorded format-2 reply, note on Enter.
- TestRound2UnknownLists, TestRound2EmptyListsStayKnown: reply key `worktrees` -> `agents`; "0 files, 0 worktrees" -> "0 files, 0 agents"; "no 0 files / Recent commits" assertions kept.
- TestRound2FakeCoreContract / TestRound2ContractMethodCoverage: the recorded changes.list cases are recaptured from the real core (testdata/core-replies.json); the changes.diff capture is removed because the terminal no longer calls it (coverage test would otherwise fail on a method the terminal must not call). The fake serves the recorded reply as is.
- TestRound4QBack, TestRound4QuitAndCtrlC, TestRound4BackBars: the `diff` view row/loop entry removed (view no longer exists); the `if view != "diff"` branch of the Changes-shortcut assertion became unconditional.
- fixes_test.go (money redaction fixture) and TestR3_13_EveryFieldStripped (r3_test.go): fixture struct fields only (Add -> Kind; Commits -> Note) so the same escape/money checks run on the new fields; assertions unchanged.
- fakecore_test.go: fixture/serve shape only (agents, note, dropped_agents; changes.diff returns the core's unavailable reply).

New tests (changes_v2_test.go): TestChRecordedReplyGroupsAndCounts, TestChUnknownShowsNote, TestChEnterShowsNote, TestChChildRowOffersOnlyOwnersCopy, TestChOpenUsesOnlyProjectRoot, TestChDroppedAndUnreportedTotals, TestChFitsAt80x24. TestS33bAPIOnlyRendering (no project/git read in rendering) still passes unchanged.

Notes: "only when that file exists in the owner's project" is enforced when `o` runs (the verified opener refuses a missing file with a plain reason); listing, refresh and Enter read no project file, so the row always shows the label. Codex moves note is shown always (the core does not say which provider an agent used).

## Fix round 1 (review ch3-review: H1, M2, M3, M4)
- Dropped-agent text changed by M4 (all reported totals, unknown shown as unknown): "2 more agents not shown (9 files, 1 command)." -> "2 more agents not shown (files 9, commands 1, outside the project 0, unreadable 0)."; "1 more agent not shown (1 file, 0 commands)." -> "... (files 1, commands 0, outside the project 0, unreadable 0)."; unreported totals "Some agents are not shown; their totals are unknown." -> "Some agents not shown (files unknown, commands unknown, outside the project unknown, unreadable unknown)." Edited in TestChRecordedReplyGroupsAndCounts, TestChDroppedAndUnreportedTotals (new this unit) and TestRound2RealReplyShapes (round2_test.go).
- New runtime-red tests: TestChUnicodeControlPathsAreDroppedNotRepaired (H1), TestChNoteAndCountsReachableWithManyFiles (M2), TestChChildClickSelectsOnly (M3), TestChDroppedTotalsShowAllAndUnknown (M4), TestChOpenReadsOwnersProjectFile (follow-up: the verified opener reads the owner's project file through the built-in reader).
- TestChOpenUsesOnlyProjectRoot kept (accessor check), strengthened by the opener test above.
