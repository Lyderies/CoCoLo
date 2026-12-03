# CANCEL-EFFECTS (decision 842)

- **CANCEL-1:** Stop (the cancel signal's exception, ONE-7) is never swallowed by a catch-all on the wizard's run path.
  A cancel that lands inside `effects.git_executable` (or any other `try ... except Exception` helper) stops the operation
  at that step and is reported as stopped (ONE-10 text when an operation began without a recorded completion).
  A Stop raised outside the run (the preload's Contaminated refusal) is answered as a plain protocol error (engine initialize)
  or the plain message (direct wizard), never a crash or a traceback.
