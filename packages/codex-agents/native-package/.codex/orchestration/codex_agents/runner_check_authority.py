"""Authority for one fixed helper, published only by an admitted protected runner.

The parent holds its exact runner.lock descriptor from publication until synchronous
helper work finishes and its receipt is retired. Contention alone is not authority.
No container-session registration or diagnostic PID file participates here.
"""
from contextlib import contextmanager
from dataclasses import dataclass, field
import fcntl
import json
import os
from pathlib import Path
import stat
import sys

from . import host_commands, launch_journal, session_guard
from .host_paths import HostPathError, _open_verified_directory, account_home

PURPOSE = 'learning-update-check-v1'
MAX_RECORD_BYTES = 65536
_ADMISSION_SEAL = object()


class AuthorityRefused(ValueError):
    pass


def runtime_root():
    return Path(__file__).resolve().parents[3]


@dataclass(frozen=True)
class Admission:
    subject: session_guard.ValidatedSession
    project: Path
    runtime: Path
    clone: Path
    state: Path
    binding: dict
    seal: object


@dataclass(frozen=True)
class Receipt:
    name: str
    device: int
    inode: int
    raw: bytes
    birth: object = field(default=None, compare=False)


def _birth(info, fd):
    """GL-RCA-1R: creation time in ns of the open file (Linux statx btime only, identity-checked), else None."""
    from .login_store import _birth as birth
    return birth(info, fd)


def _birth_required():
    return sys.platform.startswith('linux')


def _same_receipt(current, receipt):
    """GL-RCA-1R: the same record file, not a replacement that was given the freed (device, inode). Where a creation time
    cannot be set by userspace (Linux) both must be known and equal, else not the same (never remove)."""
    if current != receipt:
        return False
    if _birth_required():
        return current.birth is not None and current.birth == receipt.birth
    return True


def _require(ok):
    if not ok:
        raise AuthorityRefused('children check runner authority is unavailable or unsafe')


def _verified_runtime(runtime, project):
    _require(runtime == runtime_root())
    _require(host_commands.runtime_copy_problem(runtime, project, check_bytecode=False) is None)
    binding = host_commands.runtime_binding(runtime / '.codex/orchestration')
    _require(binding is not None and binding['project_root'] == str(project))
    return binding


def admit_protected_runner(runtime, clone, project, state, *, subject=None):
    """Called at the protected CLI admission boundary, never from gather_children."""
    runtime, clone, project, state = map(Path, (runtime, clone, project, state))
    binding = _verified_runtime(runtime, project)
    _require(str(clone) == binding['clone_root'])
    if subject is None:
        subject = session_guard.check_current_session(runtime, clone, project)
    context = {**subject.context, 'folders': [*subject.context['folders'], ['state', str(state)]]}
    record = session_guard.check_session(subject.record.thread_id, runtime, clone, project,
                                         dependency_context=context)
    return Admission(session_guard.ValidatedSession(record, context), project, runtime, clone, state,
                     binding, _ADMISSION_SEAL)


@contextmanager
def _directory(*, create=False):
    """Account-derived, descriptor-walked, private namespace; one nonblocking flock."""
    parent = directory = None
    try:
        parent, _ = _open_verified_directory(account_home() / '.codex')
        if create:
            try:
                os.mkdir('runner-check-authorities', 0o700, dir_fd=parent)
            except FileExistsError:
                pass
        directory = os.open('runner-check-authorities', os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=parent)
        info = os.fstat(directory)
        _require(info.st_uid == os.getuid() and stat.S_IMODE(info.st_mode) == 0o700)
        fcntl.flock(directory, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield directory
    except (OSError, HostPathError) as exc:
        raise AuthorityRefused('children check runner authority is unavailable or busy') from exc
    finally:
        if directory is not None:
            os.close(directory)
        if parent is not None:
            os.close(parent)


def _read(directory, name):
    fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=directory)
    try:
        info = os.fstat(fd)
        _require(stat.S_ISREG(info.st_mode) and info.st_uid == os.getuid() and
                 stat.S_IMODE(info.st_mode) == 0o600 and info.st_nlink == 1 and
                 info.st_size <= MAX_RECORD_BYTES)
        raw = os.read(fd, MAX_RECORD_BYTES + 1)
        _require(len(raw) <= MAX_RECORD_BYTES)
        value = json.loads(raw)
        _require(isinstance(value, dict) and value.get('purpose') == PURPOSE)
        return value, Receipt(name, info.st_dev, info.st_ino, raw, _birth(info, fd))
    except (ValueError, RecursionError) as exc:
        raise AuthorityRefused('invalid children check runner record') from exc
    finally:
        os.close(fd)


def _identity(pid):
    record = launch_journal.process_record(pid)
    value = {'pid': pid, 'birth': record[2] if record else None, 'boot': launch_journal.boot_identity()}
    return value if launch_journal._runner(value) else None


def _lock(path, expected):
    """Verify path identity and independent contention; no symlink or FIFO opens."""
    directory, _ = _open_verified_directory(path.parent)
    try:
        fd = os.open(path.name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=directory)
    finally:
        os.close(directory)
    try:
        info = os.fstat(fd)
        _require(stat.S_ISREG(info.st_mode) and info.st_uid == os.getuid() and info.st_nlink == 1)
        _require([info.st_dev, info.st_ino] == expected)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return
        raise AuthorityRefused('children check runner lock is not held')
    finally:
        os.close(fd)


def _unlink_receipt(directory, receipt):
    try:
        _, current = _read(directory, receipt.name)
    except (FileNotFoundError, AuthorityRefused):
        return
    if _same_receipt(current, receipt):
        os.unlink(receipt.name, dir_fd=directory)
        os.fsync(directory)


def register_protected_runner(admission, lock_fd, lock_path):
    _require(isinstance(admission, Admission) and admission.seal is _ADMISSION_SEAL)
    _require(_verified_runtime(admission.runtime, admission.project) == admission.binding)
    identity = launch_journal.runner_identity()
    _require(identity is not None)
    info = os.fstat(lock_fd)
    lock_path = Path(lock_path)
    _require(lock_path.is_absolute())
    _lock(lock_path, [info.st_dev, info.st_ino])
    session_guard.check_session(admission.subject.record.thread_id, admission.runtime, admission.clone,
                                admission.project, dependency_context=admission.subject.context)
    value = dict(purpose=PURPOSE, runner=identity, thread=admission.subject.record.thread_id,
                 context=admission.subject.context, project=str(admission.project), runtime=str(admission.runtime),
                 clone=str(admission.clone), state=str(admission.state), binding=admission.binding,
                 lock={'path': str(lock_path), 'identity': [info.st_dev, info.st_ino]})
    raw = json.dumps(value, sort_keys=True).encode()
    _require(len(raw) <= MAX_RECORD_BYTES)
    name = str(identity['pid']) + '.json'
    with _directory(create=True) as directory:
        try:
            old, receipt = _read(directory, name)
        except FileNotFoundError:
            pass
        else:
            # Only positive evidence of a different incarnation permits PID-reuse recovery.
            _require(launch_journal._runner(old.get('runner')) and old['runner']['pid'] == identity['pid'])
            _require(old['runner'] != identity and _identity(identity['pid']) == identity)
            _unlink_receipt(directory, receipt)
        fd = os.open(name, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600, dir_fd=directory)
        info = os.fstat(fd)
        receipt = Receipt(name, info.st_dev, info.st_ino, raw, _birth(info, fd))
        try:
            _require(os.write(fd, raw) == len(raw))
            os.fsync(fd)
            os.fsync(directory)
        except BaseException:
            # We still hold the serialization lock and exclusively created this inode.
            now = os.stat(name, dir_fd=directory, follow_symlinks=False)
            if (now.st_dev, now.st_ino) == (info.st_dev, info.st_ino):
                os.unlink(name, dir_fd=directory)
            raise
        finally:
            os.close(fd)
    return receipt


def resolve_parent_runner(project, runtime, state):
    """Authenticate only the direct parent's live incarnation, then re-read its subject."""
    try:
        parent = os.getppid()
        identity = _identity(parent)
        _require(identity is not None)
        with _directory() as directory:
            value, _ = _read(directory, str(parent) + '.json')
            _require(value['runner'] == identity)
            _require(value['project'] == str(project) and value['runtime'] == str(runtime) and value['state'] == str(state))
            _require(_verified_runtime(Path(runtime), Path(project)) == value['binding'])
            _require(value['clone'] == value['binding']['clone_root'])
            _lock(Path(value['lock']['path']), value['lock']['identity'])
            record = session_guard.check_session(value['thread'], Path(runtime), Path(value['clone']), Path(project),
                                                 dependency_context=value['context'])
            _require(os.getppid() == parent and _identity(parent) == identity)
            return record
    except (OSError, HostPathError, KeyError, TypeError, session_guard.SessionRefused) as exc:
        raise AuthorityRefused('children check runner authority refused') from exc


def retire_protected_runner(receipt):
    if receipt is None:
        return
    with _directory() as directory:
        _unlink_receipt(directory, receipt)
