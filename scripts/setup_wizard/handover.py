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

from . import staging


_DIRECTORY = os.O_RDONLY | os.O_NOFOLLOW | os.O_DIRECTORY
_preparing = contextvars.ContextVar("wizard_pair", default=None)
_dispatch = contextvars.ContextVar("wizard_handover", default=None)
_wizard_update = contextvars.ContextVar("wizard_update", default=None)


@contextlib.contextmanager
def update_scope():
    """Share one observation only among owner commands in this wizard attempt."""
    token = _wizard_update.set({})
    try:
        yield
    finally:
        _wizard_update.reset(token)


def wizard_update():
    return _wizard_update.get()


@contextlib.contextmanager
def locked(home, project, *, create=True):
    """Serialize preparation, receiver entry and fencing on a stable private directory."""
    if not re.fullmatch("[a-f0-9]{64}", project):
        raise ValueError("invalid handover project")
    fd = os.open(home, _DIRECTORY)
    try:
        for name in (".codex", "cocolo-setup", project):
            if create:
                try:
                    os.mkdir(name, 0o700, dir_fd=fd)
                except FileExistsError:
                    pass
                else:
                    os.fsync(fd)
            try:
                child = os.open(name, _DIRECTORY, dir_fd=fd)
            except FileNotFoundError:
                if create:
                    raise
                yield None
                return
            parent, fd = fd, child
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


def _publish(folder, name, content, *, first=False):
    temporary = name if first else "." + secrets.token_hex(16)
    fd = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600, dir_fd=folder)
    with os.fdopen(fd, "wb") as stream:
        stream.write(content)
        stream.flush()
        os.fsync(stream.fileno())
    if not first:
        os.replace(temporary, name, src_dir_fd=folder, dst_dir_fd=folder)
    os.fsync(folder)


def _save(folder, record, *, first=False):
    # Bind the active run before publication. A crash between the two
    # writes leaves a mismatch, never permission to use the older decision.
    name = _name(record)
    content = _bytes(record)
    active = record["run"] + ":" + hashlib.sha256(content).hexdigest()
    _publish(folder, "active", active.encode("ascii"))
    _publish(folder, name, content, first=first)


def _read_file(folder, name, limit):
    fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=folder)
    with os.fdopen(fd, "rb") as stream:
        info = os.fstat(fd)
        if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.geteuid()
                or info.st_mode & 0o077 or info.st_nlink != 1 or info.st_size > limit):
            raise ValueError("unsafe handover record")
        content = stream.read(limit + 1)
        if len(content) != info.st_size:
            raise ValueError("incomplete handover record")
        return content


def _active(folder):
    active = _read_file(folder, "active", 97)
    if not re.fullmatch(rb"[0-9a-f]{32}:[0-9a-f]{64}", active):
        raise ValueError("invalid active handover")
    return active.decode("ascii").split(":")


def _read(folder, expected):
    run, digest = _active(folder)
    if run != expected["run"]:
        raise ValueError("handover superseded")
    content = _read_file(folder, _name(expected), 16384)
    if hashlib.sha256(content).hexdigest() != digest:
        raise ValueError("handover evidence changed")
    return content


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


def _metadata(info):
    return [info.st_dev, info.st_ino, info.st_uid, info.st_mode, info.st_gid, info.st_nlink,
            info.st_size, info.st_mtime_ns, info.st_ctime_ns]


def _fingerprint(parent, name, info):
    """Compare the same selected tree before handover. Never load or run its contents."""
    directory = stat.S_ISDIR(info.st_mode)
    if info.st_uid != os.geteuid() or not (directory or stat.S_ISREG(info.st_mode)):
        raise ValueError("unexpected preparation entry")
    flags = _DIRECTORY if directory else os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
    fd = os.open(name, flags, dir_fd=parent)
    try:
        metadata = _metadata(info)
        if metadata != _metadata(os.fstat(fd)):
            raise ValueError("preparation entry replaced while opening")
        result = hashlib.sha256(_bytes(metadata))
        if directory:
            for child in sorted(os.listdir(fd)):
                item = os.stat(child, dir_fd=fd, follow_symlinks=False)
                result.update(_bytes([child, _fingerprint(fd, child, item)]))
        else:
            with os.fdopen(fd, "rb", closefd=False) as stream:
                result.update(hashlib.file_digest(stream, "sha256").digest())
        if (metadata != _metadata(os.fstat(fd))
                or metadata != _metadata(os.stat(name, dir_fd=parent, follow_symlinks=False))):
            raise ValueError("preparation entry changed while recording")
        return result.hexdigest()
    finally:
        os.close(fd)


def _identity(base, parts):
    """Keep parent identities and the selected object's inventory digest."""
    fd = os.dup(base) if isinstance(base, int) else os.open(base, _DIRECTORY)
    try:
        trail = []
        for i, name in enumerate(parts):
            info = os.fstat(fd)
            trail.append([info.st_dev, info.st_ino, info.st_uid, info.st_mode])
            try:
                info = os.stat(name, dir_fd=fd, follow_symlinks=False)
            except FileNotFoundError:
                return trail + [None]
            if i == len(parts) - 1:
                return trail + [[*_metadata(info), _fingerprint(fd, name, info)]]
            parent, fd = fd, os.open(name, _DIRECTORY, dir_fd=fd)
            os.close(parent)
    except RecursionError:
        raise ValueError("preparation tree is too deep") from None
    finally:
        os.close(fd)


def _snapshot(home, root, project, runtime, interpreter):
    bucket = (".codex", "agent-orchestration", project[:12])
    cache = (".codex", "orchestration", ".cocolo-bytecode", runtime, interpreter)
    return {
        "project": _identity(root, cache),
        "protected": _identity(home, (*bucket, runtime)),
        "record": _identity(home, (*bucket, ".pins", runtime + "." + interpreter + ".install.json")),
        "lifetime": _identity(home, (*bucket, ".pins", runtime + ".lifetime")),
    }


def _previous(folder, project):
    """Read only the bound run. Never choose a receipt by time or filename order."""
    try:
        run, _ = _active(folder)
    except FileNotFoundError:
        if os.listdir(folder):
            raise ValueError("missing active handover") from None
        return None
    raw = _read(folder, {"run": run})
    try:
        record = json.loads(raw)
        if (not isinstance(record, dict) or record.get("format") != 1 or record.get("run") != run
                or record.get("project") != project or _bytes(record) != raw
                or record.get("phase") not in ("preparing", "prepared", "entered", "fenced")):
            raise ValueError("unrelated handover record")
    except RecursionError:
        raise ValueError("invalid handover record") from None
    return record


def _nothing_published(home, root, project, runtime, interpreter):
    """110S: no project or protected copy, record, lifetime pin or registration exists for this release."""
    facts = _snapshot(home, root, project, runtime, interpreter)
    facts["registration"] = _identity(home, (".codex", "agent-orchestration", project[:12], ".pins", runtime + ".registered"))
    return all(fact[-1] is None for fact in facts.values())


@contextlib.contextmanager
def startup_proof(home, root, runtime=None, interpreter=None):
    """Keep the existing decision locked while proving a previous run's bytecode. 110S-2: an unfinished preparation
    of ANOTHER release (the incoming one is given) is superseded by the preparation that follows, not a reason to stop."""
    if home is None:
        yield True
        return
    project = hashlib.sha256(str(Path(root).resolve()).encode()).hexdigest()
    with locked(home, project, create=False) as folder:
        prior = _previous(folder, project) if folder is not None else None
        other = (prior is not None and runtime is not None
                 and (prior.get("runtime"), prior.get("interpreter")) != (runtime, interpreter)
                 and _nothing_published(home, Path(root).resolve(), project, *_own_release(prior)))
        yield not (prior and prior["phase"] == "preparing" and "stage" in prior and not other)


class PublicationUnconfirmed(ValueError):
    """The receiving command entered, but both installations cannot be confirmed."""


def _publication_start(record):
    if record["phase"] != "entered":
        raise ValueError("handover was not entered")
    return (record["project"] + ":" + record["run"] + ":" + hashlib.sha256(_bytes(record)).hexdigest()).encode()


def _publication_complete(folder, record):
    run = record["run"]
    if not set(os.listdir(folder)).intersection({run + ".promoting", run + ".published"}):
        return False
    start = _publication_start(record)
    if (_read_file(folder, run + ".promoting", 256) != start
            or _read_file(folder, run + ".published", 256) != hashlib.sha256(start).hexdigest().encode()):
        raise ValueError("incomplete handover publication")
    return True


def _isolation_intent(record):
    """Separate the immutable refusal decision from the reversible move journal."""
    run = record["run"]
    if (record["phase"] != "fenced" or record.get("stage") != ".cocolo-stage-" + run
            or record["before"]["project_stage"][-1] is not None
            or record["before"]["protected_stage"][-1] is not None):
        raise ValueError("cannot isolate a different attempt")
    return dict(run=run, source=record["stage"], destination="isolated-" + run,
                decision=hashlib.sha256(_bytes(record)).hexdigest(),
                project_parent=record["before"]["project_stage"][0],
                store_parent=record["before"]["protected_stage"][-2],
                source_id=record["after"]["project_stage"][-1][:2])


def _isolated_pair(folder, root, record):
    intent = _isolation_intent(record)
    project = _identity(root, (intent["source"],))
    local = _identity(folder, (intent["destination"],))
    remote = _identity(folder, (intent["source"],))
    if (project != [intent["project_parent"], None] or local[0] != intent["store_parent"]
            or local[-1] is None or local[-1][:2] != intent["source_id"]
            or remote != record["after"]["protected_stage"][-2:]):
        raise ValueError("isolated pair changed")
    return dict(intent=intent, local=local, remote=remote)


def _isolation_complete(folder, root, record):
    """Incomplete or ambiguous moves require inspection, never automatic ownership."""
    run = record["run"]
    entries = set(os.listdir(folder))
    if not entries.intersection({run + ".isolating", run + ".isolated"}):
        return False
    if (_read_file(folder, run + ".isolating", 16384) != _bytes(_isolation_intent(record))
            or _read_file(folder, run + ".isolated", 16384) != _bytes(_isolated_pair(folder, root, record))):
        raise ValueError("unconfirmed isolation")
    return True


def _exclude_late_entry(folder, previous, snapshot):
    """Fence a request that was verified but never entered. 110S-1: it is judged against its OWN runtime,
    interpreter and snapshot (as 110H does for a published hand-over), never the incoming release's."""
    if previous is None or previous["phase"] != "prepared":
        # Only a verified prepared request can still enter. An intent alone
        # never dispatched. Entered requests stay with the owner journal.
        return
    earlier = _own_release(previous)
    if previous.get("after") != snapshot(*earlier):
        raise ValueError("earlier preparation changed")
    decide(folder, previous, "fenced")


def _own_release(record):
    earlier = (record.get("runtime"), record.get("interpreter"))
    if not all(isinstance(part, str) and re.fullmatch("[0-9a-f]{64}", part) for part in earlier):
        raise ValueError("invalid handover record")
    return earlier


@contextlib.contextmanager
def preparation(home, root, runtime, interpreter, *, private=False):
    """Persist evidence before preparation. Preserve incomplete attempts for diagnosis."""
    if home is None or not all(re.fullmatch("[0-9a-f]{64}", part) for part in (runtime, interpreter)):
        raise ValueError("cannot identify the handover")
    root = Path(root).resolve(strict=True)
    project = hashlib.sha256(str(root).encode()).hexdigest()

    def snapshot(runtime=runtime, interpreter=interpreter):
        facts = _snapshot(home, root, project, runtime, interpreter)
        if stage:
            pins = (".codex", "agent-orchestration", project[:12], ".pins")
            facts.update(project_stage=_identity(root, (stage,)),
                         protected_stage=_identity(home, (".codex", "cocolo-setup", project, stage)),
                         registration=_identity(home, (*pins, runtime + ".registered")))
        return facts

    with locked(home, project) as folder, contextlib.ExitStack() as stack:
        prior = _previous(folder, project)
        stage = (prior or {}).get("stage")
        if stage is not None and (not isinstance(stage, str) or not re.fullmatch(r"\.cocolo-stage-[a-f0-9]{32}", stage)):
            raise ValueError("invalid staging name")
        _exclude_late_entry(folder, prior, snapshot)
        if stage and _isolation_complete(folder, root, prior):
            stage = None
        if stage:
            # 110H: an earlier hand-over published the files of the release it recorded, so its publication is
            # judged against that release's runtime and interpreter, never the incoming release's.
            earlier = _own_release(prior)
            current = snapshot(*earlier)
            moved = (prior["phase"] == "entered" and all(current[k][-1] is None
                     for k in ("project_stage", "protected_stage")) and all(current[k][-1] is not None
                     for k in ("project", "protected", "record", "lifetime")))
            try:
                complete = _publication_complete(folder, prior)
            except (ValueError, OSError) as exc:
                raise PublicationUnconfirmed from exc
            # A failed update's rollback removes the project's published candidate bytecode (the project is as it was);
            # the protected copy and the records stay, so the retry prepares the candidate again in the ordinary way.
            discarded = (complete and not moved and prior["phase"] == "entered" and current["project"][-1] is None
                         and all(current[k][-1] is None for k in ("project_stage", "protected_stage"))
                         and all(current[k][-1] is not None for k in ("protected", "record", "lifetime")))
            if moved != complete and not discarded:
                raise PublicationUnconfirmed
            # 110S-2: a hand-over of another release that never entered (preparing, or fenced here or earlier) and
            # published nothing is superseded on its own evidence: only its stage may exist, so this release starts a
            # new record with a new stage. Anything published, or a stage that changed, stays refused.
            superseded = (earlier != (runtime, interpreter) and prior["phase"] in ("preparing", "prepared", "fenced")
                          and not complete and all(current[k][-1] is None for k in
                                                   ("project", "protected", "record", "lifetime", "registration"))
                          and (prior["phase"] == "preparing" or prior.get("after") == current))
            if moved or discarded or superseded:
                stage = None  # ordinary native verification is still required
            elif (not private or prior.get("after") != current or prior.get("runtime") != runtime
                  or prior.get("interpreter") != interpreter):
                raise ValueError("cannot resume an unverified bytecode pair")
        run = secrets.token_hex(16)
        before = snapshot()
        if private and not stage and before["project"][-1] is None and before["protected"][-1] is None:
            stage = ".cocolo-stage-" + run
            before = snapshot()
            if any(before[k][-1] is not None for k in ("project_stage", "protected_stage", "registration",
                                                       "lifetime", "record")):
                raise ValueError("unexpected bytecode installation state")
        intent = dict(format=1, run=run, project=project, phase="preparing",
                      runtime=runtime, interpreter=interpreter, before=before)
        pair = None
        if stage:
            intent["stage"] = stage
            pair = staging.Pair(stack, folder, root, home, intent, snapshot)
        begin(folder, intent)
        stack.callback(_preparing.reset, _preparing.set(pair))

        def verified(reply):
            bound = reply["bytecode_digest"]
            if reply["ready"] is not True or not re.fullmatch("[0-9a-f]{64}", bound):
                raise ValueError("missing preparation binding")
            count = sum(1 for w in reply["writes"] if w["after"] and w["path"].endswith(".pyc"))
            prepared = dict(intent, phase="prepared", bound=bound, persisted=count,
                            report=hashlib.sha256(_bytes(reply)).hexdigest(),
                            after=snapshot())
            if pair and (pair.publish is None or pair.after != prepared["after"]):
                raise ValueError("missing or changed private preparation")
            ready(folder, intent, prepared)
            return Ticket(folder, prepared, root, snapshot, pair)
        yield verified


class Ticket(NamedTuple):
    folder: int
    prepared: dict
    root: Path
    snapshot: Callable[[], dict]
    pair: staging.Pair | None = None

    def publication(self, *, complete):
        if self.phase() != "entered":
            raise ValueError("missing handover entry")
        record = dict(self.prepared, phase="entered")
        start = _publication_start(record)
        run = record["run"]
        if complete:
            if _read_file(self.folder, run + ".promoting", 256) != start:
                raise ValueError("handover publication changed")
            _publish(self.folder, run + ".published", hashlib.sha256(start).hexdigest().encode(), first=True)
        else:
            if run + ".published" in os.listdir(self.folder):
                raise ValueError("unexpected publication marker")
            _publish(self.folder, run + ".promoting", start, first=True)

    def begin_isolation(self):
        if self.phase() != "fenced":
            raise ValueError("missing refusal decision")
        record = dict(self.prepared, phase="fenced")
        intent = _isolation_intent(record)
        names = set(os.listdir(self.folder))
        run = record["run"]
        if names.intersection({intent["destination"], run + ".isolating", run + ".isolated"}):
            raise ValueError("private destination already exists")
        for name in names:
            if name.endswith(".json") and name != _name(record):
                other = json.loads(_read_file(self.folder, name, 16384))
                if not isinstance(other, dict) or other.get("stage") == record["stage"]:
                    raise ValueError("unexpected or shared stage")
        _publish(self.folder, run + ".isolating", _bytes(intent), first=True)
        return intent["destination"]

    def finish_isolation(self):
        if self.phase() != "fenced":
            raise ValueError("refusal changed during isolation")
        record = dict(self.prepared, phase="fenced")
        proof = _isolated_pair(self.folder, self.root, record)
        if _read_file(self.folder, record["run"] + ".isolating", 16384) != _bytes(proof["intent"]):
            raise ValueError("isolation intent changed")
        _publish(self.folder, record["run"] + ".isolated", _bytes(proof), first=True)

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
            if ticket.pair:
                ticket.pair.isolate(ticket)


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


def preparing():
    return _preparing.get()


def publish():
    """Called by the actual checkpointed owner handler before any owner work."""
    pending = _dispatch.get()
    if pending is not None:
        ticket, _ = pending
        if ticket.phase() != "entered":
            raise ValueError("handover has no receiver")
        if ticket.pair:
            ticket.pair.publish(ticket)
