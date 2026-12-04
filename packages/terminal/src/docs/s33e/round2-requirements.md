
## Round 2 accepted requirements — decision 603 (before tests/code)

- TERM-14.R2.CONTROL: refuse plain Update on the control project with “The control project updates only through a reviewed install”; point to action 3. Ordinary projects still use the wizard; unknown control identity closes Update.
- TERM-14.R2.VERSION: require a newer-version gate and authoritative installed/reviewed versions; equal versions (including changed digests), older/missing/invalid versions refuse plainly. Numeric major.minor.patch versions only; unsupported version formats close the gate.
- TERM-11.R2.PATH: resolve the entry script and catalogue module's own symlink before selecting package code/catalogue; catalogue resolution stays lazy to preserve no import-time I/O.
- TERM-11.R2.ABSOLUTE: normalize --project to an absolute path before connection and refuse any relative update target.
- TERM-14.R2.DISCONNECTED: missing reviewed integration says it is not connected yet.
- S33E-CLEANUP.R2.CLOEXEC: after taking its own shared lease, Go marks every matching inherited launch lease close-on-exec, preserving the native terminal's protection but preventing wizard/native-app descendants from retaining it.
- TERM-12.R2.SMOKE: owner real-TTY check includes the library's 500 ms stuck-input-reader edge; no real terminal is exercised by automated tests.

Every changed behavior gets a new failing test first. Existing assertions remain unchanged; fixture setup may supply newly required version evidence or make the old update target an ordinary project. No real tools, wizard/setup/installer, sockets, network or .git writes.
