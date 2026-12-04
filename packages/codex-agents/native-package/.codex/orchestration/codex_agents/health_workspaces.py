"""HM-2a: leftover CoCoLo preparation folders (docs/requirements/s11-hm2a.md; plan step S11, SW-8, decision 309).

A health check, `workspaces`, over CoCoLo's scratch area (the real scratch container, `bridge.scratch_base()` plus
`bridge.SCRATCH_CONTAINER`). It removes only a `prepare-*` folder whose owner is PROVEN gone, and reports everything
else it finds odd. It reads what `codex_preparation.py` and the driver keep; it never edits it.

Removal needs positive proof (fix round, review r1). Missing records plus age are not proof. A folder is removed only
when all of these hold:

- its owner marker (`host_paths.PREPARATION_OWNER_MARKER`, written when the folder was made) names this check's state
  root, a project and a launch-journal instance, and that instance's lock file is free (a non-blocking flock
  succeeds: `launch_journal.instance_stopped`). The service holds that lock while it runs, and the kernel frees it
  when that process ends. A folder with no marker, a marker of another state root, or an instance whose lock file is
  missing is reported and never removed. A held lock means a running owner and the folder is kept. A clock jump
  cannot cause a removal, because the proof is the lock, not the time;
- no launch-journal entry of any project of this state root names it, whatever the entry's state or service instance
  (`journal_live_workspaces`: read only, no lock, nothing written);
- no driver recorded it as a removal it still owes (decision 309, PREPCLEAN-4). That record lives in the ledger, so
  this module is GIVEN a reader for it (`pending`) and never opens the ledger or history itself: the caller makes that
  reader ask the owner thread (E1b-1, decision 311);
- its marker is at least `MIN_ORPHAN_AGE_SECONDS` old.

Each pass lists the folders first, then reads both record sets, so a folder a driver recorded meanwhile is kept. A
record set that cannot be read completely (an error, or any truncation: past a listing, entry or path limit) means
nothing is removed that pass, and the pass says so. A check that has not been given both readers does nothing.

Path safety is the test `codex_preparation.remove_recorded_workspace` makes (`workspace_problem`), applied through
descriptors: the container is opened once per pass with O_DIRECTORY|O_NOFOLLOW and checked by fstat (a directory of
this user, the same one its path names); every folder is looked at, opened and removed relative to that pinned
descriptor, and every level below through its own pinned, fstat-checked descriptor (unlinkat, rmdir and fchmod
relative to it). No link is ever followed and no path is walked by name, so swapping the container or a subfolder for
a link mid-removal cannot redirect it. No mode is changed before the owner is proven gone (the marker is read through a
search-only descriptor where a folder is not listable); after that, a folder of ours made unlistable gets its mode
back only through fchmod on a descriptor opened O_NOFOLLOW and verified by fstat, never by name. A link, a file or
another user's folder is reported and left exactly as it is.
A folder is proven gone only when looking for it in the pinned container raises FileNotFoundError; any other error
means not proven.

Bounds (each listed in tests/lifetime_caps.json with a past-the-limit test): one pass examines at most
`MAX_ENTRIES_SCANNED` entries of the container (every entry read counts, and the time share is checked while listing)
and `MAX_FOLDERS_LISTED` `prepare-*` folders, going on with the listing the last pass stopped in (kept between passes,
so leftovers behind live or other entries are reached however large the container is), removes at most
`MAX_REMOVALS_PER_PASS` folders and `MAX_REMOVAL_ENTRIES_PER_PASS` entries in them, never deeper than
`MAX_REMOVAL_DEPTH`, and stops at its deadline (checked before every removal step, so a cut pass leaves nothing
deleting). A folder not finished is kept with its marker and continued at the next pass: the last check comes
before the marker goes, the folder's rmdir follows it at once, and a failed rmdir puts the marker back. A reader may
hand back at most `MAX_RECORD_ITEMS` items and `MAX_RECORD_PATHS` distinct paths; the journal reader takes at most
`MAX_ENTRIES_SCANNED` entries of the projects folder, `MAX_JOURNAL_PROJECTS` projects, `MAX_JOURNAL_NAMES` names of
launch folders and `MAX_JOURNAL_ENTRIES` entries, all counted while it lists. Standard library only.
"""
from __future__ import annotations

import fcntl
import hashlib
import itertools
import json
import os
import re
import stat
import time
import unicodedata
from pathlib import Path

from . import host_paths, launch_journal
from .health_monitor import MAX_TEXT, PROJECT_ID, SUBJECT, Check, Finding

CHECK_NAME = 'workspaces'
FOLDER_PREFIX = 'prepare-'
MARKER = host_paths.PREPARATION_OWNER_MARKER
MAX_MARKER_BYTES = 4096
# A folder whose marker is younger than this is never an orphan (an extra guard; the proof is its owner's free lock).
MIN_ORPHAN_AGE_SECONDS = 3600
# A folder still pending (owed to its driver) after this many passes is reported.
PENDING_REPORT_PASSES = 10
# One pass examines at most this many entries of the container, and at most this many `prepare-*` folders.
MAX_ENTRIES_SCANNED = 1024
MAX_FOLDERS_LISTED = 256
# One pass removes at most this many folders, and at most this many entries inside them, never deeper than this.
MAX_REMOVALS_PER_PASS = 4
MAX_REMOVAL_ENTRIES_PER_PASS = 4096
MAX_REMOVAL_DEPTH = 64
# A record reader may hand back this many distinct paths, and this many items in all (repeats included).
MAX_RECORD_PATHS = 8192
MAX_RECORD_ITEMS = 4 * MAX_RECORD_PATHS
MAX_JOURNAL_PROJECTS = 256
MAX_JOURNAL_ENTRIES = 4096
MAX_JOURNAL_NAMES = 2 * MAX_JOURNAL_ENTRIES
# Entries named in one listing of a folder being removed (it is listed again until it is empty).
_REMOVAL_BATCH = 256
# The container listing checks the time share after every this many entries read (so a pass whose share is over
# still lists a small container, and reads at most this many entries of a large one).
_LISTING_DEADLINE_EVERY = 64
_DIRECTORY = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | getattr(os, 'O_CLOEXEC', 0)
# Open a folder for search only (no listing): needs only its search bit, so an unlistable folder of ours can be
# verified by fstat and its mode changed through that descriptor. None where the platform has no O_SEARCH.
_SEARCH_DIRECTORY = (None if getattr(os, 'O_SEARCH', None) is None
                     else os.O_SEARCH | os.O_DIRECTORY | os.O_NOFOLLOW | getattr(os, 'O_CLOEXEC', 0))
_MARKER_READ = os.O_RDONLY | os.O_NOFOLLOW | getattr(os, 'O_CLOEXEC', 0) | getattr(os, 'O_NONBLOCK', 0)
_INSTANCE = re.compile(r'[0-9a-f]{32}')
_MARKER_FIELDS = {'instance', 'kind', 'project_id', 'state_root', 'version'}
# AUDA1-R3: a write-workspace marker (version 2) is bound to its child id, a random allocation and the identities
# (device, inode) of its staging container and of the wrapper itself. Version 1 write markers stay readable but are
# never ownership proof (legacy read, strict default).
_WRITE_MARKER_FIELDS = _MARKER_FIELDS | {'allocation', 'child_id', 'container', 'wrapper'}


def _identity_pair(value):
    if type(value) is not list or len(value) != 2 or any(type(n) is not int or n < 0 for n in value):
        return None
    return tuple(value)


def write_marker_bound(value, container, name, ident, *, exact=False):
    """Whether a parsed write marker is version 2 and bound to this child id (`name`), this staging container
    (device, inode) and this wrapper. The wrapper's inode must equal the folder's and its device the container's;
    with `exact`, the folder's device too (the removal pass checks devices itself, refusing a mount)."""
    if type(value) is not dict or set(value) != _WRITE_MARKER_FIELDS or value['version'] != 2:
        return False
    wrapper, recorded = _identity_pair(value['wrapper']), _identity_pair(value['container'])
    return (type(value['allocation']) is str and _INSTANCE.fullmatch(value['allocation']) is not None
            and value['child_id'] == name and recorded == tuple(container) and wrapper is not None
            and wrapper[1] == ident[1] and wrapper[0] == recorded[0] and (not exact or wrapper == tuple(ident)))


def workspace_problem(path, container, *, uid=None):
    """Why this path is not a folder of ours to remove (a reason code), or None when it is.

    The same test as `codex_preparation.remove_recorded_workspace` (decision 309): absolute, no `..`, a `prepare-*`
    name, the real scratch container as parent, a real folder owned by this user, and a container that is real.
    Reads the path with lstat only; nothing is followed or changed. A pass applies the same test through its pinned
    container descriptor (`_entry_problem`)."""
    path, container = Path(path), Path(container)
    uid = os.geteuid() if uid is None else uid
    if not path.is_absolute():
        return 'not_absolute'
    if '..' in path.parts:
        return 'dot_dot'
    if not path.name.startswith(FOLDER_PREFIX):
        return 'not_a_preparation_name'
    if path.parent != container:
        return 'not_in_container'
    try:
        info = os.lstat(path)
    except FileNotFoundError:
        return 'missing'
    except OSError:
        return 'unreadable'
    problem = _entry_problem(info, uid)
    if problem is not None:
        return problem
    if os.path.realpath(container) != str(container):
        return 'container_unsafe'
    return None


def _entry_problem(info, uid):
    if stat.S_ISLNK(info.st_mode):
        return 'folder_is_a_link'
    if not stat.S_ISDIR(info.st_mode):
        return 'folder_not_a_directory'
    if info.st_uid != uid:
        return 'folder_foreign_owner'
    return None


def journal_live_workspaces(state_root):
    """A reader of the folders every launch-journal entry of this state root names: set of paths, or None when the
    set is not complete (a journal folder that is not owner-only or cannot be listed, an entry that cannot be read,
    or more entries, projects, names or journal entries than the bounds, each counted while listing). Read only: no
    lock is taken and nothing is written."""
    projects = Path(state_root) / 'projects'

    def read():
        names, scanned = [], 0
        try:
            with os.scandir(projects) as listing:
                for item in listing:
                    scanned += 1
                    if scanned > MAX_ENTRIES_SCANNED:
                        return None  # a project past the limit could name any folder
                    if PROJECT_ID.fullmatch(item.name):
                        names.append(item.name)
                        if len(names) > MAX_JOURNAL_PROJECTS:
                            return None
        except FileNotFoundError:
            return set()
        except OSError:
            return None
        found, count, seen = set(), 0, 0
        for name in sorted(names):
            directory = projects / name / 'launches'
            try:
                info = os.lstat(directory)
            except FileNotFoundError:
                continue  # a project that never launched anything
            except OSError:
                return None
            if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.geteuid() or info.st_mode & 0o077:
                return None
            files = []
            try:
                with os.scandir(directory) as listing:
                    for item in listing:
                        seen += 1
                        if seen > MAX_JOURNAL_NAMES:
                            return None
                        if launch_journal._entry_name(item.name):
                            count += 1
                            if count > MAX_JOURNAL_ENTRIES:
                                return None
                            files.append(item.name)
            except OSError:
                return None
            for entry in sorted(files):
                value = launch_journal._read_entry_or_none(directory / entry)
                if value is None:
                    return None  # an entry that cannot be read may name any folder
                if value.get('workspace') is not None:
                    found.add(str(value['workspace']))
        return found

    return read


def _folded(path):
    return unicodedata.normalize('NFC', path).casefold()


def _protection(paths):
    """AUDA1-R5: (resolved case-folded spellings, identities) of recorded paths, or None when one cannot be
    resolved (any error but not found): a record that cannot be compared protects everything that pass."""
    spellings, identities = set(), set()
    for path in paths:
        try:
            resolved = os.path.realpath(path)
        except (OSError, ValueError):
            return None
        spelling = _folded(resolved)
        while spelling not in spellings:  # the record and every folder above it: a record inside a folder names it
            spellings.add(spelling)
            spelling = os.path.dirname(spelling)
        try:
            info = os.lstat(resolved)
        except FileNotFoundError:
            continue
        except (OSError, ValueError):
            return None
        identities.add((info.st_dev, info.st_ino))
    return spellings, identities


def _protected(protection, path, ident):
    """Whether a record names this folder (a real folder in the verified, link-free container): the same resolved,
    case-folded spelling or one inside it, or the same device + inode."""
    spellings, identities = protection
    return ident in identities or _folded(str(path)) in spellings


def _sentence(text):
    clean = ''.join(character if character.isprintable() else ' ' for character in str(text))
    return clean[:MAX_TEXT]


def _subject(name):
    return name if type(name) is str and SUBJECT.fullmatch(name) else 'folder'


def _finding(subject, outcome, reason, text):
    return Finding(CHECK_NAME, 'machine', subject, outcome, reason, _sentence(text))


CLEANUP_COMMAND = 'cleanup-leftover-folders'


def _unproven_finding(count, container):
    """PREP-1: all leftover folders whose owner cannot be proven, as ONE finding (a count, never one line each).
    HG-3 (0.4.0): the step is the owner command's dry run and a manual delete; the command removes nothing."""
    many = count != 1
    head = (f'{count} leftover CoCoLo preparation folder{"s are" if many else " is"} not in use, but nothing proves '
            f'the service{"s that made them have" if many else " that made it has"} stopped, so '
            f'{"they were" if many else "it was"} left alone.')
    step = f' Dry run: {CLEANUP_COMMAND} lists them; delete them by hand after stopping CoCoLo.'
    text = head + step
    if _sentence(text) != text:  # past the finding bound: the command alone
        text = (f'{count} leftover preparation folder{"s" if many else ""}: dry run {CLEANUP_COMMAND}; delete by hand '
                'after stopping CoCoLo.')
    return _finding('folders', 'reported', 'owner_unknown', text)


_UNSAFE = {
    'folder_is_a_link': 'is a link, not a real folder. It was not followed or removed; look at it by hand.',
    'folder_not_a_directory': 'is a file, not a folder. It was left alone; look at it by hand.',
    'folder_foreign_owner': 'belongs to another user of this machine. It was left alone; look at it by hand.',
    'unreadable': 'could not be looked at. It was left alone; it is checked again at the next pass.',
}


# Decision 365: what the person can do about each unknown reason of the pending records (kept short: findings are 240 characters).
_STEPS = {
    'deadline': 'No action needed; it is tried again next pass.',
    'too_many_projects': 'No action needed yet; report it if it lasts.',
    'too_many_pending': 'It stays until the extra records clear; report it if it lasts.',
    'projects_unreadable': 'Check the CoCoLo state folder is readable; report it if it lasts.',
    'history_unreadable': 'That project history cannot be read; report it if it lasts.',
    'evidence_unreadable': 'A removal record is damaged; report it if it lasts.',
}


class _Budget:
    """What one pass may still spend on removal: entries removed so far, and its deadline."""

    def __init__(self, context):
        self.used, self.context = 0, context

    def spent(self):
        return self.used >= MAX_REMOVAL_ENTRIES_PER_PASS or self.context.expired()


def _verified(parent, name, flags, ident, uid):
    """A descriptor of `name` in the pinned `parent` opened with `flags` (never following a link), if fstat shows it
    is still the folder that was looked at (same device and inode, a directory of `uid`); None otherwise. A refused
    open raises (PermissionError and the rest), so the caller can tell 'not readable' from 'not ours'."""
    descriptor = os.open(name, flags, dir_fd=parent)
    try:
        info = os.fstat(descriptor)
    except OSError:
        info = None
    if info is None or (info.st_dev, info.st_ino) != ident or not stat.S_ISDIR(info.st_mode) or info.st_uid != uid:
        os.close(descriptor)
        return None
    return descriptor


def _look_folder(parent, name, ident, uid):
    """A descriptor to read the owner marker through, BEFORE any owner proof: nothing is changed. A folder that is
    not listable is opened for search only where the platform can (O_SEARCH); otherwise None (owner not proven)."""
    for flags in (_DIRECTORY, _SEARCH_DIRECTORY):
        if flags is None:
            continue
        try:
            return _verified(parent, name, flags, ident, uid)
        except PermissionError:
            continue
        except OSError:
            return None
    return None


def _open_folder(parent, name, ident, uid, budget=None):
    """A listable descriptor of `name` in the pinned `parent`, if it is still the folder that was looked at; None
    otherwise. Only called once the owner is proven gone. An owner-only folder made unlistable gets its mode back
    only through fchmod on a descriptor opened O_NOFOLLOW and verified by fstat (the same device, inode and user),
    never by name; where the platform cannot open a folder for search (no O_SEARCH) it stays as it is (not
    removed, reported)."""
    try:
        return _verified(parent, name, _DIRECTORY, ident, uid)
    except PermissionError:
        pass
    except OSError:
        return None
    if _SEARCH_DIRECTORY is None:
        return None
    try:
        search = _verified(parent, name, _SEARCH_DIRECTORY, ident, uid)
    except OSError:
        return None
    if search is None:
        return None  # another folder stands there now: it is left exactly as it is
    try:
        if budget is not None and budget.spent():
            return None  # AUDA1-R6: no mode change once the pass's budget or deadline is spent
        os.fchmod(search, 0o700)  # the verified folder itself, through its own descriptor
    except OSError:
        return None
    finally:
        os.close(search)
    try:
        return _verified(parent, name, _DIRECTORY, ident, uid)
    except OSError:
        return None


def _in_place(chain):
    """AUDA1-R2: whether every level (parent descriptor, name, its own descriptor) from the pinned container down is
    still named by the very folder its descriptor holds (device + inode). A folder moved away is not."""
    try:
        for parent, name, descriptor in chain:
            named, held = os.stat(name, dir_fd=parent, follow_symlinks=False), os.fstat(descriptor)
            if (named.st_dev, named.st_ino) != (held.st_dev, held.st_ino):
                return False
    except OSError:
        return False
    return True


def _remove_tree(parent, name, ident, uid, budget, depth=0, chain=()):
    """Remove the folder `name` of the pinned `parent` and everything in it, through descriptors only.

    True once it is removed; False when the budget or deadline stopped it, or it could not be (a level that is not
    the folder looked at, too deep, an error). At the top level the owner marker is removed last, so a folder that is
    only partly removed keeps its owner proof for the next pass. AUDA1-R2: before every unlink, rmdir and chmod,
    every level from the pinned container down must still be named by the folder its descriptor holds; a folder
    moved away keeps what is left in it. AUDA1-R6: nothing is opened for change or chmodded once the budget is
    spent."""
    if ident[0] != os.fstat(parent).st_dev:
        return False  # a mounted top folder or nested level: never open or chmod it
    if depth > MAX_REMOVAL_DEPTH or budget.spent():
        return False
    descriptor = _open_folder(parent, name, ident, uid, budget)
    if descriptor is None:
        return False
    here = chain + ((parent, name, descriptor),)
    try:
        if budget.spent() or not _in_place(here):
            return False
        os.fchmod(descriptor, 0o700)  # through the pinned descriptor: a read-only level of ours can be emptied
        while True:
            if budget.spent():
                return False
            with os.scandir(descriptor) as listing:
                batch = [entry.name for entry in itertools.islice(listing, _REMOVAL_BATCH)]
            if depth == 0:
                batch = [child for child in batch if child != MARKER]
            if not batch:
                break
            for child in batch:
                if budget.spent():
                    return False
                try:
                    info = os.stat(child, dir_fd=descriptor, follow_symlinks=False)
                except FileNotFoundError:
                    continue
                if info.st_dev != ident[0]:
                    return False  # includes mounted files; keep the owner marker for reporting/retry
                if stat.S_ISDIR(info.st_mode):
                    if not _remove_tree(descriptor, child, (info.st_dev, info.st_ino), uid, budget, depth + 1, here):
                        return False
                    continue
                if not _in_place(here):
                    return False
                try:
                    os.unlink(child, dir_fd=descriptor)  # a link is removed, never followed
                except FileNotFoundError:
                    pass
                budget.used += 1
        if depth == 0:
            # The last budget check comes BEFORE the marker goes; the marker and the folder then go back to back
            # (`_finish`), so a pass that stops never leaves a folder without its owner proof.
            if budget.spent():
                return False
            return _finish(parent, name, descriptor, budget)
    except OSError:
        return False
    finally:
        os.close(descriptor)
    if budget.spent() or not _in_place(chain):
        return False
    try:
        named = os.stat(name, dir_fd=parent, follow_symlinks=False)
        if (named.st_dev, named.st_ino) != tuple(ident):
            return False  # another folder stands at the name now: it is left as it is
        os.rmdir(name, dir_fd=parent)
    except OSError:
        return False
    budget.used += 1
    return True


def _finish(parent, name, folder, budget):
    """Remove the emptied top folder's owner marker, then the folder itself at once: no check, no other step
    between. If the rmdir fails, the marker is put back as it was (the same bytes and times), so the next pass can
    still prove the owner gone and finish. A marker that is missing or not a marker now removes nothing."""
    descriptor = os.open(MARKER, _MARKER_READ, dir_fd=folder)
    try:
        info = os.fstat(descriptor)
        if not stat.S_ISREG(info.st_mode) or info.st_size > MAX_MARKER_BYTES:
            return False
        data = os.read(descriptor, MAX_MARKER_BYTES + 1)
    finally:
        os.close(descriptor)
    try:
        # The name must still be the very folder emptied through `folder`; a replacement stays untouched.
        here, mine = os.stat(name, dir_fd=parent, follow_symlinks=False), os.fstat(folder)
        if (here.st_dev, here.st_ino) != (mine.st_dev, mine.st_ino):
            return False
    except OSError:
        return False
    os.unlink(MARKER, dir_fd=folder)
    try:
        os.rmdir(name, dir_fd=parent)
    except OSError:
        _restore_marker(folder, data, info)
        return False
    budget.used += 2
    return True


def _restore_marker(folder, data, info):
    try:
        descriptor = os.open(MARKER, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW
                             | getattr(os, 'O_CLOEXEC', 0), 0o600, dir_fd=folder)
    except OSError:
        return
    try:
        os.write(descriptor, data)
        if os.utime in os.supports_fd:
            os.utime(descriptor, ns=(info.st_atime_ns, info.st_mtime_ns))
    except OSError:
        pass
    finally:
        try:
            os.close(descriptor)
        except OSError:
            pass


class WorkspaceCheck(Check):
    """HM-2a's check (see the module notes). `container` is the scratch container (default: the real one, resolved at
    each pass), `live` and `pending` are the readers of the two record sets (callables returning paths, or None when
    unreadable), `state_root` is the learning state whose launch-journal instances owner markers must name (without
    it no owner is ever proven, so nothing is removed). `remove` replaces the pinned remover with a callable given the
    folder's path (a test seam) and `uid` is the user the folders must belong to. Without both readers the check does
    nothing."""

    name = CHECK_NAME
    owner_kind = host_paths.PREPARATION_OWNER_KIND

    def _matches_name(self, name):
        return name.startswith(FOLDER_PREFIX)

    def __init__(self, *, container=None, live=None, pending=None, state_root=None, remove=None, uid=None):
        self._container = None if container is None else Path(container)
        self._live, self._pending = live, pending
        self._state_root = None if state_root is None else Path(state_root)
        self._remove = remove
        self._uid = os.geteuid() if uid is None else uid
        # Passes a folder has been pending: only folders pending now are kept, so it ends with them.
        self.pending_passes = {}
        # The container listing the next pass goes on with: (container device and inode, its open listing), or None
        # to start a new one. Kept between passes so every pass reads at most MAX_ENTRIES_SCANNED entries and still
        # reaches the end of a huge container (rotating: a listing that ends is closed and the next starts again).
        self._scan = None

    def _container_path(self):
        if self._container is not None:
            return self._container
        try:
            from . import bridge
            return Path(os.path.realpath(bridge.scratch_base())) / bridge.SCRATCH_CONTAINER
        except Exception:
            return None

    def close(self):
        """Close the kept container listing, if any (the next pass starts a new one)."""
        scan, self._scan = getattr(self, '_scan', None), None
        if scan is not None:
            try:
                scan[1].close()
            except Exception:
                pass

    def __del__(self):
        self.close()

    def _listing(self, container, ident, context):
        """(`prepare-*` names, whether entries were left unexamined) for this pass, going on from where the last
        pass stopped. Every entry read counts toward MAX_ENTRIES_SCANNED and the time share is checked every
        `_LISTING_DEADLINE_EVERY` entries, so a pass never reads more than the cap, however far into the container
        it is. Names only; nothing is followed."""
        if self._scan is not None and self._scan[0] != ident:
            self.close()  # another folder stands at the container's path now: start again there
        resumed = self._scan is not None
        names, read = [], 0
        try:
            while True:
                if self._scan is None:
                    listing = os.scandir(container)
                    self._scan = (ident, listing, iter(listing))
                entries, pulled, ended = self._scan[2], 0, False
                while read < MAX_ENTRIES_SCANNED and len(names) < MAX_FOLDERS_LISTED:
                    if read and read % _LISTING_DEADLINE_EVERY == 0 and context.expired():
                        break
                    try:
                        entry = next(entries)
                    except StopIteration:
                        ended = True
                        break
                    read += 1
                    pulled += 1
                    if self._matches_name(entry.name):
                        names.append(entry.name)
                if ended:
                    self.close()
                    if resumed and pulled == 0:
                        resumed = False  # the kept listing was at its end: start again from the first entry
                        continue
                break
        except BaseException:
            self.close()
            raise
        return sorted(names), not ended or resumed

    @staticmethod
    def _records(reader):
        """The distinct paths a reader gives, or (None, the exception type) when they are not all there: an error, or
        more items or distinct paths than the bounds (any truncation means the set is not complete)."""
        try:
            value = reader()
            if value is None:
                reason = getattr(reader, 'reason', None)  # decision 365: a reader may say why (a plain code)
                return None, (reason if type(reason) is str and SUBJECT.fullmatch(reason) else None)
            paths, items = set(), 0
            for item in value:
                items += 1
                if items > MAX_RECORD_ITEMS:
                    return None, None
                paths.add(str(item))
                if len(paths) > MAX_RECORD_PATHS:
                    return None, None
        except Exception as error:
            return None, type(error).__name__
        return paths, None

    @staticmethod
    def _records_finding(what, error):
        """The one 'records unreadable' finding. `error` is an exception class name or, from the pending reader
        (decision 365), a reason code; a reason code is also the subject, so the status line shows what is left."""
        step = _STEPS.get((error or '').split(':')[0])
        if step:  # a named reason: short, so the longest (a project id and an error class) fits 240 characters
            text = f'Owed folder removals could not be fully read ({error}), so nothing was removed. {step}'
        else:
            text = (f'The records of {what} are incomplete or could not be read'
                    + (f' ({error})' if error else '') + ', so no leftover preparation folder was removed. '
                    'It is tried again at the next pass.')
        return _finding(error if step else 'records', 'reported', 'records_unreadable', text)

    def _root_matches(self, marker_root, root):
        return marker_root == root

    def _marker_value(self, container, name, ident, *, expected_marker=None, any_root=False):
        """(the folder's owner marker as a validated dict, its file's mtime) or (None, None): a marker of this
        check's kind and shape, read through descriptors without following a link. Unless `any_root`, it must name this
        check's state root."""
        if self._state_root is None and not any_root:
            return None, None
        folder = _look_folder(container, name, ident, self._uid)  # no mode is changed before owner proof
        if folder is None:
            return None, None
        try:
            descriptor = os.open(MARKER, _MARKER_READ, dir_fd=folder)
        except OSError:
            return None, None
        finally:
            os.close(folder)
        try:
            info = os.fstat(descriptor)
            if not stat.S_ISREG(info.st_mode) or info.st_uid != self._uid or info.st_size > MAX_MARKER_BYTES:
                return None, None
            data = os.read(descriptor, MAX_MARKER_BYTES + 1)
        except OSError:
            return None, None
        finally:
            os.close(descriptor)
        if expected_marker is not None and data != expected_marker:
            return None, None
        try:
            value = json.loads(data)
        except (ValueError, RecursionError):
            return None, None
        root = None if self._state_root is None else os.path.realpath(self._state_root)
        if (not self._marker_binds(value, container, name, ident)
                or value['kind'] != self.owner_kind or type(value['state_root']) is not str
                or (not any_root and not self._root_matches(value['state_root'], root))
                or type(value['project_id']) is not str or not PROJECT_ID.fullmatch(value['project_id'])
                or type(value['instance']) is not str or not _INSTANCE.fullmatch(value['instance'])):
            return None, None
        return value, info.st_mtime

    @staticmethod
    def _marker_binds(value, container, name, ident):
        """The marker shape of this check's kind (HM-2a preparation markers: version 1)."""
        return type(value) is dict and set(value) == _MARKER_FIELDS and value['version'] == 1

    def _owner(self, container, name, ident, *, owner_journal=None, expected_marker=None):
        """('stopped', marker time) when the folder's owner is proven gone, ('running', None) when its owner holds its
        lock, (None, None) when nothing is proven (no or unreadable marker, another state root, no lock file)."""
        value, made = self._marker_value(container, name, ident, expected_marker=expected_marker)
        if value is None:
            return None, None
        root = os.path.realpath(self._state_root)
        directory = Path(root) / 'projects' / value['project_id'] / 'launches'
        if (type(owner_journal) is launch_journal.LaunchJournal
                and owner_journal.owns_instance_lock(directory, value['instance'])):
            return 'stopped', made  # caller has separately proved this run stopped
        if launch_journal.instance_stopped(directory, value['instance']):
            return 'stopped', made
        if launch_journal._lock_held(directory / (value['instance'] + '.lock')):
            return 'running', None
        return None, None

    def run(self, context):
        if self._live is None or self._pending is None:
            return []
        container = self._container_path()
        if container is None:
            return []
        try:
            descriptor = os.open(container, _DIRECTORY)
        except FileNotFoundError:
            self.pending_passes.clear()
            return []  # no scratch area yet: nothing to tidy
        except OSError:
            descriptor = None
        if descriptor is None:
            return [self._unsafe_container()]
        try:
            return self._pass(descriptor, container, context)
        finally:
            os.close(descriptor)

    @staticmethod
    def _unsafe_container():
        return _finding('container', 'reported', 'container_unsafe',
                        'The CoCoLo scratch folder is not a real folder of this user, so no leftover preparation '
                        'folder was removed. Look at it by hand.')

    def _pass(self, fd, container, context):
        try:
            pinned, named = os.fstat(fd), os.lstat(container)
        except OSError:
            return [self._unsafe_container()]
        if (not stat.S_ISDIR(pinned.st_mode) or pinned.st_uid != os.geteuid()
                or (named.st_dev, named.st_ino) != (pinned.st_dev, pinned.st_ino)
                or os.path.realpath(container) != str(container)):
            return [self._unsafe_container()]
        try:
            names, more = self._listing(fd, (pinned.st_dev, pinned.st_ino), context)  # listed first: the records below are read after it
        except OSError:
            return [_finding('container', 'reported', 'container_unsafe',
                             'The CoCoLo scratch folder could not be listed, so no leftover preparation folder '
                             'was removed. It is tried again at the next pass.')]
        findings = []
        if more:
            findings.append(_finding('container', 'reported', 'too_many_folders',
                                     'The CoCoLo scratch folder holds more entries than one check looks at; the '
                                     'rest are looked at in the next checks.'))
        live, live_error = self._records(self._live)
        pending, pending_error = self._records(self._pending)
        if names and live is not None and (live := _protection(live)) is None:
            live_error = 'unresolved_record'
        if names and pending is not None and (pending := _protection(pending)) is None:
            pending_error = 'unresolved_record'
        if live is None or pending is None:
            what = 'which preparation folders are in use' if live is None else 'which removals a driver still owes'
            error = live_error if live is None else pending_error
            findings.append(self._records_finding(what, error))
        now = context.now_ms / 1000
        candidates, seen_pending, unproven = [], {}, 0
        for name in names:
            path = container / name
            try:
                info = os.stat(name, dir_fd=fd, follow_symlinks=False)
                problem = _entry_problem(info, self._uid)
            except FileNotFoundError:
                continue
            except OSError:
                problem = 'unreadable'
            if problem is not None:
                findings.append(_finding(_subject(name), 'reported', problem,
                                         f'A CoCoLo preparation folder ({name}) ' + _UNSAFE.get(
                                             problem, 'cannot be checked. It was left alone.')))
                continue
            ident = (info.st_dev, info.st_ino)
            if pending is not None and _protected(pending, path, ident):
                passes = min(self.pending_passes.get(name, 0) + 1, PENDING_REPORT_PASSES)
                seen_pending[name] = passes
                if passes >= PENDING_REPORT_PASSES:
                    findings.append(_finding(_subject(name), 'reported', 'removal_still_pending',
                                             f'A CoCoLo preparation folder ({name}) has been waiting to be removed '
                                             f'for {PENDING_REPORT_PASSES} checks. Its service keeps retrying; '
                                             'look at it by hand if it stays.'))
                continue
            if live is None or pending is None or _protected(live, path, ident):
                continue
            owner, made = self._owner(fd, name, ident)
            if owner == 'running':
                continue
            if owner is None:
                if now - info.st_mtime >= MIN_ORPHAN_AGE_SECONDS:
                    unproven += 1  # PREP-1: reported once, below, with a count
                continue
            if now - made >= MIN_ORPHAN_AGE_SECONDS:
                candidates.append((name, ident))
        if pending is not None:
            self.pending_passes = seen_pending
        if unproven:
            findings.append(_unproven_finding(unproven, container))
        budget, removed, waiting = _Budget(context), 0, 0
        for name, ident in candidates:
            if removed >= MAX_REMOVALS_PER_PASS or budget.spent():
                waiting += 1
                continue
            removed += 1
            findings.append(self._remove_one(fd, container, name, ident, budget))
        if waiting:
            findings.append(_finding('container', 'reported', 'folders_waiting',
                                     f'{waiting} more leftover preparation folder(s) wait for the next check; at '
                                     f'most {MAX_REMOVALS_PER_PASS} are removed in one.'))
        return findings

    def _remove_one(self, fd, container, name, ident, budget):
        stopped = False
        if self._remove is not None:
            try:
                self._remove(container / name)
            except Exception:
                pass
        else:
            try:
                done = _remove_tree(fd, name, ident, self._uid, budget)
            except Exception:
                done = False
            stopped = not done and budget.spent()
        # Only the folder's observed absence in the pinned container is proof, whatever the remover did.
        try:
            os.stat(name, dir_fd=fd, follow_symlinks=False)
        except FileNotFoundError:
            return _finding(_subject(name), 'fixed', 'orphan_removed',
                            f'A leftover CoCoLo preparation folder ({name}) belonged to no running service and '
                            'was owed to none; it was removed.')
        except OSError:
            pass
        if stopped:
            return _finding(_subject(name), 'reported', 'orphan_removal_continues',
                            f'A leftover CoCoLo preparation folder ({name}) is being removed; it is large, so its '
                            'removal goes on at the next check.')
        return _finding(_subject(name), 'reported', 'orphan_removal_failed',
                        f'A leftover CoCoLo preparation folder ({name}) belongs to no running service but could '
                        'not be removed. It is tried again at the next check.')


# --- HG-3: the owner command that removes leftovers it can prove unused --------------------------------------

MAX_CLEANUP_FOLDERS = 4096
CLEANUP_SECONDS = 120.0


class _Clock:
    """The check context a cleanup run gives the pinned remover: a deadline, nothing else."""

    def __init__(self, seconds):
        self.deadline = time.monotonic() + seconds
        self.now_ms = int(time.time() * 1000)

    def expired(self):
        return time.monotonic() >= self.deadline


def lock_state(path):
    """Tri-state liveness of one instance lock: 'free' (absent, or a verified regular file whose flock was taken),
    'live' (another process holds it), 'unknown' (anything else: cannot open, not a regular file, not the file the
    name shows, any other error). Unknown is never free."""
    try:
        descriptor = os.open(path, os.O_RDONLY | getattr(os, 'O_NOFOLLOW', 0) | getattr(os, 'O_NONBLOCK', 0))
    except FileNotFoundError:
        return 'free'
    except OSError:
        return 'unknown'
    try:
        opened, named = os.fstat(descriptor), os.lstat(path)
        if (not stat.S_ISREG(opened.st_mode) or not stat.S_ISREG(named.st_mode)
                or (opened.st_dev, opened.st_ino) != (named.st_dev, named.st_ino)):
            return 'unknown'
        try:
            fcntl.flock(descriptor, fcntl.LOCK_SH | fcntl.LOCK_NB)
        except BlockingIOError:
            return 'live'
        except OSError:
            return 'unknown'
        return 'free'
    except OSError:
        return 'unknown'
    finally:
        os.close(descriptor)


def services_live(state_root):
    """Whether any CoCoLo service of this state root is running now, by the services' own liveness proof (the launch
    journal instance locks): ('live', project id) when one holds its lock, ('none', '') when every lock under every
    project is free or absent, ('unknown', why) when something cannot be read. Never by age; nothing is written."""
    projects = Path(os.path.realpath(state_root)) / 'projects'
    try:
        info = os.lstat(projects)
    except FileNotFoundError:
        return 'none', ''
    except OSError:
        return 'unknown', 'the projects folder cannot be read'
    if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.geteuid():
        return 'unknown', 'the projects folder is not a real folder of this user'
    scanned = looked = 0
    try:
        with os.scandir(projects) as listing:
            names = []
            for item in listing:
                scanned += 1
                if scanned > MAX_ENTRIES_SCANNED:
                    return 'unknown', 'too many entries in the projects folder'
                if PROJECT_ID.fullmatch(item.name):
                    names.append(item.name)
    except OSError:
        return 'unknown', 'the projects folder cannot be listed'
    for name in sorted(names):
        directory = projects / name / 'launches'
        try:
            info = os.lstat(directory)
        except FileNotFoundError:
            continue
        except OSError:
            return 'unknown', 'a project launch folder cannot be read'
        if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.geteuid():
            return 'unknown', 'a project launch folder is not a real folder of this user'
        try:
            with os.scandir(directory) as listing:
                for item in listing:
                    looked += 1
                    if looked > MAX_JOURNAL_NAMES:
                        return 'unknown', 'too many launch entries'
                    if item.name.endswith('.lock') and _INSTANCE.fullmatch(item.name[:-5]):
                        state = lock_state(directory / item.name)
                        if state == 'live':
                            return 'live', name
                        if state != 'free':
                            return 'unknown', 'a service lock cannot be proven free'
        except OSError:
            return 'unknown', 'a project launch folder cannot be listed'
    return 'none', ''


APPLY_REFUSED = ('Removing leftover folders automatically is not available in this version. Stop CoCoLo (all '
                 'projects), then delete the folders listed above by hand, or wait for a later version.')


class LeftoverCleanup(WorkspaceCheck):
    """HG-3 (0.4.0: DRY RUN ONLY): lists the leftover `prepare-*` folders in the scratch container and says which look
    unused. A folder 'looks unused' only when every check passes: it is a real folder of this user inside the container
    (no link followed, every step through pinned descriptors), it carries a readable CoCoLo owner marker, and no CoCoLo
    service runs on this machine for any project of any state root a marker names, by the services' own liveness proof
    (the launch journal instance locks), never by age. Anything else is left and listed with the reason; anything that
    could not be read makes the report incomplete and is never listed as unused. This class has no deletion code:
    removing needs a machine-wide service gate that does not exist yet (0.5.0 follow-up)."""

    def clean(self, apply=False, seconds=CLEANUP_SECONDS):
        """A plain report: {"services", "looks_unused", "left": [{"folder", "reason"}], "more", "unreadable" (how many
        folders or markers could not be read), "incomplete" (more folders than one run lists, or something unreadable),
        "refused" (the plain message when --apply was asked for, else ''), "summary"}. Nothing is ever changed."""
        clock = _Clock(seconds)
        report = {'services': 'unknown', 'looks_unused': [], 'left': [], 'more': False, 'unreadable': 0,
                  'incomplete': False, 'refused': APPLY_REFUSED if apply else '', 'summary': ''}
        try:
            self._look(clock, report)
        finally:
            report['incomplete'] = bool(report['more'] or report['unreadable'])
            report['summary'] = self._summary(report)
        return report

    @staticmethod
    def _summary(report):
        unused, left = len(report['looks_unused']), len(report['left'])
        text = f"{unused} look{'s' if unused == 1 else ''} unused; {left} left alone (in use, unknown or not ours)"
        if report['unreadable']:
            text += f"; incomplete: {report['unreadable']} could not be read"
        if report['more']:
            text += '; incomplete: more folders than one run lists'
        return text

    def _marker_readable(self, fd, name, ident):
        """False when the folder or its marker exists but cannot be read (so nothing is proven either way); True when
        the marker is absent or was opened (its content is judged by `_marker_value`)."""
        folder = _look_folder(fd, name, ident, self._uid)
        if folder is None:
            return False
        try:
            probe = os.open(MARKER, _MARKER_READ, dir_fd=folder)
        except FileNotFoundError:
            return True
        except OSError:
            return False
        finally:
            os.close(folder)
        os.close(probe)
        return True

    def _look(self, clock, report):
        container = self._container_path()
        if container is None:
            report['left'].append({'folder': '', 'reason': 'the scratch folder could not be found'})
            return
        try:
            fd = os.open(container, _DIRECTORY)
        except FileNotFoundError:
            report['services'] = 'none'
            return
        except OSError:
            report['left'].append({'folder': '', 'reason': 'the scratch folder is not a real folder of this user'})
            return
        try:
            self._scan_scratch(fd, container, clock, report)
        finally:
            os.close(fd)

    def _scan_scratch(self, fd, container, clock, report):
        try:
            pinned, named = os.fstat(fd), os.lstat(container)
        except OSError:
            report['left'].append({'folder': '', 'reason': 'the scratch folder could not be checked'})
            report['unreadable'] += 1
            return
        if (not stat.S_ISDIR(pinned.st_mode) or pinned.st_uid != os.geteuid()
                or (named.st_dev, named.st_ino) != (pinned.st_dev, pinned.st_ino)
                or os.path.realpath(container) != str(container)):
            report['left'].append({'folder': '', 'reason': 'the scratch folder is not a real folder of this user'})
            return
        names, more, rounds = [], True, 0
        while more and len(names) < MAX_CLEANUP_FOLDERS and rounds < 64 and not clock.expired():
            try:
                found, more = self._listing(fd, (pinned.st_dev, pinned.st_ino), clock)
            except OSError:
                report['left'].append({'folder': '', 'reason': 'the scratch folder could not be listed'})
                report['unreadable'] += 1
                self.close()
                return
            names = sorted(set(names) | set(found))
            rounds += 1
        self.close()
        report['more'] = bool(more)
        candidates, roots = [], {os.path.realpath(self._state_root)} if self._state_root is not None else set()
        for name in names:
            try:
                info = os.stat(name, dir_fd=fd, follow_symlinks=False)
                problem = _entry_problem(info, self._uid)
            except FileNotFoundError:
                continue
            except OSError:
                report['left'].append({'folder': name, 'reason': 'could not be read, so it is not listed as unused'})
                report['unreadable'] += 1
                continue
            if problem is not None:
                report['left'].append({'folder': name, 'reason': _UNSAFE.get(problem, 'cannot be checked')})
                continue
            ident = (info.st_dev, info.st_ino)
            if not self._marker_readable(fd, name, ident):
                report['left'].append({'folder': name, 'reason': 'cannot be opened, or its owner marker cannot be read, so it is not '
                                       'listed as unused'})
                report['unreadable'] += 1
                continue
            value, _made = self._marker_value(fd, name, ident, any_root=True)
            if value is None:
                report['left'].append({'folder': name, 'reason': 'has no CoCoLo owner marker it can read, so it is not '
                                       'proven to be a CoCoLo preparation folder'})
                continue
            roots.add(os.path.realpath(value['state_root']))
            candidates.append(name)
        verdict, detail = 'none', ''
        for root in sorted(roots):
            state, why = services_live(root)
            if state != 'none':
                verdict, detail = state, why
                break
        report['services'] = verdict
        if verdict != 'none':
            reason = ('a CoCoLo service is running (project %s)' % detail if verdict == 'live'
                      else 'whether a CoCoLo service is running could not be proven (%s)' % detail)
            report['left'].extend({'folder': name, 'reason': reason} for name in candidates)
            return
        report['looks_unused'] = list(candidates)


def cleanup_leftover_folders(state_root, *, apply=False, container=None, uid=None, seconds=CLEANUP_SECONDS):
    """The owner command's body: see LeftoverCleanup. A dry run in 0.4.0: `apply` only adds the plain refusal. Never
    raises for a folder it cannot prove; it lists it."""
    cleaner = LeftoverCleanup(container=container, state_root=state_root, uid=uid,
                              live=lambda: set(), pending=lambda: set())
    return cleaner.clean(apply=apply, seconds=seconds)


def register(monitor, state_root, *, pending, **options):
    """Add the check to a health monitor: its live set from the launch journals under `state_root`, its owner proof
    against that state root's journal instances, its pending removals from `pending` (a reader the caller makes ask
    the owner thread, E1b-1)."""
    check = WorkspaceCheck(live=journal_live_workspaces(state_root), pending=pending, state_root=state_root,
                           **options)
    monitor.register(check)
    return check


class WriteWorkspaceCheck(WorkspaceCheck):
    """HM-2b: one explicitly supplied project's staging container, never discovered through links.

    The caller must register this with complete live/pending readers before enabling write runs.
    Inherits HM-2a's owner lock proof, descriptor safety, scan/removal budgets and retry state.
    """

    @staticmethod
    def _marker_binds(value, container, name, ident):
        """AUDA1-R3: only a version 2 marker bound to this name, this pinned container and this wrapper proves
        ownership; a copied, relocated or version 1 marker is read but reported and kept."""
        try:
            pinned = os.fstat(container)
        except OSError:
            return False
        return write_marker_bound(value, (pinned.st_dev, pinned.st_ino), name, ident)

    def _root_matches(self, marker_root, root):
        # Read existing absolute-root markers too; all new write markers use a digest.
        digest = 'sha256:' + hashlib.sha256(os.fsencode(root)).hexdigest()
        return marker_root == digest or marker_root == root

    name = 'write_workspaces'
    owner_kind = 'cocolo_write_workspace'

    def _matches_name(self, name):
        return re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_-]{0,95}', name) is not None

    def run(self, context):
        return [Finding(self.name, f.scope, f.subject, f.outcome, f.reason_code,
                        f.text.replace('preparation folder', 'write workspace')
                        .replace('scratch folder', 'write staging folder'))
                for f in super().run(context)]


def register_write_workspace(monitor, state_root, container, *, pending, **options):
    """Explicit, I/O-free HM-2b registration; no launch path is enabled here."""
    check = WriteWorkspaceCheck(container=container, state_root=state_root,
                                live=journal_live_workspaces(state_root), pending=pending, **options)
    monitor.register(check)
    return check
