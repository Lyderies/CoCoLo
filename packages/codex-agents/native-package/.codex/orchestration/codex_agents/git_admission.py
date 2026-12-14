"""GL-STORE-9: bounded owner history of read-only git folders, never widened by a launch.

Only an explicit, idle owner re-trust replaces a workspace entry. No I/O on import.
This store alone is not the per-call git validation boundary.
"""
from contextlib import contextmanager
import fcntl
import json
import os
from pathlib import Path
import stat
import tempfile
import threading

ADMISSION_FILE = 'git-admissions.json'
MAX_ADMISSION_WORKSPACES = 1024
MAX_ADMISSION_FOLDERS = 4096
MAX_ADMISSION_BYTES = 4 * 1024 * 1024
MAX_ALIAS_EXPANSIONS = 40
_AUTHORITY = None
_AUTHORITY_USERS = 0
_AUTHORITY_ALLOW_MISSING = False
_AUTHORITY_LOCK = threading.RLock()
# Sibling launch threads share a host authority. Serialize only the protected
# history transaction; the OS flock still refuses a competing process promptly.
_HISTORY_WRITE_LOCK = threading.RLock()


@contextmanager
def admission_authority(state_root, *, allow_missing=False):
    """Trusted CLI/host lifetime binding, shared by its worker threads.

    No request, workspace file or child environment may select this authority.
    Keep it installed through teardown and owner reconciliation.
    """
    global _AUTHORITY, _AUTHORITY_USERS, _AUTHORITY_ALLOW_MISSING
    with _AUTHORITY_LOCK:
        previous = _AUTHORITY
        selected = None if state_root is None else Path(state_root)
        if previous is not None and selected is not None and previous != selected:
            raise ValueError('git admission authority conflicts with the active host')
        if previous is not None and allow_missing != _AUTHORITY_ALLOW_MISSING:
            raise ValueError('git admission authority missing-state policy conflicts with the active host')
        selected = previous if selected is None else selected
        if selected is not None:
            _AUTHORITY = selected
            _AUTHORITY_ALLOW_MISSING = allow_missing
            _AUTHORITY_USERS += 1
    try:
        yield
    finally:
        with _AUTHORITY_LOCK:
            if selected is not None:
                _AUTHORITY_USERS -= 1
                if not _AUTHORITY_USERS:
                    _AUTHORITY = None
                    _AUTHORITY_ALLOW_MISSING = False


def authority_root():
    from .host_paths import HostPathError, default_state_root
    try:
        root = _AUTHORITY if _AUTHORITY is not None else default_state_root()
        if not root.is_absolute() or root.resolve() != root:
            raise ValueError('git admission authority is unresolved or unsafe')
        return root
    except (HostPathError, OSError, ValueError, TypeError) as error:
        raise ValueError('git admission authority is unresolved or unsafe') from error


def require_authority(state_root):
    if Path(state_root) != authority_root():
        raise ValueError('git admission authority differs from runtime state root')


def _first_tolerated_part(root):
    """Index in root.parts of the first part a read-only preview may find missing: the part just below the home
    folder when root lies under it, else only the last part."""
    from .host_paths import HostPathError, _state_location
    last = len(root.parts) - 1
    try:
        anchor = _state_location(None)[1]
        if root.parts[:len(anchor.parts)] == anchor.parts and len(root.parts) > len(anchor.parts):
            return len(anchor.parts)
    except (HostPathError, OSError, ValueError):
        pass
    return last


def _read_history(stack):
    from .runner_git import _directory
    root = authority_root()
    try:
        fd = _directory(stack, '/')
        for index, part in enumerate(root.parts[1:], 1):
            try:
                fd = _directory(stack, part, fd)
            except FileNotFoundError:
                # Only an explicit read-only preview may use never-created state.
                # Check the sibling witness too: lost primary history still refuses.
                # Below the account home folder any missing part is never-created state (a fresh machine); the
                # parts above it, and the whole path when the preview flag is off, are refused as before.
                if _AUTHORITY_ALLOW_MISSING and index >= _first_tolerated_part(root):
                    return _load(root)
                raise
        info = os.fstat(fd)
        if info.st_uid != os.geteuid() or info.st_mode & 0o077:
            raise ValueError('git admission state is not owner-private')
        return _load(root, directory_fd=fd)
    except OSError as error:
        raise ValueError('git admission authority is missing or unsafe') from error


def _private_file(fd):
    info = os.fstat(fd)
    if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.geteuid()
            or info.st_nlink != 1 or info.st_mode & 0o077):
        raise ValueError('git admission state is not owner-private')


@contextmanager
def _locked(state_root):
    root = Path(state_root)
    if not root.is_absolute() or root.resolve() != root:
        raise ValueError('git admission state path is unsafe')
    root.mkdir(mode=0o700, exist_ok=True)
    info = root.lstat()
    if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.geteuid() or info.st_mode & 0o077:
        raise ValueError('git admission state is not owner-private')
    fd = os.open(root / 'git-admissions.lock', os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600)
    try:
        _private_file(fd)
        # Do not let an unavailable writer block launch indefinitely.
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise ValueError('git admission state is busy') from None
        yield root
    finally:
        os.close(fd)


def _identity(path, *, link=False):
    path = Path(path)
    if not path.is_absolute() or path.resolve() != path:
        raise ValueError('git admission metadata path is unsafe')
    info = path.lstat()
    if not (stat.S_ISDIR(info.st_mode) or (link and stat.S_ISREG(info.st_mode) and info.st_nlink == 1)):
        raise ValueError('git admission metadata is not a folder or protected link')
    return [str(path), info.st_dev, info.st_ino]


def _snapshot(plan):
    # Keep identities of read-only bind sources, including regular .git links.
    # The root link may be masked rather than bound for external linked layouts.
    sources = [Path(source) for _place, source in plan.binds]
    root_link = plan.path / '.git'
    if root_link.is_file():
        sources.append(root_link)
    folders = []
    for source in sources:
        row = _identity(source, link=True)
        if row not in folders:
            folders.append(row)
        if len(folders) > MAX_ADMISSION_FOLDERS:
            raise ValueError('git admission folder bound exceeded')
    return {'root': _identity(plan.path), 'folders': sorted(folders)}


def _history_by_identity(data):
    """Identity is the key; serialized paths remain compatible location hints."""
    indexed = {}
    for location, entry in data['workspaces'].items():
        identity = tuple(entry['root'][1:])
        if identity in indexed:
            raise ValueError('git admission duplicate workspace identity')
        indexed[identity] = (location, entry)
    return indexed


def _relocated(entry, location):
    previous = Path(entry['root'][0])
    def row_at(row):
        path = Path(row[0])
        if path.is_relative_to(previous):
            path = Path(location) / path.relative_to(previous)
        return [str(path), *row[1:]]
    return {'root': [str(location), *entry['root'][1:]],
            'folders': sorted(row_at(row) for row in entry['folders'])}


def _validate(data):
    if type(data) is not dict or set(data) != {'version', 'workspaces'} or data['version'] != 1:
        raise ValueError('git admission state is corrupt')
    entries = data['workspaces']
    if type(entries) is not dict or len(entries) > MAX_ADMISSION_WORKSPACES:
        raise ValueError('git admission workspace bound exceeded')
    for key, entry in entries.items():
        if type(entry) is not dict or set(entry) != {'root', 'folders'} or type(entry['folders']) is not list:
            raise ValueError('git admission state is corrupt')
        if len(entry['folders']) > MAX_ADMISSION_FOLDERS:
            raise ValueError('git admission folder bound exceeded')
        for row in [entry['root'], *entry['folders']]:
            if (type(row) is not list or len(row) != 3 or type(row[0]) is not str
                    or not os.path.isabs(row[0]) or any(type(n) is not int or n < 0 for n in row[1:])):
                raise ValueError('git admission identity is corrupt')
        if entry['root'][0] != key:
            raise ValueError('git admission root is corrupt')
    _history_by_identity(data)
    return data


def _load_file(root, *, directory_fd=None):
    try:
        fd = os.open(root / ADMISSION_FILE if directory_fd is None else ADMISSION_FILE,
                     os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC | os.O_NONBLOCK, dir_fd=directory_fd)
    except FileNotFoundError:
        return None
    with os.fdopen(fd, 'rb') as stream:
        _private_file(stream.fileno())
        raw = stream.read(MAX_ADMISSION_BYTES + 1)
    if len(raw) > MAX_ADMISSION_BYTES:
        raise ValueError('git admission byte bound exceeded')
    try:
        return _validate(json.loads(raw))
    except (UnicodeError, json.JSONDecodeError, TypeError, KeyError, RecursionError):
        raise ValueError('git admission state is corrupt') from None


def _save_file(root, data):
    _validate(data)
    raw = json.dumps(data, sort_keys=True, separators=(',', ':')).encode()
    if len(raw) > MAX_ADMISSION_BYTES:
        raise ValueError('git admission byte bound exceeded')
    fd, temporary = tempfile.mkstemp(prefix='.git-admission-', dir=root)
    try:
        with os.fdopen(fd, 'wb') as stream:
            stream.write(raw)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, root / ADMISSION_FILE)
        directory = os.open(root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            os.fsync(directory)
        finally:
            os.close(directory)
    finally:
        Path(temporary).unlink(missing_ok=True)


def _anchor_path(root):
    # Independent of the replaceable state directory: backups/restores of that
    # directory must not roll back the first-writable-start history witness.
    return root.with_name('.' + root.name + '-git-admission-history')


def _anchor(root):
    path = _anchor_path(root)
    if path.resolve() != path:
        raise ValueError('git admission recovery path is unsafe')
    try:
        fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC)
    except FileNotFoundError:
        return None
    try:
        info = os.fstat(fd)
        if info.st_uid != os.geteuid() or info.st_mode & 0o077:
            raise ValueError('git admission recovery state is not owner-private')
        return _load_file(path, directory_fd=fd)
    finally:
        os.close(fd)


def _load(root, *, directory_fd=None, recover=False):
    witness = _anchor(root)
    try:
        data = _load_file(root, directory_fd=directory_fd)
    except ValueError:
        if not recover or witness is None:
            raise
        data = None
    if recover:
        if data is None:
            return witness if witness is not None else {'version': 1, 'workspaces': {}}
        if witness is None:
            return data
        # A valid primary may be newer than its witness, or vice versa.
        # Preserve every workspace and intersect shared permissions.
        indexed = _history_by_identity(data)
        for key, entry in witness['workspaces'].items():
            found = indexed.get(tuple(entry['root'][1:]))
            if found is not None:
                location, old = found
                relocated = _relocated(entry, location)
                old['folders'] = [row for row in old['folders'] if row in relocated['folders']]
            elif key in data['workspaces']:
                raise ValueError('git admission recovery root identity differs: ' + key)
            else:
                data['workspaces'][key] = entry
        return _validate(data)
    if data != witness:
        raise ValueError('git admission history is missing or rolled back; explicit owner re-trust required')
    return data if data is not None else {'version': 1, 'workspaces': {}}


def _save(root, data):
    # Witness first, both durable. An interrupted two-file write fails closed
    # until explicit owner recovery; it never opens a fresh admission window.
    with _locked(_anchor_path(root)) as anchor:
        _save_file(anchor, data)
        _save_file(root, data)


def _record(root, plan, *, retrust=False):
    current = _snapshot(plan)
    anchor = _anchor_path(root)
    if plan.path.is_relative_to(anchor) or anchor.is_relative_to(plan.path):
        raise ValueError('git admission recovery state overlaps workspace')
    data = _load(root, recover=retrust)
    key = str(plan.path)
    found = _history_by_identity(data).get(tuple(current['root'][1:]))
    previous_key, old = found if found is not None else (key, data['workspaces'].get(key))
    renamed = previous_key != key
    if renamed and key in data['workspaces']:
        raise ValueError('git admission rename conflicts with recorded workspace slot')
    if old is not None and (not retrust or renamed):
        old = _relocated(old, key) if renamed else old
        current = {'root': old['root'], 'folders': [row for row in old['folders']
            if current['root'] == old['root'] and row in current['folders']]}
    if renamed:
        del data['workspaces'][previous_key]
    data['workspaces'][key] = current
    _save(root, data)
    return current


def record_workspace(state_root, plan):
    """Persist the first plan, or intersect it with the prior identities before create."""
    if _AUTHORITY is not None:
        require_authority(state_root)
    with _HISTORY_WRITE_LOCK, _locked(state_root) as root:
        return _record(root, plan)


def retrust_workspace(state_root, workspace, *, workspace_base):
    """Owner recovery command; never called implicitly by a launch or git read."""
    if _AUTHORITY is not None:
        require_authority(state_root)
    from .child_launch import CHILD_SESSION_MARKER, runner_session_active, runner_session_lock
    from .login_store import workspace_plan
    if CHILD_SESSION_MARKER in os.environ or Path('/run/.containerenv').exists() or Path('/.dockerenv').exists():
        raise ValueError('git re-trust is owner-only')
    with runner_session_lock():
        if runner_session_active() is not None:
            raise ValueError('git re-trust requires no active or unresolved runner session')
        plan = workspace_plan(workspace, workspace_base=workspace_base, state_root=state_root)
        with _HISTORY_WRITE_LOCK, _locked(state_root) as root:
            return _record(root, plan, retrust=True)


class BoundRepository:
    """Live validated descriptors; only run_git consumes this selection."""
    def __init__(self, root_fd, git_fd, chain, *, selector=".git", metadata=(), links=()):
        self.root_fd = root_fd
        info = os.fstat(git_fd)
        self.git_identity = (info.st_dev, info.st_ino)
        self.chain = chain
        self.selector = selector
        self.metadata = metadata
        self.links = links

    def recheck(self):
        # Refuse swaps already visible before spawn. Execution safety does not
        # depend on this check: the child uses the retained root descriptor.
        from contextlib import ExitStack
        from .runner_git import _directory
        try:
            with ExitStack() as stack:
                fd = _directory(stack, '/')
                for name, before in self.chain.items():
                    if name != '/':
                        fd = _directory(stack, Path(name).name, fd)
                    now = os.fstat(fd)
                    if (now.st_dev, now.st_ino) != (before.st_dev, before.st_ino):
                        raise ValueError('git admission path changed before execution')
                self._check_git()
        except OSError as error:
            raise ValueError('git admission path changed before execution') from error

    def _check_git(self):
        from contextlib import ExitStack
        from .runner_git import _directory, _read
        with ExitStack() as stack:
            def directory(relative):
                fd = self.root_fd
                for part in Path(relative).parts:
                    fd = _directory(stack, part, fd)
                return fd
            for relative, identity in self.metadata or ((self.selector, self.git_identity),):
                info = os.fstat(directory(relative))
                if (info.st_dev, info.st_ino) != identity:
                    raise ValueError('git admission git folder changed before execution')
            for relative, identity, content in self.links:
                path = Path(relative)
                parent = directory(path.parent)
                info = os.stat(path.name, dir_fd=parent, follow_symlinks=False)
                if ((info.st_dev, info.st_ino) != identity
                        or _read(parent, path.name, strip=False) != content):
                    raise ValueError('git admission metadata link changed before execution')

    def child_setup(self):
        os.fchdir(self.root_fd)
        self._check_git()


def _check_owner_redirects(stack, root, data):
    """Inspect Git's metadata/config graph without running Git or following unchecked redirects."""
    import re
    from .runner_git import _directory, _read
    protected = [row for entry in data['workspaces'].values()
                 for row in [entry['root'], *entry['folders']]]
    protected_ids = {tuple(row[1:]) for row in protected}

    def target(path):
        # Open each component before interpreting '..'. Never collapse a symlink
        # followed by '..' into a different pathname from the one Git opens.
        raw = Path(path)
        if not raw.is_absolute():
            raise ValueError('git admission owner redirect is not absolute')
        fd = _directory(stack, '/')
        for index, part in enumerate(raw.parts[1:], 1):
            try:
                info = os.stat(part, dir_fd=fd, follow_symlinks=False)
            except FileNotFoundError:
                if '..' in raw.parts[index + 1:]:
                    raise ValueError('git admission owner redirect has an unavailable parent') from None
                break
            if stat.S_ISLNK(info.st_mode):
                raise ValueError('git admission owner redirect has a symlink component')
            if (info.st_dev, info.st_ino) in protected_ids:
                raise ValueError('git admission owner redirect enters recorded workspace or metadata')
            if index < len(raw.parts) - 1:
                fd = _directory(stack, part, fd)
        # Normalization is safe only after the no-follow component walk. Also
        # protect absent targets beneath recorded paths, including replaced slots.
        checked = Path(os.path.normpath(raw))
        if any(checked.is_relative_to(row[0]) for row in protected):
            raise ValueError('git admission owner redirect enters recorded workspace or metadata')
        return checked

    def read(path):
        path = target(path)
        fd = _directory(stack, '/')
        try:
            for part in path.parent.parts[1:]:
                fd = _directory(stack, part, fd)
            return _read(fd, path.name, strip=False)
        except FileNotFoundError:
            return None

    directory = target(root / '.git')
    if directory.is_file():
        content = read(directory)
        lines = content.splitlines()
        if len(lines) != 1 or not lines[0].startswith('gitdir:') or not lines[0][7:].strip():
            raise ValueError('git admission invalid owner git link')
        directory = target(directory.parent / lines[0][7:].strip())
    git_fd = _directory(stack, str(directory))
    common = read(directory / 'commondir')
    common_dir = directory
    if common is not None:
        if len(common.splitlines()) != 1 or not common.strip():
            raise ValueError('git admission invalid owner common link')
        common_dir = target(directory / common.strip())
    common_fd = git_fd if common_dir == directory else _directory(stack, str(common_dir))
    _directory(stack, 'objects', common_fd)
    pending = [folder / name for folder in {directory, common_dir} for name in ('config', 'config.worktree')]
    visited = set()
    config_bytes = 0
    while pending:
        path = target(pending.pop())
        if path in visited:
            continue
        visited.add(path)
        content = read(path)
        if content is None:
            continue
        config_bytes += len(content.encode('utf-8'))
        if config_bytes > MAX_ADMISSION_BYTES:
            raise ValueError('git admission owner configuration byte bound exceeded')
        section = ''
        dotted_path = False
        for line in content.removeprefix('\ufeff').splitlines():
            line = line.strip()
            if not line or line.startswith(('#', ';')):
                continue
            if line.endswith('\\'):
                raise ValueError('git admission continued owner configuration is refused')
            if line.startswith('['):
                header = re.fullmatch(r'\[([A-Za-z][A-Za-z0-9.-]*)(?:\s+"[^"\\]*")?\]\s*(?:[#;].*)?', line)
                if header is None:
                    raise ValueError('git admission invalid owner configuration section')
                section = header[1].split('.')[0].lower()
                dotted_path = header[1].lower() == 'include.path'
            elif section in {'include', 'includeif'}:
                key, equal, value = line.partition('=')
                if key.strip().lower() != 'path' and not dotted_path:
                    continue
                if not equal:
                    raise ValueError('git admission invalid owner include path')
                value = value.strip()
                parsed = re.fullmatch(r'"([^"\\]*)"\s*(?:[#;].*)?', value)
                if parsed:
                    value = parsed[1]
                else:
                    parsed = re.fullmatch(r'([^"\\#;]+?)(?:\s*[#;].*)?', value)
                    if parsed is None:
                        raise ValueError('git admission ambiguous owner include path')
                    value = parsed[1].strip()
                if not value or value.startswith(('~', '%(')):
                    raise ValueError('git admission unresolved owner include path')
                pending.append(target(path.parent / value))


@contextmanager
def checked_repository(workspace):
    """Y4: validate an admitted selection using open directory chains.

    Recorded selections retain the root descriptor for child-side fchdir and
    relative selectors. Unrecorded owner repositories keep the private cwd.
    Linked selections validate every recorded link and effective config source.
    """
    from contextlib import ExitStack
    from .runner_git import _directory, _read
    import re

    retained = {}

    def walk(stack, path, chain=None):
        # Never normalize away symlinks or '..' before opening each component.
        raw = os.fspath(path)
        if not os.path.isabs(raw) or '..' in raw.split('/'):
            raise ValueError('git admission selector is unsafe')
        fd = retained.get('/')
        if fd is None:
            fd = retained['/'] = _directory(stack, '/')
        current = Path('/')
        if chain is not None:
            chain[str(current)] = os.fstat(fd)
        for part in raw.split('/'):
            if part and part != '.':
                current = current / part
                if str(current) not in retained:
                    retained[str(current)] = _directory(stack, part, fd)
                fd = retained[str(current)]
                if chain is not None:
                    chain[str(current)] = os.fstat(fd)
        return fd

    def match(fd, path, row):
        info = os.fstat(fd)
        if row != [str(path), info.st_dev, info.st_ino]:
            raise ValueError('git admission identity is unrecorded or replaced')

    def optional(fd, name):
        try:
            return _read(fd, name, strip=False)
        except FileNotFoundError:
            return None

    def config(fd, name):
        contents = optional(fd, name)
        if contents is None:
            return
        # Deliberately conservative grammar: no continued lines or ambiguous
        # section headers. Git's section names are ASCII and case insensitive;
        # both modern and historical dotted include syntax are rejected.
        for line in contents.splitlines():
            line = line.strip()
            if not line or line.startswith(('#', ';')):
                continue
            if line.endswith('\\'):
                raise ValueError('git admission continued configuration is refused')
            if line.startswith('['):
                header = re.fullmatch(r'\[([A-Za-z][A-Za-z0-9.-]*)(?:\s+"[^"\\]*")?\]\s*(?:[#;].*)?', line)
                if header is None or header[1].split('.')[0].lower() in {'include', 'includeif'}:
                    raise ValueError('git admission configuration include or invalid section is refused')

    with ExitStack() as stack:
        try:
            root = Path(workspace)
            if not root.is_absolute() or '..' in root.parts:
                raise ValueError('git admission selector is unsafe')
            data = _read_history(stack)
            protected = [row for entry in data['workspaces'].values()
                         for row in [entry['root'], *entry['folders']]]
            protected_ids = {tuple(row[1:]) for row in protected}
            protected_slots = {row[0] for row in protected}

            def boundary(path, fd):
                info = os.fstat(fd)
                if str(path) in protected_slots or (info.st_dev, info.st_ino) in protected_ids:
                    return True
                try:
                    os.stat('.git', dir_fd=fd, follow_symlinks=False)
                except FileNotFoundError:
                    return False
                return True

            # Retain every opened component. Only an owner-side alias strictly
            # above all repository/history boundaries may be resolved. Once a
            # boundary is reached, no pathname resolution can replace this chain.
            chain = {}
            current = Path('/')
            root_fd = walk(stack, current, chain)
            inside = boundary(current, root_fd)
            # Mark link-target components separately from the caller's suffix:
            # every intermediate target must stay strictly outside a boundary.
            # Each target carries only its active expansion ancestry. Caller
            # suffixes may revisit a link after its earlier target has finished.
            pending = [(part, False, frozenset()) for part in reversed(root.parts[1:])]
            expansions = 0
            while pending:
                part, alias_target, expanding_links = pending.pop()
                if part == '..':
                    # Only link targets can contain '..'; the original selector
                    # was rejected above. Its prefix has already been checked.
                    chain.pop(str(current), None)
                    current = current.parent
                    root_fd = retained[str(current)]
                    chain[str(current)] = os.fstat(root_fd)
                    continue
                candidate = current / part
                before = os.stat(part, dir_fd=root_fd, follow_symlinks=False)
                if stat.S_ISLNK(before.st_mode):
                    if inside or str(candidate) in protected_slots or not pending:
                        raise ValueError('git admission selector has a boundary or internal symlink')
                    identity = (before.st_dev, before.st_ino)
                    expansions += 1
                    if identity in expanding_links or expansions > MAX_ALIAS_EXPANSIONS:
                        raise ValueError('git admission ancestor alias cycle is refused')
                    target = Path(os.readlink(part, dir_fd=root_fd))
                    after = os.stat(part, dir_fd=root_fd, follow_symlinks=False)
                    if identity != (after.st_dev, after.st_ino):
                        raise ValueError('git admission ancestor alias changed during traversal')
                    if target.is_absolute():
                        current = Path('/')
                        root_fd = retained['/']
                        chain = {'/': os.fstat(root_fd)}
                        if boundary(current, root_fd):
                            raise ValueError('git admission ancestor alias crosses a repository boundary')
                        parts = target.parts[1:]
                    else:
                        parts = target.parts
                    pending.extend((piece, True, expanding_links | {identity}) for piece in reversed(parts))
                    continue
                opened = _directory(stack, part, root_fd)
                after = os.fstat(opened)
                if (before.st_dev, before.st_ino) != (after.st_dev, after.st_ino):
                    raise ValueError('git admission selector changed during traversal')
                current, root_fd = candidate, opened
                retained[str(current)] = root_fd
                chain[str(current)] = after
                inside = inside or boundary(current, root_fd)
                if alias_target and inside:
                    raise ValueError('git admission ancestor alias crosses a repository boundary')
            root = current
            for path, device, inode in protected:
                observed = chain.get(path)
                if observed is not None and (observed.st_dev, observed.st_ino) != (device, inode):
                    raise ValueError('git admission recorded slot was replaced')
            identities = {(info.st_dev, info.st_ino) for info in chain.values()}
            matches = []
            for (device, inode), (name, entry) in _history_by_identity(data).items():
                # Check recorded slots actually reached by the descriptor walk;
                # no lexical prefix is used to decide workspace membership.
                observed = chain.get(name)
                if observed is not None and (observed.st_dev, observed.st_ino) != (device, inode):
                    raise ValueError('git admission workspace root was replaced')
                if (device, inode) in identities:
                    location = next(path for path, info in chain.items()
                                    if (info.st_dev, info.st_ino) == (device, inode))
                    matches.append(_relocated(entry, location))
            directory = root / '.git'
            if not matches:
                # A parent's owner exemption cannot import child-controlled metadata.
                _check_owner_redirects(stack, root, data)
                selection = directory
            else:
                # Every overlapping workspace must authorize each metadata object.
                for entry in matches:
                    recorded_root = Path(entry['root'][0])
                    match(walk(stack, recorded_root), recorded_root, entry['root'])
                metadata, links = [], []

                def recorded(path, info):
                    row = [str(path), info.st_dev, info.st_ino]
                    if any(row not in entry['folders'] for entry in matches):
                        raise ValueError('git admission identity is unrecorded or replaced')

                def folder(path):
                    fd = walk(stack, path)
                    info = os.fstat(fd)
                    recorded(path, info)
                    metadata.append((os.path.relpath(path, root), (info.st_dev, info.st_ino)))
                    return fd

                def link(parent, name, path, prefix='', *, require_record=False):
                    content = _read(parent, name, strip=False)
                    lines = content.splitlines()
                    if len(lines) != 1 or not lines[0].startswith(prefix) or not lines[0][len(prefix):].strip():
                        raise ValueError('git admission invalid metadata link')
                    info = os.stat(name, dir_fd=parent, follow_symlinks=False)
                    if require_record:
                        recorded(path, info)
                    links.append((os.path.relpath(path, root), (info.st_dev, info.st_ino), content))
                    value = lines[0][len(prefix):].strip()
                    # Resolve '..' only AFTER no-follow opening every link component.
                    raw = path.parent / value
                    fd = _directory(stack, '/')
                    for part in raw.parts[1:]:
                        fd = _directory(stack, part, fd)
                    target = Path(os.path.normpath(raw))
                    return target

                info = os.stat('.git', dir_fd=root_fd, follow_symlinks=False)
                if stat.S_ISREG(info.st_mode):
                    directory = link(root_fd, '.git', directory, 'gitdir:', require_record=True)
                git_fd = folder(directory)
                common = optional(git_fd, 'commondir')
                common_path = directory if common is None else link(git_fd, 'commondir', directory / 'commondir')
                common_fd = git_fd if common is None else folder(common_path)
                for config_fd in {git_fd, common_fd}:
                    config(config_fd, 'config')
                    config(config_fd, 'config.worktree')
                objects = _directory(stack, 'objects', common_fd)
                try:
                    info = _directory(stack, 'info', objects)
                except FileNotFoundError:
                    info = None
                if info is not None:
                    for name in ('alternates', 'http-alternates'):
                        alternate = optional(info, name)
                        if alternate is not None and alternate.strip():
                            raise ValueError('git admission alternate object directories are refused')
                selection = BoundRepository(root_fd, git_fd, chain, selector=os.path.relpath(directory, root),
                                            metadata=metadata, links=links)
        except (OSError, UnicodeError) as error:
            raise ValueError('git admission metadata is unavailable or unsafe') from error
        except ValueError as error:
            if str(error).startswith('git admission'):
                raise
            raise ValueError('git admission metadata is unsafe') from error
        yield selection


def check_private_cwd(path):
    """Reject merge scratch within any recorded workspace, including renamed roots."""
    check_outside_workspaces(path, require_private=True)


def check_outside_workspaces(path, *, require_private=False):
    """Refuse recorded child/runner workspaces, even after an ancestor rename."""
    from contextlib import ExitStack
    from .runner_git import _directory
    raw = os.fspath(path)
    if not os.path.isabs(raw) or '..' in raw.split('/'):
        raise ValueError('private git workspace selector is unsafe')
    with ExitStack() as stack:
        fd = _directory(stack, '/')
        chain = {'/': os.fstat(fd)}
        current = Path('/')
        for part in raw.split('/'):
            if part and part != '.':
                fd = _directory(stack, part, fd)
                current = current / part
                chain[str(current)] = os.fstat(fd)
        info = os.fstat(fd)
        if require_private and (info.st_uid != os.geteuid() or info.st_mode & 0o077):
            raise ValueError('git staging cwd is not owner-private')
        data = _read_history(stack)
        identities = {(item.st_dev, item.st_ino) for item in chain.values()}
        for entry in data['workspaces'].values():
            name, device, inode = entry['root']
            if name in chain or (device, inode) in identities:
                raise ValueError('git staging cwd is inside a recorded workspace')
