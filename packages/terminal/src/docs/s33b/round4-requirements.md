# Round 4 — decision 583

- Restore the old q back destinations for details, CoBit, Changes, diff and help;
  top-level q quits outside input, and Ctrl+C always quits. Sub-view key bars
  say q back (visible at 80 and 120 columns); screen-bar clicks agree.
- Tab toggles Home input / CoBits focus, preserving draft and selection, with
  mouse on/off and locked/unlocked. Other screens retain Tab picker access.
- Test a lost reply after the confirmed control call using RPCClient over a
  net.Pipe: FakeCore handles the second write before the reply is discarded.
  The UI shows uncertainty, clears confirmation and does not retry.
- Existing assertion calls remain unchanged. Explicitly skip only contradictory
  round-3 expectations; change six picker-navigation inputs to Esc, F2, Tab.
- The fourth LOW is a release follow-up: testdata/core-replies.json is still
  pinned to S36c; recapture when S36c merges. No live core calls in this round.

ROUND4-RED.log runs these new tests against HEAD model.go/screens.go via an
untracked Go overlay. Q back, its labels and the CoBits Tab action fail; the
new confirmed-reply test passes (coverage for an existing correct behavior).
