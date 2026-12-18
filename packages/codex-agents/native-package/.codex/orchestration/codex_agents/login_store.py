"""S20: separate CoCoLo login authority, sanitized child plans and OS writer custody.

No persistence is accessed at import. Provider commands are owned by the installed
adapters. A transport must retain the returned lease until OS proof of gone; failure
after create must return a handle, not raise (an exception means no effects occurred).
Locks sit outside mounted login folders, so a child cannot unlink a writer's lock.
"""
from .child_launch import CHILD_CONTAINMENT_FILE, _marker_present, child_launch

from contextlib import contextmanager
from dataclasses import dataclass, field, replace
import fcntl
import json
import os
import pwd
from pathlib import Path
import re
import secrets
import shlex
import stat
import sys
import threading
import time

from .provider_registry import ContainerProviderAdapter

HOME = "/var/cocolo-home"
_NAME = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9_-]{0,63}")
PROVIDERS = ("claude", "codex")
OWNER_STORES = (
    ".codex",
    ".claude",
    ".config",
    ".ssh",
    ".aws",
    ".git-credentials",
    ".gitconfig",
    ".netrc",
    ".npmrc",
    ".pypirc",
    ".kube",
    ".docker",
    ".azure",
    ".gnupg",
    "library",
)
# Child callers may add only lifecycle markers; config, loaders and agent sockets never pass through.
EXTRA_ENVIRONMENT = frozenset({"COCOLO_RUN_TAG", "COCOLO_TEST_MARKER", "TERM"})
# S26 go-live U9 (GL-STORE-6): the child-session marker the contained orchestrator carries. It grants nothing (it makes
# the primary-host commands refuse) and is accepted only as "1" (child_launch.CHILD_SESSION_MARKER).
CHILD_SESSION_ENVIRONMENT = "COCOLO_CHILD_SESSION"
PROXY_ENVIRONMENT = frozenset(
    {"HTTP_PROXY", "HTTPS_PROXY", "http_proxy", "https_proxy", "NO_PROXY", "no_proxy"}
)


class LoginBusy(RuntimeError):
    """The selected CoCoLo login already has a credential writer."""


class IdentityLockBusy(RuntimeError):
    """The trusted identity writer did not release its directory lock in time."""


# S26 go-live U2 (GL-ID-1): trusted login identities and identity-mismatch holds live in this folder of the state root,
# beside `logins/` and `login-locks/`: never inside a login folder, so never in any mount a child is given.
IDENTITY_FOLDER = "login-identities"
IDENTITY_LOCK_SECONDS = 0.1
_FINGERPRINT = re.compile(r"[0-9a-f]{64}")
_CONTAINER = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9_.-]{0,127}")
_HELD = re.compile(r"(claude|codex)-([a-zA-Z0-9][a-zA-Z0-9_-]{0,63})\.(?:held|pending)")


def _valid_fingerprint(value):
    return isinstance(value, str) and _FINGERPRINT.fullmatch(value) is not None


def _write_private(path, text):
    """Replace `path` atomically with a private (0600) regular file holding `text`; a symlink there is replaced, never
    followed."""
    temporary = path.with_name("." + path.name + f".{os.getpid()}.{threading.get_ident()}.tmp")
    fd = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600)
    try:
        try:
            remaining = memoryview(text.encode())
            while remaining:
                written = os.write(fd, remaining)
                if written <= 0 or written > len(remaining):
                    raise OSError('incomplete private identity write')
                remaining = remaining[written:]
            os.fsync(fd)
        finally:
            os.close(fd)
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)
    directory = os.open(path.parent, os.O_RDONLY | os.O_CLOEXEC)
    try:
        os.fsync(directory)
    finally:
        os.close(directory)


def _read_private(path, limit):
    """The text of a private regular file owned by this user with one link, or None when it is missing or unsafe."""
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC | getattr(os, "O_NONBLOCK", 0))
    except OSError:
        return None
    try:
        info = os.fstat(fd)
        if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or info.st_nlink != 1
                or info.st_mode & 0o077 or info.st_size > limit):
            return None
        data = os.pread(fd, limit + 1, 0)
    finally:
        os.close(fd)
    try:
        return data.decode("ascii") if len(data) <= limit else None
    except UnicodeDecodeError:
        return None


def identity_holds(state_root):
    """Read only (nothing created or changed): each CoCoLo login held after an identity mismatch, as
    (provider, name, container) sorted; container is None when its record is unreadable (still held).
    A .pending fallback survives sign-in until the owner reconciles the interrupted run."""
    folder = Path(state_root) / IDENTITY_FOLDER
    unreadable = ((None, 'cannot inspect login-identities', None),)
    fd = None
    try:
        try:
            info = os.lstat(folder)
        except FileNotFoundError:
            return ()  # Confirmed absence only; other inspection failures retain a refusal.
        if (not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid()
                or info.st_mode & 0o077 or folder.resolve() != folder):
            return unreadable
        fd = os.open(folder, os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC)
        opened = os.fstat(fd)
        if (opened.st_dev, opened.st_ino) != (info.st_dev, info.st_ino):
            return unreadable
        try:
            fcntl.flock(fd, fcntl.LOCK_SH | fcntl.LOCK_NB)
        except BlockingIOError:
            return ((None, 'busy, retry', None),)
        holds = []
        for entry in sorted(os.listdir(fd)):
            matched = _HELD.fullmatch(entry)
            if matched is None:
                continue
            text = _read_private(folder / entry, 160)
            container = None
            if text is not None and text.startswith("container:") and text.endswith("\n"):
                candidate = text[len("container:"):-1]
                container = candidate if _CONTAINER.fullmatch(candidate) else None
            holds.append((matched.group(1), matched.group(2), container))
        current = os.lstat(folder)
        if (current.st_dev, current.st_ino) != (info.st_dev, info.st_ino):
            return unreadable
        return tuple(holds)
    except IdentityLockBusy:
        return ((None, 'busy, retry', None),)
    except (OSError, ValueError):
        return unreadable
    finally:
        if fd is not None:
            os.close(fd)


def _plain_path(path, *, budget=None):
    path = Path(path)
    resolved = path.resolve() if budget is None else budget.resolve(path)
    if not path.is_absolute() or any(c in str(path) for c in ",:\n\0") or resolved != path:
        raise ValueError("a plain absolute path without symlinks is required")
    return path


def os_owner_home(*, budget=None):
    """The OS account, never an environment-selected HOME (no credential I/O)."""
    path = Path(pwd.getpwuid(os.getuid()).pw_dir)
    return path.resolve() if budget is None else budget.resolve(path)


def _identity(path):
    try:
        info = path.stat()
        return info.st_dev, info.st_ino
    except FileNotFoundError:
        return None


def paths_overlap(left, right, *, budget=None):
    """Real paths plus directory identity catch symlink and bind/case aliases."""
    resolve = (lambda p: Path(p).resolve()) if budget is None else budget.resolve
    left, right = resolve(left), resolve(right)
    if left.is_relative_to(right) or right.is_relative_to(left):
        return True
    lhs, rhs = _identity(left), _identity(right)
    return ((lhs is not None and any(_identity(p) == lhs for p in (right, *right.parents)))
            or (rhs is not None and any(_identity(p) == rhs for p in (left, *left.parents))))


def _safe_root(path, owner):
    # These lexical exclusions never open or stat any owner credential location.
    written, home = Path(str(path).casefold()), Path(str(owner).casefold())
    protected = [home / name for name in OWNER_STORES]
    protected += [home / '.local/share', Path('/library/keychains'),
                  Path('/run/user'), Path('/var/run/user')]
    for variable in ('CODEX_HOME', 'CLAUDE_CONFIG_DIR', 'SSH_AUTH_SOCK', 'XDG_RUNTIME_DIR'):
        value = os.environ.get(variable, '')
        if os.path.isabs(value):
            root = Path(value).parent if variable == 'SSH_AUTH_SOCK' else Path(value)
            protected.append(Path(str(root).casefold()))
    if written == home or home.is_relative_to(written):
        raise ValueError("a mount or login root must not include the owner home")
    if any(written.is_relative_to(p) or p.is_relative_to(written) for p in protected):
        raise ValueError("an owner credential, configuration or socket root is forbidden")
    if any(part.casefold() in OWNER_STORES or part.casefold().startswith(('com.apple.launchd.', 'ssh-'))
           for part in path.parts):
        raise ValueError("credential, provider and agent-socket folders are forbidden")
    local = home / '.local'
    if written == local or (written.is_relative_to(local) and not written.is_relative_to(local / 'state')):
        raise ValueError("owner local configuration/data stores are forbidden")
    return path


# S26 U17d (S20 LOW-D, decision 501): below the workspace root these names are ordinary project content (a
# repository's own .npmrc, .config or Library). Owner stores are still refused as the root or an
# ancestor of it (_safe_root); credential, provider and agent-socket folders still refuse anywhere below it.
ORDINARY_PROJECT_NAMES = frozenset({".npmrc", ".config", "library"})
_SECRET_DESCENDANTS = frozenset(OWNER_STORES) - ORDINARY_PROJECT_NAMES
_AGENT_SOCKET_PREFIXES = ('com.apple.launchd.', 'ssh-')
GIT_LINK_MAX_BYTES = 4096
MAX_REPOSITORY_MASKS = 64
_PLAIN_REL = re.compile(r"[^\x00-\x1f\x7f,:\\]+")


@dataclass(frozen=True)
class WalkLimits:
    """GL-CON-3b: shared limits for names, link contents, resolution/I/O operations and elapsed time."""
    depth: int = 64
    entries: int = 200_000
    name_bytes: int = 16 * 1024 * 1024
    link_bytes: int = 16 * 1024 * 1024
    operations: int = 200_000
    seconds: float = 5.0


WALK_LIMITS = WalkLimits()


class WorkspaceRefused(ValueError):
    """A plain refusal; its message names no host path and is shown to the owner as it is."""


class _Budget:
    def __init__(self, limits):
        self.limits, self.entries, self.name_bytes = limits, 0, 0
        self.operations = self.link_bytes = 0
        self.deadline = time.monotonic() + limits.seconds

    def check_time(self):
        if time.monotonic() >= self.deadline:
            raise WorkspaceRefused("the workspace is too large to check: elapsed time budget exceeded")

    def operation(self):
        self.check_time()
        self.operations += 1
        if self.operations > self.limits.operations:
            raise WorkspaceRefused("the workspace is too large to check: path operation budget exceeded")

    def read_bytes(self, count):
        self.check_time()
        self.link_bytes += count
        if self.link_bytes > self.limits.link_bytes:
            raise WorkspaceRefused("the workspace is too large to check: link byte budget exceeded")

    def resolve(self, path):
        self.operation()
        result = Path(os.path.realpath(path))
        self.check_time()
        return result

    def count(self, name):
        self.check_time()
        self.entries += 1
        self.name_bytes += len(os.fsencode(name))
        if self.entries > self.limits.entries:
            raise WorkspaceRefused(f"the workspace is too large to check: more than {self.limits.entries} entries")
        if self.name_bytes > self.limits.name_bytes:
            raise WorkspaceRefused(
                f"the workspace is too large to check: more than {self.limits.name_bytes} bytes of names")


def _walk(root, budget, visit=None, protected=frozenset()):
    """Stream pinned directories; open children relative to the parent fd, without following links. `protected`: the
    (device, inode) of every protected login and marker file; a workspace file that is another name for one refuses."""
    root = Path(root)
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC

    def descend(fd, folder, depth):
        budget.check_time()
        if depth > budget.limits.depth:
            raise WorkspaceRefused(
                f"the workspace is too large to check: it has folders deeper than {budget.limits.depth} folders")
        with os.scandir(fd) as entries:
            for entry in entries:
                budget.count(entry.name)
                here = folder / entry.name
                name = entry.name.casefold()
                if (name in {'.mcp.json', '.claude.json'}
                        or folder.name.casefold() == '.claude' and name in {'settings.json', 'settings.local.json'}
                        or folder.name.casefold() == '.codex' and name == 'config.toml'):
                    raise WorkspaceRefused('workspace MCP configuration is refused; no child was started')
                info = entry.stat(follow_symlinks=False)
                mode = info.st_mode
                # GL-ID-2 / GL-CON-11: a harmless name can alias a private marker or credential. Only such an alias
                # refuses (D1229): ordinary hardlinks (a local git clone's objects, a pnpm store) are allowed.
                if stat.S_ISREG(mode) and info.st_nlink != 1 and (info.st_dev, info.st_ino) in protected:
                    raise WorkspaceRefused('the workspace contains another name for a CoCoLo login file; no child was started')
                if not (stat.S_ISREG(mode) or stat.S_ISDIR(mode) or stat.S_ISLNK(mode)):
                    raise WorkspaceRefused('the workspace contains a socket or special file; no child was started')
                directory = entry.is_dir()
                if name in _SECRET_DESCENDANTS or (directory and name.startswith(_AGENT_SOCKET_PREFIXES)):
                    raise ValueError("the allowed root contains a credential or agent-socket folder")
                if name == '.local' and directory:
                    try:
                        os.stat(entry.name + '/share', dir_fd=fd)
                    except FileNotFoundError:
                        pass
                    else:
                        raise ValueError("the allowed root contains a local data store")
                if entry.is_symlink():
                    budget.operation()
                    value = os.readlink(entry.name, dir_fd=fd)
                    budget.read_bytes(len(os.fsencode(value)))
                    if (name == '.git' or os.path.isabs(value)
                            or not budget.resolve(folder / value).is_relative_to(root)):
                        raise _repository_refused("a symbolic link exposes a host path or leaves the checked root")
                if visit is not None and visit(entry, folder, fd) is False:
                    continue
                if entry.is_dir(follow_symlinks=False):
                    budget.operation()
                    before = entry.stat(follow_symlinks=False)
                    child = os.open(entry.name, flags, dir_fd=fd)
                    try:
                        after = os.fstat(child)
                        if (before.st_dev, before.st_ino) != (after.st_dev, after.st_ino):
                            raise _repository_refused("a directory changed during the check")
                        descend(child, here, depth + 1)
                    finally:
                        os.close(child)
        budget.check_time()

    budget.operation()
    fd = os.open(root, flags)
    try:
        descend(fd, root, 0)
    finally:
        os.close(fd)


@dataclass(frozen=True)
class WorkspacePlan:
    """GL-CON-3c: what a child needs to see a repository read-only without a host path. Container places are
    (root, relative path) pairs; root is 'workspace', 'common' (a git common folder) or 'dir' (a git folder), and
    container_runtime owns the container paths of those roots."""
    path: Path
    binds: tuple = ()        # (root or (root, rel), host folder): extra read-only binds
    masks: tuple = ()        # (root, rel): link files covered by an empty read-only bind
    hidden: tuple = ()       # (root, rel): folders covered by an empty read-only tmpfs
    environment: tuple = ()  # (name, (root, rel)): git variables naming container places


def _repository_refused(reason):
    return WorkspaceRefused("the repository layout is refused: " + reason)


def _read_link(path, prefix, budget, *, dir_fd=None, identity=None):
    """One `<prefix> <path>` line from a git link file: a regular file, read without following links, at most 4 KiB."""
    budget.operation()
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC | getattr(os, 'O_NONBLOCK', 0),
                     dir_fd=dir_fd)
    except OSError:
        raise _repository_refused("a git link file cannot be read") from None
    with os.fdopen(fd, 'rb') as stream:
        info = os.fstat(stream.fileno())
        if identity is not None and (info.st_dev, info.st_ino) != identity:
            raise _repository_refused("a git back-link has the wrong identity")
        if not stat.S_ISREG(info.st_mode):
            raise _repository_refused("a git link is not a regular file")
        remaining = max(0, budget.limits.link_bytes - budget.link_bytes)
        raw = stream.read(min(GIT_LINK_MAX_BYTES, remaining) + 1)
        budget.read_bytes(len(raw))
    if len(raw) > GIT_LINK_MAX_BYTES:
        raise _repository_refused("a git link file is larger than 4 KiB")
    try:
        text = raw.decode()
    except UnicodeDecodeError:
        raise _repository_refused("a git link file is not plain text") from None
    lines = text.splitlines()
    if prefix:
        if len(lines) != 1 or not lines[0].startswith(prefix) or not lines[0][len(prefix):].strip():
            raise _repository_refused("a .git file is not a single 'gitdir:' line")
        value = lines[0][len(prefix):].strip()
    else:
        if len(lines) != 1 or not lines[0].strip():
            raise _repository_refused("a git commondir file is not a single line")
        value = lines[0].strip()
    if '\0' in value:
        raise _repository_refused("a git link names an invalid path")
    return value


def _rel(path, root):
    rel = Path(path).relative_to(root).as_posix()
    if rel != '.' and not _PLAIN_REL.fullmatch(rel):
        raise _repository_refused("a git link sits in a folder whose name has a comma, colon, backslash or control character")
    return '' if rel == '.' else rel


def _git_folder(link, base, workspace, state, owner, budget, *, label):
    """An outside git folder gets the workspace's own checks: allow root, owner stores, state root, bounded walk."""
    try:
        folder = budget.resolve(link)
        folder = _plain_path(folder, budget=budget)
    except WorkspaceRefused:
        raise
    except ValueError:
        raise _repository_refused(f"the {label} has an unusable path") from None
    if not folder.is_dir():
        raise _repository_refused(f"the {label} is not a folder")
    if folder == base or not folder.is_relative_to(base):
        raise _repository_refused(f"the {label} is outside the configured workspace_base")
    try:
        _safe_root(folder, owner)
    except ValueError:
        raise _repository_refused(f"the {label} is an owner credential or configuration location") from None
    if paths_overlap(folder, state, budget=budget):
        raise _repository_refused(f"the {label} overlaps the CoCoLo state root")
    if paths_overlap(folder, workspace, budget=budget):
        raise _repository_refused(f"the {label} overlaps the workspace")
    return folder


def _covered_place(place, mask, source):
    root, relative = (place, '') if isinstance(place, str) else place
    if root != mask[0]:
        return False
    if Path(relative).is_relative_to(Path(mask[1])):
        return True
    parts, mask_parts = Path(relative).parts, Path(mask[1]).parts
    if len(parts) < len(mask_parts):
        return False
    # Compare the actual directory at the mask's depth. Case aliases resolve to the same
    # inode, while differently cased directories on a case-sensitive filesystem stay distinct.
    base = Path(source)
    for _part in parts:
        base = base.parent
    identity = _identity(base / mask[1])
    return identity is not None and identity == _identity(base.joinpath(*parts[:len(mask_parts)]))


def _mask(plan, kind, place):
    # Discovery order cannot let a later bind reveal a previously hidden registration (or vice versa).
    if any(_covered_place(target, place, source) for target, source in plan['binds']):
        raise _repository_refused("a git bind would expose a hidden or masked place")
    if place not in plan[kind]:
        plan[kind].append(place)
    if len(plan['masks']) + len(plan['hidden']) > MAX_REPOSITORY_MASKS:
        raise _repository_refused(f"more than {MAX_REPOSITORY_MASKS} git links would need masking")


def _readonly(plan, root, folder, workspace):
    place = (root, _rel(folder, workspace))
    if any(_covered_place(place, mask, folder) for mask in (*plan['hidden'], *plan['masks'])):
        raise _repository_refused("a git bind would expose a hidden or masked place")
    bind = (place, str(folder))
    if bind not in plan['binds']:
        plan['binds'].append(bind)
    if len(plan['binds']) > MAX_REPOSITORY_MASKS:
        raise _repository_refused("too many read-only git mounts")


def _metadata_visit(plan, root, base):
    def visit(entry, folder, fd):
        if entry.name == 'worktrees' and entry.is_symlink():
            raise _repository_refused("worktree registrations cannot be symbolic links")
        if entry.name == 'worktrees' and entry.is_dir(follow_symlinks=False):
            _mask(plan, 'hidden', (root, _rel(folder / entry.name, base)))
            return False  # Nothing under the empty mask is exposed or needs walking.
    return visit


def _linked_git(workspace, link, base, state, owner, budget, plan, identity, protected=frozenset()):
    """Only the main repository's .git/worktrees/<name> with a reciprocal inode proof is admitted."""
    private = _git_folder(link, base, workspace, state, owner, budget, label="git folder")
    value = _read_link(private / 'commondir', '', budget)
    common = _git_folder(value if os.path.isabs(value) else private / value, base, workspace, state, owner,
                         budget, label="git common folder")
    if (common.name != '.git' or private.parent.name != 'worktrees'
            or _identity(private.parent.parent) != _identity(common)
            or _identity(common / 'worktrees' / private.name) != _identity(private)):
        raise _repository_refused("the git folder is not this repository's linked worktree")
    backlink = _read_link(private / 'gitdir', '', budget)
    backpath = budget.resolve(private / backlink)
    if backpath != workspace / '.git' or _identity(backpath) != identity:
        raise _repository_refused("the git back-link does not identify this workspace")
    reciprocal = _read_link(backpath, 'gitdir:', budget, identity=identity)
    if _identity(budget.resolve(backpath.parent / reciprocal)) != _identity(private):
        raise _repository_refused("the workspace link does not identify its git folder")
    _mask(plan, 'masks', ('dir', 'gitdir'))
    if os.path.isabs(value):
        _mask(plan, 'masks', ('dir', 'commondir'))
    _walk(common, budget, _metadata_visit(plan, 'common', common), protected)
    _walk(private, budget, _metadata_visit(plan, 'dir', private), protected)
    plan['binds'] += [('common', str(common)), ('dir', str(private))]
    plan['environment'] += [('GIT_DIR', ('dir', '')), ('GIT_COMMON_DIR', ('common', '')),
                            ('GIT_WORK_TREE', ('workspace', ''))]


def _protected_files(state, budget):
    """(device, inode) of every regular file under the login and marker folders (D1229), without following links."""
    found = set()
    for folder in (Path(state) / 'logins', Path(state) / 'login-locks'):
        if not folder.is_dir() or folder.is_symlink():
            continue
        for current, directories, files in os.walk(folder, followlinks=False):
            budget.check_time()
            for name in files:
                budget.count(name)
                info = os.lstat(os.path.join(current, name))
                if stat.S_ISREG(info.st_mode):
                    found.add((info.st_dev, info.st_ino))
    return frozenset(found)


def _workspace_git(workspace, base, state, owner, budget, plan, protected=frozenset()):
    git_roots = []

    def visit(entry, folder, fd):
        here = folder / entry.name
        if entry.name == 'worktrees':
            if '.git' in here.relative_to(workspace).parts or any(here.is_relative_to(p) for p in git_roots):
                if entry.is_symlink():
                    raise _repository_refused("worktree registrations cannot be symbolic links")
                if entry.is_dir(follow_symlinks=False):
                    _mask(plan, 'hidden', ('workspace', _rel(here, workspace)))
                    return False
        if entry.name != '.git':
            return
        if entry.is_symlink():
            raise _repository_refused("a .git entry is a symbolic link")
        if entry.is_dir(follow_symlinks=False):
            _readonly(plan, 'workspace', here, workspace)
            git_roots.append(here)
            return
        if not entry.is_file(follow_symlinks=False):
            raise _repository_refused("a .git entry is not a folder or a regular file")
        info = entry.stat(follow_symlinks=False)
        identity = (info.st_dev, info.st_ino)
        value = _read_link(entry.name, 'gitdir:', budget, dir_fd=fd, identity=identity)
        target = budget.resolve(folder / value)
        inside = target != workspace and target.is_relative_to(workspace)
        if inside:
            if not target.is_dir():
                raise _repository_refused("a .git file names something that is not a folder")
            _readonly(plan, 'workspace', target, workspace)
            git_roots.append(target)
            if not os.path.isabs(value):
                _readonly(plan, 'workspace', here, workspace)
                return
        _mask(plan, 'masks', ('workspace', _rel(here, workspace)))
        if folder == workspace:
            if inside:
                plan['environment'] += [('GIT_DIR', ('workspace', _rel(target, workspace))),
                                        ('GIT_WORK_TREE', ('workspace', ''))]
            else:
                plan['linked'] = (folder / value, identity)

    _walk(workspace, budget, visit, protected)
    # A relative gitdir can precede its link in directory order. Recheck it as metadata so all modules' worktrees
    # are hidden regardless of discovery order; the same operation/name/time budget covers both passes.
    for folder in dict.fromkeys(git_roots):
        _walk(folder, budget, _metadata_visit(plan, 'workspace', workspace), protected)
    if 'linked' in plan:
        link, identity = plan.pop('linked')
        _linked_git(workspace, link, base, state, owner, budget, plan, identity, protected)
    budget.check_time()


def workspace_plan(path, owner_home=None, *, workspace_base=None, state_root=None):
    """S20-4a/6a workspace checks plus GL-CON-3b (bounded walk) and GL-CON-3c (repository layout)."""
    budget = _Budget(WALK_LIMITS)
    path = _plain_path(path, budget=budget)
    owner = os_owner_home(budget=budget) if owner_home is None else _plain_path(owner_home, budget=budget)
    if workspace_base is None or state_root is None:
        raise ValueError("configured workspace_base and CoCoLo state root are required")
    base, state = _plain_path(workspace_base, budget=budget), _plain_path(state_root, budget=budget)
    if path == base or not path.is_relative_to(base):
        raise ValueError("the workspace must be inside the configured workspace_base")
    _safe_root(path, owner)
    _safe_root(state, owner)
    if paths_overlap(path, state, budget=budget):
        raise ValueError("the workspace and CoCoLo state root must not overlap")
    plan = {'binds': [], 'masks': [], 'hidden': [], 'environment': []}
    _workspace_git(path, base, state, owner, budget, plan, _protected_files(state, budget))
    return WorkspacePlan(path, *(tuple(plan[key]) for key in ('binds', 'masks', 'hidden', 'environment')))


def safe_workspace(path, owner_home=None, *, workspace_base=None, state_root=None):
    return workspace_plan(path, owner_home, workspace_base=workspace_base, state_root=state_root).path


def _private_directory(path, *, create=False):
    if create:
        try:
            path.mkdir(mode=0o700)
        except FileExistsError:
            pass
    info = path.lstat()
    if (
        not stat.S_ISDIR(info.st_mode)
        or info.st_uid != os.getuid()
        or stat.S_IMODE(info.st_mode) != 0o700
        or path.resolve() != path
    ):
        raise ValueError("CoCoLo login folders must be owned, 0700 and without symlinks")


@dataclass(frozen=True)
class Login:
    state_root: Path
    owner_home: Path = field(repr=False)
    provider: str
    name: str
    path: Path
    writer: object = field(default=None, repr=False, compare=False)


def validate_login(login, *, require_writer=False):
    if type(login) is not Login or login.provider not in PROVIDERS or not _NAME.fullmatch(login.name):
        raise ValueError("a selected CoCoLo login is required")
    _safe_root(_plain_path(login.state_root), _plain_path(login.owner_home))
    expected = login.state_root / "logins" / login.provider / login.name
    if login.path != expected:
        raise ValueError("the login is outside its CoCoLo layout")
    for folder in (login.state_root, login.state_root / "logins", login.path.parent, login.path):
        _private_directory(folder)
    if require_writer and (not isinstance(login.writer, LoginLease) or not login.writer.active):
        raise ValueError("the CoCoLo login has no active writer lease")
    return login


def login_mount(login):
    validate_login(login)
    return str(login.path), HOME + "/." + login.provider, True


def validate_extra_environment(extra):
    from .process_tree import RUN_TAG_VARIABLE

    if any(name not in EXTRA_ENVIRONMENT | PROXY_ENVIRONMENT | {RUN_TAG_VARIABLE, CHILD_SESSION_ENVIRONMENT}
           for name in extra):
        raise ValueError("only CoCoLo lifecycle environment markers may be supplied")
    if CHILD_SESSION_ENVIRONMENT in extra and extra[CHILD_SESSION_ENVIRONMENT] != "1":
        raise ValueError("the child-session marker is only ever 1")
    for name in PROXY_ENVIRONMENT & extra.keys():
        value = extra[name]
        if name.lower() == "no_proxy":
            if value != "localhost,127.0.0.1,::1":
                raise ValueError("only the run proxy bypass list is allowed")
        elif not isinstance(value, str) or not re.fullmatch(r"http://[0-9.]+:[0-9]{1,5}", value):
            raise ValueError("only a numeric run proxy endpoint is allowed")
    if any(not isinstance(value, str) or "\0" in value for value in extra.values()):
        raise ValueError("invalid lifecycle environment value")


def child_environment(provider, extra=None):
    if provider is not None and provider not in PROVIDERS:
        raise ValueError("unknown installed login provider")
    extra = {} if extra is None else dict(extra)
    validate_extra_environment(extra)
    settings = (
        ("credential.helper", ""),
        ("credential.interactive", "false"),
        ("protocol.allow", "never"),
        ("protocol.file.allow", "always"),
        ("core.hooksPath", "/dev/null"),
    )
    env = {
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_CONFIG_GLOBAL": "/dev/null",
        "GIT_CONFIG_SYSTEM": "/dev/null",
        "GIT_TERMINAL_PROMPT": "0",
        "GIT_ALLOW_PROTOCOL": "file",
        "GIT_CONFIG_COUNT": str(len(settings)),
        "GIT_ASKPASS": "/bin/false",
        "SSH_ASKPASS": "/bin/false",
        "XDG_CONFIG_HOME": HOME + "/.config",
        "XDG_CACHE_HOME": HOME + "/.cache",
        "CODEX_HOME": HOME + "/.codex",
        "CLAUDE_CONFIG_DIR": HOME + "/.claude",
    }
    for i, (key, value) in enumerate(settings):
        env[f"GIT_CONFIG_KEY_{i}"], env[f"GIT_CONFIG_VALUE_{i}"] = key, value
    return {**env, **extra}


@dataclass(frozen=True)
class ChildPlan:
    command: tuple
    environment: dict
    mount: None
    login: Login
    stdin_data: bytes | None = field(default=None, repr=False)


class LoginLease:
    def __init__(self, fd, handle, *, selection=None):
        self._fd, self.handle = fd, handle
        self._selection, self._pid = selection, os.getpid()
        self._container = None
        self._guard = threading.Lock()
        self._predecessor = self._successor = None

    @property
    def active(self):
        return self._fd is not None

    def reserve_successor(self):
        """Keep the same OS writer lock across proven-dead predecessor cleanup.

        dup shares the locked open-file description; closing either unused holder
        cannot unlock the other. The successor cannot claim while the old holder lives.
        """
        with self._guard:
            if not self.active or self._container is None:
                raise ValueError('a successor needs an active container writer')
            if self._successor is not None and self._successor.active:
                raise ValueError('the writer already has a reserved successor')
            successor = LoginLease(os.dup(self._fd), None)
            successor._guard = self._guard
            successor._predecessor = self
            self._successor = successor
            return successor

    def predecessor_active(self):
        with self._guard:
            return self._predecessor is not None and self._predecessor.active

    def claim(self, identity):
        with self._guard:
            if (not self.active or self._container is not None
                    or self._predecessor is not None and self._predecessor.active):
                raise ValueError("the login lease is inactive or already assigned to a container")
            # Durable ownership lets a restarted runtime clear ONLY this container's marker.
            # Write before create; an intent with no engine effect is recoverable by the same stop.
            os.ftruncate(self._fd, 0)
            os.pwrite(self._fd, ("container:" + identity + "\n").encode(), 0)
            os.fsync(self._fd)
            self._container = identity
            self._predecessor = None

    def finish(self, *, gone):
        with self._guard:
            if gone is True and self._fd is not None:
                fd = self._fd
                try:
                    if self._predecessor is None or not self._predecessor.active:
                        os.ftruncate(fd, 0)
                        os.fsync(fd)
                finally:
                    self._fd = None
                    os.close(fd)


class LoginStore:
    def __init__(self, state_root, *, owner_home=None):
        self.owner_home = os_owner_home() if owner_home is None else _plain_path(owner_home)
        self.root = _safe_root(_plain_path(state_root), self.owner_home)
        # Never mkdir parents through an owner store or silently adopt a public state folder.
        _private_directory(self.root, create=True)
        _private_directory(self.root / "logins", create=True)
        _private_directory(self.root / "login-locks", create=True)

    def login(self, provider, name):
        if provider not in PROVIDERS or not isinstance(name, str) or not _NAME.fullmatch(name):
            raise ValueError("unknown provider or invalid CoCoLo login name")
        base = self.root / "logins" / provider
        _private_directory(base, create=True)
        _private_directory(base / name, create=True)
        return validate_login(Login(self.root, self.owner_home, provider, name, base / name))

    def reserve(self, provider, name):
        """Nonblocking writer reservation BEFORE admission takes a slot.

        An empty, OS-locked marker is intentional: death before dispatch has no child to recover.
        `start`/`claim` durably mark actual use before any container effect.
        """
        selected = self.login(provider, name)
        # The trusted proxy refreshes credentials; its writer is held for the whole workload custody.
        lock_root = self.root / "login-locks"
        _private_directory(lock_root)
        lock = f"{selected.provider}-{name}.lock"
        # Distinguish an existing lock from one created after the initial check. A competing creator owns the latter.
        try:
            os.lstat(lock_root / lock)
            fresh = False
        except FileNotFoundError:
            fresh = True
        fresh_note = _note_for(self.root / RECONCILE_FOLDER, lock) if fresh else None
        fresh_note_identity = _note_identity(self.root / RECONCILE_FOLDER, lock[:-len('.lock')] + '.json') if fresh else None
        if fresh:
            if _refused(lock_root / lock):
                raise LoginBusy("this CoCoLo login waits for the owner's reconciliation (see status)")
            try:
                fd = os.open(lock_root / lock, os.O_RDWR | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600)
            except FileExistsError as error:
                raise LoginBusy("another writer created this CoCoLo login reservation") from error
        else:
            fd = os.open(lock_root / lock, os.O_RDWR | os.O_NOFOLLOW | os.O_CLOEXEC)
        try:
            info = os.fstat(fd)
            if info.st_mode & stat.S_ISVTX:
                raise LoginBusy("this CoCoLo login waits for the owner's reconciliation of its lock file (see status)")
            if not _safe_lock(info):
                raise ValueError("unsafe CoCoLo login writer lock")
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError as error:
                raise LoginBusy("this CoCoLo login already has a writer") from error
            with _refusal_guard(lock_root):
                # Metadata sampled before flock cannot authorize use: another recovery may
                # have refused the inode while we waited to acquire it.
                info = os.fstat(fd)
                if _refused(lock_root / lock) or info.st_mode & stat.S_ISVTX:
                    raise LoginBusy("this CoCoLo login waits for the owner's reconciliation (see status)")
                if not _safe_lock(info):
                    raise ValueError("unsafe CoCoLo login writer lock")
                if os.pread(fd, 16, 0):
                    raise LoginBusy("the login has an unsettled writer; prove its container gone before recovery")
                folder = self.root / RECONCILE_FOLDER
                if fresh:
                    # The owner deleted the noted lock file (their reconciliation): its note is stale, even if this new
                    # file got the old inode number.
                    _unlink_stale_note(folder, lock[:-len('.lock')] + '.json', expected=fresh_note,
                                       expected_identity=fresh_note_identity)
                elif _waits_for_owner(_note_for(folder, lock), info, fd):
                    raise LoginBusy("this CoCoLo login waits for the owner's reconciliation of its lock file (see status)")
                if _refused(lock_root / lock):
                    raise LoginBusy("this CoCoLo login waits for the owner's reconciliation (see status)")
                return replace(selected, writer=LoginLease(fd, None, selection=(self.root, provider, name)))
        except BaseException:
            os.close(fd)
            raise

    def start(self, adapter: ContainerProviderAdapter, name, *, login=False, request=None, run, reserved=None):
        selected = self.reserve(adapter.provider_id, name) if reserved is None else validate_login(reserved, require_writer=True)
        lease = selected.writer
        try:
            if selected.state_root != self.root or (selected.provider, selected.name) != (adapter.provider_id, name):
                raise ValueError('the reserved login does not match this dispatch')
            if reserved is None:
                os.pwrite(lease._fd, b"active\n", 0)
                os.fsync(lease._fd)
            if login:
                command = adapter.container_login_command()
            else:
                # Trusted selection is control-side input, never a request field or child environment path.
                container_options = {'container_home': selected.path} if selected.provider == 'codex' else {}
                command = adapter.container_command(request, **container_options)
            stdin_data = None if login else adapter.container_stdin(request)
            launch = child_launch(selected.provider, command, child_environment(selected.provider),
                                  purpose='login' if login else 'model', path='container', container_home=selected.path)
            plan = ChildPlan(tuple(launch.argv), launch.environment, None, selected, stdin_data)
            handle = run(plan)
        except BaseException as error:
            refusal = getattr(error, "refusal", None)
            cleanup = getattr(refusal, "cleanup", None)
            if (
                lease._container is not None
                and not (cleanup is not None and cleanup.gone)
            ):
                error.login_lease = lease  # caller retains custody and retries stop; never unlock on unknown
            else:
                lease.finish(gone=True)  # transport contract: exception means no create/effect
            raise
        lease.handle = handle
        return lease

    # -- S26 go-live U2 (GL-ID-1): the trusted account identity of each CoCoLo login.
    @contextmanager
    def _identity_paths(self, provider, name, *, create=False):
        # Validate without login(): even a missing login/identity lookup must create nothing.
        if provider not in PROVIDERS or not isinstance(name, str) or not _NAME.fullmatch(name):
            raise ValueError("unknown provider or invalid CoCoLo login name")
        folder = self.root / IDENTITY_FOLDER
        _private_directory(folder, create=create)
        # Lock the stable directory inode across both records, across store instances and processes.
        # Reads open the existing directory only; a missing directory remains an unbound identity.
        fd = os.open(folder, os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC)
        try:
            mode = fcntl.LOCK_EX if create else fcntl.LOCK_SH
            deadline = time.monotonic() + IDENTITY_LOCK_SECONDS
            while True:
                try:
                    fcntl.flock(fd, mode | fcntl.LOCK_NB)
                    break
                except BlockingIOError:
                    remaining = deadline - time.monotonic()
                    if remaining <= 0:
                        raise IdentityLockBusy('trusted CoCoLo login identity is being updated') from None
                    time.sleep(min(0.005, remaining))
            stem = f"{provider}-{name}"
            yield folder / (stem + ".identity"), folder / (stem + ".held")
        finally:
            os.close(fd)

    @contextmanager
    def _identity_writer(self, provider, name, selected):
        """Pin the exact current writer through the mutation, including against concurrent finish()."""
        validate_login(selected, require_writer=True)
        lease = selected.writer
        expected = (self.root, provider, name)
        if ((selected.state_root, selected.provider, selected.name) != expected
                or type(lease) is not LoginLease or lease._selection != expected or lease._pid != os.getpid()):
            raise ValueError('identity binding requires the selected login current writer')
        with lease._guard:
            if not lease.active:
                raise ValueError('identity binding requires an active writer')
            lock_root = self.root / 'login-locks'
            _private_directory(lock_root)
            try:
                current = os.lstat(lock_root / f'{provider}-{name}.lock')
                held = os.fstat(lease._fd)
            except OSError:
                raise ValueError('identity binding requires the current writer marker') from None
            if (not _safe_lock(current) or not _safe_lock(held)
                    or (current.st_dev, current.st_ino) != (held.st_dev, held.st_ino)):
                raise ValueError('identity binding requires the current writer marker')
            yield

    def bind_identity(self, provider, name, fingerprint, *, selected=None):
        """Record the account the login is signed in as (the trusted side's observation, never a file a child can
        reach). A new binding ends an ordinary identity-mismatch hold on the login;
        a .pending fallback requires separate run reconciliation and is never removed here."""
        if not _valid_fingerprint(fingerprint):
            raise ValueError("an account fingerprint is a lowercase SHA-256 digest")
        with self._identity_writer(provider, name, selected), \
                self._identity_paths(provider, name, create=True) as (identity, held):
            _write_private(identity, fingerprint + "\n")
            try:
                os.unlink(held)
            except FileNotFoundError:
                pass

    def _invalidate_sign_in_identity(self, selected):
        """Durably forget the previous account BEFORE any credential mutation; retain mismatch holds."""
        with self._identity_writer(selected.provider, selected.name, selected), \
                self._identity_paths(selected.provider, selected.name, create=True) as (identity, held):
            try:
                identity.unlink()
            except FileNotFoundError:
                pass
            fd = os.open(identity.parent, os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC)
            try:
                os.fsync(fd)
            finally:
                os.close(fd)

    def bound_identity(self, provider, name):
        """The login's trusted account fingerprint, or None: unbound, held after a mismatch, or an unsafe or
        malformed record (never read as an identity)."""
        try:
            with self._identity_paths(provider, name) as (identity, held):
                if os.path.lexists(held) or os.path.lexists(held.with_suffix('.pending')):
                    return None
                value = _read_private(identity, 65)
        except (OSError, ValueError):
            return None
        if value is None or not value.endswith("\n") or not _valid_fingerprint(value[:-1]):
            return None
        return value[:-1]

    def hold_identity_mismatch(self, provider, name, *, container):
        """The login was observed signed in as another account than the admitted one: hold it (no admission until the
        owner signs it in again) and remember the run container for the owner's alert. The hold is written before the
        binding goes, so a crash in between still refuses."""
        if not isinstance(container, str) or not _CONTAINER.fullmatch(container):
            raise ValueError("a container name is required")
        with self._identity_paths(provider, name, create=True) as (identity, held):
            _write_private(held, "container:" + container + "\n")
            try:
                os.unlink(identity)
            except FileNotFoundError:
                pass

    def hold_identity_uncertain(self, provider, name, *, container, reconciliation=False):
        """Fail closed after the identity lock's retry budget is exhausted.

        The hold marker is atomic and durable without taking that contended lock. The
        identity record may remain, but bound_identity refuses while the marker exists.
        If the journal pending write failed, use a separate .pending file: bind_identity
        never unlinks it, even concurrently. The owner must reconcile the run before
        removing it; a new sign-in cannot supply the interrupted run's identity.
        """
        if provider not in PROVIDERS or not isinstance(name, str) or not _NAME.fullmatch(name):
            raise ValueError("unknown provider or invalid CoCoLo login name")
        if not isinstance(container, str) or not _CONTAINER.fullmatch(container):
            raise ValueError("a container name is required")
        folder = self.root / IDENTITY_FOLDER
        _private_directory(folder, create=True)
        suffix = 'pending' if reconciliation else 'held'
        _write_private(folder / f"{provider}-{name}.{suffix}", "container:" + container + "\n")

    def recover_container(self, name):
        """Caller has OS proof of death. Clear only its exact durable marker, never a live fd holder.

        Legacy `active` markers have no binding and remain refused for owner reconciliation. S26 review r1: one
        unsafe or vanished lock file is skipped (never cleared, so its login stays refused) and named in the
        returned tuple; it never stops the recovery of the other files.

        GL-ID-4 (U3): each skipped lock file that still exists is then noted for the owner (`RECONCILE_FOLDER`, one
        note per lock file) and status shows its reconciliation step until the owner has removed or replaced it
        (`reconciliation_steps`); a note whose lock is reconciled is removed here. U3 fix round 1: a lock file that
        already has a note about this very file (same device and inode), or whose note cannot be read, is skipped
        under flock before it is read, so it is never cleared or reused without the owner's reconciliation, even once
        its permissions or a transient I/O error recover. Every skip also persists an independent
        create-exclusive .refused record in login-locks before releasing custody, including when the note
        cannot be written. Neither chmod nor replacing/removing the lock reconciles that record: status
        names both files the owner must remove after checking for active runs. A malformed note never stops
        the recovery. A note that cannot be written raises ReconcileNoteError (an OSError whose plain message names the lock files) after
        every lock file was handled; the login stays refused either way.

        Fix round 2: synchronize an empty .recovering intent before inspecting a
        marker. Failed/interrupted intents refuse reservation and later recovery;
        only clean completion or synchronized .refused publication removes them.
        Process one marker at a time, retaining its flock and the directory guard
        through note publication. Record-only refusals also retry synchronization.
        """
        lock_root = self.root / 'login-locks'
        _private_directory(lock_root)
        expected = ('container:' + name + '\n').encode()
        skipped = {}
        unattributed = set()
        persistence_failed = set()
        note_errors = []
        # Snapshot names, not descriptors. Include records whose marker vanished.
        paths = {path.with_suffix('.lock') for path in lock_root.iterdir()
                 if _LOCK_FILE.fullmatch(path.name) or
                 path.suffix in ('.refused', '.recovering') and
                 _LOCK_FILE.fullmatch(path.with_suffix('.lock').name)}
        handled = set()
        for path in sorted(paths):
            fd = None
            try:
                try:
                    fd = os.open(path, os.O_RDWR | os.O_NOFOLLOW | os.O_CLOEXEC)
                    try:
                        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    except BlockingIOError:
                        continue
                    except OSError:
                        # No marker custody: publish under the directory guard,
                        # just as for an open failure; never touch this marker.
                        os.close(fd)
                        fd = None
                        skipped[path.name] = 'unreadable'
                except OSError:
                    skipped[path.name] = 'replaced'
                with _refusal_guard(lock_root):
                    marker = None
                    intent = path.with_suffix('.recovering')
                    try:
                        refused = _refused(path)
                        if refused:
                            unattributed.add(path.name)
                        if fd is None:
                            skipped.setdefault(path.name, 'replaced')
                            # Open/operational flock failure has no marker custody.
                            # Keep independent write-ahead refusal even if both
                            # permanent-record and note publication then fail.
                            _sync_refusal(intent)
                        elif refused:
                            info = os.fstat(fd)
                            skipped[path.name] = ('unsafe' if not _safe_lock(info)
                                                  and not info.st_mode & stat.S_ISVTX else 'unreadable')
                        else:
                            # Write-ahead custody: no marker inspection or mutation
                            # until this independent intent is synchronized. A crash
                            # or failed read leaves it for the next recovery, even
                            # when refusal/note publication and chmod all fail.
                            try:
                                _sync_refusal(intent)
                            except OSError:
                                persistence_failed.add(path.name)
                                raise
                            info = os.fstat(fd)
                            known = _note_for(self.root / RECONCILE_FOLDER, path.name)
                            if not _safe_lock(info) or _waits_for_owner(known, info, fd):
                                skipped[path.name] = ('unsafe' if not _safe_lock(info)
                                                      and not info.st_mode & stat.S_ISVTX else 'unreadable')
                            else:
                                marker = os.pread(fd, len(expected) + 1, 0)
                                # Ignore only our own fresh write-ahead intent.
                                if _refused(path, recovering=False):
                                    skipped[path.name] = 'unreadable'
                                elif marker == expected:
                                    os.ftruncate(fd, 0)
                                    os.fsync(fd)
                            if path.name not in skipped:
                                _finish_recovery_intent(intent)
                    except OSError:
                        skipped[path.name] = 'unreadable'
                    if path.name in skipped:
                        try:
                            _persist_refusal(path)
                            # A synchronized permanent refusal replaces the intent.
                            _finish_recovery_intent(intent)
                        except OSError:
                            persistence_failed.add(path.name)
                            if fd is not None:
                                if marker == expected:
                                    try:
                                        os.pwrite(fd, marker, 0)
                                        os.fsync(fd)
                                    except OSError:
                                        pass
                                try:
                                    os.fchmod(fd, os.fstat(fd).st_mode | stat.S_ISVTX)
                                    os.fsync(fd)
                                except OSError:
                                    pass
                    # Publish the note before releasing this marker's flock. Limit
                    # stale-note cleanup to this marker, preserving other notes.
                    notes = _noted(self.root / RECONCILE_FOLDER)
                    try:
                        self._note_skipped(lock_root, name,
                                           {path.name: skipped[path.name]} if path.name in skipped else {},
                                           None if notes is None else
                                           {key: value for key, value in notes.items() if key == path.name},
                                           unattributed=unattributed)
                    except ReconcileNoteError as error:
                        note_errors.append(str(error))
                    handled.add(path.name)
            finally:
                if fd is not None:
                    os.close(fd)
        # Notes for absent/reconciled markers still need their ordinary cleanup.
        with _refusal_guard(lock_root):
            notes = _noted(self.root / RECONCILE_FOLDER)
            self._note_skipped(lock_root, name, {},
                               None if notes is None else
                               {key: value for key, value in notes.items() if key not in handled})
        if persistence_failed:
            raise ReconcilePersistenceError(
                'CoCoLo login refusal could not be synchronized for ' + ', '.join(sorted(persistence_failed))
                + '; logins stay refused; login custody must be retried before settlement')
        if note_errors:
            raise ReconcileNoteError('; '.join(note_errors))
        return tuple(skipped)

    def _note_skipped(self, lock_root, container, skipped, notes, *, unattributed=()):
        """GL-ID-4: one owner note per skipped lock file that still exists; stale notes of reconciled locks go."""
        folder = self.root / RECONCILE_FOLDER
        if not skipped and not os.path.lexists(folder):
            return
        failed = []  # (lock file name, whether status still sees it without a note)
        try:
            _private_directory(folder, create=True)
            writable = True
        except (OSError, ValueError):
            writable = False
        for lock, reason in skipped.items():
            try:
                info = os.lstat(lock_root / lock)
            except FileNotFoundError:
                continue  # gone: nothing refuses this login any more
            except OSError:
                info = None
            identity = (None, None) if info is None else (info.st_dev, info.st_ino)
            birth = None if info is None else _birth(info, lock_root / lock)
            known = None if notes is None else notes.get(lock)
            if type(known) is dict and known['device'] is not None and info is not None \
                    and _same_lock(known, info, lock_root / lock):
                continue
            if type(known) is dict and known['device'] is None and identity == (None, None):
                continue  # the same file is already noted: its first container and reason stay
            note = {'version': 1, 'lock': lock, 'reason': reason,
                    'container': container if (lock not in unattributed and isinstance(container, str)
                                               and _CONTAINER.fullmatch(container))
                    else 'unknown', 'at_ms': time.time_ns() // 1_000_000, 'device': identity[0],
                    'inode': identity[1], 'birth': birth}
            try:
                if not writable:
                    raise OSError('the login reconciliation folder is not a private folder')
                _write_note(folder, lock[:-len('.lock')] + '.json', note)
            except OSError:
                failed.append((lock, _refused(lock_root / lock) or info is not None and not _safe_lock(info)))
        for lock, note in (notes or {}).items():
            if lock in skipped or type(note) is not dict or not _reconciled(lock_root / lock, note):
                continue
            try:
                (folder / (lock[:-len('.lock')] + '.json')).unlink()
            except FileNotFoundError:
                pass
        if failed:
            raise _note_failure(lock_root, failed)


class TrustedIdentitySource:
    """VM control-side interface, never workload output or owner-home cached identity.

    A provider implementation must authenticate the account of this selected credential and return its
    admission fingerprint. The explicit owner VM command supplies the provider implementation; this default observes nothing.
    """

    def observe(self, selected):
        return None


class VMLoginController:
    """Trusted VM sign-in transaction; provider implementations are supplied by the owner VM command.

    commit_credentials is a trusted synchronous VM-side operation, supplied by the owner sign-in
    integration, never by the workload. It returns exactly True only after credential persistence succeeds
    and all credential writers stop. Its return value is not identity evidence. No container route calls this.
    """

    def __init__(self, store, *, identity_source=None):
        self.store = store
        self.identity_source = TrustedIdentitySource() if identity_source is None else identity_source
        # H-N20 fix r2 G3: True once this controller holds the selected writer, so the owner entry never reports a
        # later unexpected error as an open/reserve failure.
        self.reserved = False

    def sign_in(self, provider, name, *, commit_credentials):
        self.reserved = False  # acceptance correction: never stale when a controller is reused
        selected = self.store.reserve(provider, name)
        self.reserved = True
        try:
            result = self._sign_in_selected(provider, name, selected, commit_credentials)
        finally:
            try:
                selected.writer.finish(gone=True)
                released = True
            except Exception:
                # H-N20 F3: the lease closes its descriptor even when clearing the lock fails; never pass the raw error.
                released = False
        if not released:
            return result + " Its login writer could not be released cleanly; check this login's status before using it."
        return result

    def _sign_in_selected(self, provider, name, selected, commit_credentials):
        try:
            try:
                self.store._invalidate_sign_in_identity(selected)
            except Exception:
                return 'CoCoLo sign-in could not start; credentials were not changed.'
            if commit_credentials(selected) is not True:
                return self._unbound_unless_superseded(provider, name, 'CoCoLo sign-in did not complete; the login is unbound.')
            # Recheck after the trusted persistence operation and again atomically at publication.
            with self.store._identity_writer(provider, name, selected):
                pass
            fingerprint = self.identity_source.observe(selected)
            if not _valid_fingerprint(fingerprint):
                return self._unbound_unless_superseded(
                    provider, name, 'CoCoLo sign-in identity is unobservable; the login is unbound.')
            try:
                self.store.bind_identity(provider, name, fingerprint, selected=selected)
            except ValueError:
                # Refused before anything was written: this sign-in no longer holds the selected writer, so a later
                # sign-in may already have bound the login (D1332). Never claim 'unbound' without checking.
                return self._unbound_unless_superseded(
                    provider, name, 'CoCoLo sign-in completion failed; the login is unbound.')
            except Exception:
                # D1329: the binding may already be written (a later step such as the folder sync failed). Forget it
                # while this writer is still held, so 'unbound' is true; if even that fails, say the state is uncertain.
                try:
                    self.store._invalidate_sign_in_identity(selected)
                except Exception:
                    return ('CoCoLo sign-in identity could not be confirmed as recorded or removed; sign in to this '
                            'login again before using it.')
                return 'CoCoLo sign-in identity could not be recorded; the login is unbound.'
            return 'CoCoLo sign-in identity is bound.'
        except Exception:
            # Provider errors may contain credentials. Do not return or chain them to owner-facing output.
            return self._unbound_unless_superseded(provider, name, 'CoCoLo sign-in completion failed; the login is unbound.')

    def _unbound_unless_superseded(self, provider, name, unbound_message):
        # D1332: this sign-in wrote no binding of its own (its start removed any earlier one). 'Unbound' is said only
        # when the login really has no binding; a later sign-in that took over may have bound it meanwhile.
        try:
            bound = self.store.bound_identity(provider, name)
        except Exception:
            return ("CoCoLo sign-in did not record an identity, and this login's binding could not be read; check "
                    'its status before using it.')
        if bound is None:
            return unbound_message
        return ('CoCoLo sign-in did not record an identity; a later sign-in of this login holds its current '
                'binding.')


class TrustedCredentialPersistence:
    """H-N20 data-free contract: the trusted VM-side store of the selected login's credentials (D1325).

    A provider implementation persists the credentials of the owner's sign-in for `selected` (holding its writer) and
    returns exactly True only after persistence succeeded and every credential writer stopped. Its result is never
    identity evidence. The owner VM command supplies the provider implementation (H-U21-B-1); this
    default stays unavailable, so callers without explicit trusted persistence remain switched off.
    """

    available = False

    def commit(self, selected):
        return False


# H-N20: the owner VM sign-in entry never runs inside a CoCoLo child or any container; a marker whose absence cannot be
# confirmed counts as present (child_launch._marker_present).
SIGN_IN_CONTAINMENT_MARKERS = (CHILD_CONTAINMENT_FILE, '/run/.containerenv', '/.dockerenv')


def _sign_in_contained():
    if CHILD_SESSION_ENVIRONMENT in os.environ:
        return True
    return any(_marker_present(path) for path in SIGN_IN_CONTAINMENT_MARKERS)


def owner_vm_sign_in(state_root, provider, name, *, persistence=None, identity_source=None):
    """H-N20 / H-U21-B-1: the owner's VM sign-in entry, the only production caller of VMLoginController.sign_in.

    It runs on the trusted VM side for one selected CoCoLo login. `persistence` and `identity_source` are the provider's
    trusted implementations from the owner VM command; with the defaults the entry refuses before reserving anything. The
    controller reserves the selected writer, forgets the old account, commits the credentials, observes the account and
    binds through the lease-checked binder; this entry adds no binding of its own. Returns a plain owner message.
    """
    if _sign_in_contained():
        return ('CoCoLo sign-in runs only on the trusted VM side, not from a CoCoLo child or container; '
                'nothing was changed.')
    if provider not in PROVIDERS or not isinstance(name, str) or not _NAME.fullmatch(name):
        return 'CoCoLo sign-in needs a known provider and a valid CoCoLo login name; nothing was changed.'
    persistence = TrustedCredentialPersistence() if persistence is None else persistence
    try:
        available = getattr(persistence, 'available', False) is True
    except Exception:
        # H-N20 F3: an unreadable availability is not availability; its error may carry provider detail. Its cause is
        # unknown, so the message names none (independent decision correction).
        return (f'CoCoLo sign-in for {provider} could not confirm that its trusted credential persistence is available; '
                'nothing was changed.')
    if not available:
        return (f'CoCoLo sign-in for {provider} is not available yet: its trusted credential persistence waits for the '
                'live sign-in facts; nothing was changed.')
    # Provider-specific global custody comes before the selected identity can be
    # invalidated. A failed preflight leaves every existing binding intact.
    try:
        prepare = getattr(persistence, 'prepare', None)
        if prepare is not None:
            prepare()
    except Exception:
        return ('CoCoLo sign-in could not prepare private staging; no credential or binding was changed. '
                'Wait for any active sign-in to finish. Stop and reconcile previous writers before removing '
                'retained .vm-signin-* folders in the state root, then try again.')
    controller = None
    try:
        controller = VMLoginController(LoginStore(state_root), identity_source=identity_source)
        return controller.sign_in(provider, name, commit_credentials=persistence.commit)
    except Exception as error:
        # The raw error is never shown (provider errors may carry credentials).
        if controller is not None and controller.reserved:
            # H-N20 fix r2 G3: sign_in answers its own failures, so this is unexpected; credentials or the binding may
            # have changed. sign_in's finally has already tried to release the writer.
            return ('CoCoLo sign-in stopped unexpectedly after it reserved this login; its credentials or binding may '
                    'have changed. Check its status and sign in to this login again before using it.')
        # Opening the store or reserving the writer failed: no credential or binding was touched, but on a fresh store
        # LoginStore()/reserve() may already have made the login folders or an empty writer lock file (fix r2 G1).
        if isinstance(error, LoginBusy):
            # LoginBusy proves only that this reservation failed: a held lock, an unsettled writer, a pending owner
            # reconciliation, or a lock file another creator made (and may already have released). Name no holder.
            return ('This CoCoLo login could not be reserved: another writer may hold or have claimed it, or recovery or '
                    'your reconciliation may be needed; no sign-in started and no credential or binding was changed. '
                    'Check its status and try again.')
        return ('CoCoLo sign-in could not open or reserve this login; no sign-in started and no credential or binding '
                'was changed (an empty login folder or writer lock file may remain). Check this login\'s status and '
                'try again.')


class ReconcileNoteError(OSError):
    """GL-ID-4 fix round 1 (T1 d): an owner reconciliation note could not be written. Its plain message names the
    lock files, says each login stays refused, and says which of them status cannot show without a note."""


class ReconcilePersistenceError(ReconcileNoteError):
    """Refusal durability is unconfirmed: retain the journal's login custody."""


# GL-ID-4 (S26 go-live U3, BLK-13): a login whose writer lock recovery had to skip is noted beside `login-locks`, one
# owner-only note per lock file, and shown in status with the owner's reconciliation step. Never guessed away: only a
# lock file the owner removed, or replaced by a safe file of its own (another inode), ends the step.
RECONCILE_FOLDER = 'login-reconcile'
MAX_RECONCILE_NOTE_BYTES = 1024
# Fix round 1 (M2): status lists EVERY outstanding step in `login_reconciliation`; at most this many are also owner
# alerts, followed by one line that says how many more there are.
MAX_RECONCILE_ALERTS = 16
_LOCK_FILE = re.compile(r'(claude|codex)-([a-zA-Z0-9][a-zA-Z0-9_-]{0,63})\.lock')
_NOTE_FILE = re.compile(r'((?:claude|codex)-[a-zA-Z0-9][a-zA-Z0-9_-]{0,63})\.json')
_CONTAINER = re.compile(r'[a-zA-Z0-9][a-zA-Z0-9_.-]{0,127}')
_NOTE_FIELDS = frozenset({'version', 'lock', 'reason', 'container', 'at_ms', 'device', 'inode', 'birth'})
_LEGACY_NOTE_FIELDS = _NOTE_FIELDS - {'birth'}  # written before GL-ID-4R: no creation time, so fail closed
_SKIP_WORDS = {
    'unsafe': 'the lock file is no longer a private file owned by you: its permissions, owner or links were changed, '
              'or something else was put in its place',
    'unreadable': 'the lock file could not be read or cleared',
    'replaced': 'the lock file was replaced while it was being checked',
    'unconfirmed': 'its earlier reconciliation note could not be read, so CoCoLo cannot tell whether this lock file '
                   'was already left for you',
}
_UNTRUSTED = object()  # a note (or the notes folder) that exists but cannot be trusted


def _refused(lock, *, recovering=True):
    """Existence alone refuses; unreadable, linked or malformed signals never grant use.

    A record is deliberately independent of inode/birth/mode: backups may assign new
    inodes and permission normalization may remove sticky. Only the owner removes it.
    """
    for suffix in (('.refused', '.recovering') if recovering else ('.refused',)):
        try:
            os.lstat(lock.with_suffix(suffix))
        except FileNotFoundError:
            continue
        except OSError:
            return True
        return True
    return False


@contextmanager
def _refusal_guard(lock_root):
    """Stable guard also serializes open-failure publication with final authorization.

    Marker flock is acquired first when one exists. No caller waits for a marker
    while holding this directory lock. The private directory is never replaced
    by CoCoLo and is outside all workload mounts.
    """
    try:
        fd = os.open(lock_root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC)
    except OSError as error:
        raise ReconcilePersistenceError('CoCoLo login refusal directory is unavailable; login custody stays held') from error
    try:
        try:
            info = os.fstat(fd)
            if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid() or stat.S_IMODE(info.st_mode) != 0o700:
                raise ReconcilePersistenceError('CoCoLo login refusal directory is untrusted; login custody stays held')
            fcntl.flock(fd, fcntl.LOCK_EX)
        except OSError as error:
            raise ReconcilePersistenceError('CoCoLo login refusal guard is unavailable; login custody stays held') from error
        yield
    finally:
        os.close(fd)


def _persist_refusal(lock):
    """Retry synchronization on EEXIST; existing unsafe objects still refuse use."""
    _sync_refusal(lock.with_suffix('.refused'))


def _sync_refusal(path):
    """Synchronize an empty private refusal or write-ahead custody record."""
    try:
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600)
    except FileExistsError:
        # Never replace an existing object or follow a link. A normal earlier
        # record might have survived a failed fsync and must be synchronized now.
        info = os.lstat(path)
        if not _safe_lock(info):
            raise ReconcilePersistenceError('existing CoCoLo login refusal record is untrusted; login stays refused')
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC)
    try:
        if not _safe_lock(os.fstat(fd)):
            raise ReconcilePersistenceError('CoCoLo login refusal record is untrusted; login stays refused')
        os.fsync(fd)
    finally:
        os.close(fd)
    directory = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC)
    try:
        os.fsync(directory)
    finally:
        os.close(directory)


def _finish_recovery_intent(path):
    """Remove only a fresh successful intent or one replaced by durable refusal.

    An earlier intent always takes the refusal path, never authorizes a truncate.
    Clean completion uses a temporary durable .refused successor while syncing
    intent removal. Its final unlink commits success; an unsynced removal can
    only resurrect refusal after a crash, never authorize an unfinished recovery.
    """
    directory = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC)
    try:
        # Establish directory durability before risking the only refusal signal.
        # In particular, an unavailable directory must leave the intent intact.
        os.fsync(directory)
        successor = path.with_suffix('.refused')
        temporary = not os.path.lexists(successor)
        # Never risk the last durable refusal on fallible restoration. Even a
        # clean completion needs independent custody across its post-unlink sync.
        # Retry synchronization of existing permanent records as well.
        if temporary:
            _persist_refusal(path.with_suffix('.lock'))
        else:
            _sync_refusal(successor)
        try:
            path.unlink()
        except FileNotFoundError:
            return
        try:
            os.fsync(directory)
        except OSError:
            # Preserve the intent when possible, but refusal no longer depends
            # on replacement creation or fsync: the successor is already durable.
            _sync_refusal(path)
            raise
    finally:
        os.close(directory)
    if temporary:
        # Last operation, after closing the directory: success needs no durable
        # deletion of refusal. Failed unlink leaves durable refusal; rollback
        # after a crash conservatively refuses again.
        successor.unlink()


def _safe_lock(info):
    return (stat.S_ISREG(info.st_mode) and info.st_uid == os.getuid() and info.st_nlink == 1
            # Retain fail-closed compatibility with the older F2 sticky flag. New
            # refusal durability uses a separate record and does not require sticky.
            and not info.st_mode & (0o077 | stat.S_ISVTX))


def _birth(info, target):
    """GL-ID-4R: the file's creation time in ns, read without opening it (`info` came from lstat or fstat; `target` is
    its path or an open descriptor), or None. Only Linux statx btime counts: no system call can set it, so a later one
    proves a new file even when the freed (device, inode) is reused. macOS/BSD creation time can be raised or lowered in
    place (setattrlist), so there it is never evidence: (device, inode) alone decides. ctime and mtime change on chmod and
    truncation of the same file, so they are never used."""
    if sys.platform.startswith('linux'):
        return _statx_birth(target, info)
    return None


def _statx_birth(target, info=None):
    """Linux: statx(STATX_INO|STATX_BTIME) on a path (never following a link) or an open descriptor. With `info` (the lstat or
    fstat result the caller checked) both mask bits must be returned and the result must describe the same (device, inode), else None (fail closed:
    the path may have been swapped between the two calls). A missing ctypes also gives None."""
    try:
        import ctypes
        libc = ctypes.CDLL(None, use_errno=True)
        buffer = ctypes.create_string_buffer(256)
        if type(target) is int:
            code = libc.statx(target, b'', 0x1000, 0x900, buffer)  # AT_EMPTY_PATH, STATX_INO|STATX_BTIME
        elif isinstance(target, tuple):
            code = libc.statx(target[0], os.fsencode(target[1]), 0x100, 0x900, buffer)
        else:
            code = libc.statx(-100, os.fsencode(target), 0x100, 0x900, buffer)  # AT_FDCWD, AT_SYMLINK_NOFOLLOW
        if code != 0:
            return None
        mask = int.from_bytes(buffer.raw[0:4], sys.byteorder)
        if mask & 0x900 != 0x900:  # both STATX_INO and STATX_BTIME must be valid
            return None
        if info is not None:
            device = os.makedev(int.from_bytes(buffer.raw[136:140], sys.byteorder),
                                int.from_bytes(buffer.raw[140:144], sys.byteorder))
            if (device, int.from_bytes(buffer.raw[32:40], sys.byteorder)) != (info.st_dev, info.st_ino):
                return None
        seconds = int.from_bytes(buffer.raw[80:88], sys.byteorder, signed=True)
        nanoseconds = int.from_bytes(buffer.raw[88:92], sys.byteorder)
        return seconds * 1_000_000_000 + nanoseconds
    except (ImportError, AttributeError, OSError, ValueError, TypeError):
        return None


def _same_lock(note, info, target):
    """The same lock file as the note describes: same (device, inode) and no creation time proving otherwise. Only a
    strictly LATER creation time proves a replacement: the creation time of one file can be lowered in place (macOS
    utimes/setattrlist), so an earlier or equal one keeps the step. When either is unknown the answer is "same"."""
    if (info.st_dev, info.st_ino) != (note['device'], note['inode']):
        return False
    then, now = note['birth'], _birth(info, target)
    return then is None or now is None or now <= then


def _waits_for_owner(known, info, target):
    """Fix round 1 (T1 c): this open lock file was already left for the owner (a note about this very file, or a
    note that cannot be read), so recovery and reservation must not read, clear or reuse it."""
    if known is _UNTRUSTED:
        return True
    if type(known) is not dict:
        return False
    return known['device'] is None or _same_lock(known, info, target)


def _reconciled(lock_path, note, *, dir_fd=None):
    """Read only (lstat, never open or lock): the owner removed the lock file, or a safe file with another identity
    (a fresh writer's) replaced it. Fixing permissions or truncating in place is not proof."""
    try:
        info = os.stat(lock_path, dir_fd=dir_fd, follow_symlinks=False) if dir_fd is not None else os.lstat(lock_path)
    except FileNotFoundError:
        return True
    except OSError:
        return False
    return (_safe_lock(info) and note['device'] is not None
            and not _same_lock(note, info, (dir_fd, lock_path) if dir_fd is not None else lock_path))


def _write_note(folder, name, note):
    body = json.dumps(note, sort_keys=True, separators=(',', ':')).encode('ascii')
    if len(body) > MAX_RECONCILE_NOTE_BYTES:
        raise OSError('login reconciliation note is too large')
    temporary = folder / ('.note.%s.tmp' % secrets.token_hex(4))
    try:
        descriptor = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600)
        try:
            view = memoryview(body)
            while view:
                view = view[os.write(descriptor, view):]
            os.fsync(descriptor)
        finally:
            os.close(descriptor)
        os.replace(temporary, folder / name)
    except OSError:
        try:
            temporary.unlink()
        except OSError:
            pass
        raise


def _note_failure(lock_root, failed):
    def named(locks):
        return ', '.join(locks[:8]) + (f' and {len(locks) - 8} more' if len(locks) > 8 else '')

    unseen = [lock for lock, visible in failed if not visible]
    text = (f'the owner reconciliation note of CoCoLo login lock file(s) {named([lock for lock, _ in failed])} '
            'could not be written; each of those logins stays refused')
    if unseen:
        text += (f'; status cannot show {named(unseen)} without a note: make sure no CoCoLo run uses those logins, '
                 f'then delete those lock files in {lock_root}')
    else:
        text += '; status still shows them from their lock-file metadata'
    return ReconcileNoteError(text)


def _read_note(path, *, dir_fd=None):
    """The note in that file if it is an owner-only plain file of the fixed shape and types, else None (read only;
    never raises for any content)."""
    try:
        descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC, dir_fd=dir_fd)
    except OSError:
        return None
    try:
        info = os.fstat(descriptor)
        if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077
                or info.st_size > MAX_RECONCILE_NOTE_BYTES):
            return None
        value = json.loads(os.read(descriptor, MAX_RECONCILE_NOTE_BYTES + 1))
    except (OSError, ValueError, RecursionError):
        return None
    finally:
        os.close(descriptor)
    # Fix round 1 (M1): every field's type is checked before it is used (a list reason once raised TypeError).
    if type(value) is dict and value.keys() == _LEGACY_NOTE_FIELDS:
        value['birth'] = None
    if type(value) is not dict or value.keys() != _NOTE_FIELDS:
        return None
    version, lock, reason, container = value['version'], value['lock'], value['reason'], value['container']
    at_ms, device, inode = value['at_ms'], value['device'], value['inode']
    if (type(version) is not int or version != 1
            or type(lock) is not str or not _LOCK_FILE.fullmatch(lock)
            or type(reason) is not str or reason not in _SKIP_WORDS
            or type(container) is not str or not _CONTAINER.fullmatch(container)
            or type(at_ms) is not int
            or not (value['birth'] is None or type(value['birth']) is int)
            or not (device is None and inode is None or type(device) is int and type(inode) is int)):
        return None
    return value


def _noted(folder):
    """Read only: {lock file name: its note, or _UNTRUSTED when the note cannot be read or names another lock file}
    for every note file; {} when there is no folder; None when the folder itself cannot be trusted or listed."""
    try:
        descriptor = os.open(folder, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC)
    except FileNotFoundError:
        return {}
    except OSError:
        return None
    try:
        info = os.fstat(descriptor)
        if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077:
            return None
        names = sorted(os.listdir(descriptor))
        found = {}
        for name in names:
            match = _NOTE_FILE.fullmatch(name)
            if match is None:
                continue
            lock = match.group(1) + '.lock'
            note = _read_note(name, dir_fd=descriptor)
            found[lock] = note if note is not None and note['lock'] == lock else _UNTRUSTED
        return found
    except OSError:
        return None
    finally:
        os.close(descriptor)


def _note_for(folder, lock):
    """Read only: that lock file's note, _UNTRUSTED, or None when it has none."""
    notes = _noted(folder)
    return _UNTRUSTED if notes is None else notes.get(lock)


def _note_identity(folder, name):
    """Identity of a note object, without following either its directory or the note."""
    try:
        fd = os.open(folder, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC)
    except FileNotFoundError:
        return None
    except OSError:
        return _UNTRUSTED
    try:
        info = os.fstat(fd)
        if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077:
            return _UNTRUSTED
        return _note_identity_at(fd, name)
    except OSError:
        return _UNTRUSTED
    finally:
        os.close(fd)


def _note_identity_at(directory, name):
    try:
        info = os.stat(name, dir_fd=directory, follow_symlinks=False)
    except FileNotFoundError:
        return None
    except OSError:
        return _UNTRUSTED
    return info.st_dev, info.st_ino, info.st_mtime_ns, info.st_ctime_ns


def _unlink_stale_note(folder, name, *, expected=None, expected_identity=()):
    """Remove a reconciled note only through a private, non-symlinked directory descriptor."""
    try:
        descriptor = os.open(folder, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC)
    except FileNotFoundError:
        return
    except OSError as error:
        raise LoginBusy(f"the CoCoLo login reconciliation folder {folder} is untrusted; inspect and repair it") from error
    try:
        info = os.fstat(descriptor)
        if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077:
            raise LoginBusy(f"the CoCoLo login reconciliation folder {folder} is untrusted; inspect and repair it")
        current = _read_note(name, dir_fd=descriptor)
        if current != expected or (expected_identity != () and
                                   (expected_identity is _UNTRUSTED
                                    or _note_identity_at(descriptor, name) != expected_identity)):
            raise LoginBusy(f"the CoCoLo login reconciliation note {folder / name} changed or is untrusted; "
                            "inspect and repair it before reserving")
        try:
            os.unlink(name, dir_fd=descriptor)
        except FileNotFoundError:
            pass
        except OSError as error:
            raise LoginBusy(f"the CoCoLo login reconciliation note {folder / name} could not be removed; "
                            "inspect and repair the note before reserving this login") from error
    finally:
        os.close(descriptor)


def reconciliation_steps(state_root):
    """GL-ID-4, for status: each CoCoLo login a skipped lock file keeps refused, with the owner's plain step.

    Read only: pin private directories, read notes and inspect locks relative to the
    pinned directory; never open or lock a marker, clear or create anything.
    A note that cannot be read is shown as such, and so is an unsafe or durably
    flagged unreadable lock file with no note. Independent .refused records remain visible even when
    the corresponding lock is absent or replaced. Every outstanding step is returned (fix round 1, M2); [] when there
    is nothing to reconcile."""
    root = Path(state_root)
    folder, lock_root = root / RECONCILE_FOLDER, root / 'login-locks'
    try:
        directory = os.open(lock_root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC)
    except FileNotFoundError:
        if _noted(folder) == {}:
            return []
        return [_unavailable_reconciliation(lock_root)]
    except OSError:
        return [_unavailable_reconciliation(lock_root)]
    try:
        info = os.fstat(directory)
        if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid() or stat.S_IMODE(info.st_mode) != 0o700:
            return [_unavailable_reconciliation(lock_root)]
        names = sorted(os.listdir(directory))
        notes = _noted(folder)
        steps = []
        if notes is None:
            steps.append(_unreadable_step(folder, lock_root, None))
            notes = {}
        for lock in sorted(notes):
            note = notes[lock]
            if note is _UNTRUSTED:
                steps.append(_unreadable_step(folder / (lock[:-len('.lock')] + '.json'), lock_root, lock))
            elif not _reconciled(lock, note, dir_fd=directory):
                steps.append(_step(note, lock_root))
        for name in names:
            if name in notes or not _LOCK_FILE.fullmatch(name):
                continue
            try:
                info = os.stat(name, dir_fd=directory, follow_symlinks=False)
            except FileNotFoundError:
                continue
            except OSError:
                return [_unavailable_reconciliation(lock_root)]
            if not _safe_lock(info):
                reason = 'unreadable' if info.st_mode & stat.S_ISVTX else 'unsafe'
                steps.append(_unnoted_step(name, lock_root, reason))
        # Refusals survive lock replacement without relying on mode or inode identity.
        shown = {item['lock']: item for item in steps}
        for name in names:
            if Path(name).suffix not in ('.refused', '.recovering'):
                continue
            lock_name = Path(name).with_suffix('.lock').name
            if not _LOCK_FILE.fullmatch(lock_name):
                continue
            lock_path = str(lock_root / lock_name)
            item = shown.get(lock_path)
            if item is None:
                item = _unnoted_step(lock_name, lock_root, 'unreadable')
                steps.append(item)
                shown[lock_path] = item
            item['step'] += (f" After checking that no run uses this login and deleting {lock_path}, "
                             f"delete the separate refusal record {lock_root / name}. "
                             "Changing permissions or replacing the lock does not reconcile this record.")
        return steps
    except OSError:
        return [_unavailable_reconciliation(lock_root)]
    finally:
        os.close(directory)


def _unavailable_reconciliation(lock_root):
    return {'provider': None, 'login': None, 'lock': None, 'reason': 'note_unreadable',
            'container': None, 'at_ms': None,
            'step': f'CoCoLo login reconciliation state unavailable: cannot safely inspect {lock_root}; '
                    'check its owner, permissions and storage before reconciling any login.'}


_RECONCILE_HOW = ("To reconcile it: make sure no CoCoLo run on this machine is still using this login "
                  "(podman ps --all --filter label=cocolo.run lists the run containers), then delete {lock}. The next "
                  "run that selects this login creates a fresh lock file. If you did not change the file yourself, "
                  "check what else in the CoCoLo state folder changed before you delete it.")


def _step(note, lock_root):
    provider, login = _LOCK_FILE.fullmatch(note['lock']).groups()
    lock = lock_root / note['lock']
    step = (f"CoCoLo login {provider} '{login}' stays refused: its writer lock could not be checked safely after run "
            f"container {note['container']} was proven stopped ({_SKIP_WORDS[note['reason']]}). CoCoLo never clears "
            "it by guessing. " + _RECONCILE_HOW.format(lock=lock))
    return {'provider': provider, 'login': login, 'lock': str(lock), 'reason': note['reason'],
            'container': note['container'], 'at_ms': note['at_ms'], 'step': step}


def _unnoted_step(name, lock_root, reason='unsafe'):
    provider, login = _LOCK_FILE.fullmatch(name).groups()
    lock = lock_root / name
    step = (f"CoCoLo login {provider} '{login}' stays refused: {_SKIP_WORDS[reason]}, and no reconciliation note "
            "was recorded for it (it changed outside a CoCoLo recovery, or its note could not be written). CoCoLo "
            "never clears it by guessing. " + _RECONCILE_HOW.format(lock=lock))
    return {'provider': provider, 'login': login, 'lock': str(lock), 'reason': reason, 'container': None,
            'at_ms': None, 'step': step}


def _unreadable_step(path, lock_root, lock):
    match = None if lock is None else _LOCK_FILE.fullmatch(lock)
    if lock is None:
        try:
            real_folder = stat.S_ISDIR(os.lstat(path).st_mode)
        except OSError:
            real_folder = False
        if real_folder:
            repair = (f"fix its owner and permissions with sudo chown \"$(id -un)\" {shlex.quote(str(path))} "
                      f"&& chmod 700 {shlex.quote(str(path))}; keep its existing notes")
        else:
            repair = f"remove the unsafe folder {path} and create a private 0700 directory owned by you there"
        step = (f"The CoCoLo login reconciliation folder {path} is untrusted, so a CoCoLo login may stay refused "
                "without its reason being shown. To reconcile it: make sure no CoCoLo run on this machine is "
                f"running, {repair}; then delete each lock file in {lock_root} that a run reports as refused.")
    else:
        step = (f"A CoCoLo login reconciliation note could not be read ({path}), so a CoCoLo login may stay refused "
                "without its reason being shown. To reconcile it: make sure no CoCoLo run on this machine is "
                f"running, then delete each lock file in {lock_root} that a run reports as refused, and then "
                "delete the note.")
    return {'provider': None if match is None else match.group(1), 'login': None if match is None else match.group(2),
            'lock': None if lock is None else str(lock_root / lock), 'reason': 'note_unreadable', 'container': None,
            'at_ms': None, 'step': step}
