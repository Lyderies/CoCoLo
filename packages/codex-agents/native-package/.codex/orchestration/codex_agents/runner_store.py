"""S26 go-live U6a (GL-STORE-1): the protected runner store, out of every child's reach.

The store is `<owner state>/projects/<project id>/runner/`:

* Resolved from the host project registry only (the ledger's `projects` table, read-only, by the keyed digest of the
  project's canonical root). A pointer, environment variable or file the project holds is never read, so a child in
  the project cannot steer the store anywhere (a). An unregistered project or a linked/relative project root refuses.
* Created owner-only (0700) and refused, never repaired, when another user could read or write it or when a link
  stands anywhere below the state root on the way to it.
* Read and written only under ONE shared lock (`store.lock` in the store; every RunnerStore and StoreRecords reader and writer takes it,
  waiting at most LOCK_WAIT_SECONDS) (d), and only from ONE fixed anchor, the store folder itself: record names are
  plain relative paths inside it, every folder below the anchor is opened without following a link, and no caller
  can supply a root or an anchor, so an out-of-anchor folder never silently becomes its own anchor (e).

`mount_refusal` is the mount-plan check (b, c): a container whose effective mounted objects (native engine bind
handles, with explicit backend evidence) includes the store, a sibling record folder (the S26 launch journal, the egress
network authority records, ...), the folder above them or any ancestor, by canonical path OR by device and inode
(hard links, case aliases and macOS firmlink aliases), is refused; an incomplete engine inspection or an unproven
VM guest namespace is refused too. Path-only source inspection cannot authorize a mount.

RECORD_INVENTORY is the complete round-1 record inventory: every record the runner modules keep under
`<project>/.orch` (and the pre-S32 archive beside it), with the place it takes in the store. Coordination locks stay
in the project (STAYS_IN_PROJECT, CH-5). The move itself is migration (U8); the owner CLI moves onto the store in U7.
Nothing here switches anything on: the `runner_store` activation gate stays closed (container_launch).
No file or database is touched at import.
"""
import contextlib
import errno
import fcntl
import fnmatch
import json
import os
import pwd
from pathlib import Path
import re
import sqlite3
import stat
import threading
import time
from dataclasses import dataclass

from . import runner_records
from .container_runtime import CONTAINER_HOME, MachineState, WORKSPACE_TARGET, podman_mount_tag

STORE_FOLDER = 'runner'
RECORDS_FOLDER = 'records'
LOCK_NAME = 'store.lock'
LOCK_WAIT_SECONDS = 10.0          # read at each call: a consumer waits at most this long for the shared lock
LOCK_POLL_SECONDS = 0.02
NAME_MAX_BYTES = 1024
MAX_MOUNTS = 64                   # a mount table longer than this is not a complete, checkable inspection
MAX_PROTECTED_ENTRIES = 20000     # all entries under the owner state, per inspection
MAX_MOUNT_ENTRIES = 20000         # all mounted descendants, per inspection; excess refuses
DATABASE_NAME = 'learning.sqlite3'
_PROJECT_ID = re.compile(r'prj_[0-9a-f]{32}')
_DIRECTORY = getattr(os, 'O_DIRECTORY', 0)
_CLOEXEC = getattr(os, 'O_CLOEXEC', 0)
_UNSAFE_ERRNOS = (errno.ELOOP, errno.ENOTDIR, errno.EMLINK)

MESSAGES = {
    'project_root_invalid': 'The project folder must be given as its own absolute path (no link, no relative path), '
                            'so its runner store cannot be found. Check the project path and try again. Nothing was changed.',
    'state_root_invalid': "CoCoLo's state folder could not be checked, so the runner store cannot be found. Nothing "
                          'was changed. Check the state folder and try again.',
    'registry_unreadable': "CoCoLo's project registry could not be read, so the runner store cannot be found. Nothing "
                           'was changed. Inspect the owner registry and try again.',
    'project_not_registered': 'This project is not registered with CoCoLo, so it has no runner store. Run setup for '
                              'the project first. Nothing was changed.',
    'store_inside_project': "CoCoLo's state folder is inside the project, where a child could reach the runner store. "
                            'Move the state folder out of the project. Nothing was changed.',
    'project_inside_state': "The project folder is inside CoCoLo's state folder, so a child working in it could reach "
                            'the runner store. Move the project out of the state folder. Nothing was changed.',
    'store_missing': 'This project has no runner store yet. Nothing was changed.',
    'store_not_private': 'The runner store folder is not private to you (another user could read or write it); it '
                         'was not repaired automatically. Make it owner-only (chmod 700) and try again.',
    'store_unsafe': 'The runner store holds a link or an unexpected file where a record or folder should be, so '
                    'nothing was read or written there. Inspect the store with the owner before trying again.',
    'name_outside_store': 'A runner record name must be a plain path inside the store; this one is not, so nothing '
                          'was read or written. Choose a plain record name inside the store and try again.',
    'name_reserved': "That name is the runner store's own lock, not a record; nothing was read or written. "
                     'Choose another record name and try again.',
    'record_unreadable': 'A runner record could not be read as JSON, so it was not changed.',
    'store_busy': 'The runner store is busy with another CoCoLo command; nothing was changed. Try again in a moment.',
}


class StoreRefused(RuntimeError):
    """A plain refusal with a stable code; the message never names a path."""

    def __init__(self, code, message=None):
        self.code = code
        super().__init__(message or MESSAGES[code])


class StoreBusy(StoreRefused):
    """The shared store lock stayed held for LOCK_WAIT_SECONDS; nothing was changed."""

    def __init__(self):
        super().__init__('store_busy')


# ---- (a) resolution from the host registry -----------------------------------------------------------------------
class _Resolution:
    """What open_store proved; the only thing a RunnerStore can be made from."""
    __slots__ = ('project_id', 'root')

    def __init__(self, project_id, root):
        self.project_id = project_id
        self.root = root


def _within(path, folder):
    path, folder = str(path), str(folder).rstrip('/')
    return path == folder or path.startswith(folder + '/')


def _registered_project_id(paths, canonical_root):
    """The active registration of exactly this canonical root, read-only from the ledger (never written, never a
    ledger owner), or None. StoreRefused('registry_unreadable') when the registry cannot be read."""
    from .collector_paths import StateError, _check_owner_mode
    from .learning_contracts import keyed_digest
    database = paths.root / DATABASE_NAME
    try:
        digest = keyed_digest(paths.digest_key(), str(canonical_root))
        _check_owner_mode(database, directory=False)
        connection = sqlite3.connect('%s?mode=ro' % database.as_uri(), uri=True, timeout=1)
        try:
            rows = connection.execute("SELECT project_id FROM projects WHERE root_digest=? AND status='active' "
                                      'LIMIT 2', (digest,)).fetchall()
        finally:
            connection.close()
    except (StateError, OSError, sqlite3.Error, ValueError):
        raise StoreRefused('registry_unreadable') from None
    if not rows:
        return None
    if len(rows) != 1 or not isinstance(rows[0][0], str) or not _PROJECT_ID.fullmatch(rows[0][0]):
        raise StoreRefused('registry_unreadable')
    return rows[0][0]


def open_owner_store(project, state_root=None):
    """Use the protected store for a registered owner CLI project, otherwise keep the pre-setup CLI available.

    Resolve the owner's spelling (including macOS /tmp) before the strict store lookup. Only an absent registry
    or an absent registration selects legacy commands; an unreadable registry or an unsafe store still refuses.
    This never creates state or registers a project. open_store remains strict for every protected-store caller.
    """
    from .collector_paths import CollectorPaths, StateError, _assert_no_symlink_components, default_state_root
    try:
        canonical = Path(project).resolve(strict=True)
        if not canonical.is_dir():
            raise ValueError('not a project directory')
    except (OSError, ValueError, RuntimeError):
        raise StoreRefused('project_root_invalid') from None
    try:
        root = default_state_root() if state_root is None else Path(state_root).expanduser()
        if not root.is_absolute():
            raise StateError('state root must be absolute')
        if not _checked_exists(root):
            if state_root is not None:
                return None if _default_registration(canonical) is None else _refuse('state_root_invalid')
            return None
        _assert_no_symlink_components(root)
        paths = CollectorPaths(root)
    except (StateError, OSError, TypeError, ValueError):
        raise StoreRefused('state_root_invalid') from None
    try:
        registry_exists = _checked_exists(paths.root / DATABASE_NAME)
    except OSError:
        raise StoreRefused('registry_unreadable') from None
    if not registry_exists:
        if state_root is not None:
            return None if _default_registration(canonical) is None else _refuse('registry_unreadable')
        return None
    if _registered_project_id(paths, canonical) is None:
        return None
    return open_store(canonical, paths.root)


def _refuse(code):
    raise StoreRefused(code)


def _default_registration(canonical):
    from .collector_paths import CollectorPaths, StateError, default_state_root
    try:
        root = default_state_root()
        if not _checked_exists(root) or not _checked_exists(root / DATABASE_NAME):
            return None
        return _registered_project_id(CollectorPaths(root), canonical)
    except (StateError, OSError, ValueError):
        raise StoreRefused('registry_unreadable') from None


def _checked_exists(path):
    try:
        os.lstat(path)
        return True
    except FileNotFoundError:
        return False


def open_store(project, state_root=None, *, create=True):
    """The project's RunnerStore, resolved from the host registry. `project` is the project root exactly as the
    owner's command names it (absolute, no link); `state_root` the owner state (default: where it is now). Nothing in
    the project is opened or read. create=False never creates the store (StoreRefused 'store_missing')."""
    from .collector_paths import CollectorPaths, StateError, _canonical_project_root
    try:
        given = Path(project)
        if '..' in given.parts:
            raise StateError('project root must be canonical')
        canonical = _canonical_project_root(given)
    except (StateError, OSError, TypeError, ValueError, RuntimeError):
        raise StoreRefused('project_root_invalid') from None
    try:
        paths = CollectorPaths(None if state_root is None else Path(state_root))
    except (StateError, OSError, TypeError, ValueError):
        raise StoreRefused('state_root_invalid') from None
    if _within(paths.root, canonical):
        raise StoreRefused('store_inside_project')
    if _within(canonical, paths.root):
        raise StoreRefused('project_inside_state')
    project_id = _registered_project_id(paths, canonical)
    if project_id is None:
        raise StoreRefused('project_not_registered')
    root = paths.root / 'projects' / project_id / STORE_FOLDER
    try:
        fd = runner_records.dir_fd(root, paths.root, create=create)
    except FileNotFoundError:
        raise StoreRefused('store_missing') from None
    except OSError:                  # a link or a non-folder on the way (UnsafeRecord is an OSError too)
        raise StoreRefused('store_unsafe') from None
    try:
        info = os.fstat(fd)
    finally:
        os.close(fd)
    if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.geteuid() or stat.S_IMODE(info.st_mode) & 0o077:
        raise StoreRefused('store_not_private')
    return RunnerStore(_Resolution(project_id, root))


# ---- the store: one shared lock (d), one fixed anchor (e) --------------------------------------------------------
class RunnerStore:
    """One project's protected runner store. Made only by open_store; it has no caller-supplied root or anchor.
    Every record reader and writer takes the shared lock, including aggregate reads and protection inventory. Every folder below the store is reached without following a link."""

    def __init__(self, resolution):
        if type(resolution) is not _Resolution:
            raise TypeError('a RunnerStore is opened with runner_store.open_store')
        self.project_id = resolution.project_id
        self.root = resolution.root
        self._threads = threading.Lock()
        self._holder = None

    # -- names and the anchor --
    def check_anchor(self, anchor):
        """The anchor of every store write: exactly the store folder. Anything else (None included, which would make
        the written folder its own anchor) is refused."""
        if anchor is None or not isinstance(anchor, Path) or anchor != self.root:
            raise StoreRefused('name_outside_store')
        return anchor

    def _path(self, name):
        if type(name) is not str or not name or '\0' in name or name.startswith('/'):
            raise StoreRefused('name_outside_store')
        try:
            if len(name.encode('utf-8')) > NAME_MAX_BYTES:
                raise StoreRefused('name_outside_store')
        except UnicodeEncodeError:
            raise StoreRefused('name_outside_store') from None
        parts = name.split('/')
        if any(part in ('', '.', '..') for part in parts):
            raise StoreRefused('name_outside_store')
        if name.casefold() == LOCK_NAME.casefold():
            raise StoreRefused('name_reserved')
        return self.root.joinpath(*parts)

    @contextlib.contextmanager
    def _safety(self):
        """A link, special file or foreign file met on the way is the plain refusal 'store_unsafe'."""
        try:
            yield
        except runner_records.UnsafeRecord:
            raise StoreRefused('store_unsafe') from None
        except OSError as error:
            if error.errno in _UNSAFE_ERRNOS:
                raise StoreRefused('store_unsafe') from None
            raise

    # -- the shared lock --
    @contextlib.contextmanager
    def locked(self):
        """The store's one shared lock (an flock on `store.lock`, so every process and every store object of this
        project agree), held for the block; re-entrant within one consumer. StoreBusy after LOCK_WAIT_SECONDS."""
        me = threading.get_ident()
        if self._holder == me:
            yield
            return
        wait = max(0.0, float(LOCK_WAIT_SECONDS))
        deadline = time.monotonic() + wait
        if not self._threads.acquire(timeout=wait):
            raise StoreBusy()
        try:
            with self._safety():
                fd = runner_records.open_lock(self.root / LOCK_NAME, self.check_anchor(self.root))
            try:
                while True:
                    try:
                        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                        break
                    except BlockingIOError:
                        remaining = deadline - time.monotonic()
                        if remaining <= 0:
                            raise StoreBusy() from None
                        time.sleep(min(LOCK_POLL_SECONDS, remaining))
                self._holder = me
                try:
                    with self._safety():
                        yield
                finally:
                    self._holder = None
            finally:
                os.close(fd)            # closing releases the flock
        finally:
            self._threads.release()

    # -- mutators (each takes the shared lock) --
    def write(self, name, data, *, confirm=False):
        path = self._path(name)
        with self.locked():
            runner_records.atomic_write(path, data, durable=True, anchor=self.check_anchor(self.root), confirm=confirm)

    def append(self, name, data):
        path = self._path(name)
        if not isinstance(data, (bytes, bytearray)):
            raise TypeError('append takes bytes')
        with self.locked():
            runner_records.append_bytes(path, bytes(data), self.check_anchor(self.root))

    def remove(self, name):
        path = self._path(name)
        with self.locked():
            runner_records.remove(path, self.check_anchor(self.root))

    def update(self, name, change):
        """Read-modify-write of one JSON record under the lock: `change(value or None)` gives the new value."""
        path = self._path(name)
        with self.locked():
            raw = self.read(name)
            try:
                value = None if raw is None else json.loads(raw)
            except (ValueError, RecursionError):
                raise StoreRefused('record_unreadable') from None
            new = change(value)
            runner_records.atomic_write(path, json.dumps(new), durable=True, anchor=self.check_anchor(self.root))
            return new

    # -- readers: the same lock covers appends and multi-file handoffs --
    @staticmethod
    def _read_at(folder, name):
        try:
            fd = runner_records.open_regular(name, dir_fd=folder)
        except FileNotFoundError:
            return None
        try:
            if os.fstat(fd).st_size > runner_records.RECORD_MAX:
                raise runner_records.UnsafeRecord('record exceeds its bound')
            data = runner_records._read_fd(fd, runner_records.RECORD_MAX)
        finally:
            os.close(fd)
        if len(data) > runner_records.RECORD_MAX:
            raise runner_records.UnsafeRecord('record exceeds its bound')
        return data

    def read(self, name):
        """Bounded record bytes, or None; the checked folder stays open until the read completes."""
        path = self._path(name)
        with self.locked():
            try:
                folder = runner_records.dir_fd(path.parent, self.check_anchor(self.root), create=False)
            except FileNotFoundError:
                return None
            try:
                return self._read_at(folder, path.name)
            finally:
                os.close(folder)

    def exists(self, name):
        path = self._path(name)
        with self.locked():
            try:
                folder = runner_records.dir_fd(path.parent, self.check_anchor(self.root), create=False)
            except FileNotFoundError:
                return False
            try:
                info = os.stat(path.name, dir_fd=folder, follow_symlinks=False)
            except FileNotFoundError:
                return False
            finally:
                os.close(folder)
            if not stat.S_ISREG(info.st_mode):
                raise StoreRefused('store_unsafe')
            return True

    def records(self, **options):
        return StoreRecords(self, **options)

    def write_project(self, record, *, state_root, now_ms):
        from . import spiral_records
        with self.locked():
            self.read('records/project.json')  # checked, no-follow path through the record folder
            spiral_records.write_project(self._path('records'), record, seal_root=state_root, now_ms=now_ms)

    def release_custody(self):
        from .runner import cmd_release_custody
        with self.locked():
            self.read('custody.json')
            self.read('state.json')
            return cmd_release_custody(self.root, self.root)

    def make_lifetime(self, endpoint):
        from .runner_lifetime import Lifetime
        with self.locked():
            self.read('lifetime.json')
            return Lifetime(self._path('lifetime.json'), endpoint, anchor=self.root)


class StoreRecords(runner_records.Records):
    """The orchestrator records (state, hand-offs, packet) kept in the store's `records/` folder: anchored at the
    store, and every read-modify-write takes the store's shared lock instead of a lock file of its own."""

    def __init__(self, store, keep_full=3, max_decisions=20, clock=time.time):
        if not isinstance(store, RunnerStore):
            raise TypeError('StoreRecords are opened from a RunnerStore')
        self._store = store
        super().__init__(store.root / RECORDS_FOLDER, keep_full=keep_full, max_decisions=max_decisions, clock=clock,
                         anchor=store.check_anchor(store.root))

    def _lock(self):
        return self._store.locked()

    @staticmethod
    def _decode(raw):
        try:
            value = json.loads(raw) if raw is not None else None
            return value if isinstance(value, dict) else None
        except (ValueError, RecursionError):
            return None

    def _read_json(self, path):
        return self._decode(self._store.read(str(path.relative_to(self._store.root))))

    def state(self):
        with self._lock():
            return super().state()

    def handoffs(self):
        with self._lock():
            try:
                folder = runner_records.dir_fd(self._hdir(), self._store.check_anchor(self._store.root), create=False)
            except FileNotFoundError:
                return []
            try:
                out = []
                for name in sorted(os.listdir(folder)):
                    if fnmatch.fnmatchcase(name, 'h-*.json'):
                        record = self._decode(self._store._read_at(folder, name))
                        if record and 'version' in record:
                            out.append(record)
                return sorted(out, key=lambda record: record['version'])
            finally:
                os.close(folder)

    def get(self, version=None, preamble=None):
        with self._lock():
            return super().get(version, preamble)

    def resume_packet(self, preamble=None, version=None):
        with self._lock():
            return super().resume_packet(preamble, version)

    def snapshot_git(self, cwd):
        # Unlike get/resume_packet this writes state via set_git when git returns a branch or HEAD.
        with self._lock():
            return super().snapshot_git(cwd)


# ---- (b, c) the mount plan -----------------------------------------------------------------------------------------
REACH_MESSAGE = ("A container mount would reach CoCoLo's protected runner records (the runner store, its launch "
                 'journal or network records, or a folder above them), so nothing was started.')
INCOMPLETE_MESSAGE = ('The container engine or machine could not be inspected completely, so CoCoLo cannot prove the '
                      "runner records are out of the child's reach; nothing was started.")
_MOUNT_TYPES_WITH_SOURCE = ('bind', 'volume')
_MOUNT_TYPES_WITHOUT_SOURCE = ('tmpfs',)


def _identity(info):
    return info.st_dev, info.st_ino


class _ScanChanged(Exception):
    """The observed tree changed during inspection; never approve that observation."""


def _stamp(info):
    if stat.S_ISREG(info.st_mode):
        # Content writes do not change which object is exposed by a mount.
        return info.st_dev, info.st_ino, info.st_mode
    return info.st_dev, info.st_ino, info.st_mtime_ns, info.st_ctime_ns, info.st_mode


def _verify_directories(fd, snapshot):
    """Reopen every recorded directory after the final walk, without retaining sibling descriptors.

    Only paths from the bounded snapshot are visited; every component is opened relative to its parent with
    no symlink following. Release each parent after opening its child, including on a failed verification.
    """
    for path, stamp in snapshot.items():
        if not stat.S_ISDIR(stamp[-1]):
            continue
        current = fd
        try:
            for name in path:
                child = os.open(name, os.O_RDONLY | _DIRECTORY | os.O_NOFOLLOW | _CLOEXEC,
                                dir_fd=current)
                if current != fd:
                    os.close(current)
                current = child
            if _stamp(os.fstat(current)) != stamp:
                raise _ScanChanged()
        except (OSError, ValueError) as error:
            # A recorded directory can no longer be verified at its recorded location.
            raise _ScanChanged() from error
        finally:
            if current != fd:
                os.close(current)


def _scan_bound(fd, budget, max_entries, protected=frozenset(), *, reject_multilink=False):
    """Require two identical bounded walks of the effective object, never its source name.

    Only directories are opened: closing even a duplicate regular-file descriptor would drop this process's
    POSIX record locks. The stack owns one directory descriptor per active level, independent of tree breadth.
    Compare every directory's identity/change stamp across walks and recheck all directories after the final
    walk: later siblings can change already-finished ones. True means reach, None incomplete.
    """
    baseline = None
    initial_budget = budget[0]
    for _ in range(2):
        pending = []
        snapshot = {}
        identities = set()
        budget[0] = initial_budget
        try:
            root = os.fstat(fd)
            snapshot[()] = _stamp(root)
            if baseline is not None and baseline.get(()) != snapshot[()]:
                raise _ScanChanged()
            if _identity(root) in protected:
                return True
            if reject_multilink and stat.S_ISREG(root.st_mode) and root.st_nlink != 1:
                return None
            identities.add(_identity(root))
            if stat.S_ISDIR(root.st_mode):
                pending.append((os.dup(fd), (), root, None))
            elif not stat.S_ISREG(root.st_mode):
                return None
            while pending:
                current, path, before, names = pending[-1]
                if names is None:
                    listed = []
                    with os.scandir(current) as entries:
                        for entry in entries:
                            budget[0] += 1
                            if budget[0] > max_entries:
                                return None
                            listed.append(entry.name)
                    names = iter(listed)
                    pending[-1] = (current, path, before, names)
                name = next(names, None)
                if name is None:
                    if _stamp(os.fstat(current)) != _stamp(before):
                        raise _ScanChanged()
                    pending.pop()
                    os.close(current)
                    continue
                child_path = path + (name,)
                info = os.stat(name, dir_fd=current, follow_symlinks=False)
                snapshot[child_path] = _stamp(info)
                if baseline is not None and baseline.get(child_path) != snapshot[child_path]:
                    raise _ScanChanged()
                key = _identity(info)
                if key in protected:
                    return True
                if reject_multilink and stat.S_ISREG(info.st_mode) and info.st_nlink != 1:
                    return None
                identities.add(key)
                if stat.S_ISDIR(info.st_mode):
                    child = os.open(name, os.O_RDONLY | _DIRECTORY | os.O_NOFOLLOW | _CLOEXEC,
                                    dir_fd=current)
                    pending.append((child, child_path, info, None))
                    if _stamp(os.fstat(child)) != _stamp(info):
                        raise _ScanChanged()
                elif not stat.S_ISREG(info.st_mode):
                    return None
            if _stamp(os.fstat(fd)) != _stamp(root):
                raise _ScanChanged()
        except (OSError, ValueError):
            return None
        finally:
            for current, _, _, _ in pending:
                os.close(current)
        if baseline is not None and snapshot != baseline:
            raise _ScanChanged()
        baseline = snapshot
    _verify_directories(fd, snapshot)
    return identities


def _protected(store):
    """The whole owner state and its physical ancestors, under this project's shared record lock.
    Identity comparisons cover case aliases and firmlinks without guessing filesystem case sensitivity."""
    with store.locked():
        state_root = store.root.parent.parent.parent
        try:
            fd = os.open(state_root, os.O_RDONLY | _DIRECTORY | os.O_NOFOLLOW | _CLOEXEC)
            try:
                identities = _scan_bound(fd, [0], MAX_PROTECTED_ENTRIES)
                if identities is None:
                    return None
                for _ in range(4096):
                    here = _identity(os.fstat(fd))
                    identities.add(here)
                    up = os.open('..', os.O_RDONLY | _DIRECTORY | _CLOEXEC, dir_fd=fd)
                    os.close(fd)
                    fd = up
                    if _identity(os.fstat(fd)) == here:
                        return frozenset(identities)
                return None
            finally:
                os.close(fd)
        except (OSError, ValueError):
            return None


def _mount_sources(inspection):
    """The host sources of a complete engine mount table (podman inspect's `Mounts`), or None when incomplete."""
    if not isinstance(inspection, dict):
        return None
    mounts = inspection.get('Mounts')
    if not isinstance(mounts, list) or len(mounts) > MAX_MOUNTS:
        return None
    sources = []
    destinations = set()
    for mount in mounts:
        if not isinstance(mount, dict):
            return None
        destination = mount.get('Destination')
        if (type(destination) is not str or not destination.startswith('/') or '\0' in destination
                or any(part in ('.', '..') for part in destination.split('/')) or destination in destinations):
            return None
        destinations.add(destination)
        kind = mount.get('Type')
        if kind in _MOUNT_TYPES_WITHOUT_SOURCE:
            continue
        if kind not in _MOUNT_TYPES_WITH_SOURCE:
            return None
        source = mount.get('Source')
        if type(source) is not str or not source.startswith('/') or '\0' in source:
            return None
        sources.append((destination, source))
    return sources


def _machine_shares(machine, machine_shares):
    """[(guest target, host folder)] of every VM share, each proven by its podman tag against the host folders the
    machine is set to share; None when the machine or any share cannot be proven."""
    from .container_runtime import MachineState, podman_mount_tag
    if not isinstance(machine, MachineState) or not machine.running or machine.shares is None or machine.mounts is None:
        return None
    if not isinstance(machine_shares, (tuple, list)) or not machine_shares:
        return None
    tags = {}
    for host in machine_shares:
        text = str(host) if isinstance(host, (str, Path)) else None
        if not text or not text.startswith('/'):
            return None
        tags[podman_mount_tag(text)] = text
    if len(machine.mounts) > MAX_MOUNTS:
        return None
    shares = []
    for row in machine.mounts:
        if not (isinstance(row, tuple) and len(row) == 3 and all(type(part) is str for part in row)):
            return None
        tag, target, _kind = row
        if tag not in tags or not target.startswith('/'):
            return None                             # a share or mount no named host folder accounts for
        shares.append((target, tags[tag]))
    if not set(machine.shares) <= {target for target, _ in shares}:
        return None                                 # a share whose host folder is not proven by a mount
    return shares


def mount_refusal(store, inspection, *, backend=None, bound_sources=None, machine=None, machine_shares=None):
    """Check at use, under the shared store lock. An explicit backend is mandatory.

    Native bind/volume entries require `bound_sources[destination]`: a borrowed, readable descriptor of the object
    ACTUALLY BOUND, supplied by the trusted engine adapter (opened in its mount namespace, or held from an fd-based
    bind). Opening inspection['Source'] after create is NOT evidence. Handles must describe the effective namespace,
    including nested mounts, and remain alive through admission/use. This function never closes caller handles.
    Plain podman inspect does not supply that proof: without an adapter the plan refuses. No adapter is enabled here.

    VM share paths alone cannot prove guest symlink resolution or bind identity. VM approval therefore refuses until
    an engine adapter can supply that proof; a known dangerous share still reports reach. No guest-to-host string map.
    """
    from .container_runtime import Refusal
    incomplete = Refusal('mount_inspection_incomplete', INCOMPLETE_MESSAGE)
    reach = Refusal('mount_reaches_runner_store', REACH_MESSAGE)
    try:
        sources = _mount_sources(inspection)
        if sources is None or backend not in ('native', 'vm'):
            return incomplete
        if backend == 'native' and (machine is not None or machine_shares is not None):
            return incomplete
        with store.locked():
            protected = _protected(store)
            if protected is None:
                return incomplete
            budget = [0]
            if backend == 'vm':
                shares = _machine_shares(machine, machine_shares)
                if shares is None:
                    return incomplete
                for _, host in shares:
                    try:
                        fd = os.open(host, os.O_RDONLY | _DIRECTORY | _CLOEXEC)
                        try:
                            if _scan_bound(fd, budget, MAX_MOUNT_ENTRIES, protected) is True:
                                return reach
                        finally:
                            os.close(fd)
                    except (OSError, ValueError):
                        return incomplete
                return incomplete
            if not isinstance(bound_sources, dict) or set(bound_sources) != {dest for dest, _ in sources}:
                return incomplete
            for destination, _ in sources:
                fd = bound_sources[destination]
                if type(fd) is not int or fd < 0:
                    return incomplete
                try:
                    verdict = _scan_bound(fd, budget, MAX_MOUNT_ENTRIES, protected)
                except OSError:
                    return incomplete
                if verdict is True:
                    return reach
                if verdict is None:
                    return incomplete
            return None
    except _ScanChanged:
        return Refusal('mount_inspection_changed',
                       'A folder changed while CoCoLo checked the mounts; nothing was started. Try again.')
    except (StoreRefused, OSError):
        return incomplete


# ---- (a) the complete round-1 record inventory -------------------------------------------------------------------
@dataclass(frozen=True)
class InventoryEntry:
    store: str               # where it lives in the store (relative; may be a pattern)
    legacy: str | None       # where round 1 kept it, relative to the project root (a pattern), or None
    what: str


# orch_goal.JSONL: the goal store's row files (kept here, not imported: the store never loads the goal engine).
GOAL_ROW_FILES = ('units', 'evidence', 'questions', 'decisions', 'log', 'ended', 'ledger-outbox')
_GOAL_FILES = (('goal.json', 'the goal'), ('steps.json', 'goal steps'), ('failures.json', 'goal failure bins'),
               ('meta.json', 'goal store metadata'), ('transaction.json', 'goal store commit journal'),
               ('proposals.jsonl', 'goal proposals from the orchestrator'),
               *((name + '.jsonl', 'goal rows: ' + name) for name in GOAL_ROW_FILES))


def _entries():
    rows = [
        # runner.py, the .orch folder itself
        ('state.json', 'runner state: command ledger, inbox stream, cursor (runner.py)'),
        ('custody.json', 'runner session custody (runner_proc)'),
        ('custody.unreadable-*.json', 'kept copies of an unreadable custody record'),
        ('events.jsonl', 'runner event log'),
        ('inbox.jsonl', 'owner messages (say) waiting for the runner'),
        ('lifetime.json', 'lifetime request record (runner_lifetime)'),
        ('runner.lock', 'one-runner-per-project lock'),
        ('runner.pid', 'the running runner'),
        ('STOP', 'owner stop marker'),
        ('PAUSE', 'owner pause marker'),
        ('HANDOFF_NOW', 'owner hand-off request marker'),
        ('PHASE_DONE', 'phase-done marker'),
        ('handoffs/handoff-*.md', 'exported hand-off text'),
        # runner_records.Records and runner_core_records.CoreRecords: .orch/records
        ('records/state.json', 'continuous orchestrator state'),
        ('records/handoff.json', 'the latest handoff.get answer'),
        ('records/handoffs/h-*.json', 'versioned hand-off records'),
        ('records/commands.jsonl', 'the owner command stream (runner_intake)'),
        ('records/decisions.jsonl', 'recorded decisions'),
        ('records/command_acks.jsonl', 'command acknowledgements'),
        ('records/activity.jsonl', 'orchestrator activity'),
        ('records/messages.jsonl', 'messages'),
        ('records/history.jsonl', 'stop history'),
        ('records/changes.json', 'files the agents changed (format 2)'),
        ('records/diffs.jsonl', 'diffs (empty since decision 697)'),
        # spiral_records: .orch/records
        ('records/project.json', 'spiral project record'),
        ('records/priority.json', 'spiral priority steps'),
        ('records/usage.json', 'spiral usage record (sealed)'),
        ('records/reviews.jsonl', 'spiral review history'),
        ('records/launches.jsonl', 'spiral launch history'),
    ]
    for folder in ('goal', 'records/goal'):          # orch_goal.GoalStore: both locations runner_archive upgrades
        for name, what in _GOAL_FILES:
            rows.append((folder + '/' + name, what))
        parent = folder.rpartition('/')[0]
        prefix = parent + '/' if parent else ''
        rows.append((prefix + 'GOAL-*.md', 'goal summary beside the goal store'))
        rows.append((prefix + 'goal-before-s36b.json', 'pre-S36b backup of the goal store'))
    entries = [InventoryEntry(store, '.orch/' + store, what) for store, what in rows]
    entries += [
        InventoryEntry('archives/orch-before-s32.json', '.orch-before-s32.json',
                       'pre-S32 archive of every runner record (runner_archive.upgrade, beside .orch)'),
        InventoryEntry(LOCK_NAME, '.orch/records/.records.lock', "replaced by the store's one shared lock"),
        InventoryEntry(LOCK_NAME, '.orch/records/.spiral.lock', "replaced by the store's one shared lock"),
    ]
    return tuple(entries)


RECORD_INVENTORY = _entries()
# Owner-root refusal evidence is never migrated into a project's removable runner subtree.
ACCOUNT_RECORDS = ('runner-refused-*',)
# The folders and files beside the store in <state>/projects/<project id>/: protected with it (mount_refusal walks the
# whole folder, so one not listed here is protected too).
JOURNAL_FOLDER = 'launches'
SIBLING_RECORDS = (
    (JOURNAL_FOLDER, 'the S26 launch journal (launch_journal, container_launch.journal_state_root)'),
    ('egress', 'run network authority records: proxy policy and policy.lock (container_launch.networks_for_runtime)'),
    ('history.sqlite3', 'the project store'),
    ('service-restarts.json', 'project service restarts (service_restart)'),
    ('usage-recovery.json', 'usage recovery journal (client_runtime)'),
    ('wake-unpublished', 'unpublished wake markers (project_wake)'),
)
# Coordination locks stay in the project (CH-5, GL-STORE-4): they are never inventoried or moved.
STAYS_IN_PROJECT = ('.orch/MERGE_LOCK', '.orch/WIDE_PASS_LOCK', '.orch/INSTALL_LOCK')
# U8 creates these only in the protected store; they have no legacy source path.
MIGRATION_RECORDS = ('migration.json', 'archives/migration-*/files')


def inventoried(path):
    """True when `path` (relative to the project root) is a round-1 runner record that moves into the store."""
    if type(path) is not str or not path or path.startswith('/') or '\0' in path or path in STAYS_IN_PROJECT:
        return False
    parts = path.split('/')
    if any(part in ('', '.', '..') for part in parts):
        return False
    for entry in RECORD_INVENTORY:
        if entry.legacy is None:
            continue
        pattern = entry.legacy.split('/')
        if len(pattern) == len(parts) and all(fnmatch.fnmatchcase(part, glob) for part, glob in zip(parts, pattern)):
            return True
    return False


# ---- U6c: share and mount PLAN only -----------------------------------------------------
# S26 U6c: proposed share/mount layout, NOT a launch permission or engine adapter.
#
# Nothing imports this from a product route. No folders are staged or copied here.
# One Mac host share holds workspaces and per-run *credential-free* bridge inputs.
# The bridge's original control.parent (answers, claims, other runs) stays private.
# Only the selected workspace and input leaf are proposed read-only workload binds.
# HOME and /tmp remain container tmpfs; no login bind or secret environment exists.
#
# D-U0: authentication is injected outside the workload. VM logins, refresh writer
# markers, proxy admin, CA private key, upstream trust and derived proxy policy live
# on private VM disk. Host egress authority stays beside the protected runner store;
# future trusted control transport must provision bounded policy, never share that
# directory. Linux uses protected owner state for the same proxy-private material.
# U17a must implement method/path restrictions, network-bound run identity, TLS
# validation, refresh and trusted observations; provider compatibility remains live
# proof. This plan does not claim any of those operations already work.
#
# Path inspection here is a preflight snapshot. Native effective validation ALSO
# requires borrowed handles of actual binds from a trusted adapter, held through
# use, per runner_store.mount_refusal. Opening Source after create is not evidence.
# VM effective validation always refuses until a guest adapter exists. Share-table
# validation alone never grants effective mount approval. All gates stay closed.


class PlanRefused(ValueError):
    """Local planning exception, not a new runtime/wire refusal code; no host paths."""


@dataclass(frozen=True)
class Mount:
    role: str
    source: Path
    target: str
    read_only: bool = True


@dataclass(frozen=True)
class PrivateLocation:
    role: str
    domain: str
    path: Path


@dataclass(frozen=True)
class MountPlan:
    backend: str
    share_root: Path
    workspace: Path
    bridge_input: Path
    private_scratch: Path
    run_token: str
    shares: tuple[Path, ...]
    mounts: tuple[Mount, ...]
    private: tuple[PrivateLocation, ...]
    identities: tuple[tuple[int, int], ...]
    authentication: str = 'trusted-egress-injection'
    home: str = CONTAINER_HOME
    tmpfs: tuple[str, ...] = ('/tmp', CONTAINER_HOME)


def _refuse():
    raise PlanRefused('The share or mount plan is unsafe or incomplete; nothing was started.')


def _path(value):
    if not isinstance(value, (str, Path)):
        _refuse()
    path = Path(value)
    if not path.is_absolute() or '..' in path.parts or '\0' in str(path) or path.resolve() != path:
        _refuse()
    return path


@contextlib.contextmanager
def _directory(path):
    """Open every component without following links; caller owns only a borrowed fd."""
    fd = os.open(path.anchor, os.O_RDONLY | os.O_DIRECTORY | os.O_CLOEXEC)
    try:
        for part in path.parts[1:]:
            child = os.open(part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC, dir_fd=fd)
            os.close(fd)
            fd = child
        yield fd
    finally:
        os.close(fd)


def _overlap(left, right):
    return left.is_relative_to(right) or right.is_relative_to(left)


def _owner_home():
    # The password database is host authority; a child-controlled HOME is not.
    try:
        return _path(Path(pwd.getpwuid(os.geteuid()).pw_dir).resolve())
    except (KeyError, TypeError, OSError, RuntimeError, ValueError):
        _refuse()


def _run_layout(store, root, run_token):
    """Read the existing admitted run record from this store's private sibling.

    No caller record/path or new persisted shape: the launch token selects a
    checked journal entry; its token names the staged input leaf and its workspace
    is the bridge's original control.parent. U17 still owns actual staging.
    """
    from .launch_journal import MAX_ENTRY_BYTES, checked_entry
    if type(run_token) is not str or re.fullmatch(r'lnc_[0-9a-f]{32}', run_token) is None:
        _refuse()
    with _directory(store.root.parent / 'launches') as parent:
        info = os.fstat(parent)
        if info.st_uid != os.geteuid() or info.st_mode & 0o077:
            _refuse()
        fd = os.open(run_token + '.json', os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC,
                     dir_fd=parent)
        try:
            info = os.fstat(fd)
            if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.geteuid() or info.st_mode & 0o077
                    or info.st_nlink != 1 or info.st_size > MAX_ENTRY_BYTES):
                _refuse()
            try:
                record = checked_entry(json.loads(os.read(fd, MAX_ENTRY_BYTES + 1)))
            except (AttributeError, KeyError, TypeError, ValueError, RecursionError):
                # Malformed field shapes may be rejected by the shared parser via
                # an exception (for example an unhashable state). Keep the plan's
                # public failure path plain and path-free.
                _refuse()
        finally:
            os.close(fd)
    if (record is None or record.get('version') != 2 or record.get('token') != run_token
            or record.get('project_id') != store.project_id or type(record.get('lease')) is not dict
            or record['lease'].get('project_id') != store.project_id
            or type(record.get('bridge_run_id')) is not str or record.get('state') != 'intent'):
        _refuse()
    return root / 'bridge-inputs' / record['token'], _path(record.get('workspace'))


def _private_locations(store, backend, private_scratch):
    state = store.root.parent.parent.parent
    proxy_root = Path('/var/lib/cocolo-private') if backend == 'vm' else state / 'proxy-private'
    domain = 'guest' if backend == 'vm' else 'host'
    return (
        PrivateLocation('owner_home', 'host', _owner_home()),
        PrivateLocation('state', 'host', state),
        PrivateLocation('runner_store', 'host', store.root),
        PrivateLocation('bridge_scratch', 'host', private_scratch),
        PrivateLocation('egress_records', 'host', store.root.parent / 'egress'),
        *(PrivateLocation(role, domain, proxy_root / name) for role, name in (
            ('logins', 'logins'), ('writer_markers', 'writer-markers'), ('proxy_admin', 'admin'),
            ('ca_private_key', 'tls/ca.key'), ('upstream_trust', 'tls/upstream-trust'),
            ('proxy_policy', 'policy'))),
    )


def _scratch_protected(fd):
    protected = _scan_bound(fd, [0], MAX_PROTECTED_ENTRIES)
    if not isinstance(protected, set):
        _refuse()
    return protected


def _check_sources(store, sources, scratch_fd, home_fd):
    """Protect named private trees and refuse multi-linked files in shared trees.

    Owner home itself is pinned, never inventoried: a registered project below it
    may be shared while unrelated links, sockets and protected folders stay private.
    """
    inspection = {'Mounts': [dict(Type='bind', Source=str(path), Destination=f'/check/{index}', RW=False)
                             for index, (path, _fd) in enumerate(sources)]}
    handles = {f'/check/{index}': fd for index, (_path, fd) in enumerate(sources)}
    # Reject reaching home before any whole-tree store scan can enter it.
    protected = _scratch_protected(scratch_fd) | {_identity(os.fstat(home_fd))}
    budget = [0]
    for _path_value, fd in sources:
        result = _scan_bound(fd, budget, MAX_MOUNT_ENTRIES, protected, reject_multilink=True)
        if not isinstance(result, set):
            _refuse()
    if mount_refusal(store, inspection, backend='native', bound_sources=handles) is not None:
        _refuse()


def build_plan(*, store, backend, share_root, workspace, bridge_input, private_scratch, run_token):
    """Validate existing candidate directories; return an immutable proposal only.

    The registered project and existing admitted launch journal record bind the
    workspace, staged input leaf and original private control.parent. Caller paths
    must match those authorities. Owner home comes from the password database.
    No source content is copied and no directories are created
    (the existing store's shared lock may be opened by U6a's validation).
    """
    try:
        if type(store) is not RunnerStore or backend not in ('vm', 'native'):
            _refuse()
        root, work, inputs, scratch = map(_path, (share_root, workspace, bridge_input, private_scratch))
        state = store.root.parent.parent.parent
        if (root == work or root == inputs or not work.is_relative_to(root) or not inputs.is_relative_to(root)
                or _overlap(work, inputs) or _overlap(root, state) or _overlap(root, store.root)
                or _overlap(root, scratch) or _owner_home().is_relative_to(root)
                or (backend == 'vm' and _overlap(root, Path('/var/lib/cocolo-private')))):
            _refuse()
        with store.locked(), contextlib.ExitStack() as stack:
            from .collector_paths import CollectorPaths
            if _registered_project_id(CollectorPaths(state), work) != store.project_id:
                _refuse()
            expected_inputs, expected_scratch = _run_layout(store, root, run_token)
            if inputs != expected_inputs:
                _refuse()
            if scratch != expected_scratch:
                _refuse()
            paths = (root, work, inputs, scratch, _owner_home())
            fds = tuple(stack.enter_context(_directory(path)) for path in paths)
            identities = tuple(_identity(os.fstat(fd)) for fd in fds)
            if len(set(identities)) != len(identities):
                _refuse()
            # Scan the entire shared root even though the workload sees only two leaves.
            _check_sources(store, [(root, fds[0])], fds[3], fds[4])
            # Fail if any source was replaced while its held object was inspected.
            # This remains a preflight snapshot; effective binds need their own handles.
            for path, identity in zip(paths, identities):
                with _directory(path) as current:
                    if _identity(os.fstat(current)) != identity:
                        _refuse()
            return MountPlan(backend, root, work, inputs, scratch, run_token,
                             (root,) if backend == 'vm' else (),
                             (Mount('workspace', work, WORKSPACE_TARGET),
                              Mount('bridge_input', inputs, '/run/cocolo/input')),
                             _private_locations(store, backend, scratch), identities)
    except (OSError, RuntimeError, ValueError) as error:
        if isinstance(error, PlanRefused):
            raise
        _refuse()


def validate_plan(plan, store):
    """Recheck shape, private inventory, current source identities and contents."""
    if type(plan) is not MountPlan:
        _refuse()
    fresh = build_plan(store=store, backend=plan.backend, share_root=plan.share_root,
                       workspace=plan.workspace, bridge_input=plan.bridge_input,
                       private_scratch=plan.private_scratch, run_token=plan.run_token)
    if plan != fresh:
        _refuse()


def validate_shares(plan, machine):
    """Compare a complete synthetic/adapter share table; not guest bind proof.

    The caller must also validate_plan against the registry-resolved store and
    validate_effective before any future use. Native Linux has no VM shares.
    """
    if type(plan) is not MountPlan:
        _refuse()
    if plan.backend == 'native' and not plan.shares and machine is None:
        return
    if plan.backend != 'vm' or plan.shares != (plan.share_root,):
        _refuse()
    root = str(plan.share_root)
    if (not isinstance(machine, MachineState) or machine.name != 'cocolo' or machine.running is not True
            or machine.shares != (root,)
            or machine.mounts != ((podman_mount_tag(root), root, 'virtiofs'),)):
        _refuse()


def validate_effective(plan, store, inspection, *, bound_sources=None):
    """Native synthetic effective-bind validation; VM always refuses pending adapter.

    Descriptor values must represent actual effective mounted objects including
    nested mounts, held through admission/use. No product supplies them yet.
    Engine-managed tmpfs mounts may be present at the two planned destinations;
    no other binds, volumes or unknown mounts are accepted.
    """
    validate_plan(plan, store)
    if plan.backend != 'native':
        raise PlanRefused('VM guest bind identity is unproven; nothing was started.')
    if not isinstance(inspection, dict) or not isinstance(bound_sources, dict):
        _refuse()
    mounts = inspection.get('Mounts')
    if not isinstance(mounts, list) or len(mounts) > len(plan.mounts) + len(plan.tmpfs):
        _refuse()
    expected = {entry.target: entry for entry in plan.mounts}
    if set(bound_sources) != set(expected):
        _refuse()
    seen = set()
    try:
        with (store.locked(), _directory(plan.private_scratch) as scratch_fd,
              _directory(_owner_home()) as home_fd):
            if (_identity(os.fstat(scratch_fd)) != plan.identities[3]
                    or _identity(os.fstat(home_fd)) != plan.identities[4]):
                _refuse()
            sources = []
            for row in mounts:
                if not isinstance(row, dict):
                    _refuse()
                target = row.get('Destination')
                if type(target) is not str or target in seen:
                    _refuse()
                seen.add(target)
                if row.get('Type') == 'tmpfs' and target in plan.tmpfs and not row.get('Source'):
                    continue
                entry = expected.get(target)
                if (entry is None or row.get('Type') != 'bind' or row.get('Source') != str(entry.source)
                        or row.get('RW') is not False):
                    _refuse()
                fd = bound_sources[target]
                if type(fd) is not int or fd < 0:
                    _refuse()
                index = 1 if entry.role == 'workspace' else 2
                if _identity(os.fstat(fd)) != plan.identities[index]:
                    _refuse()
                sources.append((entry.source, fd))
            if not set(expected) <= seen:
                _refuse()
            _check_sources(store, sources, scratch_fd, home_fd)
    except (OSError, RuntimeError, ValueError) as error:
        if isinstance(error, PlanRefused):
            raise
        _refuse()


def planned_create_arguments(plan, store, runtime, spec, identity):
    """Build GL-CON-1's proposed create argv, using the real hardened runtime builder.

    This is a pre-create boundary, not permission to launch. Production integration
    still needs trusted bound-source evidence and validate_effective (which refuses
    VM use without a guest adapter). No engine is called and no gate is opened.
    U6c's read-only plan is enforced as-is; additional repository/login binds and
    runner-write require their own reviewed plan, never an implicit exception.
    """
    validate_plan(plan, store)
    if (spec.workspace != str(plan.workspace) or spec.workspace_writable is not False
            or spec.login is not None or spec.run_id != plan.run_token
            or runtime.project_id != store.project_id or identity.project_id != store.project_id
            or identity.run_id != plan.run_token or identity != runtime.identity(spec.run_id)):
        _refuse()
    for entry in plan.mounts:
        # Podman volume delimiters must not change the source/target/options split.
        if any(char in str(entry.source) + entry.target for char in ',:\n\r\0'):
            _refuse()
    # U17b acceptance (D1239): the image must be the reviewed digest reference and can never be read as an option,
    # so nothing in the tail can carry a bind or another create option.
    from . import container_runtime
    if (type(spec.image) is not str or not spec.image or spec.image.startswith('-')
            or any(char.isspace() or char == '\0' for char in spec.image)
            or container_runtime.reviewed_image_problems(spec.image)):
        _refuse()
    try:
        args = runtime.create_arguments(spec, identity)
        tail = [spec.image, *spec.command]
        if (not spec.command or type(args) is not list or len(args) <= len(tail)
                or args[0] != 'create' or args[-len(tail):] != tail):
            _refuse()
        options = args[1:-len(tail)]
        # Closed option grammar: short/split flags, --mount, volumes-from, rootfs,
        # devices and future mount-bearing options cannot evade the volume check.
        value_options = {'--name', '--hostname', '--label', '--pull', '--http-proxy',
            '--cap-drop', '--security-opt', '--env', '--userns', '--pids-limit',
            '--memory', '--memory-swap', '--cpu-period', '--cpu-quota', '--network',
            '--stop-signal', '--timeout', '--entrypoint', '--log-driver', '--volume', '--tmpfs'}
        switches = {'--read-only', '--init', '--interactive'}
        for arg in options:
            if type(arg) is not str or '\0' in arg:
                _refuse()
            if arg not in switches and ('=' not in arg or arg.split('=', 1)[0] not in value_options):
                _refuse()
        volumes = [arg for arg in options if arg.startswith('--volume=')]
        expected_workspace = f'--volume={plan.workspace}:{WORKSPACE_TARGET}:ro'
        # Merge of U17b and U17g (D1258): the only other volume is U17g's fixed read-only containment marker
        # (source /dev/null, so it carries nothing from the host); its exact form and position are required.
        from .child_launch import CHILD_CONTAINMENT_FILE
        if volumes != [expected_workspace, f'--volume=/dev/null:{CHILD_CONTAINMENT_FILE}:ro']:
            _refuse()
        tmpfs = [arg for arg in options if arg.startswith('--tmpfs=')]
        if tmpfs != [f'--tmpfs=/tmp:size={spec.limits.tmpfs_bytes}',
                     f'--tmpfs={CONTAINER_HOME}:size={spec.limits.tmpfs_bytes},mode=0700,U']:
            _refuse()
        # Never discard a builder's unexpected bind: reject above, then add only
        # the admitted input leaf. Disable image-declared anonymous volumes too.
        inputs = plan.mounts[1]
        options += [f'--volume={inputs.source}:{inputs.target}:ro', '--image-volume=ignore']
        # The builder may have observed/replaced paths. Recheck authority, content
        # and identities after it; actual bind handles are still required at use.
        validate_plan(plan, store)
        return ['create', *options, *tail]
    except (OSError, TypeError, ValueError):
        _refuse()
