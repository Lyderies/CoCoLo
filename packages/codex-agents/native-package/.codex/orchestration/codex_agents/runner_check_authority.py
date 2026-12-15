"""Authority for one fixed helper, published only by an admitted protected runner.

The parent holds its exact runner.lock descriptor from publication until synchronous
helper work finishes and its receipt is retired. Contention alone is not authority.
No container-session registration or diagnostic PID file participates here.
"""
from contextlib import contextmanager
from dataclasses import dataclass
import fcntl
import json
import os
from pathlib import Path
import secrets
import stat
import time

from . import host_commands, launch_journal, session_guard
from .host_paths import HostPathError, _open_verified_directory, account_home

PURPOSE = 'learning-update-check-v1'
MAX_RECORD_BYTES = 65536
LOCK_WAIT_SECONDS = 10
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


class _Pin:
    """GL-RCA-2: an open read-only descriptor to the registered record's inode. While it is open the kernel can neither
    free nor reuse that inode number, so a replacement file can never share the receipt's (device, inode). `close` is
    idempotent; a collected, unretired receipt still releases it."""
    def __init__(self, fd):
        self.fd = fd

    def close(self):
        fd, self.fd = self.fd, None
        if fd is not None:
            os.close(fd)

    def identity(self):
        info = os.fstat(self.fd)
        return info.st_dev, info.st_ino

    def __del__(self):
        try:
            self.close()
        except Exception:
            pass


@dataclass(frozen=True)
class Receipt:
    """Never leaves the process that registered it (the runner keeps it in memory); `pin` is an fd of this process."""
    name: str
    device: int
    inode: int
    raw: bytes
    pin: object = None  # a receipt without one (legacy or read back) is judged by (device, inode, bytes) alone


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
def _directory(*, create=False, wait=False):
    """Account-derived, descriptor-walked, private (0700) namespace; one flock on the directory is the single lock for
    registration, retirement and stale-PID recovery (GL-RCA-1R). Readers refuse when it is busy; writers (`wait`) wait
    a bounded time for it."""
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
        deadline = time.monotonic() + (LOCK_WAIT_SECONDS if wait else 0)
        while True:
            try:
                fcntl.flock(directory, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                if time.monotonic() >= deadline:
                    raise
                time.sleep(0.01)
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
        return value, Receipt(name, info.st_dev, info.st_ino, raw)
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
    """GL-RCA-1R + GL-RCA-2: caller holds the directory lock. Remove the canonical name only when its (device, inode, bytes)
    are exactly the receipt's. A registration receipt holds a descriptor to the original inode, so the current name must be
    that very inode (a replacement cannot have reused it) and the bytes must match; a receipt whose descriptor is already
    closed has been retired and does nothing. A receipt without a descriptor (legacy record, read back under the lock) is
    judged by (device, inode, bytes) alone. Registration receipts are closed by the caller on every path."""
    pin = receipt.pin
    if pin is not None and pin.fd is None:
        return
    try:
        _, current = _read(directory, receipt.name)
    except (FileNotFoundError, AuthorityRefused):
        return
    if pin is not None and (current.device, current.inode) != pin.identity():
        return
    if (current.device, current.inode, current.raw) != (receipt.device, receipt.inode, receipt.raw):
        return
    os.unlink(receipt.name, dir_fd=directory)
    os.fsync(directory)


def _unlink_published(directory, receipt):
    """Registration rollback (lock held): remove the canonical name only while it is still the file just published
    ((device, inode, bytes) match); a mismatching replacement is preserved. The directory is synced after cleanup."""
    try:
        now = os.stat(receipt.name, dir_fd=directory, follow_symlinks=False)
    except FileNotFoundError:
        return
    if (now.st_dev, now.st_ino) != (receipt.device, receipt.inode):
        return
    fd = os.open(receipt.name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=directory)
    try:
        same = os.read(fd, MAX_RECORD_BYTES + 1) == receipt.raw
    finally:
        os.close(fd)
    if same:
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
                 lock={'path': str(lock_path), 'identity': [info.st_dev, info.st_ino]},
                 nonce=secrets.token_hex(16))
    raw = json.dumps(value, sort_keys=True).encode()
    _require(len(raw) <= MAX_RECORD_BYTES)
    name = str(identity['pid']) + '.json'
    with _directory(create=True, wait=True) as directory:
        try:
            old, receipt = _read(directory, name)
        except FileNotFoundError:
            pass
        else:
            # Only positive evidence of a different incarnation permits PID-reuse recovery.
            _require(launch_journal._runner(old.get('runner')) and old['runner']['pid'] == identity['pid'])
            _require(old['runner'] != identity and _identity(identity['pid']) == identity)
            _unlink_receipt(directory, receipt)
        # The complete record is written and synced under a private name, then linked into the canonical name (os.link
        # fails if the name exists): no half-written record is ever visible. A private `.register-*` file can survive an
        # abrupt termination before the link, and a complete canonical record one after it; neither blocks later
        # registrations of another incarnation (stale-PID recovery above handles the record). Needs hard-link support.
        temporary = '.register-' + secrets.token_hex(8)
        fd = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600, dir_fd=directory)
        failure, published, cleanup = None, False, []
        receipt = pin = None
        try:
            info = os.fstat(fd)
            pin = _Pin(os.open(temporary, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=directory))
            _require(pin.identity() == (info.st_dev, info.st_ino))
            receipt = Receipt(name, info.st_dev, info.st_ino, raw, pin)  # built before publication
            _require(os.write(fd, raw) == len(raw))
            os.fsync(fd)
            os.link(temporary, name, src_dir_fd=directory, dst_dir_fd=directory, follow_symlinks=False)
            published = True
        except BaseException as exc:
            failure = exc
        for step in (lambda: os.close(fd), lambda: os.unlink(temporary, dir_fd=directory)):  # independently attempted
            try:
                step()
            except Exception as exc:
                cleanup.append(exc)
        if failure is None:
            try:
                os.fsync(directory)
            except BaseException as exc:
                failure = exc
        if failure is None and cleanup:
            failure = cleanup[0]  # a canonical record with a stray second link is never returned
        if failure is not None:
            if published:
                try:
                    _unlink_published(directory, receipt)
                except Exception as exc:
                    cleanup.append(exc)
            for exc in cleanup:
                if exc is not failure:
                    failure.add_note('registration cleanup also failed: %r' % (exc,))
            if pin is not None:
                try:
                    pin.close()  # rollback never keeps the original inode alive
                except Exception as exc:
                    failure.add_note('registration pin close also failed: %r' % (exc,))  # never masks the original
            raise failure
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
    try:
        with _directory(wait=True) as directory:
            _unlink_receipt(directory, receipt)
    finally:
        if receipt.pin is not None:
            receipt.pin.close()  # success, refusal and every exception
