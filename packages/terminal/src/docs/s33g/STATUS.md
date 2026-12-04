# S33g round 2 — uncommitted

TERM15-M2/L3 requirements were recorded in requirements.md before tests/code. RED-round2.log
shows missing run date/fingerprint and always-visible install details. Both regressions pass:
F4 renders "last owner run <UTC date>", executable SHA-256 and core stale/integrity messages.
Clients are visible independently; install Lines appear once only when details are open.
The package binds evidence to the current binary without launching a provider on API reads.

GREEN-round2.log: 135 socket-free Go tests selected, 4.381 s, with 83 native socket tests
reserved in socket-tests.txt. Host-tool shim attempts: []. gofmt and git diff --check pass.
GOCACHE/GOTMPDIR stayed in .gocache; GOPROXY=off, GOTOOLCHAIN=local. No real provider,
terminal launcher, network, socket or .git write; no version/release digest change.
No existing assertion changed. One existing F4 fixture now assigns its unchanged client
strings to install.Clients instead of install.Lines; its comparisons are preserved.

These results are informational: nothing gates on them yet. Owner-only file/dir modes
cannot distinguish a malicious process with the owner's uid; no stronger owner proof is
claimed. Optional unreviewed-version trial remains off. Package STATUS.md records full
sub-ID evidence and the wizard direct suites' sandbox fixture-directory write failures.
Primary must rerun those wizard modules with their normal fixture directory writable,
and the 83 terminal native tests via docs/s33c/check_go.py --sockets (then --race).
OWNER ONLY after review/install: run installed check-client from the owner terminal and
inspect the dated F4 projection. The exact command is in package docs/requirements/s33g/STATUS.md.
No background test remains running; both worktrees remain uncommitted.
