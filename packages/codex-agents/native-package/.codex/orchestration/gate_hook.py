#!/usr/bin/env python3
# ruff: noqa: E402 -- source-only isolated runtime bootstrap.
"""CoCoLo blocking pre-effect hook. Run only from an immutable trusted install."""

_DENY = '{"hookSpecificOutput":{"hookEventName":"PreToolUse","permissionDecision":"deny","permissionDecisionReason":"CoCoLo gate refused or is unavailable."}}'


def _blocking_failure():
    try:
        print(_DENY, flush=True)
    except BaseException:
        try:
            import os
            os.write(1, (_DENY + '\n').encode())
        except BaseException:
            pass  # Exit 2 still blocks when stdout itself is unavailable.
        # A second flush at interpreter shutdown would replace exit 2 with 120.
        try:
            import sys
            sys.stdout = None
        except BaseException:
            pass
    return 2


def _blocking_signal(signum, frame):
    raise SystemExit(2)

try:
    if __name__ == '__main__':
        import signal as _bc_signal
        for _bc_name in ('SIGTERM', 'SIGINT', 'SIGHUP', 'SIGQUIT'):
            if hasattr(_bc_signal, _bc_name):
                _bc_signal.signal(getattr(_bc_signal, _bc_name), _blocking_signal)
        import os as _bc_os
        import sys as _bc_sys
        _bc_sys.dont_write_bytecode = True
        _bc_sys.pycache_prefix = '/dev/null'
        _bc_root = _bc_os.path.dirname(_bc_os.path.abspath(__file__))
        _bc_sys.path.insert(0, _bc_root)
        _bc_file = _bc_os.path.join(_bc_root, 'bytecode_runtime.py')
        _bc_namespace = {'__name__': '_cocolo_bytecode', '__file__': _bc_file}
        with open(_bc_file, 'rb') as _bc_handle:
            exec(compile(_bc_handle.read(), _bc_file, 'exec'), _bc_namespace)
        _bc_namespace['activate'](_bc_namespace['Path'](_bc_root))
    from codex_agents.gate_hook import main
    if __name__ == '__main__':
        _exit_code = main()
except BaseException:
    raise SystemExit(_blocking_failure()) from None

if __name__ == '__main__':
    raise SystemExit(_exit_code)
