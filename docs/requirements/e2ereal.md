# E2EREAL: e2e Worlds start the project service exactly as installed

Base: 0.8.75 batch (`c627a424`), branch `fix/0875-g6-shim`. Found by the 0cfa25cd (0.8.74) L1 run: G6 `running_child`
failed (`g6_running_child_failed`, `g1_unexpected_exit`).

## Requirements

- **E2EREAL-1:** an e2e World that updates a project while a child runs starts the earlier build's project service
  exactly as the installer's starter does (the trusted interpreter, `-I -B -S -X pycache_prefix=/dev/null`, the recorded
  launch copy's `project_host.py`, `--state-root`, `--project-root`, no stand-in `boot.py`), so the product's takeover
  launch proof (A1 I3, `takeover_process._trusted`) pins the predecessor and the update goes ahead (G6 `running_child`,
  L12.3). Test: `RealLaunchLineTests` in `tests/test_e2e_update_safety.py` (no World started).

## Finding

The World's stand-in interpreter (`.e2e-bin/python3`, an `exec` of the real interpreter on `.e2e-bin/boot.py`) puts
`boot.py` in the service's argument line, and TESTSPEED-2 (`1ea00a53`) also changed the cache flags. `_trusted` accepts
only the exact installer line, so with a child counted the takeover refuses `predecessor_unproven`. Making the shim
start `project_host.py` strictly is not enough: the earlier build's starter names its own clone's `project_host.py`,
while the proof expects the recorded launch copy's, and `boot.py` would still lead the line. Fix (tests only, no product
file): `World.replace_service_as_installed` restarts the service from the launch copy with `World.real_service`'s line
(the pattern `bytecode_takeover_native_support.start_real_predecessor` already uses), called by the L12.3/G6 child scene
before the child runs. The shim and its TESTSPEED-2 shared cache for setup and installer starts are unchanged.

## Assertion changed (old -> new)

`l12_3_update_with_a_running_child_goes_ahead_and_the_child_ends_lost`, "the busy update is one command":
old `update.steps == ['setup_update']` -> new: exactly one `setup_update` step AND every other step in the update's window
is the scene's own dispatch: exactly one such step, labelled `dispatch`, recorded with `refuses=True` (only the scene's
background dispatch is started that way), its exit code equal to `run.code`, and the dispatch thread finished. Any other
command issued during the update (a stop, a retry, a second dispatch) still fails it. The update's step records are kept
in `do_update` as `step_records` (the labels in `steps` are unchanged).

Evidence the old form was wrong for an update that goes ahead, not a moved window:
- The assertion text first existed in 146955fc (2026-11-26, the B4t-0 rewrite "goes ahead"); before it, the same
  `['setup_update']` assertion judged the REFUSED update (54bd4908, 2026-11-25, decision 270 era), where the refused
  update left the child and its dispatch running through the window, so no dispatch step fell inside it.
- The window is `view.steps[len(steps) before the update:]`, a step being appended when its command returns
  (`e2e_support.py` terminal/cli/host record); unchanged since 54bd4908 and not touched by TESTSPEED-2 (1ea00a53) or by
  this fix. When the update now goes ahead it stops the child, the background dispatch returns, and its step is
  appended inside the window. Seen live on 072326a0: `['dispatch', 'setup_update']`, update exit 0.
- No e2e run of the goes-ahead form was ever green before: the first runs after 146955fc (0cfa25cd, c627a424) failed
  `running_child`/G1 on the unproven predecessor (this unit's finding), so L12.3 "goes ahead" had no passing e2e to compare.
