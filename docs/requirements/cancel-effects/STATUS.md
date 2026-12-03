# CANCEL-EFFECTS status (decision 842, base c6108cac)
- Defect: `terminal.Stop` (raised by `cancellable()`'s signal handler, ONE-7) was an Exception subclass; ~13 `except Exception`
  sites in effects.py (e.g. git_executable) plus others in steps.py, flow.py, inproc.py suppress() and similar swallowed a cancel
  and the operation went on (root:test_engine_session#2 under load, SIGTERM during the Git check).
- Approach chosen: `Stop` derives from BaseException (one line, terminal.py). Why not re-raise at each site: the signal can land
  at ANY point, so every present and future catch-all (also `contextlib.suppress(Exception)`) would need the same guard; an AST
  guard would only cover try/except. Precedent: inproc.Cancelled is already a BaseException for the same reason (ONE-9a).
- Safety check: every `except Stop` site is explicit (engine.py run/reviewed_run, flow.py, setup-wizard.py), unchanged. The only
  catch-alls that are not on the run path (engine.py 304/378/593) run outside `cancellable()`, where no handler raises Stop.
  `except BaseException` sites already re-raise or clean up. Named setup-wizard/engine modules stay green.
- Tests: tests/test_cancel_effects.py (CANCEL-1): Stop injected into git_executable, projects_file, steps.routing_bridges
  propagates; Stop is not an Exception. Red on c6108cac (4 failures), green with the fix.
- No runtime file digest touched; runtime-releases.json untouched (0.8.81 batch records the digest).

## Review round 1 fixes (last fix round)
- MED: `inproc.Contaminated` is a Stop raised by preload (not on the cancellable run path); the catch-alls at engine.py initialize
  and setup-wizard.py `_wizard_main` no longer caught it. Both now catch `Stop` explicitly: engine replies `unavailable` with the
  Stop's own plain message (engine stays up); the direct wizard prints that message to stderr, exit status 1 (unchanged).
  The only Stop subclass is Contaminated; every other `raise Stop(` is inside wizard.main/guarded under `except Stop` (engine run,
  reviewed_run, setup-wizard main), so nothing else relied on `except Exception`.
- LOW: removed the dead `if isinstance(error, Stop): raise` in inproc.guarded (Stop is no longer an Exception; behaviour unchanged).
- LOW: test added: a Stop in an effects catch-all during an engine-run op reaches the engine as "stopped" with the ONE-10 text.
- Tests: 3 new in tests/test_cancel_effects.py (StopOutsideTheRunTests); the two preload tests red on f29bea16, green now.
