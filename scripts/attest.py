#!/usr/bin/env python3
# ruff: noqa: E402 -- source-only bootstrap/import-path setup precedes application imports.
"""Guided owner billing attestation for an orchestrated project.

Usage: ``python3 -I -B -S -X pycache_prefix=/dev/null scripts/attest.py --target <project>
[--state-root <dir>]``, or the same with ``--change-passphrase`` to change the owner key's
passphrase.

Admission requires, per provider account, an owner-signed statement that the account
cannot be charged beyond its subscription. This command walks the human owner through
it. What proves a person signed is the owner key's passphrase: the key is refused unless
it is encrypted, and signing runs without ssh-agent so a loaded key cannot sign silently.
The key is used only from the account's own ~/.ssh folder (the home folder the system account
database names), checked again before every use, so no other program can swap the file
between the checks and the signing. The command also insists on an interactive terminal, but
that alone does not keep a program out; the passphrase does.

The isolation flags, which ./setup.sh always passes, keep anything in the working directory,
the environment, site-packages or a bytecode cache out of this process; it imports only the
standard library. Owner commands run this repository's own orchestrator CLI with the
project named by --project-root, never the project's installed copy, and only after the
installed copy is checked to be this release, byte for byte. The key being enrolled, the
statement being signed and its signature travel through pipes and never touch disk, and
only the statement the owner approved is signed.
"""

from __future__ import annotations

# PY-MIN: the plain minimum-version refusal comes before the bootstrap loads anything newer than this file's syntax.
if __name__ == '__main__':
    import sys as _v_sys
    if _v_sys.version_info < (3, 14):
        _v_sys.stderr.write("CoCoLo needs Python 3.14 or newer; this computer has %d.%d.%d. "
                            "Install Python 3.14, then run setup again.\n" % tuple(_v_sys.version_info[:3]))
        raise SystemExit(1)

# S13H-2: entry-only activation; importing an owner tool performs no cache I/O.
if __name__ == '__main__':
    import os as _bc_os
    import sys as _bc_sys
    _bc_sys.dont_write_bytecode = True
    _bc_sys.pycache_prefix = '/dev/null'
    _bc_root = _bc_os.path.realpath(_bc_os.path.join(_bc_os.path.dirname(_bc_os.path.dirname(__file__)), 'packages/codex-agents/native-package/.codex/orchestration'))
    _bc_file = _bc_os.path.join(_bc_root, 'bytecode_runtime.py')
    _bc_namespace = {'__name__': '_cocolo_bytecode', '__file__': _bc_file}
    with open(_bc_file, 'rb') as _bc_handle:
        exec(compile(_bc_handle.read(), _bc_file, 'exec'), _bc_namespace)
    _bc_namespace['activate'](_bc_namespace['Path'](_bc_root))


import argparse
import base64
import contextlib
import getpass
import hashlib
import importlib.util
import json
import math
import os
import pwd
import re
import secrets
import shutil
import signal
import stat
import subprocess
import sys
import tempfile
import time
import warnings
from pathlib import Path

NAMESPACE = "codex-agents-owner-v1"
SSH_KEYGEN = "/usr/bin/ssh-keygen"
DEFAULT_KEY = "~/.ssh/codex-agents-owner"
CLI_RELATIVE = Path(".codex/orchestration/cli.py")
ROUTING_RELATIVE = Path(".codex/orchestration/provider-routing.json")
QUESTIONS = {
    "claude": "Is extra usage (pay-as-you-go overage) turned off for this Claude account?",
    "codex_buy": "Is buying Codex credits turned off for this account?",
    "codex_spend": "Is spending any existing Codex credit balance turned off for this account?",
}
KEY_ADVICE = (
    "The owner key proves that a person approved the billing statement.\n"
    "The passphrase is what proves a person signed: without one, any program on this machine,\n"
    "including an AI agent, could sign. Keys without a passphrase are refused."
)

_TEMP_DIRS: set[Path] = set()
_CLEANUP_FAILURES: list[Path] = []

# This repository's own copy of the native package: the bytes an installed project's
# orchestration runtime must match before an owner tool runs it.
NATIVE_PACKAGE = Path(__file__).resolve().parents[1] / "packages" / "codex-agents" / "native-package"
RUNTIME_RELATIVE = Path(".codex") / "orchestration"
MANIFEST_RELATIVE = RUNTIME_RELATIVE / "install-manifest.json"
# Every Python an owner tool starts gets these: isolated mode (no environment variables,
# user site-packages or script directory on the path), no bytecode written, no
# site-packages, and no cached bytecode read from the project's __pycache__ folders (the
# cache prefix points below /dev/null, where no folder can exist).
PYTHON_FLAGS = ("-I", "-B", "-S", "-X", "pycache_prefix=/dev/null")
GETCONF = "/usr/bin/getconf"
SCRATCH_BASE: str | None = None  # tests only; the platform's private folder otherwise
ACCOUNT_HOME: str | None = None  # tests only; the system account database's home otherwise
MACOS_ADMIN_GROUP = 80
# This repository's own orchestrator package, fixed to this file's location (a test may point
# NATIVE_PACKAGE at a stand-in bundle; the code owner tools import never moves with it).
CLONE_ORCHESTRATION = (Path(__file__).resolve().parents[1] / "packages" / "codex-agents" / "native-package"
                       / ".codex" / "orchestration")
_PACKAGE_SPEC = importlib.util.spec_from_file_location(
    "cocolo_package_files", CLONE_ORCHESTRATION.parents[2] / "scripts" / "package_files.py")
package_files = importlib.util.module_from_spec(_PACKAGE_SPEC)
_PACKAGE_SPEC.loader.exec_module(package_files)


class AttestError(RuntimeError):
    """A step failed in a way the owner should read about; never carries identifiers."""


# --- terminal ---------------------------------------------------------------------------


def _is_terminal() -> bool:
    return sys.stdin.isatty() and sys.stdout.isatty()


# --- host-private scratch ---------------------------------------------------------------
# Working files (the public key being enrolled, the statement being signed, its signature)
# never go to /tmp or $TMPDIR: a sandboxed AI agent running as this same user can write
# there and could swap a file between two steps. They live in a fresh owner-only folder
# inside the per-user cache folder on macOS, or $XDG_RUNTIME_DIR elsewhere, which those
# sandboxes cannot write; a base under the home folder is refused, since a Codex session may
# be opened on a folder there. This mirrors host_paths.private_directory in the runtime.
# ./setup.sh keeps its logs, install plan and input snapshots here (owner_tool scratch).


def within(path: Path, root: Path) -> bool:
    return path == root or root in path.parents


def _darwin_directory(name: str) -> str | None:
    try:
        info = os.lstat(GETCONF)
        if not stat.S_ISREG(info.st_mode) or info.st_uid != 0:
            return None
        completed = subprocess.run([GETCONF, name], env={"PATH": os.defpath}, stdin=subprocess.DEVNULL,
                                   capture_output=True, text=True, timeout=5, check=False)
    except (OSError, subprocess.SubprocessError):
        return None
    value = completed.stdout.strip()
    return value if completed.returncode == 0 and os.path.isabs(value) else None


def temp_roots() -> set[Path]:
    """Every temporary folder a sandboxed session may write, resolved."""

    candidates = ["/tmp", "/var/tmp", tempfile.gettempdir(), os.environ.get("TMPDIR") or ""]
    if sys.platform == "darwin":
        candidates.append(_darwin_directory("DARWIN_USER_TEMP_DIR") or "")
    return {Path(os.path.realpath(item)) for item in candidates if os.path.isabs(item)}


NO_SCRATCH = (
    "no private working folder is available (macOS: your user cache folder; Linux: "
    "$XDG_RUNTIME_DIR, which a normal login session sets). Working files are never put in a "
    "temporary folder, where an AI agent could change them"
)


def scratch_base(project: Path | None = None) -> Path:
    """The existing host folder that holds private scratch, outside every sandbox's reach."""

    if SCRATCH_BASE is not None:
        value: str | None = SCRATCH_BASE
    elif sys.platform == "darwin":
        value = _darwin_directory("DARWIN_USER_CACHE_DIR")
    else:
        value = os.environ.get("XDG_RUNTIME_DIR")
    if not value or not os.path.isabs(value):
        raise AttestError(NO_SCRATCH)
    resolved = Path(os.path.realpath(value))
    untrusted = [*temp_roots(), *([Path(os.path.realpath(project))] if project else [])]
    home = Path(os.path.realpath(Path.home()))
    if any(within(resolved, root) or within(root, resolved) for root in untrusted) or within(resolved, home):
        raise AttestError(NO_SCRATCH)
    return Path(value)


def _component_problem(info: os.stat_result) -> bool:
    if info.st_uid not in (0, os.geteuid()):
        return True
    others = info.st_mode & stat.S_IWOTH
    group = info.st_mode & stat.S_IWGRP and not (
        sys.platform == "darwin" and info.st_gid == MACOS_ADMIN_GROUP)
    return bool(others or group) and not (
        stat.S_ISDIR(info.st_mode) and info.st_mode & stat.S_ISVTX and info.st_uid == 0)


def _open_verified_directory(path: Path) -> tuple[int, Path]:
    """Open an existing folder by descriptors, never following a symlink.

    Root-owned system links (such as /var on macOS) are resolved first; any other symlink
    refuses. Every component must belong to you or root and be writable by no one else.
    """

    full = Path(os.path.abspath(path))
    for _ in range(40):
        current = Path(full.anchor)
        for index, part in enumerate(full.parts[1:]):
            current = current / part
            try:
                info = os.lstat(current)
            except OSError as exc:
                raise AttestError(NO_SCRATCH) from exc
            if stat.S_ISLNK(info.st_mode):
                if info.st_uid != 0:
                    raise AttestError("the private working folder's path passes through a symbolic link")
                full = Path(os.path.realpath(current), *full.parts[index + 2:])
                break
        else:
            break
    else:
        raise AttestError("the private working folder's path has too many symbolic links")
    descriptor = os.open("/", os.O_RDONLY | os.O_DIRECTORY)
    try:
        for part in full.parts[1:]:
            child = os.open(part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=descriptor)
            os.close(descriptor)
            descriptor = child
            if _component_problem(os.fstat(descriptor)):
                raise AttestError("the private working folder's path can be changed by other users")
    except OSError as exc:
        os.close(descriptor)
        raise AttestError("the private working folder's path passes through a symbolic link") from exc
    except AttestError:
        os.close(descriptor)
        raise
    return descriptor, full


def _private_child(parent: int, name: str, *, create: bool) -> int:
    if create:
        try:
            os.mkdir(name, 0o700, dir_fd=parent)
        except FileExistsError:
            pass
    descriptor = os.open(name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=parent)
    info = os.fstat(descriptor)
    if info.st_uid != os.geteuid() or info.st_mode & 0o077:
        os.close(descriptor)
        raise AttestError("the private working folder is not yours alone")
    return descriptor


def make_scratch(prefix: str, project: Path | None = None) -> Path:
    """Create a fresh owner-only folder at <private base>/agent-orchestration-owner/<prefix><hex>."""

    if not re.fullmatch(r"[a-z]+-", prefix):
        raise AttestError("invalid working folder name")
    base_fd, canonical = _open_verified_directory(scratch_base(project))
    try:
        try:
            container_fd = _private_child(base_fd, SCRATCH_CONTAINER, create=True)
        except OSError as exc:
            raise AttestError(NO_SCRATCH) from exc
        try:
            for _ in range(64):
                name = f"{prefix}{secrets.token_hex(6)}"
                try:
                    os.mkdir(name, 0o700, dir_fd=container_fd)
                except FileExistsError:
                    continue
                os.close(_private_child(container_fd, name, create=False))
                path = canonical / SCRATCH_CONTAINER / name
                _TEMP_DIRS.add(path)
                return path
            raise AttestError("a private working folder could not be created")
        finally:
            os.close(container_fd)
    finally:
        os.close(base_fd)


def remove_scratch(path: Path) -> bool:
    shutil.rmtree(path, ignore_errors=True)
    if path.exists():
        if path not in _CLEANUP_FAILURES:
            _CLEANUP_FAILURES.append(path)
        print("Warning: a private working folder could not be removed; delete it yourself:", path,
              file=sys.stderr)
        return False
    _TEMP_DIRS.discard(path)
    return True


# --- the trusted interpreter and the project's runtime ----------------------------------


# The runtime's own rule for where a trusted program may be installed
# (host_paths.TRUSTED_INSTALL_ROOTS and install_location_problem), loaded by file from this
# repository's package so owner tools and the runtime decide alike. It imports only the
# standard library.
_HOST_PATHS_FILE = CLONE_ORCHESTRATION / "codex_agents" / "host_paths.py"
_HOST_PATHS_SPEC = importlib.util.spec_from_file_location("agent_orchestration_host_paths", _HOST_PATHS_FILE)
host_paths = importlib.util.module_from_spec(_HOST_PATHS_SPEC)
_HOST_PATHS_SPEC.loader.exec_module(host_paths)
UNTRUSTED_PYTHON_ADVICE = "Put a system Python, such as Homebrew's or python.org's, first on PATH"
# The owner tools' scratch container, by the runtime's name for it: the session guard refuses a
# Codex session that can write it.
SCRATCH_CONTAINER = host_paths.OWNER_SCRATCH_CONTAINER


def clone_module(name: str):
    """A module of this repository's own orchestrator package (``codex_agents.<name>``),
    imported only when needed, so owner tools decide exactly as the runtime does. Never the
    project's installed copy: a module loaded from anywhere else is refused."""

    root = str(CLONE_ORCHESTRATION)
    added = root not in sys.path
    if added:
        sys.path.insert(0, root)
    try:
        module = importlib.import_module(f"codex_agents.{name}")
    except Exception as exc:
        raise AttestError("this setup's own orchestrator package could not be loaded") from exc
    finally:
        if added:
            sys.path.remove(root)
    if not within(Path(os.path.realpath(module.__file__)), Path(os.path.realpath(root))):
        raise AttestError("this setup's own orchestrator package could not be loaded")
    return module


def python_location_problem(executable: Path, project: Path | None = None) -> str | None:
    """Why an interpreter's real file may not run owner code, or None; decided without running it.

    Refused: a temporary folder or the project (an AI agent can write both); a virtual
    environment's copy (its pyvenv.cfg can point it at other code); macOS's /usr/bin xcrun
    shim (it reads a lookup cache under $TMPDIR); and anything outside the runtime's trusted
    installation folders (host_paths.install_location_problem: system folders, Homebrew,
    python.org, Xcode, Nix, or a hidden top-level folder of the account's home folder). A
    sibling install such as /srv/work/tools, which a session opened on /srv/work could
    change, is refused. ./setup.sh applies the same rules in bash before it starts any Python.
    """

    if not executable.is_absolute() or Path(os.path.realpath(executable)) != executable:
        return "its real location cannot be determined"
    if any(within(executable, root) for root in temp_roots()):
        return "it is in a temporary folder, where an AI agent could change it"
    if project is not None and within(executable, Path(os.path.realpath(project))):
        return "it is inside the project, where an AI agent could change it"
    if any((folder / "pyvenv.cfg").exists() for folder in (executable.parent, executable.parent.parent)):
        return "it belongs to a virtual environment, whose settings an AI agent could change"
    if sys.platform == "darwin" and executable.parent == Path("/usr/bin"):
        return "it is macOS's /usr/bin/python3, a shim that reads a cache an AI agent can write"
    return host_paths.install_location_problem(executable)


def trusted_python(project: Path | None = None) -> str:
    """The interpreter every child Python runs on: this one, as its real file."""

    executable = Path(os.path.realpath(sys.executable)) if sys.executable else None
    if executable is None or not executable.is_absolute() or not executable.is_file():
        raise AttestError("this Python's own program file cannot be found")
    problem = python_location_problem(executable, project)
    if problem is not None:
        raise AttestError(f"this Python cannot be trusted: {problem}. {UNTRUSTED_PYTHON_ADVICE}")
    return str(executable)


def clone_cli() -> Path:
    """The orchestrator code owner commands run: this repository's own package, never the
    project's installed copy, which a Codex session opened on a parent folder could change."""

    return NATIVE_PACKAGE / RUNTIME_RELATIVE / "cli.py"


def cli_command(project: Path, args: list[str]) -> list[str]:
    """The isolated command line that runs this repository's CLI for the project.

    The project is named only by ``--project-root`` in `args`; nothing from the project's
    ``.codex/orchestration`` is executed.
    """

    return [trusted_python(project), *PYTHON_FLAGS, str(clone_cli()), *args]


# The project's own configuration files the installer and setup write beside the runtime
# (runtime_files.PROJECT_FILES; a test keeps them equal).
PROJECT_FILES = ("install-manifest.json", "install-pending.json", "local-install.json", "operational-checks.json",
                 "project-agent-routing.json", "provider-routing.json")


def _runtime_bundle() -> dict[str, bytes]:
    """This repository's copy of every package file under .codex/orchestration."""

    try:
        files = {relative: path.read_bytes()
                 for relative, path in package_files.bundle_files(NATIVE_PACKAGE).items()
                 if relative.startswith(RUNTIME_RELATIVE.as_posix() + "/")}
    except package_files.BundleError as exc:
        raise AttestError(str(exc)) from exc
    if not files:
        raise AttestError("this setup's own package copy is missing")
    return files


def _read_below(root_fd: int, relative: str, limit: int = 8 * 1024 * 1024) -> bytes | None:
    """Read a regular file under root_fd without following any symlink; None if absent."""

    parts = relative.split("/")
    descriptor = os.dup(root_fd)
    try:
        for part in parts[:-1]:
            child = os.open(part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=descriptor)
            os.close(descriptor)
            descriptor = child
        info = os.stat(parts[-1], dir_fd=descriptor, follow_symlinks=False)
        if not stat.S_ISREG(info.st_mode):
            return b""  # never equal to a real file's bytes; a symlink or other type refuses
        handle = os.open(parts[-1], os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=descriptor)
        try:
            if not stat.S_ISREG(os.fstat(handle).st_mode):
                return b""  # Swapped after the check (review 040-s5-wizard-4 a): refused like any non-file.
            chunks, size = [], 0
            while size <= limit:
                chunk = os.read(handle, 65536)
                if not chunk:
                    break
                chunks.append(chunk)
                size += len(chunk)
            return b"".join(chunks)
        finally:
            os.close(handle)
    except FileNotFoundError:
        return None
    finally:
        os.close(descriptor)


CORE_SOCKET = "core.sock"


def _is_cores_socket(info: os.stat_result) -> bool:
    """A socket (never a file, link or other type) owned by this user and closed to every other account."""

    return stat.S_ISSOCK(info.st_mode) and info.st_uid == os.geteuid() and not info.st_mode & 0o077


def _unexpected_entry(root_fd: int, folder: str, allowed: set[str]) -> bool:
    """Whether `folder` under root_fd holds anything but `allowed` files and their folders.

    Any symlink (with or without an extension, to a file or a folder), any folder that
    holds no allowed file (a package, __pycache__) and any other file counts. Finder's
    .DS_Store, a regular file nothing imports, is ignored; so is the core service's own
    `core.sock` when it is a socket this user owns that no other account can open.
    """

    folders = {"/".join(item.split("/")[:index]) for item in allowed for index in range(1, item.count("/") + 1)}
    pending = [""]
    while pending:
        here = pending.pop()
        fd = os.open(f"{folder}/{here}" if here else folder,
                     os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=root_fd)
        try:
            for name in os.listdir(fd):
                relative = f"{here}/{name}" if here else name
                info = os.stat(name, dir_fd=fd, follow_symlinks=False)
                if stat.S_ISLNK(info.st_mode):
                    return True
                if stat.S_ISDIR(info.st_mode):
                    if relative not in folders:
                        return True
                    pending.append(relative)
                elif relative in allowed:
                    continue
                elif name == ".DS_Store" and stat.S_ISREG(info.st_mode):
                    continue
                elif not here and name == CORE_SOCKET and _is_cores_socket(info):
                    continue  # the project's own running core service (ONE-13a): exactly this socket, nothing else
                else:
                    return True
        finally:
            os.close(fd)
    return False


RUNTIME_ADVICE = (
    "so setup stops here. Update the install from this setup (./setup.sh, then Update the "
    "install), or restore the project's files with git"
)


def check_project_runtime(project: Path) -> None:
    """Refuse unless the project's installed orchestrator is exactly this repository's copy.

    Owner commands run this repository's own CLI, never the project's, so this is a
    precondition, not what makes them safe: the installed version must equal this setup's,
    every package file under .codex/orchestration must have identical bytes, and that folder
    may hold nothing else but the project's own configuration (no extra module, package,
    bytecode or symlink of any name), as the protected copy the Codex rule runs requires.
    """

    expected_version = (NATIVE_PACKAGE / "VERSION").read_text(encoding="ascii").strip()
    bundle = _runtime_bundle()
    lead = "the orchestrator installed in this project is not an exact copy of this setup's version"
    try:
        root_fd = os.open(os.path.realpath(project), os.O_RDONLY | os.O_DIRECTORY)
    except OSError as exc:
        raise AttestError(f"{lead}: the project folder cannot be opened, {RUNTIME_ADVICE}") from exc
    try:
        raw = _read_below(root_fd, MANIFEST_RELATIVE.as_posix(), limit=1024 * 1024)
        try:
            manifest = json.loads(raw) if raw else None
        except (UnicodeDecodeError, ValueError):
            manifest = None
        installed = manifest.get("version") if isinstance(manifest, dict) else None
        if not isinstance(installed, str):
            raise AttestError(f"{lead}: its install record is missing or unreadable, {RUNTIME_ADVICE}")
        if installed != expected_version:
            shown = re.sub(r"[^0-9A-Za-z.+-]", "", installed)[:20] or "unknown"
            raise AttestError(f"{lead}: version {shown} is installed and this setup is version "
                              f"{expected_version}, {RUNTIME_ADVICE}")
        for relative, expected in bundle.items():
            current = _read_below(root_fd, relative)
            if current is None or hashlib.sha256(current).digest() != hashlib.sha256(expected).digest():
                raise AttestError(f"{lead}: {relative} differs from this setup's copy, {RUNTIME_ADVICE}")
        prefix = RUNTIME_RELATIVE.as_posix() + "/"
        allowed = {relative.removeprefix(prefix) for relative in bundle} | set(PROJECT_FILES)
        allowed.update(clone_module('host_commands').installed_bytecode_files(project))
        if _unexpected_entry(root_fd, RUNTIME_RELATIVE.as_posix(), allowed):
            raise AttestError(f"{lead}: {RUNTIME_RELATIVE.as_posix()} holds a file, folder or link the "
                              f"package does not install (such as bytecode or an extra module), "
                              f"{RUNTIME_ADVICE}")
    except OSError as exc:
        raise AttestError(f"{lead}: its files cannot be read safely, {RUNTIME_ADVICE}") from exc
    finally:
        os.close(root_fd)


def copy_input(source: Path, destination: Path, limit: int = 1024 * 1024) -> None:
    """Snapshot an owner-chosen input file into the private working folder.

    The source must be a regular file of at most `limit` bytes (it is opened non-blocking,
    so a FIFO never hangs), and the destination a new owner-only file.
    """

    try:
        handle = os.open(source, os.O_RDONLY | os.O_NONBLOCK)
    except OSError as exc:
        raise AttestError("that file cannot be opened") from exc
    try:
        if not stat.S_ISREG(os.fstat(handle).st_mode):
            raise AttestError("that is not a regular file")
        data = b""
        while len(data) <= limit:
            chunk = os.read(handle, 65536)
            if not chunk:
                break
            data += chunk
        if len(data) > limit:
            raise AttestError("that file is too large")
    finally:
        os.close(handle)
    try:
        out = os.open(destination, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    except OSError as exc:
        raise AttestError("the private copy could not be created") from exc
    try:
        view = memoryview(data)
        while view:  # os.write may write fewer bytes than it was given (review 040-s5-wizard-2 c)
            written = os.write(out, view)
            if written <= 0:
                raise AttestError("the private copy could not be written")
            view = view[written:]
    except BaseException:
        os.close(out)
        out = -1
        Path(destination).unlink(missing_ok=True)
        raise
    finally:
        if out >= 0:
            os.close(out)


# --- provider sign-in checks ------------------------------------------------------------
# ./setup.sh's sign-in checks run each client the way the runtime does: found only on the
# runtime's trusted search path (providers.trusted_search_path), never the inherited PATH,
# where an earlier folder a Codex session can write could hold a planted program; its real
# file checked by the runtime's own rules (providers.resolve_client: no symlink, no component
# another user can change, outside temporary folders and the project, in a trusted
# installation folder) before it ever runs; and started with the runtime's minimal client
# environment (providers.client_environment), a private TMPDIR and working folder, a deadline
# and a size cap. Only the fixed read-only status command runs.
CLIENT_COMMANDS = {"codex": ("login", "status"), "claude": ("auth", "status", "--json")}
CLIENT_TIMEOUT_SECONDS = 15
CLIENT_OUTPUT_LIMIT = 262_144
# client-status exit codes: 0 the client said yes, then one per outcome ./setup.sh explains.
CLIENT_SIGNED_OUT, CLIENT_MISSING, CLIENT_UNTRUSTED, CLIENT_FAILED = 10, 11, 12, 13


def client_status(name: str, project: Path | None = None) -> tuple[int, bytes]:
    """Run one provider client's status command safely; return an exit code and its output."""

    providers = clone_module("providers")
    if shutil.which(name, path=providers.trusted_search_path()) is None:
        return CLIENT_MISSING, b""
    untrusted = [Path(os.path.realpath(project))] if project is not None else []
    try:
        executable, _digest = providers.resolve_client(name, untrusted=untrusted)
    except (providers.ContractError, OSError):
        return CLIENT_UNTRUSTED, b""
    scratch = make_scratch("client-")
    try:
        # Termination signals wait while the client starts, so it is never running unprotected: from
        # the first step after Popen, any exit stops its group (review 040-s5-wizard-3 a).
        held = {signal.SIGINT, signal.SIGTERM, signal.SIGHUP}
        previous = signal.pthread_sigmask(signal.SIG_BLOCK, held)
        try:
            process = subprocess.Popen(
                [executable, *CLIENT_COMMANDS[name]], cwd=scratch,
                env=providers.client_environment(os.environ, scratch),
                stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                start_new_session=True,
                # The client starts with the mask this check had, never with its signals held
                # (review 040-s5-wizard-5 a); attest starts no thread, so a preexec function is safe.
                preexec_fn=lambda: signal.pthread_sigmask(signal.SIG_SETMASK, previous))
        except OSError:
            signal.pthread_sigmask(signal.SIG_SETMASK, previous)
            return CLIENT_FAILED, b""
        try:
            signal.pthread_sigmask(signal.SIG_SETMASK, previous)
            # Read as it arrives, never more than the cap: a client that keeps writing is stopped
            # (its whole process group) the moment it passes the cap or the deadline.
            deadline = time.monotonic() + CLIENT_TIMEOUT_SECONDS
            output = providers.read_bounded(process.stdout, limit=CLIENT_OUTPUT_LIMIT, deadline=deadline)
            process.wait(timeout=max(deadline - time.monotonic(), 0.1))
        except (providers.BoundedReadError, subprocess.TimeoutExpired, OSError):
            providers.stop_process_group(process)
            return CLIENT_FAILED, b""
        except BaseException:
            # Stopped from outside (a signal turned into SystemExit): the client runs in a session of
            # its own, so its group is stopped here too (review 040-s5-wizard-2 a).
            providers.stop_process_group(process)
            raise
        finally:
            process.stdout.close()
    finally:
        remove_scratch(scratch)
    return (0 if process.returncode == 0 else CLIENT_SIGNED_OUT), output


LEGACY_READ_LIMIT = 65_536


def _read_small(path: Path) -> bytes | None:
    """A small regular file through a no-follow descriptor; None when absent or unusable."""

    try:
        descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except OSError:
        return None
    try:
        if not stat.S_ISREG(os.fstat(descriptor).st_mode):
            return None
        content = os.read(descriptor, LEGACY_READ_LIMIT + 1)
    except OSError:
        return None
    finally:
        os.close(descriptor)
    return content if len(content) <= LEGACY_READ_LIMIT else None


def _check_display_parameters(contracts, key_type: str, encoded: str) -> None:
    """Additional public-parameter checks, solely for the legacy display.

    The shared encoding checker establishes field counts and canonical integers;
    it does not establish curve membership or sensible RSA public parameters.
    This is not verification, proof of possession or an owner-authority check.
    """

    parts = contracts._ssh_key_parts(base64.b64decode(encoded, validate=True))
    if key_type in {"ecdsa-sha2-nistp256", "sk-ecdsa-sha2-nistp256@openssh.com"}:
        point = parts[2]
        x = int.from_bytes(point[1:33], "big")
        y = int.from_bytes(point[33:], "big")
        p = 0xffffffff00000001000000000000000000000000ffffffffffffffffffffffff
        b = 0x5ac635d8aa3a93e7b3ebbd55769886bc651d06b0cc53b0f63bce3c3e27d2604b
        # P-256 has cofactor one: a finite point on this curve is in its subgroup.
        if not (0 < x < p and 0 < y < p and (y * y - (x * x * x - 3 * x + b)) % p == 0):
            raise ValueError("invalid display curve point")
    elif key_type == "ssh-rsa":
        exponent, modulus = (int.from_bytes(part, "big") for part in parts[1:])
        if (modulus.bit_length() < 1024 or modulus % 2 != 1
                or not 3 <= exponent < modulus or exponent % 2 != 1
                or math.gcd(exponent, modulus) != 1 or math.isqrt(modulus) ** 2 == modulus):
            raise ValueError("invalid display RSA parameters")


def _shown_key(raw: bytes, *, signer: bool = False) -> tuple[tuple[str, str] | None, str | None]:
    """One checked public record's exact tuple and display, or unknown; never spawn."""

    try:
        contracts = clone_module("owner_key_contracts")
        if signer:
            value, fingerprint = contracts.owner_public_key_from_line(raw)
        else:
            text = raw.decode("utf-8")
            # Only one optional final line ending; never join fields across lines.
            if text.endswith("\r\n"):
                text = text[:-2]
            elif text.endswith("\n"):
                text = text[:-1]
            if any(not char.isprintable() and char != "\t" for char in text):
                return None, None
            fields = re.fullmatch(r"[ \t]*([^ \t]+)[ \t]+([^ \t]+)(?:[ \t]+.*)?", text)
            if fields is None:
                return None, None
            # An optional single-line public comment is never displayed.
            value, fingerprint = contracts.checked_public_key(f"{fields[1]} {fields[2]}")
        key_type, encoded = value.split(" ")
        _check_display_parameters(contracts, key_type, encoded)
        return (key_type, encoded), f"{key_type} {fingerprint}"
    except (AttestError, ValueError, IndexError, OverflowError):
        return None, None


def legacy_state_report() -> dict:
    """What the wizard shows before the one-time move of the pre-0.8.10 macOS state.

    The old folder sits where a Codex session opened on ~/Library could have created it, so
    the owner sees when it was created, the owner key its signer file names and whether that
    is the key in ~/.ssh/codex-agents-owner.pub, and approves the move by the signer file's
    SHA-256 (learning-register --move-legacy-state), which the runtime checks again on its
    fresh copy. Only fixed text, a date, key types and fingerprints are printed.
    """

    legacy = host_paths.legacy_state_root()
    try:
        default = host_paths.default_state_root()
    except host_paths.HostPathError as exc:
        raise AttestError(str(exc)) from None
    if legacy is None or not os.path.lexists(legacy) or os.path.lexists(default):
        return {"present": False}
    try:
        info = os.lstat(legacy)
    except OSError:
        return {"present": True, "usable": False}
    created = getattr(info, "st_birthtime", None) or info.st_ctime
    signers = _read_small(legacy / "owner-allowed-signers")
    signer_key, signer_shown = (None, None)
    if signers is not None:
        signer_key, signer_shown = _shown_key(signers, signer=True)
    current = _read_small(ssh_folder() / "codex-agents-owner.pub")
    current_key, current_shown = (None, None)
    if current is not None:
        current_key, current_shown = _shown_key(current)
    usable = stat.S_ISDIR(info.st_mode) and (signers is not None or not os.path.lexists(
        legacy / "owner-allowed-signers"))
    return {
        "present": True,
        "usable": usable,
        "created": time.strftime("%Y-%m-%d %H:%M", time.localtime(created)),
        "signers_sha256": hashlib.sha256(signers).hexdigest() if signers is not None else "none",
        "signer_key": signer_shown,
        "current_key": current_shown,
        "match": (signer_key == current_key) if signer_key and current_key else None,
    }


def owner_tool(argv: list[str]) -> int:
    """Non-interactive owner checks that ./setup.sh runs; prints only fixed text or a path.

    ``scratch PREFIX`` creates a private working folder and prints it; ``check-runtime
    PROJECT`` exits 0 only when the project's installed orchestrator is this repository's
    copy; ``copy-input SOURCE DESTINATION`` snapshots an owner-chosen input file;
    ``client-status codex|claude [PROJECT]`` runs that client's sign-in status command as the
    runtime would (client_status) and exits with its code, printing Claude's JSON for the
    wizard to parse and nothing for Codex; ``legacy-state`` prints legacy_state_report as JSON;
    ``owner-key`` prints the state's owner key report as JSON; ``projects-file`` prints
    where setup keeps its list of the projects it set up.
    """

    try:
        if len(argv) == 2 and argv[0] == "scratch":
            print(make_scratch(argv[1]))
            return 0
        if len(argv) == 2 and argv[0] == "check-runtime":
            check_project_runtime(Path(argv[1]))
            return 0
        if len(argv) == 3 and argv[0] == "copy-input":
            copy_input(Path(argv[1]), Path(argv[2]))
            return 0
        if argv == ["projects-file"]:
            # Where setup remembers the projects it set up: the installer's own folder in the
            # records, only when that is a real folder of yours that only you can open.
            folder = default_state_root() / "installer"
            info = folder.lstat()
            if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077:
                raise AttestError("the installer folder is not private")
            print(folder / "setup-projects")
            return 0
        if argv == ["legacy-state"]:
            print(json.dumps(legacy_state_report(), sort_keys=True))
            return 0
        if argv == ["owner-key"]:
            store = clone_module("learning_store")
            try:
                state = store.LearningState(default_state_root(), create=False)
                print(json.dumps(state.owner_key_report(), sort_keys=True))
            except (store.StateError, OSError) as exc:
                raise AttestError("the owner key record could not be read") from exc
            return 0
        if argv == ["client-ranges"]:
            print(json.dumps(clone_module("client_check").client_ranges(), sort_keys=True))
            return 0
        if len(argv) in (2, 3) and argv[0] == "client-status" and argv[1] in CLIENT_COMMANDS:
            previous = _install_handlers()  # SIGTERM or SIGHUP unwinds, stopping the client's group.
            try:
                code, output = client_status(argv[1], Path(argv[2]) if len(argv) == 3 else None)
            finally:
                _restore_handlers(previous)
            if argv[1] == "claude":
                sys.stdout.buffer.write(output)
                sys.stdout.flush()
            return code
    except (AttestError, OSError) as exc:
        print(exc if isinstance(exc, AttestError) else "the records folder could not be read", file=sys.stderr)
        return 1
    print("unknown owner tool", file=sys.stderr)
    return 2


# --- signals ----------------------------------------------------------------------------


def _on_signal(signum: int, _frame: object) -> None:
    for path in list(_TEMP_DIRS):
        remove_scratch(path)
    sys.exit(128 + signum)


def _install_handlers() -> dict[int, object]:
    previous: dict[int, object] = {}
    for name in ("SIGTERM", "SIGHUP"):
        number = getattr(signal, name, None)
        if number is not None:
            previous[number] = signal.signal(number, _on_signal)
    return previous


def _restore_handlers(previous: dict[int, object]) -> None:
    for number, handler in previous.items():
        signal.signal(number, handler)


# --- trusted ssh-keygen -----------------------------------------------------------------


def check_ssh_keygen() -> None:
    """Apply the CLI verifier's checks: root-owned, not group/world-writable, safe parents."""

    path = Path(SSH_KEYGEN)
    try:
        info = path.lstat()
        ok = (
            not path.is_symlink()
            and stat.S_ISREG(info.st_mode)
            and info.st_uid == 0
            and not info.st_mode & (stat.S_IWGRP | stat.S_IWOTH)
        )
        for parent in (path.parent, path.parent.parent):
            parent_info = parent.lstat()
            ok = ok and (
                not parent.is_symlink()
                and stat.S_ISDIR(parent_info.st_mode)
                and parent_info.st_uid == 0
                and not parent_info.st_mode & (stat.S_IWGRP | stat.S_IWOTH)
            )
    except OSError:
        ok = False
    if not ok:
        raise AttestError("the system ssh-keygen is missing or not root-owned and protected")


def _env() -> dict[str, str]:
    """Environment without ssh-agent or a passphrase helper program.

    A key loaded in an agent cannot sign silently, and SSH_ASKPASS cannot hand the passphrase
    prompt to another program: ssh-keygen asks on the terminal only.
    """

    env = {k: v for k, v in os.environ.items() if k not in ("SSH_AUTH_SOCK", "SSH_ASKPASS")}
    env["SSH_ASKPASS_REQUIRE"] = "never"
    return env


def ssh(args: list[str], **kwargs) -> subprocess.CompletedProcess:
    return subprocess.run([SSH_KEYGEN, *args], env=_env(), **kwargs)


# --- helpers ----------------------------------------------------------------------------


def default_state_root() -> Path:
    """The folder that holds your orchestrator records (the learning state) now, decided by
    this repository's own package, never a path of its own: host_paths.owner_state_root.

    That is the pre-0.8.10 macOS folder while it is the only one (the collector step's
    learning-register moves it once), else the default ($XDG_STATE_HOME/codex-agents or the
    account's ~/.local/state/codex-agents). The install step runs before the collector step,
    so the installer's ownership record never creates the new folder beside the old one,
    which would make the move refuse.
    """

    try:
        return Path(host_paths.owner_state_root())
    except host_paths.HostPathError as exc:
        # A plain message (a bad XDG_STATE_HOME, an unsafe ~/.local); it never names a path.
        raise AttestError(str(exc)) from None
    except Exception as exc:
        raise AttestError("the learning state folder cannot be found") from exc


def account_home() -> Path:
    """This account's home folder from the system account database, never from HOME."""

    home = ACCOUNT_HOME if ACCOUNT_HOME is not None else pwd.getpwuid(os.getuid()).pw_dir
    if not os.path.isabs(home):
        raise AttestError("your home folder cannot be found in the account database")
    return Path(os.path.normpath(home))


def _expand(text: str) -> Path:
    return account_home() / text[2:] if text.startswith("~/") else Path(text)


def ask_yes_no(prompt: str) -> bool:
    """Plain yes/no question; anything but an explicit yes is No."""

    return input(f"{prompt} [y/N] ").strip().lower() in {"y", "yes"}


def _pipe_with(data: bytes) -> int:
    """A pipe's read end that yields exactly `data`: a file a child reads as /dev/fd/N, with
    nothing written to disk."""

    if len(data) > 16_384:  # well inside every pipe buffer, so the write never blocks
        raise AttestError("the data is too large to hand over in memory")
    read_end, write_end = os.pipe()
    try:
        os.write(write_end, data)
    finally:
        os.close(write_end)
    return read_end


# ONE-3/ONE-4: set by the setup engine for the length of an in-process hand-off. CLI_RUNNER(args, stdin_text) runs this
# repository's CLI inside the engine's own process and returns (status, stdout bytes, stderr bytes); None = a process.
CLI_RUNNER = None
# ONE-9b: set by the engine with the running scope's end-to-end deadline; DEADLINE_CHECK() is true once it has passed.
DEADLINE_CHECK = None


def run_cli(target: Path, args: list[str], state_root: Path | None, *, stdin: str | None = None,
            files: dict[str, bytes] | None = None) -> dict:
    """Run this repository's CLI for the project, isolated.

    `files` maps an option to bytes handed over through a pipe (``--option /dev/fd/N``), so
    nothing the owner approved sits in a file another program could swap.
    """

    command = cli_command(target, args)
    if DEADLINE_CHECK is not None and DEADLINE_CHECK():  # ONE-9b: no further CLI call starts after the deadline
        raise AttestError("the time limit for this step passed before " + args[0] + " started; nothing was changed by it")
    descriptors: list[int] = []
    try:
        for option, data in (files or {}).items():
            descriptor = _pipe_with(data)
            descriptors.append(descriptor)
            command += [option, f"/dev/fd/{descriptor}"]
        if state_root is not None:
            command += ["--state-root", str(state_root)]
        if CLI_RUNNER is not None:  # the trust checks of cli_command ran above; the CLI runs in this process
            status, out, err = CLI_RUNNER(command[1 + len(PYTHON_FLAGS) + 1:], stdin if stdin is not None else "")
            result = subprocess.CompletedProcess(command, status, out.decode("utf-8", "replace"),
                                                 err.decode("utf-8", "replace"))
        else:
            result = subprocess.run(command, capture_output=True, text=True, pass_fds=tuple(descriptors),
                                    input=stdin if stdin is not None else "")
    finally:
        for descriptor in descriptors:
            os.close(descriptor)
    try:
        report = json.loads(result.stdout)
    except (json.JSONDecodeError, TypeError):
        report = None
    if result.returncode != 0 or not isinstance(report, dict) or report.get("ready") is not True:
        reason = report.get("error") if isinstance(report, dict) else None
        code = report.get("reason_code") if isinstance(report, dict) else None
        code = code if isinstance(code, str) and REASON_CODE.fullmatch(code) else None
        message = f"the orchestration CLI refused {args[0]}: {reason or 'no usable output'}"
        if code:
            message += f" (reason: {code})"
        raise AttestError(message + "\n" + REASON_HELP.get(code, REASON_HELP[None]))
    return report


# Reason codes are fixed identifiers, so one that matches this is safe to show.
REASON_CODE = re.compile(r"[a-z][a-z0-9_]{0,63}")
REASON_HELP = {
    None: "Run ./setup.sh again. If it happens again, choose Configure, then Update the install and walk "
          "through every step, and keep the reason shown above for a report.",
    "account_invalid_response": "The orchestrator's account service did not accept this request. Run "
                                "./setup.sh again; if it repeats, update the install from ./setup.sh.",
    "account_unavailable": "The orchestrator's account service is not running. Run ./setup.sh again; it "
                           "starts the service.",
    "observation_unavailable": "The orchestrator could not reach the provider's client. Check that the "
                               "client is installed and signed in, then run ./setup.sh again.",
    "probe_busy": "Every run slot of this Claude account is in use, or another probe is running. Try again "
                  "when a run has finished; see probe_busy in docs/troubleshooting.md.",
    "admission_capture_limit": "The provider history admission reads did not fit in one check. Try again "
                               "later; if it repeats, see admission_capture_limit in "
                               "docs/troubleshooting.md.",
    "admission_capture_work_limit": "The provider history admission reads took too long to check. Try "
                                    "again later; if it repeats, see docs/troubleshooting.md.",
    "billing_attestation_missing": "No billing statement is recorded for this provider yet. Choose Re-run "
                                   "the billing attestation only in ./setup.sh.",
}


ROUTING_READ_LIMIT = 1024 * 1024  # A routing file is read whole up to this; a larger one is refused.


def enabled_providers(target: Path) -> list[str]:
    """The providers the project's routing enables: only Codex without a routing file. The file is read
    without following a symlink anywhere on the way (_read_below), only as a regular file and whole up
    to ROUTING_READ_LIMIT; anything else is refused (reviews 040-s5-wizard-2 c, 040-s5-wizard-3 a)."""
    try:
        root = os.open(os.path.realpath(target), os.O_RDONLY | os.O_DIRECTORY)
    except OSError as exc:
        raise AttestError("provider-routing.json is unreadable") from exc
    try:
        data = _read_below(root, ROUTING_RELATIVE.as_posix(), limit=ROUTING_READ_LIMIT)
    except OSError as exc:
        raise AttestError("provider-routing.json is unreadable") from exc
    finally:
        os.close(root)
    if data is None:
        return ["codex"]
    if data == b"":
        raise AttestError("provider-routing.json is unreadable")
    if len(data) > ROUTING_READ_LIMIT:
        raise AttestError("provider-routing.json is larger than 1 MiB")
    try:
        providers = json.loads(data)["providers"]
        return [name for name in ("codex", "claude") if providers.get(name, {}).get("enabled") is True]
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
        raise AttestError("provider-routing.json is unreadable") from exc


# --- key path safety --------------------------------------------------------------------


def _lstat(path: Path) -> os.stat_result:
    return os.lstat(path)


def check_path_safe(path: Path) -> None:
    """Refuse unsafe components, whoever owns them.

    Every existing component must be owned by you or root. A directory writable by group or
    others is refused unless it has the sticky bit, since another user could rename and
    replace it. A symlink must be root-owned (a system link such as ``/var``) and is followed:
    its resolved target must pass the same rules before the walk continues.
    """

    if not path.is_absolute():
        raise AttestError("key paths must be absolute")
    current = Path(path.anchor)
    for part in path.parts[1:]:
        current = current / part
        try:
            info = _lstat(current)
        except FileNotFoundError:
            return
        except OSError as exc:
            raise AttestError("a key path component could not be checked") from exc
        if info.st_uid not in (0, os.getuid()):
            raise AttestError("a key path component is owned by another user")
        if stat.S_ISLNK(info.st_mode):
            if info.st_uid != 0:
                raise AttestError("key paths may not pass through symbolic links")
            resolved = Path(os.path.realpath(current))
            if resolved != current:
                check_path_safe(resolved)
            current = resolved
        elif (
            stat.S_ISDIR(info.st_mode)
            and info.st_mode & (stat.S_IWGRP | stat.S_IWOTH)
            and not info.st_mode & stat.S_ISVTX
        ):
            raise AttestError("a key path directory is writable by other users")


KEY_HAS_LINK = (
    "This key file has another link elsewhere; make a fresh copy in ~/.ssh (cp, not mv) and remove "
    "the old one"
)
OUTSIDE_SSH = (
    "the owner key must be a file in your own ~/.ssh folder (such as ~/.ssh/codex-agents-owner). "
    "A key anywhere else could be swapped by another program between the checks and the "
    "signing, so it is not used"
)


def ssh_folder() -> Path:
    """The account's own ~/.ssh, under the home folder the system account database names."""

    return account_home() / ".ssh"


def check_key_location(key: Path, *, exists: bool = True) -> None:
    """Refuse an owner private key outside the account's canonical ~/.ssh; run at every use.

    Enrolment, signing and the passphrase change take a private key only from ~/.ssh (or a
    folder in it), a folder no agent sandbox can write, so the file checked is the file
    ssh-keygen opens. No component of the path, from / to the key, may be a symbolic link;
    ~/.ssh and everything below it must be yours and writable by no one else, and the key file
    may have no other hard link (KEY_HAS_LINK); the folders
    above it must belong to you or root and be writable by no one else (a root-owned sticky
    folder excepted). With `exists` false (a key about to be created) the key and ~/.ssh may
    be missing; the home folder may not. A refusal never names the path: a mistyped
    passphrase can look like one.
    """

    folder = ssh_folder()
    if not key.is_absolute() or ".." in key.parts or key == folder or not within(key, folder):
        raise AttestError(OUTSIDE_SSH)
    uid = os.getuid()
    current = Path(key.anchor)
    for part in key.parts[1:]:
        current = current / part
        try:
            info = _lstat(current)
        except FileNotFoundError:
            if not exists and within(current, folder):
                return
            raise AttestError("that private key file does not exist") from None
        except OSError as exc:
            raise AttestError("a key path component could not be checked") from exc
        if stat.S_ISLNK(info.st_mode):
            raise AttestError("the owner key's path may not pass through symbolic links, so it is not used")
        if current == key and not stat.S_ISDIR(info.st_mode) and info.st_nlink != 1:
            # A hard link elsewhere (a folder an agent can write, kept when the key was moved
            # into ~/.ssh) would let that agent rewrite this same file after the checks.
            raise AttestError(KEY_HAS_LINK)
        writable = info.st_mode & (stat.S_IWGRP | stat.S_IWOTH)
        if within(current, folder):
            if info.st_uid != uid:
                raise AttestError("your ~/.ssh folder and the owner key must be owned by you")
            if writable:
                raise AttestError("your ~/.ssh folder or the owner key is writable by other users")
        elif info.st_uid not in (0, uid):
            raise AttestError("a folder above your ~/.ssh is owned by another user")
        elif writable and not (stat.S_ISDIR(info.st_mode) and info.st_mode & stat.S_ISVTX and info.st_uid == 0):
            raise AttestError("a folder above your ~/.ssh is writable by other users")


def _split_public(text: str) -> tuple[str, str]:
    fields = text.split()
    if len(fields) < 2:
        raise AttestError("ssh-keygen returned no public key")
    return fields[0], fields[1]  # the comment is dropped here


def fingerprint(key_type: str, blob: str) -> str:
    # The public key goes to ssh-keygen on stdin; only type and blob, never the comment.
    result = ssh(["-l", "-f", "-"], input=f"{key_type} {blob}\n", capture_output=True, text=True)
    fields = result.stdout.split()
    if result.returncode != 0 or len(fields) < 2 or not fields[1].startswith("SHA256:"):
        raise AttestError("ssh-keygen could not read that public key")
    return fields[1]


def shown(key: Path) -> str:
    """The key as the owner knows it: ~/... inside the home folder, with any character that
    could drive the terminal replaced (a file name in ~/.ssh is not ours to trust)."""

    try:
        text = "~/" + str(key.relative_to(account_home()))
    except ValueError:
        text = str(key)
    return re.sub(r"[^\x20-\x7e]", "?", text)


def _read_public_file(path: Path) -> str:
    """A .pub file's text, read once without following a link or blocking, at most 16 KiB."""

    descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    try:
        if not stat.S_ISREG(os.fstat(descriptor).st_mode):
            raise OSError("not a regular file")
        data = os.read(descriptor, 16_385)
    finally:
        os.close(descriptor)
    if len(data) > 16_384:
        raise OSError("too large for a public key")
    return data.decode("utf-8")


def describe_key(key_type: str, blob: str) -> str:
    return f"{key_type} {fingerprint(key_type, blob)}"


MAX_KEY_BYTES = 65_536


def _read_key_once(key: Path) -> bytes:
    """The key file's bytes, read once through one no-follow descriptor, which must be a
    regular file of yours, mode 0600 or stricter, with no other hard link."""

    try:
        info = key.lstat()
    except OSError as exc:
        raise AttestError("that private key file does not exist") from exc
    if not stat.S_ISREG(info.st_mode):
        raise AttestError("that path is not a regular file")
    try:
        descriptor = os.open(key, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except OSError as exc:
        raise AttestError("that private key file could not be read") from exc
    try:
        opened = os.fstat(descriptor)
        if not stat.S_ISREG(opened.st_mode):
            raise AttestError("that path is not a regular file")
        if opened.st_uid != os.getuid() or opened.st_mode & 0o077:
            raise AttestError("the private key must be owned by you with mode 0600 or stricter")
        if opened.st_nlink != 1:  # checked on the file actually opened, too
            raise AttestError(KEY_HAS_LINK)
        chunks, size = [], 0
        while chunk := os.read(descriptor, 65_536):
            size += len(chunk)
            if size > MAX_KEY_BYTES:
                raise AttestError("that file is too large to be a private key")
            chunks.append(chunk)
    except OSError as exc:
        raise AttestError("that private key file could not be read") from exc
    finally:
        os.close(descriptor)
    return b"".join(chunks)


@contextlib.contextmanager
def key_snapshot(key: Path):
    """A private copy of the owner key for one operation, removed when it ends.

    After the location checks, the key is read once and written to a fresh 0600 file,
    created exclusively in a new owner-only folder in the owner's scratch container. Every
    ssh-keygen step of the operation (the passphrase check, deriving, signing, changing the
    passphrase) uses that copy only, so a program that kept a descriptor or mapping on the
    key's inode (from a folder it could write, before the key was moved into ~/.ssh) cannot
    change what was checked between the checks and the use.
    """

    check_key_location(key)
    content = _read_key_once(key)
    folder = make_scratch("key-")
    try:
        # Named like the owner's file, so ssh-keygen's prompt shows a name the owner knows.
        name = key.name if re.fullmatch(r"[A-Za-z0-9._-]{1,64}", key.name) else "owner-key"
        snapshot = folder / name
        descriptor = os.open(snapshot, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
        try:
            view = memoryview(content)
            while view:
                view = view[os.write(descriptor, view):]
            os.fsync(descriptor)
        finally:
            os.close(descriptor)
        yield snapshot
    finally:
        remove_scratch(folder)


def validate_private_key(key: Path, snapshot: Path | None = None) -> None:
    """Refuse anything but an encrypted private key in ~/.ssh; checks the operation's copy."""

    if snapshot is None:
        with key_snapshot(key) as copy:
            validate_private_key(key, copy)
        return
    try:
        with open(snapshot, "rb") as handle:
            head = handle.read(64)
    except OSError as exc:
        raise AttestError("that private key file could not be read") from exc
    if b"PRIVATE KEY-----" not in head:
        raise AttestError("that path is not a private key (a public key file cannot sign)")
    unlocked = ssh(["-y", "-P", "", "-f", str(snapshot)], capture_output=True, text=True,
                   stdin=subprocess.DEVNULL)
    if unlocked.returncode == 0:
        raise AttestError(
            "that key has no passphrase, so any program could sign with it. Add one with: "
            f"ssh-keygen -p -f {key}"
        )


WRONG_TEXT = "incorrect passphrase supplied to decrypt private key"


def wrong_passphrase(result: subprocess.CompletedProcess, key: Path, kind: str) -> bool:
    """Whether ssh-keygen failed only because the passphrase did not unlock this key.

    ssh-keygen asks on the terminal (/dev/tty) and reports on stderr, so capturing stderr does
    not hide the prompt and the passphrase itself is never read here. Every line of stderr must
    be OpenSSH's complete diagnostic for this operation and this key path (``kind`` is "load"
    for -y and -Y sign, "change" for -p). Any other line, such as a save failure, or a path
    that merely contains the phrase, is not a wrong passphrase and is never retried. Nothing
    from stderr is shown or kept.
    """

    expected = (f'Load key "{key}": {WRONG_TEXT}' if kind == "load"
                else f"Failed to load key {key}: {WRONG_TEXT}")
    lines = [line.strip() for line in (result.stderr or "").splitlines() if line.strip()]
    return result.returncode != 0 and bool(lines) and all(line == expected for line in lines)


def offer_retry() -> bool:
    """After a wrong passphrase: True to try again (the default), False to give up."""

    print("That passphrase did not unlock the key.")
    print("If it is lost, exit and choose Configure, then Replace a lost owner key in ./setup.sh.")
    while True:
        answer = input("Try again or Exit? [T/e] ").strip().lower()
        if answer in ("", "t", "try", "try again"):
            return True
        if answer in ("e", "exit"):
            return False


def derive_public(key: Path, snapshot: Path | None = None) -> tuple[str, str]:
    """Ask ssh-keygen for the key's public half from the operation's copy; it prompts for the
    passphrase, with retries."""

    if snapshot is None:
        with key_snapshot(key) as copy:
            return derive_public(key, copy)
    print(f"Unlock your owner key {shown(key)}: enter its passphrase when asked (nothing is shown as you type).")
    print("ssh-keygen names a private copy of that file in a temporary folder; that is expected.")
    while True:
        result = ssh(["-y", "-f", str(snapshot)], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        if result.returncode == 0:
            return _split_public(result.stdout)
        if wrong_passphrase(result, snapshot, "load") and offer_retry():
            continue
        if wrong_passphrase(result, snapshot, "load"):
            raise AttestError("stopped: the passphrase did not unlock the key")
        raise AttestError("could not unlock the private key")


def default_key() -> Path:
    """Where the dedicated owner key is created and looked for first: ~/.ssh/codex-agents-owner
    under the account database's home folder."""

    return ssh_folder() / "codex-agents-owner"


def owner_key_locations() -> list[Path]:
    """The default key file, then the numbered ones a replacement creates beside it."""

    return [default_key(), *(ssh_folder() / f"codex-agents-owner-{n}" for n in range(2, 100))]


def _create_key(path: Path) -> None:
    check_key_location(path, exists=False)
    if not os.path.lexists(path.parent):
        if path.parent != ssh_folder():
            raise AttestError(OUTSIDE_SSH)
        os.mkdir(path.parent, 0o700)  # ~/.ssh only; the home folder must already exist
    check_key_location(path, exists=False)
    for candidate in (path, Path(str(path) + ".pub")):
        if os.path.lexists(candidate):  # also catches dangling symlinks
            raise AttestError("a file already exists where the key would go; choose another key")
    print("ssh-keygen will now ask for a passphrase. Choose one and remember it.")
    check_key_location(path, exists=False)
    result = ssh(["-t", "ed25519", "-f", str(path), "-C", "codex-agents-owner"])
    if result.returncode != 0:
        raise AttestError("key creation did not finish")
    validate_private_key(path)  # mode, owner, and refuses an empty passphrase


def choose_new_key() -> Path:
    print(KEY_ADVICE)
    if ask_yes_no(f"Create a dedicated owner key at {DEFAULT_KEY}?"):
        key = default_key()
        _create_key(key)
        return key
    print("The key must be a file in your own ~/.ssh folder.")
    print("This asks for a file location, not your passphrase. What you type is not shown.")
    entered = read_location("File location of an existing private key (blank to stop): ")
    if not entered:
        raise AttestError("no owner key chosen")
    return _accept_location(entered)


# Refusals that mean the entry itself was wrong (a typo, a passphrase typed by mistake).
RETRY_ENTRY = ("does not exist", "That is not a file location", "not a regular file", "not a private key")


def read_location(prompt: str) -> str:
    """Read a file location with terminal echo off, so a mistyped passphrase is not shown."""

    with warnings.catch_warnings():
        # If echo cannot be turned off, getpass would warn and read with echo on: stop instead.
        warnings.simplefilter("error", getpass.GetPassWarning)
        try:
            return getpass.getpass(prompt).strip()
        except getpass.GetPassWarning:
            raise AttestError(
                "this terminal cannot hide what you type, so nothing was read. "
                "Run this in a normal terminal window."
            ) from None


def _accept_location(entered: str) -> Path:
    """Expand an entry that looks like a file location; refuse anything else without echo."""

    if not entered.startswith("~/") and not os.path.isabs(entered):
        raise AttestError(NOT_A_PATH)
    return _expand(entered)  # never printed here: a mistyped passphrase can look like a path


# Exactly what LearningState.install_owner_public_key writes: one owner, one line.
SIGNER_LINE = re.compile(
    rb"codex-agents-owner (ssh-ed25519|sk-ssh-ed25519@openssh\.com|ssh-rsa|ecdsa-sha2-nistp256|"
    rb"sk-ecdsa-sha2-nistp256@openssh\.com) ([A-Za-z0-9+/=]+)\n"
)
EXTRA_SIGNERS = (
    "the owner key record does not hold exactly one owner key, so nothing will be signed. Do "
    "not attest until you know why. If you did not change it, a program may have: run ./setup.sh "
    "and choose Configure, then Replace a lost owner key"
)


def configured_public_key(state_root: Path) -> tuple[str, str] | None:
    """The one configured owner key, or None when none is configured yet.

    Anything but a single canonical ``codex-agents-owner <type> <key>`` line (a second
    signer, options, a comment) is refused: SSH verification would accept every key listed.
    """

    try:
        handle = os.open(state_root / "owner-allowed-signers", os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except FileNotFoundError:
        return None
    except OSError as exc:
        raise AttestError(EXTRA_SIGNERS) from exc
    try:
        if not stat.S_ISREG(os.fstat(handle).st_mode):
            raise AttestError(EXTRA_SIGNERS)
        raw = os.read(handle, 16_385)
    finally:
        os.close(handle)
    if not raw:
        return None  # the learning state creates the file empty
    match = SIGNER_LINE.fullmatch(raw)
    if match is None:
        raise AttestError(EXTRA_SIGNERS)
    return match.group(1).decode("ascii"), match.group(2).decode("ascii")


def ensure_owner_key(target: Path, state_root: Path, cli_state: Path | None) -> Path:
    """Return the private key whose derived public half is the configured owner key."""

    configured = configured_public_key(state_root)
    if configured is None:
        key = choose_new_key()
        with key_snapshot(key) as copy:  # one copy for the passphrase check and the derivation
            validate_private_key(key, copy)
            derived = derive_public(key, copy)
        adjacent = Path(str(key) + ".pub")
        if os.path.lexists(adjacent):
            try:
                existing = _split_public(adjacent.read_text())
            except (OSError, UnicodeDecodeError, AttestError):
                existing = None
            if existing != derived:
                raise AttestError("the .pub file next to the key does not match the private key")
        print(f"Owner key: {describe_key(*derived)}")
        # The key shown above reaches the CLI through a pipe, never a file another program
        # could swap between showing it and enrolling it.
        run_cli(target, ["learning-configure-owner-key"], cli_state,
                files={"--public-key": f"{derived[0]} {derived[1]}\n".encode("ascii")})
        # Trust only what the state now holds: it must be exactly the key shown above.
        if configured_public_key(state_root) != derived:
            raise AttestError(ENROLLED_MISMATCH)
        print("Owner public key configured.")
        return key
    print(f"Owner key already configured: {describe_key(*configured)}")
    key = locate_key_file(configured)
    with key_snapshot(key) as copy:
        validate_private_key(key, copy)
        matches = derive_public(key, copy) == configured
    if not matches:
        raise AttestError("that private key does not match the configured owner key")
    return key


ENROLLED_MISMATCH = (
    "the owner key now configured is not the key shown above, so nothing was signed. Do not "
    "attest until you know why. If you did not change it, a program may have: run ./setup.sh "
    "and choose Configure, then Replace a lost owner key"
)

NOT_A_PATH = (
    "That is not a file location. If you typed your passphrase here, it was not shown, but "
    "you can change it from ./setup.sh (Configure, then Change the owner key passphrase) if you are unsure."
)


def _default_key_file(configured: tuple[str, str]) -> Path | None:
    """The key at the default location, when it is a plain file that can be the owner key.

    A ``.pub`` file next to it, if present, must agree with the configured key; this check
    needs no passphrase. The full check (deriving the public key) happens afterwards.
    """

    without_public = None
    standard = owner_key_locations()
    for key in standard:
        try:
            check_key_location(key)
            if not stat.S_ISREG(key.lstat().st_mode):
                continue
        except (AttestError, OSError):
            continue
        adjacent = Path(str(key) + ".pub")
        if not os.path.lexists(adjacent):
            # Only if no other file matches: this could be a key already replaced.
            without_public = without_public or key
            continue
        try:
            if _split_public(_read_public_file(adjacent)) == configured:
                return key
        except (OSError, UnicodeDecodeError, AttestError):
            continue
    if without_public is not None:
        return without_public  # A key at a standard place is preferred to any other name.
    # Then a key of the owner's own naming, found by the .pub file beside it.
    try:
        others = sorted(path for path in ssh_folder().iterdir()
                        if path not in standard and not path.name.endswith(".pub"))
    except OSError:
        others = []
    for key in others:
        try:
            check_key_location(key)
            if not stat.S_ISREG(key.lstat().st_mode):
                continue
            if _split_public(_read_public_file(Path(str(key) + ".pub"))) == configured:
                return key
        except (AttestError, OSError, UnicodeDecodeError):
            continue
    return None


def locate_key_file(configured: tuple[str, str]) -> Path:
    """Find and validate the private key file for the configured owner key (no passphrase)."""

    key = _default_key_file(configured)
    found = key is not None
    if found:
        print(f"Using the owner key file at {shown(key)}")
        validate_private_key(key)
        return key
    print("No file in your ~/.ssh folder matches the owner key on record.")
    print("Where is the private key file for this owner key? It must be in your own ~/.ssh folder.")
    print("This asks for a file location, not your passphrase. What you type is not shown,")
    print("so you can paste it: for example ~/.ssh/my-key")
    for attempt in range(3):
        entered = read_location(f"Press Enter to use {DEFAULT_KEY}, or type another file location: ")
        try:
            key = _accept_location(entered) if entered else default_key()
            validate_private_key(key)
        except AttestError as exc:
            # Only a slip in the entry is worth another try; a key in an unsafe place stays refused.
            if attempt == 2 or not any(text in str(exc) for text in RETRY_ENTRY):
                raise
            print(f"That did not work: {exc}. What you typed was hidden, so check it and try again.")
            continue
        print(f"Using the private key file at {shown(key)}")  # only after it validated as a key file
        return key
    raise AttestError("no owner key chosen")


_TEMP_ROOTS = ("/tmp", "/var/tmp", "/private/tmp", "/private/var/tmp", "/private/var/folders")


def _in_temp_root(path: Path) -> bool:
    roots = {os.path.realpath(r) for r in (*_TEMP_ROOTS, tempfile.gettempdir())}
    real = os.path.realpath(path)
    return any(real == root or real.startswith(root + os.sep) for root in roots)


def _in_working_tree(path: Path) -> bool:
    """Whether a Git working tree contains path: the folder itself and every ancestor, to /."""

    real = Path(os.path.realpath(path))
    return any(os.path.lexists(folder / ".git") for folder in (real, *real.parents))


def check_trusted_state(state_root: Path, *, replacing: bool = False) -> None:
    """Trust the owner-key record only if an agent could not have written it.

    The standalone passphrase change has no project to anchor on, so the state directory and
    the signer file must be real, yours, not writable by others, and outside every temporary
    folder and Git working tree (places an agent or a project could plant a forged file).
    A replacement overwrites the signer file, so that file's own state does not stop it.
    """

    signers = state_root / "owner-allowed-signers"
    if replacing and not os.path.lexists(state_root):
        raise AttestError("no owner key is configured yet, so there is nothing to replace")
    if not replacing and not os.path.lexists(signers):
        return  # nothing to trust; the caller reports that no key is configured
    check_path_safe(state_root)
    for path in (state_root,) if replacing else (state_root, signers):
        info = path.lstat()
        if stat.S_ISLNK(info.st_mode):
            raise AttestError("the owner key record may not be a symbolic link")
        if info.st_uid != os.getuid() or info.st_mode & (stat.S_IWGRP | stat.S_IWOTH):
            raise AttestError("the owner key record must be owned by you and not writable by others")
    if not replacing and not stat.S_ISREG(signers.lstat().st_mode):
        raise AttestError("the owner key record is not a regular file")
    if _in_temp_root(state_root) or _in_working_tree(state_root):
        raise AttestError("the owner key record is in a temporary folder or a project; refusing to trust it")


REPLACE_ADVICE = (
    "This replaces your owner key without the old one, for when its passphrase is lost.\n"
    "Every billing statement signed with the old key stops counting, in every project, so\n"
    "children stop there until you sign again. This project is signed next. The old key file\n"
    "stays where it is. If you did not expect to be here, stop: a program may have sent you."
)


def _owner_key_on_record(state_root: Path) -> bool:
    store = clone_module("learning_store")
    try:
        return store.LearningState(state_root, create=False).recorded_owner_key() is not None
    except (store.StateError, OSError):
        return True  # the replacement itself decides; a failed read must not hide a record


def replace_owner_key(target: Path, state_root: Path, cli_state: Path | None) -> Path:
    """Create a new owner key, make it the owner key, and return it."""

    check_trusted_state(state_root, replacing=True)
    try:
        configured = configured_public_key(state_root)
        shown = describe_key(*configured) if configured else "none"
    except AttestError:
        shown = "unreadable"
    else:
        if configured is None and not _owner_key_on_record(state_root):
            raise AttestError("no owner key is configured yet, so there is nothing to replace. "
                              "Choose Configure, then Re-run the billing attestation only")
    print(REPLACE_ADVICE)
    print(f"Owner key now: {shown}")
    if input("Type REPLACE to continue: ").strip() != "REPLACE":
        raise AttestError("nothing was changed")
    key = next(
        (path for path in owner_key_locations()
         if not os.path.lexists(path) and not os.path.lexists(Path(str(path) + ".pub"))),
        None,
    )
    if key is None:
        raise AttestError("no free owner key file name is left in your ~/.ssh folder")
    print(f"Creating the new owner key at {key}")
    _create_key(key)
    print("Enter the new passphrase once more, to check you can use it.")
    with key_snapshot(key) as copy:
        validate_private_key(key, copy)
        derived = derive_public(key, copy)
    print(f"New owner key: {describe_key(*derived)}")
    run_cli(target, ["learning-replace-owner-key", "--project-root", str(target)], cli_state,
            files={"--public-key": f"{derived[0]} {derived[1]}\n".encode("ascii")})
    if configured_public_key(state_root) != derived:
        raise AttestError(ENROLLED_MISMATCH)
    print("The owner key was replaced. Keep the new passphrase somewhere safe.")
    return key


KEY_UNCHANGED = "the passphrase was not changed: your key file is as it was. Run the change again"
CHANGE_NOT_SAVED = (
    "The new passphrase was not saved: your key file still has its current passphrase. Run the "
    "change again and choose a non-empty passphrase."
)


def _replace_key(key: Path, content: bytes) -> None:
    """Put `content` at `key` as a new file: a fresh 0600 file in ~/.ssh, written and synced,
    then renamed over the key, so the old inode is replaced, never edited in place."""

    check_key_location(key)
    parent = os.open(key.parent, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        name = f".{key.name}.{secrets.token_hex(8)}.tmp"
        descriptor = os.open(name, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600,
                             dir_fd=parent)
        try:
            try:
                view = memoryview(content)
                while view:
                    view = view[os.write(descriptor, view):]
                os.fsync(descriptor)
            finally:
                os.close(descriptor)
            os.replace(name, key.name, src_dir_fd=parent, dst_dir_fd=parent)
            os.fsync(parent)
        except OSError as exc:
            with contextlib.suppress(OSError):
                os.unlink(name, dir_fd=parent)
            raise AttestError(f"the key file could not be saved, so {KEY_UNCHANGED}") from exc
    finally:
        os.close(parent)


def change_passphrase(state_root: Path) -> None:
    """Change the configured owner key's passphrase on a private copy, check the copy with the
    new passphrase, then replace the key file with it."""

    check_trusted_state(state_root)
    configured = configured_public_key(state_root)
    if configured is None:
        raise AttestError("no owner key is configured yet; run the billing attestation first")
    print(f"Owner key: {describe_key(*configured)}")
    key = locate_key_file(configured)
    with key_snapshot(key) as copy:
        validate_private_key(key, copy)
        print("First, ssh-keygen checks that this file is the owner key. Enter the current passphrase.")
        if derive_public(key, copy) != configured:
            raise AttestError("that private key does not match the configured owner key")
        print("Now ssh-keygen will ask for the current passphrase, then the new one twice.")
        while True:
            result = ssh(["-p", "-f", str(copy)], stderr=subprocess.PIPE, text=True)
            if result.returncode == 0:
                break
            if wrong_passphrase(result, copy, "change"):
                if offer_retry():
                    continue
                raise AttestError("the passphrase was not changed")
            # ssh-keygen worked on the private copy only, so the key file is untouched.
            raise AttestError(f"ssh-keygen stopped before it finished, so {KEY_UNCHANGED}")
        try:
            validate_private_key(key, copy)  # still encrypted, still safe
            print("Checking the key with the new passphrase. Enter it when asked.")
            if derive_public(key, copy) != configured:
                raise AttestError("that private key no longer matches the configured owner key")
        except AttestError as exc:
            raise AttestError(f"{exc}. {CHANGE_NOT_SAVED}") from exc
        try:
            with open(copy, "rb") as handle:
                changed = handle.read(MAX_KEY_BYTES + 1)
        except OSError as exc:
            raise AttestError(f"the changed key could not be read, so {KEY_UNCHANGED}") from exc
        if len(changed) > MAX_KEY_BYTES:
            raise AttestError(f"the changed key is too large, so {KEY_UNCHANGED}")
        _replace_key(key, changed)
    print("Passphrase changed. The owner key is unchanged.")


# --- attestation ------------------------------------------------------------------------


def describe(records: list[dict]) -> tuple[str, str] | None:
    """Return (plan, login method) from the identity record, or None if not logged in."""

    for record in records:
        if record.get("record_type") == "provider_identity" and record.get("logged_in") is True:
            plan = record.get("subscription_type") or record.get("plan_type") or "unknown"
            return str(plan), str(record.get("auth_method") or "unknown")
    return None


def _skip(provider: str) -> bool:
    print(
        "Skipped. Any earlier attestation for this provider stays in effect. To block this "
        "provider's children now, set it to disabled in "
        ".codex/orchestration/provider-routing.json and commit."
    )
    return False


def canonical_json(value: object) -> bytes:
    """The runtime's canonical JSON (learning_contracts.canonical_json)."""

    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode("ascii")


def content_digest(value: object) -> str:
    return hashlib.sha256(canonical_json(value)).hexdigest()


def billing_record(grant: dict) -> dict:
    """The record the runtime builds from a grant (providers.billing_attestation_record)."""

    material = {field: grant[field] for field in sorted(grant) if field != "version"}
    body = {"schema_version": 1, "record_type": "billing_attestation", **material,
            "observed_at_ms": grant["issued_at"]}
    return {**body, "record_id": f"billing_attestation:{content_digest(body)}"}


PROJECT_ID = re.compile(r"prj_[0-9a-f]{32}")


def approved_payload(grant: dict, prepared: dict) -> bytes:
    """The bytes to sign, rebuilt here from the approved grant; refuse anything else.

    The runtime signs ``{"purpose": "authenticated_owner_record", "project_id": ...,
    "record_type": "billing_attestation", "record_digest": content_digest(record)}`` as
    canonical JSON (OwnerGrantAuthority.owner_record_payload). The record digest is computed
    here from the statement the owner approved, so a payload for any other statement, record
    type or purpose is refused. Only the registered project's identifier comes from the CLI.
    """

    try:
        returned = base64.b64decode(prepared["signing_payload_b64"], validate=True)
        claimed = json.loads(returned)
    except (KeyError, TypeError, ValueError):
        raise AttestError("the orchestration CLI returned no usable statement to sign") from None
    project_id = claimed.get("project_id") if isinstance(claimed, dict) else None
    record = billing_record(grant)
    expected = canonical_json({
        "purpose": "authenticated_owner_record",
        "project_id": project_id,
        "record_type": "billing_attestation",
        "record_digest": content_digest(record),
    })
    if (not isinstance(project_id, str) or not PROJECT_ID.fullmatch(project_id)
            or returned != expected or prepared.get("record", record) != record):
        raise AttestError("the statement the orchestration CLI asked to sign is not the one you "
                          "approved, so nothing was signed")
    return expected


def attest_provider(target: Path, key: Path, provider: str, cli_state: Path | None) -> bool:
    print(f"\n== {provider.capitalize()} ==")
    records = run_cli(
        target, ["provider-observe", "--provider", provider, "--project-root", str(target)], cli_state
    ).get("records", [])
    shown = describe(records)
    identity = next((r for r in records if r.get("record_type") == "provider_identity"), None)
    if shown is None or identity is None:
        print(f"{provider.capitalize()} is not logged in, so it cannot be attested.")
        return False
    print(f"Plan: {shown[0]}   Login method: {shown[1]}")
    credits_disabled = False
    if provider == "claude":
        if not ask_yes_no(QUESTIONS["claude"]):
            return _skip(provider)
    else:
        if not ask_yes_no(QUESTIONS["codex_buy"]):
            print("Codex is not attested while credits can still be bought.")
            return _skip(provider)
        credits_disabled = ask_yes_no(QUESTIONS["codex_spend"])
    statement = ["no paid overage", "no usage credits"]
    if credits_disabled:
        statement.append("credit spending disabled")
    print(f"You are about to sign, for this {provider.capitalize()} account: " + ", ".join(statement) + ".")
    if not ask_yes_no("Sign this statement?"):
        return _skip(provider)
    grant = {
        "version": 1,
        "provider": provider,
        "account_fingerprint": identity["account_fingerprint"],
        "no_paid_overage": True,
        "no_usage_credits": True,
        "issued_at": int(time.time() * 1000),
    }
    if credits_disabled:
        grant["codex_credits_spending_disabled"] = True
    # The grant travels on stdin, never through a file another program could swap.
    grant_text = json.dumps(grant, sort_keys=True)
    base = ["learning-record-billing-attestation", "--provider", provider,
            "--project-root", str(target), "--grant", "-"]
    prepared = run_cli(target, base, cli_state, stdin=grant_text)
    payload = approved_payload(grant, prepared)
    signature = sign_in_memory(key, payload)
    # The signature must cover exactly the approved bytes held in memory.
    descriptor = _pipe_with(signature)
    try:
        checked = ssh(["-Y", "check-novalidate", "-n", NAMESPACE, "-s", f"/dev/fd/{descriptor}"],
                      input=payload, capture_output=True, pass_fds=(descriptor,))
    finally:
        os.close(descriptor)
    if checked.returncode != 0:
        raise AttestError("the signature does not cover the approved statement; nothing was recorded")
    run_cli(target, base, cli_state, stdin=grant_text, files={"--signature": signature})
    print(f"{provider.capitalize()} attested.")
    return True


SIGNATURE_HEAD = b"-----BEGIN SSH SIGNATURE-----"


def sign_in_memory(key: Path, payload: bytes, snapshot: Path | None = None) -> bytes:
    """Sign the approved bytes with ssh-keygen from the operation's copy of the key: they go in
    on stdin, the signature comes back on stdout, and ssh-keygen asks for the passphrase on
    the terminal. Neither the payload nor the signature touches disk."""

    if snapshot is None:
        with key_snapshot(key) as copy:
            return sign_in_memory(key, payload, copy)
    print(f"Now sign the statement. Enter the passphrase of {shown(key)} when asked.")
    while True:
        signed = ssh(["-Y", "sign", "-f", str(snapshot), "-n", NAMESPACE], input=payload,
                     stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        errors = signed.stderr or b""
        result = subprocess.CompletedProcess(
            signed.args, signed.returncode, signed.stdout,
            errors.decode("utf-8", "replace") if isinstance(errors, bytes) else errors)
        if signed.returncode == 0 and (signed.stdout or b"").startswith(SIGNATURE_HEAD):
            return signed.stdout
        if wrong_passphrase(result, snapshot, "load"):
            if offer_retry():
                continue
            raise AttestError("stopped: the passphrase did not unlock the key")
        raise AttestError("signing did not finish")


# End of input (Ctrl-D) at any prompt (O10 A1): a plain stop, never a traceback.
NO_ANSWER = "no answer was given (end of input)."


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--target", type=Path, help="project with the packages installed")
    parser.add_argument("--change-passphrase", action="store_true",
                        help="change the owner key's passphrase instead of attesting")
    parser.add_argument("--replace-owner-key", action="store_true",
                        help="replace a lost owner key, then attest the target")
    parser.add_argument(
        "--state-root", type=Path,
        help="learning state directory (default: platform default; an installed project's "
             "CLI accepts only the default)",
    )
    args = parser.parse_args(argv)
    if not _is_terminal():
        print("This is a human step: run it yourself in an interactive terminal. "
              "It will not run from a script, pipe or agent.", file=sys.stderr)
        return 2
    try:
        state_root = (args.state_root or default_state_root()).expanduser()
    except AttestError as exc:
        print(f"Stopped: {exc}", file=sys.stderr)
        return 1
    if args.change_passphrase:
        previous = _install_handlers()
        try:
            check_ssh_keygen()
            change_passphrase(state_root)
        except AttestError as exc:
            print(f"Stopped: {exc}", file=sys.stderr)
            return 1
        except EOFError:
            print(f"Stopped: {NO_ANSWER}", file=sys.stderr)
            return 1
        finally:
            _restore_handlers(previous)
        return 1 if _CLEANUP_FAILURES else 0
    if args.target is None:
        parser.error("--target is required")
    target = args.target.resolve()
    cli_state = args.state_root.expanduser() if args.state_root else None
    previous = _install_handlers()
    try:
        check_ssh_keygen()
        if not (target / CLI_RELATIVE).is_file():
            raise AttestError("the target has no installed orchestration CLI; run the installer first")
        trusted_python(target)
        check_project_runtime(target)
        providers = enabled_providers(target)
        key = (replace_owner_key(target, state_root, cli_state) if args.replace_owner_key
               else ensure_owner_key(target, state_root, cli_state))
        done = [p for p in providers if attest_provider(target, key, p, cli_state)]
    except AttestError as exc:
        print(f"Stopped: {exc}", file=sys.stderr)
        return 1
    except EOFError:
        print(f"Stopped: {NO_ANSWER}", file=sys.stderr)
        return 1
    finally:
        _restore_handlers(previous)
    print("\nSummary")
    print("Attested: " + (", ".join(done) if done else "none"))
    skipped = [p for p in providers if p not in done]
    if skipped:
        print("Not attested: " + ", ".join(skipped))
    print("Run this command again whenever billing settings change.")
    if _CLEANUP_FAILURES:
        return 1
    return 0 if done or not providers else 1


if __name__ == "__main__":
    sys.exit(main())
