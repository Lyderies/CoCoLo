"""D1708: unit tests never read the developer's real owner state.

Importing the installer (or any CoCoLo runtime module) installs the native-spawn guard in the test process. The guard
refuses every unpinned subprocess while it cannot rule out a runner session, and it decides that from the owner's state
folder (~/.local/state/codex-agents). A developer machine has that folder, so tests pass there; a fresh CI runner does not,
so every test that starts a process was refused. A module calls `isolate_owner_state` at import time so the session
records live in a private, empty folder for the life of the module instead.
"""
from __future__ import annotations

import atexit
import sys
import tempfile
from pathlib import Path


_ROOT: list[Path] = []


def isolate_owner_state():
    """Point child_launch's runner-session records at a private empty folder for the rest of this process.

    Call it at import time, after the installer or runtime has been loaded and before any module-level subprocess
    (tests/test_install.py starts one at import). No-op when the runtime is not loaded."""
    child_launch = sys.modules.get("codex_agents.child_launch")
    if child_launch is None:
        return None
    if not _ROOT:
        folder = tempfile.TemporaryDirectory(prefix="oss")
        atexit.register(folder.cleanup)
        _ROOT.append(Path(folder.name).resolve() / child_launch.RUNNER_SESSIONS_FOLDER)
    child_launch.runner_sessions_root = lambda: _ROOT[0]
    return _ROOT[0]
