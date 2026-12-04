# S36g assertion changes — decision 620

The rejected F6 proposal was not applied. TestGL25_GKeyOpensTheGoalViewFromHome remains byte-identical to c0c71fd.

Authorized old -> new (decision 620):
- s33b_test.go TestS33bWorktreeDiff: Tab, g -> Tab, c; all diff/content assertions unchanged.
- s33b_test.go TestS33bMissingReads: Home, Tab, g -> Home, Tab, c; missing-read assertions unchanged.
- s33b_test.go TestS33bChangeSelectionSurvivesRefresh: Tab, g, Enter -> Tab, c, Enter; selection/content assertions unchanged.
- s33b_test.go TestS33bChangesAt80Columns: Tab, g -> Tab, c; width/content assertions unchanged.
- docs/s33b/snapshots/install.txt:40: `g changes` -> `c changes` (key-bar line only).
- docs/s33b/snapshots/runs.txt:40: `g changes` -> `c changes` (key-bar line only; duplicate removed by decision 623 below).
- docs/s33b/snapshots/settings.txt:40: `g changes` -> `c changes` (key-bar line only).
- docs/s33b/snapshots/usage.txt:40: `g changes` -> `c changes` (key-bar line only).
- TestGL25_StepViewShowsChecksEvidenceCoBitsAndLog: required token `gpt-6.1-sol` -> removed only that token. Role, provider, effort medium, state, minutes, author, every check/evidence/wait/log assertion retained.
- TestGL25_NoMoneyAndNoModelChoice: existing prohibitions retained -> additionally prohibit `gpt-6.1-sol`, `opus`, `sonnet`, `haiku`, `gemini-` across Goal/Step/Decisions. Updated the superseded comment permitting model names.

Reason: primary decision 620 restores the settled design :291 and applies FIX-4 to Goal/Step/Decisions.
Proof: snapshot-refresh.diff contains only four key-bar line changes.

## Additional authorized changes — decision 623

The prepared proposed-legacy-key-assertions.diff is now authorized and applied for
exactly these three tests. Every old -> new below is decision 623:

- decision 623 — TestRound3KeysWithoutMouse (round3_test.go): Home `g -> changes` -> Home
  `g -> goal`; retain every other screen expectation and every no-side-effect assertion.
  Existing g aliases outside Home and diff-top semantics are preserved in production.
- decision 623 — TestRound3ShortcutBarsAndGuards (round3_test.go): Runs/Usage/Install/Settings
  `g changes` in keyItems and the visible key bar -> `c changes`. Every other shortcut,
  typing, mouse, modal and control assertion stays unchanged.
- decision 623 — TestRound4CoBitsTab (round4_test.go): Home CoBits bar requires `g changes` ->
  requires both `g Goal` and `c changes`. All Tab/focus/draft/selection/locked/mouse/
  no-core-call assertions stay unchanged.

- decision 623 — docs/s33b/snapshots/runs.txt:40: global `c changes` plus screen
  `c changes` -> one global `c changes`; only this key-bar line changes from decision 620.
  snapshot-refresh.diff proves the cumulative four key-bar-only changes against HEAD.

No other assertion changes. TestRound4BackBars retains every existing assertion.
audit.py checks exact test-file contents against the authorized substitutions and
checks every S33b snapshot byte against the authorized key-bar changes.

## Primary input-only edits (decision 624, follows 620)

Socket tests the builder could not run still pressed `g` to open Changes. Input only, no assertion changed:
- cobit_test.go:117, :149 (TestChangesAndDiff) and :155 (TestChangesClick): `key(..., "tab"), "g")` -> `key(..., "tab"), "c")`.
- term_test.go:311 (TestT1Chg1_ChangesAndDiffFromCore) and :337 (TestT1Chg2_NoChangesMethod): same.
- cobit_test.go:140 `g` inside the diff view ("g should return to the top") is a different, unchanged meaning.

## Round 2 (3426082)

No existing assertion, test file, or snapshot fixture changed. Added thirteen tests
in s36g_round2_test.go. audit_round2.py compares every tracked *_test.go and all
nine S36g snapshots byte-for-byte with HEAD; ROUND2-METADATA.json records the proof.

## Round 3 (17c8309)

No existing assertion or snapshot changed. The sole existing-test fixture edit is
in TestS36gR2CoreBulkCheckStatus: its goal.steps reply gains an evidence row for C-1
(E-1, ref commit). Round 3 requires evidence records rather than status alone;
the old DONE and two-RPC assertions remain byte-identical. The new
TestS36gR3GoalAndStepShareEvidenceGate rejects status-only DONE. audit_round3.py
allows exactly that fixture substitution and compares every other tracked test
and snapshot byte against HEAD; ROUND3-METADATA.json records the proof.
