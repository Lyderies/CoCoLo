#!/usr/bin/env python3
# ruff: noqa: E402 -- source-only isolated runtime bootstrap.
"""CoCoLo blocking pre-effect hook. Run only from an immutable trusted install."""
if __name__ == '__main__':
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
    raise SystemExit(main())
