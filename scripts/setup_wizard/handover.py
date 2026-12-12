"""Wizard-only handover evidence. A decision never authorizes file removal."""

import contextlib
import contextvars
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import stat
from typing import Callable, NamedTuple


_DIRECTORY = os.O_RDONLY | os.O_NOFOLLOW | os.O_DIRECTORY
_dispatch = contextvars.ContextVar("wizard_handover", default=None)


@contextlib.contextmanager
def locked(home, project):
    """Serialize preparation, receiver entry and fencing on a stable private directory."""
    if not re.fullmatch("[a-f0-9]{64}", project):
        raise ValueError("invalid handover project")
    fd = os.open(home, _DIRECTORY)
    try:
        for name in (".codex", "cocolo-setup", project):
            try:
                os.mkdir(name, 0o700, dir_fd=fd)
            except FileExistsError:
                pass
            else:
                os.fsync(fd)
            parent, fd = fd, os.open(name, _DIRECTORY, dir_fd=fd)
            os.close(parent)
            info = os.fstat(fd)
            if info.st_uid != os.geteuid() or info.st_mode & (0o022 if name == ".codex" else 0o077):
                raise PermissionError("unsafe setup record directory")
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield fd
    finally:
        os.close(fd)


def _name(record):
    if not re.fullmatch("[a-f0-9]{32}", record["run"]):
        raise ValueError("invalid handover run")
    return record["run"] + ".json"


def _bytes(record):
    return (json.dumps(record, sort_keys=True, separators=(",", ":")) + "\n").encode()


def _save(folder, record, *, first=False):
    name = _name(record)
    temporary = name if first else "." + secrets.token_hex(16)
    fd = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600, dir_fd=folder)
    with os.fdopen(fd, "wb") as stream:
        stream.write(_bytes(record))
        stream.flush()
        os.fsync(stream.fileno())
    if not first:
        os.replace(temporary, name, src_dir_fd=folder, dst_dir_fd=folder)
    os.fsync(folder)


def _read(folder, expected):
    fd = os.open(_name(expected), os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=folder)
    with os.fdopen(fd, "rb") as stream:
        info = os.fstat(fd)
        if (stat.S_IFMT(info.st_mode) != stat.S_IFREG or info.st_uid != os.geteuid()
                or info.st_mode & 0o077 or info.st_nlink != 1):
            raise ValueError("unsafe handover record")
        return stream.read(len(_bytes(expected)) + 16)


def begin(folder, intent):
    if intent["phase"] != "preparing":
        raise ValueError("invalid handover intent")
    _save(folder, intent, first=True)


def ready(folder, intent, prepared):
    if (intent["phase"] != "preparing" or prepared["phase"] != "prepared"
            or any(prepared.get(k) != v for k, v in intent.items() if k != "phase")
            or _read(folder, intent) != _bytes(intent)):
        raise ValueError("handover intent changed")
    _save(folder, prepared)


def observe(folder, prepared):
    """Read without classifying an absent, corrupt or unrelated record as non-entry."""
    raw = _read(folder, prepared)
    if prepared["phase"] == "prepared":
        for phase in ("prepared", "entered", "fenced"):
            if raw == _bytes(dict(prepared, phase=phase)):
                return phase
    raise ValueError("handover evidence changed")


def decide(folder, prepared, phase):
    if phase not in ("entered", "fenced") or observe(folder, prepared) != "prepared":
        raise ValueError("handover already decided")
    _save(folder, dict(prepared, phase=phase))


def _identity(base, parts):
    """Observe selected parent and object identities, without opening executable files."""
    fd = os.open(base, _DIRECTORY)
    try:
        trail = []
        info = os.fstat(fd)
        for name in parts:
            trail.append([info.st_dev, info.st_ino, info.st_uid, info.st_mode])
            try:
                info = os.stat(name, dir_fd=fd, follow_symlinks=False)
            except FileNotFoundError:
                return trail + [None]
            if stat.S_ISDIR(info.st_mode):
                parent, fd = fd, os.open(name, _DIRECTORY, dir_fd=fd)
                os.close(parent)
                info = os.fstat(fd)
            elif name != parts[-1] or not stat.S_ISREG(info.st_mode):
                raise ValueError("unexpected setup object")
        return trail + [[info.st_dev, info.st_ino, info.st_uid, info.st_mode, info.st_size, info.st_mtime_ns]]
    finally:
        os.close(fd)


def _snapshot(home, root, project, runtime, interpreter):
    bucket = (".codex", "agent-orchestration", project[:12])
    cache = (".codex", "orchestration", ".cocolo-bytecode", runtime, interpreter)
    return {
        "project": _identity(root, cache),
        "protected": _identity(home, (*bucket, runtime, *cache)),
        "record": _identity(home, (*bucket, ".pins", runtime + "." + interpreter + ".install.json")),
        "lifetime": _identity(home, (*bucket, ".pins", runtime + ".lifetime")),
    }


@contextlib.contextmanager
def preparation(home, root, runtime, interpreter):
    """Persist evidence before preparation. Preserve incomplete attempts for diagnosis."""
    if home is None or not all(re.fullmatch("[0-9a-f]{64}", part) for part in (runtime, interpreter)):
        raise ValueError("cannot identify the handover")
    root = Path(root).resolve(strict=True)
    project = hashlib.sha256(str(root).encode()).hexdigest()

    def snapshot():
        return _snapshot(home, root, project, runtime, interpreter)

    with locked(home, project) as folder:
        intent = dict(format=1, run=secrets.token_hex(16), project=project, phase="preparing",
                      runtime=runtime, interpreter=interpreter,
                      before=snapshot())
        begin(folder, intent)

        def verified(reply):
            bound = reply["bytecode_digest"]
            if reply["ready"] is not True or not re.fullmatch("[0-9a-f]{64}", bound):
                raise ValueError("missing preparation binding")
            count = sum(1 for w in reply["writes"] if w["after"] and w["path"].endswith(".pyc"))
            prepared = dict(intent, phase="prepared", bound=bound, persisted=count,
                            report=hashlib.sha256(_bytes(reply)).hexdigest(),
                            after=snapshot())
            ready(folder, intent, prepared)
            return Ticket(folder, prepared, root, snapshot)
        yield verified


class Ticket(NamedTuple):
    folder: int
    prepared: dict
    root: Path
    snapshot: Callable[[], dict]

    def phase(self):
        return observe(self.folder, self.prepared)


@contextlib.contextmanager
def dispatch(ticket, args):
    """Only the owner command receiver can enter. A late entry must lose to a fence."""
    if ticket is None:
        yield
        return
    token = _dispatch.set((ticket, tuple(args)))
    try:
        yield
    finally:
        _dispatch.reset(token)
        if ticket.phase() == "prepared":
            decide(ticket.folder, ticket.prepared, "fenced")


def receive(args):
    pending = _dispatch.get()
    if pending is not None:
        ticket, expected = pending
        if (tuple(args) != expected or expected[:2] != ("learning-update-takeover", "--project-root")
                or expected[3:5] != ("--action", "run") or Path(expected[2]).resolve(strict=True) != ticket.root):
            raise ValueError("different owner command during handover")
        if ticket.snapshot() != ticket.prepared["after"]:
            raise ValueError("preparation changed before handover")
        decide(ticket.folder, ticket.prepared, "entered")
