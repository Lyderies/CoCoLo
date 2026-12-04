# S33e T5 F4 — round 2 corrections ready for review (uncommitted)

Authority: PLAN-0.4.0-v2.md S33e T5; PLAN-0.4.0-terminal.md §2 and TERM-10/11/12/14;
BUILDER-RULES-0.4.0.md; owner Install script / User-friendly first; decision 578.
Accepted requirements (recorded before new tests or implementation):
- TERM-10: F4 shows installed/reviewed versions and each clean-clone, digest, verdict, suite and child gate with plain reasons. Missing evidence closes reviewed install; details and action pick-list are available.
- TERM-11: update and project setup invoke only the existing setup wizard. First run without installed projects offers that wrapper. The terminal implements no installation steps.
- TERM-12: suspend Bubble Tea and give the wizard the real terminal descriptors. No passphrase field, pipe, capture, environment/argv transfer or log; resume on success, failure and cancel with a fixed plain status.
- TERM-14: reviewed install is offered only for the control project, for a reviewed build with every gate passed; the wizard rechecks the authoritative gates before invoking the reviewed installer. No arbitrary project or script from core replies is executable authority.
- S33E-CLEANUP (decision 578): remove each private verified launch copy after use, and abandoned copies at next start, preserving active launches and unrelated files. Tests use fake executors only.

Safety: no real wizard/installer/setup, host launch tool, provider/network, sockets or .git writes.
Existing assertions must stay unchanged. Package changes restricted to wizard/launcher hooks.

## Implementation and evidence — ready for code review, production integration blocked

The three F4 actions are pick-list choices (digits select, Enter invokes); F keys/Alt digits still navigate.
Actions stay visible at 80×24; PgUp/PgDown/Home/End reach gate reasons and the sanitized core step log.
The screen reads only the existing optional `install.get` API summary; no local installer/Git/project-state
fallback was added. `install-contract.md` records the structured reply. Missing/unreadable gates refuse reviewed
install. Current package core does NOT implement `install.get`, so real gate status remains unknown.

Update uses `/bin/bash SETUP_SCRIPT --update PROJECT`; setup uses the same script's own project picker;
reviewed uses its `--reviewed-install CONTROL_PROJECT` hook. The script comes from `--setup-script`, never
from API data. All three run via Bubble Tea ExecProcess, which releases/restores the screen/input reader.
The child gets os.Stdin/os.Stdout/os.Stderr directly, with no pipes/capture, passphrase field or secret argv.
Only a fixed success/stopped status returns. Gate evidence is invalidated and the core reconnects after return;
setup refreshes the wizard's remembered project list. New project windows forward the configured script.
First run offers wizard setup after the existing personal-preferences flow.

Decision 578: each Go window holds a shared descriptor lease for its private verified executable, including
picker-created windows. Temporary-root aliases are resolved on startup (macOS /var versus /private/var).
The package supervises the child with inherited terminal streams, removes inactive copies in finally, and
sweeps abandoned marked copies on next launch. Cleanup never recursively removes directories or follows
links; live shared leases and unrelated/unmarked files are retained. Pre-S33e unmarked remnants require
owner inspection; guessing whether an unleased legacy process is alive would risk deleting a live launcher.

Requirement -> red/green evidence:
- TERM-10/14: TestS33eGatesAndControlOnly, MissingSetupAndStaleEvidenceRefuse, StructuredInstallReply.
- TERM-11/12: TestS33eWizardTTYAndResume, F4ActionsAndFirstRun, WizardFlagForwarding,
  SetupRefreshesProjectPicker. Wizard calls/execution callbacks are fake; no child ever starts.
- TERM-10/user-friendly: TestS33eMousePicksInstallAction, SmallF4AndDetailsScroll.
- S33E-CLEANUP: TestS33ePrivateBinaryLease and PrivateBinaryLeaseResolvesTemporaryRoot.
- RED.log records the absent feature; RED-followups.log and RED-small-screen.log contain behavioral
  failures before fixes. RED-cleanup.log and RED-project-refresh.log precede the new lease/refresh hooks.
  All 11 TestS33e tests are green (GREEN-small-screen.log: 0.371 s).
- REGRESSION.log: 124 socket-free tests selected, existing accepted skips retained, 4.142 s.
  RACE.log: same selection, 7.468 s. Both show zero host-tool shim attempts.
- BUILD.json: all four Darwin/Linux × amd64/arm64 targets build offline with CGO off (6.759 s total).
- Existing assertions/snapshots changed or removed: NONE. gofmt and git diff --check pass.

Primary native checks (not run here; no socket was opened): the 83 reserved cases are in socket-tests.txt.
Run `python3 docs/s33c/check_go.py --sockets` and `python3 docs/s33c/check_go.py --sockets --race` with a short
native TMPDIR. No full suite or background command remains in flight at handoff.

Remaining integration/owner steps (not approvals granted by this task):
1. Supply the trusted reviewed-install script and its read-only authoritative gate/build/control-project
   source. Neither named starting branch contains install-reviewed.py. The package hook refuses it plainly
   by default; an injected trusted adapter is tested, but the actual installer is NOT connected.
2. Connect that read-only status through the core API; current install.get returns method_not_found.
   No new core method/scope/persisted schema was added in this wizard-only package unit.
3. Merge accepted S33d with the cleanup hook: terminal_release.py is based on 7a714c96 because these S33c
   starting branches lack it. The package entry script now propagates execute()'s returned status
   (tested red -> green); merge that hook together with S33d's release artifacts.
4. Owner reviews/allows the actual install script and reviewed build, then performs native real-TTY prompt
   and screen-resume smoke checks. No install/update/setup/provider/native app was run here.

Changes remain uncommitted; no .git write, network, provider CLI, socket or live-project mutation occurred.

## Round 2 accepted requirements — decision 603 (before tests/code)

- TERM-14.R2.CONTROL: refuse plain Update on the control project with “The control project updates only through a reviewed install”; point to action 3. Ordinary projects still use the wizard; unknown control identity closes Update.
- TERM-14.R2.VERSION: require a newer-version gate and authoritative installed/reviewed versions; equal versions (including changed digests), older/missing/invalid versions refuse plainly. Numeric major.minor.patch versions only; unsupported version formats close the gate.
- TERM-11.R2.PATH: resolve the entry script and catalogue module's own symlink before selecting package code/catalogue; catalogue resolution stays lazy to preserve no import-time I/O.
- TERM-11.R2.ABSOLUTE: normalize --project to an absolute path before connection and refuse any relative update target.
- TERM-14.R2.DISCONNECTED: missing reviewed integration says it is not connected yet.
- S33E-CLEANUP.R2.CLOEXEC: after taking its own shared lease, Go marks every matching inherited launch lease close-on-exec, preserving the native terminal's protection but preventing wizard/native-app descendants from retaining it.
- TERM-12.R2.SMOKE: owner real-TTY check includes the library's 500 ms stuck-input-reader edge; no real terminal is exercised by automated tests.

Every changed behavior gets a new failing test first. Existing assertions remain unchanged; fixture setup may supply newly required version evidence or make the old update target an ordinary project. No real tools, wizard/setup/installer, sockets, network or .git writes.

## Round 2 result — MED-1/2/3 and LOW-2/3/4 corrected

Requirement -> new red -> green witnesses (RED-round2.log, GREEN-round2-targeted.log):
- TERM-14.R2.CONTROL / MED-1: TestS33eR2ControlUpdate; control Update makes zero fake executor
  calls and points to 3, an ordinary project still invokes the wizard, missing/stale identity refuses.
- TERM-14.R2.VERSION / MED-3: TestS33eR2NewerVersion; equal/older/unknown/malformed versions
  refuse despite passed digest evidence; missing newer_version gate closes install; 0.4.10 > 0.4.9.
- TERM-11.R2.ABSOLUTE / LOW-2: TestS33eR2AbsoluteProject; --project becomes absolute at startup,
  with a second guard against a relative path reaching the wizard.
- TERM-14.R2.DISCONNECTED / LOW-3: TestS33eR2DisconnectedInstaller; absent integration says
  “The reviewed installer is not connected yet.”
- S33E-CLEANUP.R2.CLOEXEC / LOW-4: TestS33eR2InheritedLeaseCloseOnExec; supervisor identifies
  the inherited descriptor; Go verifies the same inode and marks it CLOEXEC only after its own lease
  is locked. Descriptor flags are inspected directly; no process/tool is executed.
- TERM-11.R2.PATH / MED-2: package Round2Tests loads an entry through a symlink with a hostile
  decoy module next to the link, and independently reads a symlinked module's real catalogue.

Verification: all S33e Go tests pass (0.346 s); socket-free `go test ./...` via
`python3 docs/s33c/check_go.py` passes in 4.084 s; the same `--race` run passes in 7.497 s.
Both logs report `Host-tool shim attempts: []`. The 83 socket tests remain reserved for the primary,
listed in socket-tests.txt; full native socket runs were not claimed. Four offline Darwin/Linux ×
amd64/arm64 builds pass (BUILD-round2.json, 2.238 s total), outputs discarded without executing.
Package S33e + wizard-source/terminal + metadata generator: 60 tests, no failed units or metadata,
requirement or budget failures (7.4 s runner elapsed); package ruff and both diff checks pass.
Requirements generated twice byte-identically in package; proof is in its S33e evidence directory.

Existing assertions changed/removed: NONE. The old Go update fixture now identifies /owner-control
as the control project only in its update case, so its /control target represents an ordinary project;
every prior expected argv/TTY/resume assertion stays byte-for-byte unchanged. Python fixtures supply
installed/reviewed version evidence while retaining every existing assertion.

LOW-1 / TERM-12.R2.SMOKE remains an owner-only native smoke check: with the reviewed package and
script allowed, check that update/setup/reviewed handoff releases the input reader before the prompt,
including the library's 500 ms stuck-reader edge; verify the prompt receives the first keystrokes,
passphrase remains at that prompt and screen resumes after success/failure/cancel. No such real prompt
is exercised here. Trusted installer + install.get wiring remain primary integration work. Since control
identity is currently unavailable, Update also waits for that projection instead of risking a bypass.
No install, setup, wizard step, provider, host tool, network/socket, .git write or live-project mutation.
