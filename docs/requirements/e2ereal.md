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

`l12_3_update_with_a_running_child_goes_ahead_and_the_child_ends_lost`, `update.steps == ['setup_update']` ("the busy
update is one command") -> `sorted(update.steps) == ['dispatch', 'setup_update']` (same message plus the dispatch note).
Reason: that assertion never held on an update that goes ahead. The run's background `dispatch` (started by the check
itself) ends when the update stops its child and records its own step inside the update's window; seen live on 072326a0
(`['dispatch', 'setup_update']`, update exit 0). The update is still one command: exactly one `setup_update`, no stop
or retry step.
