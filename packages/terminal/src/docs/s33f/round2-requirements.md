# S33f round 2 — accepted requirements, before tests/code

- TERM-35.R2.MED1: preserve every saved core routing value; unsupported shapes/providers/models
  are readable in F5 with “CoCoLo could not show this routing table here; it is unchanged”.
  Never offer a blank replacement. Validate editable tables using current capabilities; provider
  recognition is pluggable. Read failures block writes but do not fail the remaining F5 snapshot.
- TERM-20.R2.MED2: damaged preferences require an explicit recovery choice, with a plain notice
  naming ~/.config/cocolo/prefs.json. Keep the original until that choice; rename it aside privately
  before saving defaults. Opening the file is also offered. Recovery does not repeatedly run setup;
  saves work after recovery. Preserve existing locked/atomic saves and link checks.
- TERM-20.R2.LOAD: filter stored personal options through their allowlists; retain intentional empty
  lists, but use defaults when a nonempty list has no valid entries. Replace cached maps on save.
- TERM-21.R2.TOAST: sanitize every toast at rendering and plain error reasons.
- TERM-34.R2.PICKS: F5 terminal/viewer choices show reasons, availability, recommendations and the
  current legacy setup file_opener, as well as per-type choices.
- TERM-17.R2.CAPTURE: capture a complete nine-row terminal routing payload through the actual
  in-process core validator, with sockets and external processes blocked.
- TERM-30.R2.THEME: rendering must not rebuild the theme; apply appearance when preferences change.

No existing assertion changes. No sockets, real host tools, provider CLIs, network, installs or commits.
