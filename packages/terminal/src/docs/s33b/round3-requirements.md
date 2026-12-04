# Round 3 — decision 579

- TERM-2.R3.KEYS: with --no-mouse, `?` opens help, `q` quits, Tab opens the
  project picker when no text input is focused, `g` opens Changes (except in
  diff, where g remains top), and `a` opens setup. All appear in their key bar.
  Home input keeps printable keys; Tab leaves input for the CoBits list, then
  Tab opens the picker. Existing `c` is Changes on Home/Runs and cancel in
  details/CoBit. The locked-window and confirmation guards still apply.
- TERM-2.R3.SAFE: Ctrl+H/S never open help/setup or send/control/quit; no new
  Ctrl+H/I/J/M/Q/S bindings. Typing shortcut letters never navigates, submits,
  controls, or quits. Existing F1–F5 navigation remains covered by round 2.
- TERM-2.R3.GOLDEN: refresh only the navigation/key-bar lines in the five
  official snapshots, with every other byte unchanged. Save a zero-context
  diff to snapshot-refresh.diff and old -> new evidence to assertions.md.
- Run full and race Go suites within 240s each using local caches and tool
  fakes. Record sandbox Unix-socket failures separately. Leave uncommitted.
