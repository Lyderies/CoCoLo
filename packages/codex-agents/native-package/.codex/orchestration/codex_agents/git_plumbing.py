"""Plumbing-only git for trust checks, hardened against the repository's own settings.

Trust checks may run outside the Codex sandbox through the owner's command rule,
and a repository's configuration can name programs that porcelain commands run:
an fsmonitor, clean and smudge filters, textconv, an external diff, hooks or a
pager. These checks therefore use only plumbing that reads refs and objects
(`rev-parse`, `ls-tree`, `cat-file`); callers read working-tree bytes themselves
with no-follow opens and compare them with committed blobs, never through
`git diff` or `git status`. Every call also switches the helpers off on the
command line, which overrides any configuration file, and ignores system and
global configuration.

Plumbing can still fetch: a partial clone fetches a missing object from its
promisor remote, whose transport (`ext::` runs a command) the repository's
configuration, or a file it includes, can name. So no transport is allowed at
all (an empty GIT_ALLOW_PROTOCOL overrides every `protocol.*.allow`), lazy
fetching is off where git supports GIT_NO_LAZY_FETCH, and a repository with a
promisor remote or partial-clone settings is refused before any object is read.

The git that runs is a real binary at a fixed location, never `/usr/bin/git` on
macOS: that is an xcrun shim, which consults a lookup cache under `$TMPDIR`, a
directory the sandboxed model can write.
"""

from __future__ import annotations

import os
import contextlib
import math
import selectors
import stat
import subprocess
import sys
import time
from collections.abc import Iterable, Mapping
from functools import lru_cache
from pathlib import Path

from .host_paths import executable_location_problem, temp_roots, within

# Real git binaries, in order of preference. On macOS every developer tool in
# /usr/bin (git, python3, make, ...) is an xcrun shim, so /usr/bin is never used
# there; the active developer directory comes from xcode-select's root-owned link.
DARWIN_GIT_CANDIDATES = (
    "/Library/Developer/CommandLineTools/usr/bin/git",
    "{developer_dir}/usr/bin/git",
    "/Applications/Xcode.app/Contents/Developer/usr/bin/git",
    "/opt/homebrew/bin/git",
    "/usr/local/bin/git",
)
LINUX_GIT_CANDIDATES = ("/usr/bin/git",)
XCODE_SELECT_LINK = "/var/db/xcode_select_link"
# xcrun's lookup cache lives under $TMPDIR; any shim a child or git reaches skips it.
XCRUN_NO_CACHE = {"xcrun_nocache": "1"}

GIT_ENVIRONMENT = {
    "PATH": os.defpath,
    **XCRUN_NO_CACHE,
    "LANG": "C.UTF-8",
    "LC_ALL": "C.UTF-8",
    "GIT_CONFIG_NOSYSTEM": "1",
    "GIT_CONFIG_GLOBAL": "/dev/null",
    "GIT_TERMINAL_PROMPT": "0",
    "GIT_OPTIONAL_LOCKS": "0",
    "GIT_LITERAL_PATHSPECS": "1",
    "GIT_NO_REPLACE_OBJECTS": "1",
    # An empty list allows no transport, whatever protocol.*.allow says.
    "GIT_ALLOW_PROTOCOL": "",
    "GIT_NO_LAZY_FETCH": "1",
}
GIT_OPTIONS = (
    "--no-pager",
    "--no-optional-locks",
    "--literal-pathspecs",
    "-c", "core.fsmonitor=false",
    "-c", "core.hooksPath=/dev/null",
    "-c", "core.untrackedCache=false",
    "-c", "protocol.allow=never",
    "-c", "credential.helper=",
    "-c", "gc.auto=0",
    "-c", "maintenance.auto=false",
)


class GitOutputLimitError(subprocess.SubprocessError):
    """A fixed failure without captured repository output."""


def _bounded_git_output(
    arguments: list[str], *, text: bool, timeout: float, limit: int, deadline: float | None = None,
    env: Mapping[str, str] | None = None,
) -> subprocess.CompletedProcess:
    if (type(limit) is not int or not 1 <= limit <= 32 * 1_048_576
            or type(timeout) not in (int, float) or not 0 < timeout <= 60):
        raise ValueError("bounded git limits are invalid")
    if deadline is not None and (type(deadline) not in (int, float) or not math.isfinite(deadline)):
        raise ValueError("bounded git deadline is invalid")
    deadline = min(time.monotonic() + timeout, deadline) if deadline is not None else time.monotonic() + timeout

    def remaining() -> float:
        value = deadline - time.monotonic()
        if value <= 0:
            raise subprocess.TimeoutExpired(arguments, timeout)
        return value

    remaining()
    process = subprocess.Popen(
        arguments, env=GIT_ENVIRONMENT if env is None else dict(env), stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
    )
    output = bytearray()
    try:
        with selectors.DefaultSelector() as selector:
            selector.register(process.stdout, selectors.EVENT_READ)
            while True:
                if not selector.select(remaining()):
                    raise subprocess.TimeoutExpired(arguments, timeout)
                chunk = os.read(process.stdout.fileno(), min(65536, limit + 1 - len(output)))
                remaining()
                if not chunk:
                    break
                output.extend(chunk)
                if len(output) > limit:
                    raise GitOutputLimitError("git output exceeded its limit")
        returncode = process.wait(timeout=remaining())
    except BaseException:
        # Only trusted, helper-free plumbing runs here. Reap the directly
        # launched process on overflow, timeout or caller interruption.
        with contextlib.suppress(OSError):
            process.kill()
        with contextlib.suppress(subprocess.TimeoutExpired):
            process.wait(timeout=5)
        raise
    finally:
        process.stdout.close()
    raw = bytes(output)
    return subprocess.CompletedProcess(arguments, returncode, raw.decode("utf-8") if text else raw)


def _developer_directory() -> str | None:
    """xcode-select's active developer directory, from its root-owned link only."""

    try:
        info = os.lstat(XCODE_SELECT_LINK)
        if not stat.S_ISLNK(info.st_mode) or info.st_uid != 0:
            return None
        value = os.readlink(XCODE_SELECT_LINK)
    except OSError:
        return None
    return value if os.path.isabs(value) else None


def git_candidates() -> tuple[str, ...]:
    if sys.platform != "darwin":
        return LINUX_GIT_CANDIDATES
    developer = _developer_directory()
    return tuple(
        candidate.format(developer_dir=developer) if developer else candidate
        for candidate in DARWIN_GIT_CANDIDATES
        if developer or "{developer_dir}" not in candidate
    )


def _identity(real: str) -> tuple | None:
    """What a pinned binary looks like on disk now, or None when it is gone or unreadable."""

    try:
        info = os.stat(real)
        parent = os.stat(os.path.dirname(real))
    except OSError:
        return None
    return (info.st_dev, info.st_ino, info.st_mtime_ns, info.st_mode, info.st_uid,
            parent.st_mode, parent.st_uid)


def _observe(candidate: str) -> tuple[str, tuple | None]:
    real = os.path.realpath(candidate)
    return real, _identity(real)


@lru_cache(maxsize=1)
def _trusted_git_candidates(pid: int, temporary: str) -> tuple[tuple[str, ...], tuple]:
    """Pin trusted installation paths lazily, once per process/temp environment.

    Returns the trusted real paths and a snapshot of every candidate's identity
    (its resolved path and file/parent stat), so a later use can cheaply tell
    that an installation changed (removed, replaced, retargeted symlink, new
    permissions) and re-resolve with the full trust checks.

    The PID prevents a fork from inheriting its parent's pin. `temporary` is the
    TMPDIR value: temp_roots() depends only on it within a process (fixed /tmp and
    /var/tmp, the per-process Darwin user-temp confstr), so a moved TMPDIR re-resolves
    while a stable one computes the roots once, with no gettempdir probe (S13H-S5,
    S13d-2). These locations
    cannot be changed by a sandboxed caller; caller-controlled roots are checked
    separately on every use. The cache has one entry, including a failed lookup.
    """
    untrusted = list(temp_roots())
    trusted = []
    snapshot = []
    for candidate in git_candidates():
        real, identity = _observe(candidate)
        snapshot.append((candidate, real, identity))
        if sys.platform == "darwin" and os.path.dirname(real) == "/usr/bin":
            continue
        if identity is None:
            continue
        try:
            info = os.stat(real)
        except OSError:
            continue
        if not stat.S_ISREG(info.st_mode) or not os.access(real, os.X_OK):
            continue
        if executable_location_problem(Path(real), untrusted) is None:
            if real not in trusted:
                trusted.append(real)
    return tuple(trusted), tuple(snapshot)


def _pin_is_current(snapshot: tuple) -> bool:
    return all(_observe(candidate) == (real, identity) for candidate, real, identity in snapshot)


def git_executable(untrusted: Iterable[Path] = ()) -> str | None:
    """The first pinned real git outside this call's untrusted roots, or None.

    Installation trust checks are cached per process, and each use cheaply
    rechecks the pinned candidates' identity: any change drops the pin and
    re-resolves with the full trust checks, fallback selection included.
    Repository exclusions are never cached: a root (including a symlink)
    supplied by this call still makes an otherwise trusted binary ineligible.
    No PATH lookup or import-time I/O.
    """
    roots = tuple(Path(os.path.realpath(root)) for root in untrusted)
    key = (os.getpid(), os.environ.get('TMPDIR', ''))
    pinned, snapshot = _trusted_git_candidates(*key)
    if not _pin_is_current(snapshot):
        _trusted_git_candidates.cache_clear()
        pinned, _snapshot = _trusted_git_candidates(*key)
    for candidate in pinned:
        if not any(within(Path(candidate), root) for root in roots):
            return candidate
    return None


def run_git(
    executable: str,
    root: Path,
    *arguments: str,
    text: bool = False,
    timeout: float | None = 60,
    max_output_bytes: int | None = None,
    deadline: float | None = None,
    config: tuple[str, ...] = (),
) -> subprocess.CompletedProcess:
    """Run git with the fixed options; ``config`` adds ``key=value`` settings for this one call."""

    extra = [item for setting in config for item in ("-c", setting)]
    if max_output_bytes is not None:
        return _bounded_git_output(
            [executable, *GIT_OPTIONS, *extra, "-C", str(root), *arguments],
            text=text, timeout=timeout, limit=max_output_bytes, deadline=deadline,
        )
    if deadline is not None:
        raise ValueError("a git deadline requires bounded output")
    return subprocess.run(
        [executable, *GIT_OPTIONS, *extra, "-C", str(root), *arguments],
        env=GIT_ENVIRONMENT,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        text=text,
        timeout=timeout,
        check=False,
    )


def repository_layout_problem(executable: str, root: Path, *, deadline: float | None = None) -> str | None:
    """Why the project's repository cannot be trusted, or None.

    The project must be the top of its working tree, and its git directory and
    common directory must be `<root>/.git` or lie outside the working tree, and
    outside every temporary directory unless the project itself is in one. A
    linked worktree whose shared repository sits in a sandbox-writable place
    would otherwise let the model rewrite the configuration git reads.
    """

    def request_timeout() -> float:
        if deadline is None:
            return 10
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise subprocess.TimeoutExpired("git layout check", 0)
        return min(10, remaining)

    try:
        completed = run_git(
            executable, root, "rev-parse", "--path-format=absolute",
            "--show-toplevel", "--git-dir", "--git-common-dir", text=True, timeout=request_timeout(),
            max_output_bytes=65_536, deadline=deadline,
        )
    except (OSError, UnicodeError, subprocess.SubprocessError):
        return "the project repository is unavailable"
    lines = completed.stdout.splitlines()
    if completed.returncode != 0 or len(lines) != 3:
        return "the project repository is unavailable"
    project = Path(os.path.realpath(root))
    top, git_directory, common_directory = (Path(os.path.realpath(line)) for line in lines)
    if top != project:
        return "the project is not the top of its repository"
    temporary = temp_roots()
    project_is_temporary = any(within(project, item) for item in temporary)
    for directory in (git_directory, common_directory):
        if within(directory, project) and not within(directory, project / ".git"):
            return "the project repository lies inside its working tree"
        if not project_is_temporary and any(within(directory, item) for item in temporary):
            return "the project repository lies in a temporary directory"
    # `git config` only reads configuration files, included ones too; it runs nothing.
    try:
        promisor = run_git(
            executable, root, "config", "--get-regexp",
            r"^(extensions\.partialclone|remote\..*\.(promisor|partialclonefilter))$",
            text=True, timeout=request_timeout(),
            max_output_bytes=65_536, deadline=deadline,
        )
    except (OSError, UnicodeError, subprocess.SubprocessError):
        return "the project repository is unavailable"
    if promisor.returncode != 1:
        return "the project repository is a partial clone or names a promisor remote"
    return None
