"""The Codex learning hooks file (`.codex/hooks.json`), rendered for one checkout.

Codex 0.164 runs every hook command on the host, outside the sandbox, as
``<session shell> -c "<command>"`` (zsh, bash or sh; ``$SHELL -lc`` or
``/bin/sh -lc`` when no session shell is known), in the session's working
directory, with the session's environment (`codex-rs/hooks/src/engine/
command_runner.rs` `build_command`, `core/src/session/mod.rs`
`build_hooks_config`). There is no project-root variable for project hooks, and
the working directory may be any folder below the project.

So the command names everything absolutely and looks nothing up: the trusted
interpreter the installer ran under (never a PATH `python3`, never macOS's
`/usr/bin` xcrun shim) and this checkout's own `learning_hook.py`, no `$(...)`,
no git. ``--checkout`` pins the checkout the file was rendered for: Codex 0.164 loads a
linked worktree's hooks from its main checkout (`config/src/loader/mod.rs`
`root_checkout_hooks_folder_for_dir`), so `learning_hook.py` first checks, with the
standard library only, that the event's working folder belongs to that checkout, and
does nothing otherwise. ``/usr/bin/env xcrun_nocache=1`` sets the variable without relying on a
shell's ``VAR=value cmd`` syntax. Each path is single-quoted and may not hold a
single quote, a backslash or any control character, so sh, bash, zsh and fish
all read the same words.

The rendered file holds this checkout's absolute paths, so it is never
committed: the package's `.codex/.gitignore` keeps it (and the local install
record that names the interpreter) out of Git, and each checkout gets its own
from the installer. Codex trusts each hook by its hash, so after a new render the
owner re-trusts the hooks in Codex (`/hooks`); the installer never writes trust.
"""

from __future__ import annotations

from .installed_catalogue import provider_adapter

import hashlib
import json
import re
import sys
import unicodedata
from pathlib import Path

from .host_paths import PYTHON_ISOLATION_FLAGS as PYTHON_ISOLATION_FLAGS, executable_location_problem, temp_roots

HOOKS_RELATIVE = ".codex/hooks.json"
# Written beside the runtime for this checkout only: the interpreter the hooks name and
# the digest of the rendered hooks file, so verify, update and remove rebuild the bytes.
LOCAL_MANIFEST_RELATIVE = ".codex/orchestration/local-install.json"
LOCAL_FILES = (HOOKS_RELATIVE, LOCAL_MANIFEST_RELATIVE)
HOOK_SCRIPT_RELATIVE = ".codex/orchestration/learning_hook.py"
CLIENT_VERSION = "codex-hooks-v1"
HOOK_TIMEOUT = 3
HOOK_EVENTS = (
    "SessionStart",
    "SessionEnd",
    "UserPromptSubmit",
    "Stop",
    "Interrupt",
    "SubagentStart",
    "SubagentStop",
    "PreToolUse",
    "PostToolUse",
)
ASYNC_HOOK_EVENTS = frozenset(
    {"SessionStart", "UserPromptSubmit", "SubagentStart", "PreToolUse", "PostToolUse"}
)
DESCRIPTION = (
    "Observational, redacted codex-agents learning telemetry. Written by the installer "
    "for this checkout; never commit it."
)
# What 0.8.x shipped as a static, committed file: python3 from PATH and the hook found
# through `git rev-parse`, both run outside the sandbox.
LEGACY_HOOK_COMMAND = (
    "python3 -I -B -S -X pycache_prefix=/dev/null "
    '"$(git rev-parse --show-toplevel)/.codex/orchestration/learning_hook.py" '
    "--client-version codex-hooks-v1"
)
LOCAL_MANIFEST_FORMAT = 1
MAX_LOCAL_BYTES = 65_536
_REFUSED_CATEGORIES = {"Cc", "Cf", "Cs", "Zl", "Zp"}


class HookConfigError(ValueError):
    """The hooks cannot be rendered or the local install record is unusable."""


def path_problem(value: str) -> str | None:
    """Why `value` cannot be single-quoted into the hook command, or None."""

    if not value.startswith("/"):
        return "it is not an absolute path"
    if "'" in value or "\\" in value or any(
        unicodedata.category(character) in _REFUSED_CATEGORIES for character in value
    ):
        return "it contains a quote, a backslash or a control character"
    return None


def interpreter_problem(interpreter: Path, project_root: Path) -> str | None:
    """Why the hooks may not name `interpreter`, or None; decided without running it.

    The rule's own checks (`host_paths.executable_location_problem`): canonical, owned
    by this user or root and writable by no one else, outside the project and the
    temporary folders, and under `TRUSTED_INSTALL_ROOTS` or a hidden top-level home
    folder; never macOS's `/usr/bin` xcrun shim; and quotable.
    """

    problem = path_problem(str(interpreter))
    if problem is not None:
        return problem
    if sys.platform == "darwin" and interpreter.parent == Path("/usr/bin"):
        return "it is macOS's /usr/bin/python3, an xcrun shim that reads a cache under $TMPDIR"
    return executable_location_problem(interpreter, [*temp_roots(), project_root])


def _quoted(value: str, what: str) -> str:
    problem = path_problem(value)
    if problem is not None:
        raise HookConfigError(f"the {what} cannot be named in a hook command: {problem}")
    return f"'{value}'"


def hook_command(interpreter: Path, project_root: Path) -> str:
    return provider_adapter('codex').hook_config_hook_command(sys.modules[__name__], interpreter, project_root)


def render_hooks(interpreter: Path, project_root: Path) -> bytes:
    return provider_adapter('codex').hook_config_render_hooks(sys.modules[__name__], interpreter, project_root)


def render_local_manifest(interpreter: Path, hooks: bytes) -> bytes:
    record = {
        "format": LOCAL_MANIFEST_FORMAT,
        "interpreter": str(interpreter),
        "files": {HOOKS_RELATIVE: hashlib.sha256(hooks).hexdigest()},
    }
    return (json.dumps(record, indent=2, sort_keys=True) + "\n").encode("utf-8")


def parse_local_manifest(raw: bytes) -> tuple[Path, dict[str, str]]:
    """The recorded interpreter and file digests, or HookConfigError."""

    if len(raw) > MAX_LOCAL_BYTES:
        raise HookConfigError("the local install record is too large")
    try:
        record = json.loads(raw)
    except (UnicodeDecodeError, json.JSONDecodeError, RecursionError) as exc:
        raise HookConfigError("the local install record is not valid JSON") from exc
    if (
        not isinstance(record, dict)
        or set(record) != {"format", "interpreter", "files"}
        or record["format"] != LOCAL_MANIFEST_FORMAT
        or not isinstance(record["interpreter"], str)
        or not isinstance(record["files"], dict)
        or set(record["files"]) != {HOOKS_RELATIVE}
        or not isinstance(record["files"][HOOKS_RELATIVE], str)
        or len(record["files"][HOOKS_RELATIVE]) != 64
        or any(ch not in "0123456789abcdef" for ch in record["files"][HOOKS_RELATIVE])
    ):
        raise HookConfigError("the local install record has an unknown shape")
    if path_problem(record["interpreter"]) is not None:
        raise HookConfigError("the local install record names an unusable interpreter")
    return Path(record["interpreter"]), dict(record["files"])


def registered_gate(route, effect, decision, *, now_ms, registry, catalogue):
    """Validate a bound, fresh decision before entering an adapter gate transport."""
    provider = route['provider']

    def deny(code):
        return {'decision': 'deny', 'reason_code': code, 'message': f'{provider}: {code}'}

    fields = {'run_id', 'effect_id', 'request_digest'}
    if isinstance(effect, dict) and 'attempt_id' in effect:
        fields.add('attempt_id')
    if (not isinstance(effect, dict) or effect.keys() != fields
            or any(not isinstance(value, str) or not value for value in effect.values())
            or re.fullmatch(r'[0-9a-f]{64}', effect['request_digest']) is None):
        return deny('gate_effect_invalid')
    if (not isinstance(decision, dict) or decision.keys() != fields | {'outcome', 'expires_at_ms'}
            or decision['outcome'] != 'allow' or type(decision['expires_at_ms']) is not int
            or type(now_ms) is not int or decision['expires_at_ms'] <= now_ms
            or any(decision[field] != effect[field] for field in fields)):
        return deny('gate_decision_invalid')
    adapter = registry.pinned_adapter(route)
    if route.get('mode') != 'contained-write' or not callable(getattr(adapter, 'gate', None)):
        return deny('capability_unsupported')
    verify = getattr(adapter, 'verify_gate_authority', None)
    try:
        if not callable(verify) or verify(route, effect, decision, now_ms=now_ms) is not True:
            return deny('gate_decision_invalid')
    except Exception:
        return deny('gate_decision_invalid')
    try:
        reply = adapter.gate(effect, decision, now_ms=now_ms)
    except TimeoutError:
        return deny('gate_timeout')
    except Exception:
        return deny('gate_failed')
    if reply == {'decision': 'deny'}:
        return deny('gate_refused')
    if reply != {'decision': 'allow'}:
        return deny('gate_transport_invalid')
    return {'decision': 'allow'}


def render_gate_hooks(interpreter, script, socket_path, run_id, attempt_id, token_file):
    """Separate synchronous Claude gate config, never observational learning hooks."""
    from .gate_server import identifier
    if not identifier(run_id) or not identifier(attempt_id):
        raise HookConfigError('invalid gate binding')
    paths = [str(value) for value in (interpreter, script, socket_path, token_file)]
    for value in paths:
        if path_problem(value):
            raise HookConfigError('unquotable gate path')
    command = ' '.join([_quoted(paths[0], 'interpreter'), *PYTHON_ISOLATION_FLAGS,
                        _quoted(paths[1], 'gate script'), '--socket', _quoted(paths[2], 'socket'),
                        '--run-id', "'" + run_id + "'", '--attempt-id', "'" + attempt_id + "'",
                        '--token-file', _quoted(paths[3], 'token')])
    # P7-6: Claude's built-in plugins off, the one list (child_launch); check_gate_settings accepts only this rendering.
    # S47D-R3: auto-memory off as for every Claude child.
    from .child_launch import CLAUDE_AUTO_MEMORY_OFF, CLAUDE_PLUGINS_OFF
    return (json.dumps({'permissions': {'defaultMode': 'dontAsk', 'allow': []}, 'enabledPlugins': dict(CLAUDE_PLUGINS_OFF),
                        **CLAUDE_AUTO_MEMORY_OFF,
                        'hooks': {'PreToolUse': [{'matcher': '.*', 'hooks': [
        {'type': 'command', 'command': command, 'timeout': 601}]}]}}, sort_keys=True) + '\n').encode()


def read_gate_settings(path):
    """S18-R3-N2: the one bounded read of the gate settings file, shared by hash, validation and spawn.

    Opens without following a final symlink or blocking on a FIFO, requires a regular file no larger than
    the N2 cap and reads at most cap + 1 bytes, so an oversized or special file is refused before any
    more of it is read.
    """
    import os
    import stat
    from .gate_server import MAX_FRAME_BYTES
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | getattr(os, 'O_CLOEXEC', 0))
    except (OSError, TypeError, ValueError) as exc:
        raise HookConfigError('gate settings must be a readable regular file') from exc
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_size > MAX_FRAME_BYTES:
            raise HookConfigError('gate settings must be a bounded regular file')
        chunks, total = [], 0
        while total <= MAX_FRAME_BYTES:
            chunk = os.read(fd, MAX_FRAME_BYTES + 1 - total)
            if not chunk:
                break
            chunks.append(chunk)
            total += len(chunk)
        if total > MAX_FRAME_BYTES:
            raise HookConfigError('gate settings must be a bounded regular file')
        return b''.join(chunks)
    except OSError as exc:
        raise HookConfigError('gate settings must be a readable regular file') from exc
    finally:
        os.close(fd)


def check_gate_settings(raw):
    """S18-R3-N2: the gate settings file is exactly what `render_gate_hooks` renders, nothing else."""
    import shlex
    from .gate_server import MAX_FRAME_BYTES
    if not isinstance(raw, bytes) or len(raw) > MAX_FRAME_BYTES:
        raise HookConfigError('gate settings must be a bounded byte string')
    try:
        config = json.loads(raw)
        command = config['hooks']['PreToolUse'][0]['hooks'][0]['command']
        tokens = shlex.split(command)
        flags = list(PYTHON_ISOLATION_FLAGS)
        offset = 1 + len(flags)
        values = dict(zip(tokens[offset + 1::2], tokens[offset + 2::2]))
        if (tokens[1:offset] != flags or len(tokens) != offset + 9
                or tokens[offset + 1::2] != ['--socket', '--run-id', '--attempt-id', '--token-file']
                or Path(tokens[offset]).name != 'gate_hook.py'):
            raise ValueError('not the CoCoLo gate hook command')
        rendered = render_gate_hooks(tokens[0], tokens[offset], values['--socket'], values['--run-id'],
                                     values['--attempt-id'], values['--token-file'])
    except (KeyError, IndexError, TypeError, ValueError, RecursionError, HookConfigError) as exc:
        raise HookConfigError('gate settings are not exactly the CoCoLo gate configuration') from exc
    if rendered != raw:
        raise HookConfigError('gate settings are not exactly the CoCoLo gate configuration')
