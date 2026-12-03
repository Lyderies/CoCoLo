# ONE-EXE U1a STATUS (branch one/u1a, worktree ~/Code/temp/cocolo-one-u1a, base int/p8-owner-edits 118d99fb)

Scope: owner tools (attest.py), the clone's cli.py operations and the path helper run IN-PROCESS (design ONE-4, ONE-6, ONE-9a).
Installer operations, nested package installers, `_owner_cli`, attest hand-offs: U1b. Engine, protocol, tty: U2.

Built: scripts/setup_wizard/inproc.py (call table + `guarded` wrapper), Terminal.run_inproc, flow.py call sites
(owner_tool, run_owner_cli, owner_cli_reply: codex-session-scan, learning-update-check, path helper `paths`).
Tests: tests/test_setup_w13_starts.py (+ InProcessOperationTests), tests/inproc_shim.py (observer), driver `_ops_hook`.
Requirements: tests/requirements/one-exe-u1a.json (ONE-4, ONE-6, ONE-9a), docs/requirements/one-exe-u1a.md.

Measured Python starts, one straight first-run set-up through setup.sh in a pty (stand-in python3 count / audit):
before 17 counted (+ at least 8 nested installer launches the stand-in cannot see = at least 25); after 7 counted (+9 nested
audited = at least 16). Descendants are counted by an audit hook in every process the stand-in starts (sees only its own
launches, any interpreter path); processes those launch by absolute path are NOT hooked, so both numbers are lower bounds.

The strict lifecycle e2e (L1) was started once and stopped unfinished after 5+ min (over budget; primary full run began): NOT proven there, rerun `python3 -I -B scripts/e2e_lifecycle.py --flows L1` natively.

Open for U1b/U2: no spinner during an in-process call (single thread; label shown once); the installer's nested launches;
`learning-serve` is refused in-process (os.execv); ONE-6 source preload (modules the call will import are loaded lazily here,
from source; the gate marks the project unproven first for every clone-CLI run step, as before).
