"""D1727: a prepared owner state for test fixtures and for tests whose subject assumes an installed account.

A fresh CI account has no owner state, so the runtime's spawn guard (which a test process loads when it imports the
wizard) refuses every helper process the fixture starts (git, bash, ssh-keygen). These scopes give the runtime's
host_paths copies a private account home with a prepared (0700) state. They are never used around a fresh-account
product call: preview, quit and skip keep the state absent, and an install choice makes the real tree itself."""
import contextlib
import functools
import os
import sys
import tempfile
from pathlib import Path
from unittest import mock


def prepared_account_home(directory: str) -> Path:
    """A private account home under `directory` holding a prepared, empty, owner-only owner state."""
    home = Path(os.path.realpath(directory)) / "fixture-home"
    state = home
    for name in ("", ".local", "state", "codex-agents"):
        state = state / name if name else state
        state.mkdir(mode=0o700)
    return home


@contextlib.contextmanager
def guard_state_at(home: Path, *more):
    """Every copy of the runtime's host_paths this process loaded (the spawn guard's and the owner tools'), plus
    `more` (copies loaded by file are not in sys.modules), reads `home` as the account home."""
    copies = [module for name, module in list(sys.modules.items())
              if name.endswith("host_paths") and callable(getattr(module, "account_home", None))]
    copies += [module for module in more if module not in copies]
    with contextlib.ExitStack() as stack:
        for module in copies:
            stack.enter_context(mock.patch.object(module, "account_home", return_value=home))
        # A helper process the fixture starts (git_commit's installer tool) cannot see the in-process patches above;
        # it inherits only the environment, so HOME and XDG_STATE_HOME point it at the same prepared state (CI run 5:
        # a fresh runner account has no real owner state, so that process judged the repository unavailable).
        stack.enter_context(mock.patch.dict(os.environ, {"HOME": str(home),
                                                         "XDG_STATE_HOME": str(home / ".local" / "state")}))
        yield


@contextlib.contextmanager
def fixture_spawn_guard_state(*more):
    """D1727: for fixture setup only (or a test whose subject assumes an installed account), the runtime's host_paths
    copies see a private account home with a prepared owner state, as the install choice makes it. Nothing about the
    product under test changes, and the scope ends before any fresh-account product call."""
    with tempfile.TemporaryDirectory() as directory, guard_state_at(prepared_account_home(directory), *more):
        yield


def under_fixture_guard_state(function):
    """D1727: a fixture helper that starts helper processes (git, ssh-keygen, bash) runs in fixture_spawn_guard_state."""
    @functools.wraps(function)
    def wrapper(*args, **kwargs):
        with fixture_spawn_guard_state():
            return function(*args, **kwargs)
    return wrapper
