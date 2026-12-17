"""The sole contained-custody and shared-path primitive boundary.

Every effectful function, including nested callbacks, refuses at entry. The
three observers (marker naming, private record reading, cleanup discovery) use
_guard_custody(private_only=True) first; observation grants no shared access or
persistence. Only the gate and sampled-stat validator are pure exceptions.
"""
import contextlib
import json
import os
from pathlib import Path
import re
import secrets
import stat
import sys

from .host_paths import open_private_directories


CONTAINED_EXPORT_RECORD = 'contained-export.json'
CONTAINED_MODE_RECORD = 'contained-mode'


def _guard_custody(*, private_only=False):
    """One runner gate for custody writes and shared-path access.

    Private-only readers and pure marker-name calculation may observe refusal
    without raising: host cleanup must still discover that it has no record.
    This mode authorizes neither custody persistence nor shared-path access.
    """
    from .runner import runner_refused
    refused = runner_refused()
    if refused and not private_only:
        raise ValueError('contained custody refused: containers are switched off')
    return refused


def contained_custody_marker(workspace):
    _guard_custody(private_only=True)
    # Outside private custody, so loss of that folder cannot look like host cleanup.
    return workspace.with_name('.' + workspace.name + '.contained')


def _mark_contained_workspace(workspace):
    _guard_custody()
    parent = open_private_directories(workspace.parent, (), create=False)
    try:
        descriptor = os.open(contained_custody_marker(workspace).name,
            os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600, dir_fd=parent)
        with os.fdopen(descriptor, 'wb') as stream:
            stream.write(b'contained\n')
            stream.flush()
            os.fsync(stream.fileno())
        os.fsync(parent)
    finally:
        os.close(parent)


def _descriptor_identity(info, owner):
    if (not stat.S_ISDIR(info.st_mode) or info.st_uid != owner
            or stat.S_IMODE(info.st_mode) != 0o700):
        raise ValueError('a workspace folder is not owner-only')
    return [info.st_dev, info.st_ino]


def folder_identity(folder: Path) -> list[int]:
    """Require a private canonical folder, and bind its path to the opened object."""
    _guard_custody()
    from . import container_launch
    container_launch._require_private_folder(folder)
    descriptor = open_private_directories(folder, (), create=False)
    try:
        identity = _descriptor_identity(os.fstat(descriptor), os.geteuid())
        named = folder.lstat()
        if identity != [named.st_dev, named.st_ino]:
            raise ValueError('a workspace folder changed identity')
        return identity
    finally:
        os.close(descriptor)


@contextlib.contextmanager
def _private_child_at(parent, name, *, create=False, identity=None, verify_exit=True):
    _guard_custody()
    if create:
        try:
            os.mkdir(name, 0o700, dir_fd=parent)
        except FileExistsError:
            pass
    try:
        descriptor = os.open(name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC, dir_fd=parent)
    except FileNotFoundError:
        raise
    except OSError as error:
        raise ValueError('contained workspace component unavailable') from error
    try:
        actual = _descriptor_identity(os.fstat(descriptor), os.geteuid())
        if identity is not None and actual != identity:
            raise ValueError('contained custody folder changed identity')
        yield descriptor
        if verify_exit:
            named = os.stat(name, dir_fd=parent, follow_symlinks=False)
            if [named.st_dev, named.st_ino] != actual:
                raise ValueError('contained custody folder changed identity')
    finally:
        os.close(descriptor)


def _remove_entry_at(parent, name, identity, *, directory=False, record=None, persist=None):
    """The verified parent stays pinned through the final no-follow name check.

    Namespace writers must already be stopped; there is no portable conditional
    unlink syscall. Refuse any substitution visible before this final check.
    """
    _guard_custody()
    _descriptor_identity(os.fstat(parent), os.geteuid())
    named = os.stat(name, dir_fd=parent, follow_symlinks=False)
    if [named.st_dev, named.st_ino] != identity:
        if record is not None:
            _remember_rejection(record, [named.st_dev, named.st_ino], persist)
        raise ValueError('contained removal entry changed identity')
    if directory:
        os.rmdir(name, dir_fd=parent)
    else:
        os.unlink(name, dir_fd=parent)


def _write_custody(private, record):
    """Replace a complete record atomically, then persist its directory entry."""
    _guard_custody()
    from .learning_contracts import canonical_json
    encoded = canonical_json(record)
    if len(encoded) > 8192:
        raise ValueError('contained custody record exceeds limit')
    name = CONTAINED_EXPORT_RECORD + '.' + secrets.token_hex(16)
    descriptor = os.open(name, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC,
                         0o600, dir_fd=private)
    temporary_identity = [os.fstat(descriptor).st_dev, os.fstat(descriptor).st_ino]
    first = None
    try:
        with os.fdopen(descriptor, 'wb') as stream:
            stream.write(encoded)
            stream.flush()
            os.fsync(stream.fileno())
        os.rename(name, CONTAINED_EXPORT_RECORD, src_dir_fd=private, dst_dir_fd=private)
        os.fsync(private)
    except BaseException as error:
        first = error
        raise
    finally:
        try:
            _remove_entry_at(private, name, temporary_identity)
        except FileNotFoundError:
            pass
        except BaseException:
            if first is None:
                raise
            print('Contained custody temporary cleanup failed; first error retained.', file=sys.stderr)


def contained_export(workspace: Path, runtime) -> Path:
    """Allocate a shared leaf only after a durable, recoverable private intent.

    Reserved custody names a unique not-yet-created run. It authorizes recovery
    of an empty allocation only; no export writes happen until inode custody is
    durable. Missing or malformed custody never falls back to host cleanup.
    """
    _guard_custody()
    from .container_runtime import contained_share_root, overlaps_protected, protected_roots, share_layout
    if runtime is None or runtime.unavailable is not None:
        raise ValueError('a contained runtime is required')
    # Use the child guard's accessor, including the host's XDG fallback.
    # Production name-only machine roots are already canonical; defensively
    # check their accessor result and still refuse an aliased explicit base.
    root = Path(contained_share_root(runtime))
    if runtime.machine_spec is not None:
        raw = runtime.machine_spec.workspace_root
    elif runtime.machine is not None:
        raw = str(root)
    else:
        raw = getattr(runtime.launch_config, 'workspace_base', None) or runtime.workspace_base
    if raw is not None and (not os.path.isabs(raw) or '..' in Path(raw).parts or os.path.realpath(raw) != str(raw)):
        raise ValueError('the contained workspace root is unknown or aliased')
    layout = share_layout(str(root))
    protected = (*protected_roots(runtime.state_root), str(workspace.parent))
    if (((runtime.machine_spec is not None or runtime.machine is not None)
         and overlaps_protected(str(root), protected)) or overlaps_protected(layout.workspace, protected)):
        raise ValueError('the workspace share reaches protected folders')
    root_id, private_id = folder_identity(root), folder_identity(workspace)
    with contextlib.ExitStack() as stack:
        private = open_private_directories(workspace, (), create=False)
        stack.callback(os.close, private)
        root_fd = open_private_directories(root, (), create=False)
        stack.callback(os.close, root_fd)
        if _descriptor_identity(os.fstat(private), os.geteuid()) != private_id or _descriptor_identity(os.fstat(root_fd), os.geteuid()) != root_id:
            raise ValueError('contained custody folder changed identity')
        private_export_identity = folder_identity(workspace/'export')
        # Persist outside the private folder BEFORE the first shared allocation.
        _mark_contained_workspace(workspace)
        workspaces = stack.enter_context(_private_child_at(root_fd, 'workspaces', create=True))
        os.fsync(root_fd)
        name = 'run-' + secrets.token_hex(16)
        run = Path(layout.workspace)/name
        record = {'version': 2, 'phase': 'reserved', 'root': str(root), 'root_identity': root_id,
            'workspaces_identity': _descriptor_identity(os.fstat(workspaces), os.geteuid()), 'run': name,
            'run_identity': None, 'private_identity': private_id,
            'state_root': str(runtime.state_root), 'export_identity': None}
        # Serialize/write intent before even the contained-mode sentinel. A
        # failure here leaves marker-only custody: retain the lane reservation
        # until adjudication because shared absence is not durably established.
        _write_custody(private, record)
        descriptor = os.open(CONTAINED_MODE_RECORD, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW,
                             0o600, dir_fd=private)
        with os.fdopen(descriptor, 'wb') as stream:
            stream.write(b'contained\n')
            stream.flush()
            os.fsync(stream.fileno())
        os.fsync(private)
        os.mkdir(name, 0o700, dir_fd=workspaces)
        os.fsync(workspaces)
        run_fd = stack.enter_context(_private_child_at(workspaces, name))
        record.update(phase='allocated', run_identity=_descriptor_identity(os.fstat(run_fd), os.geteuid()))
        _write_custody(private, record)
        export_fd = stack.enter_context(_private_child_at(run_fd, 'export', create=True))
        os.fsync(run_fd)
        record.update(phase='ready', export_identity=_descriptor_identity(os.fstat(export_fd), os.geteuid()))
        _write_custody(private, record)
        _remove_entry_at(private, 'export', private_export_identity, directory=True)
    export = run/'export'
    check_contained_export(workspace, export)
    return export


def _contained_record(workspace):
    _guard_custody(private_only=True)
    private = open_private_directories(workspace, (), create=False)
    try:
        try:
            descriptor = os.open(CONTAINED_EXPORT_RECORD, os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC | os.O_NONBLOCK,
                                 dir_fd=private)
        except FileNotFoundError:
            try:
                os.stat(CONTAINED_MODE_RECORD, dir_fd=private, follow_symlinks=False)
            except FileNotFoundError:
                try:
                    contained_custody_marker(workspace).lstat()
                except FileNotFoundError:
                    return None
                raise ValueError('contained custody record missing; external marker retained') from None
            raise ValueError('contained custody record missing') from None
        with os.fdopen(descriptor, 'rb') as stream:
            info = os.fstat(stream.fileno())
            if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.geteuid()
                    or stat.S_IMODE(info.st_mode) != 0o600 or info.st_size > 8192):
                raise ValueError('invalid contained custody record')
            record = json.loads(stream.read(8193))
        keys = {'version', 'root', 'root_identity', 'workspaces_identity', 'run', 'run_identity',
                'private_identity', 'state_root', 'export_identity'}
        if type(record) is not dict:
            raise ValueError('invalid contained custody record')
        if record.get('version') == 1 and record.keys() == keys:
            record = {**record, 'phase': 'ready' if record['export_identity'] is not None else 'allocated'}
        elif not ((record.get('version') == 2 and record.keys() == keys | {'phase'})
                  or (record.get('version') == 3 and record.keys() == keys | {'phase', 'detachments', 'rejections'})):
            raise ValueError('invalid contained custody record')
        detachments = record.get('detachments', {})
        if type(detachments) is not dict:
            raise ValueError('invalid contained detachments')
        for stage, identity in detachments.items():
            if (type(stage) is not str or re.fullmatch(r'[0-9]+:[0-9]+', stage) is None
                    or type(identity) is not list or len(identity) != 2
                    or any(type(n) is not int or n < 0 for n in identity)):
                raise ValueError('invalid contained detachment identity')
        rejections = record.get('rejections', [])
        if type(rejections) is not list:
            raise ValueError('invalid contained rejections')
        for identity in rejections:
            if (type(identity) is not list or len(identity) != 2
                    or any(type(n) is not int or n < 0 for n in identity)):
                raise ValueError('invalid contained rejected identity')
        record.update(version=3, detachments=detachments, rejections=rejections)
        if (record['phase'] not in {'reserved', 'allocated', 'ready', 'removed',
                                       'removal_begun', 'leaf_pending', 'preflight_pending'}
                or type(record['root']) is not str or type(record['state_root']) is not str
                or type(record['run']) is not str or re.fullmatch(r'run-(?:[0-9a-f]{8}|[0-9a-f]{32})', record['run']) is None
                or _descriptor_identity(os.fstat(private), os.geteuid()) != record['private_identity']):
            raise ValueError('invalid contained custody record')
        for key in ('root_identity', 'workspaces_identity', 'private_identity', 'run_identity', 'export_identity'):
            value = record[key]
            if value is None and key in {'run_identity', 'export_identity'}:
                continue
            if type(value) is not list or len(value) != 2 or any(type(n) is not int or n < 0 for n in value):
                raise ValueError('invalid contained custody identity')
        if ((record['phase'] not in {'reserved', 'removed'} and record['run_identity'] is None)
                or (record['phase'] == 'ready' and record['export_identity'] is None)):
            raise ValueError('incomplete contained custody record')
        return record
    finally:
        os.close(private)


@contextlib.contextmanager
def _contained_parent(workspace, record):
    _guard_custody()
    from .container_runtime import overlaps_protected, protected_roots, share_layout
    root = Path(record['root'])
    run = Path(share_layout(str(root)).workspace)/record['run']
    if overlaps_protected(str(run), (*protected_roots(record['state_root']), str(workspace.parent))):
        raise ValueError('contained custody reaches protected folders')
    with contextlib.ExitStack() as stack:
        descriptor = open_private_directories(root, (), create=False)
        stack.callback(os.close, descriptor)
        if _descriptor_identity(os.fstat(descriptor), os.geteuid()) != record['root_identity']:
            raise ValueError('contained custody folder changed identity')
        parent = stack.enter_context(_private_child_at(descriptor, 'workspaces', identity=record['workspaces_identity']))
        yield parent, run
        if folder_identity(root) != record['root_identity'] or folder_identity(run.parent) != record['workspaces_identity']:
            raise ValueError('contained custody folder changed identity')


def _recorded_run_name(parent, record):
    _guard_custody()
    identity = record['run_identity']
    if identity is None:
        # A crash before inode custody can leave only the empty reserved mkdir.
        try:
            with _private_child_at(parent, record['run']) as descriptor:
                if os.listdir(descriptor):
                    raise ValueError('reserved contained run is not empty')
                record['run_identity'] = _descriptor_identity(os.fstat(descriptor), os.geteuid())
        except FileNotFoundError:
            return None
        return record['run']
    # Scan by identity, not the original name. A renamed run remains ours; a
    # replacement under its former name is never adopted or removed.
    with os.scandir(parent) as entries:
        for count, entry in enumerate(entries):
            if count >= 4096:
                raise ValueError('contained custody scan exceeds limit')
            info = entry.stat(follow_symlinks=False)
            if [info.st_dev, info.st_ino] == identity and stat.S_ISDIR(info.st_mode):
                return entry.name
    return None


def contained_run(workspace: Path, *, export: Path | None = None) -> Path | None:
    _guard_custody()
    record = _contained_record(workspace)
    if record is None:
        return None
    with _contained_parent(workspace, record) as (parent, run):
        name = _recorded_run_name(parent, record)
        if export is not None:
            if name != record['run'] or export != run/'export' or record['phase'] != 'ready':
                raise ValueError('the contained export changed identity')
            with _private_child_at(parent, name, identity=record['run_identity']) as descriptor:
                with _private_child_at(descriptor, 'export', identity=record['export_identity']):
                    pass
        return run.parent/(name or record['run'])


@contextlib.contextmanager
def pinned_contained_export(workspace, export):
    _guard_custody()
    record = _contained_record(workspace)
    if record is None or record['phase'] != 'ready':
        raise ValueError('the contained export differs from its custody record')
    with _contained_parent(workspace, record) as (parent, run):
        if export != run/'export':
            raise ValueError('the contained export differs from its custody record')
        with _private_child_at(parent, run.name, identity=record['run_identity']) as run_fd:
            with _private_child_at(run_fd, 'export', identity=record['export_identity']) as descriptor:
                yield descriptor
                if (folder_identity(run) != record['run_identity']
                        or folder_identity(export) != record['export_identity']):
                    raise ValueError('the contained export changed identity')


def check_contained_export(workspace: Path, export: Path) -> None:
    _guard_custody()
    with pinned_contained_export(workspace, export):
        pass


CONTAINED_REMOVE_MAX_DEPTH = 64
CONTAINED_REMOVE_MAX_ENTRIES = 4096


@contextlib.contextmanager
def _detached_contained_child(parent, name, identity, *, isolated=False, record, persist, before_remove=None):
    """Remove only from a private namespace, never the checked source name.

    Check the open source, atomically detach its current name, then re-open the
    detached object O_NOFOLLOW and compare custody again before any deletion.
    A raced replacement or interrupted tree is retained in staging. Nested
    staging remains below the owned run, so recovery retains all its contents.
    All children must be stopped before their contained workspace is cleaned.
    """
    _guard_custody()
    if isolated:
        with _private_child_at(parent, name, identity=identity, verify_exit=False) as descriptor:
            yield descriptor
            if before_remove is not None:
                before_remove()
            _remove_entry_at(parent, name, identity, directory=True)
            os.fsync(parent)
        return
    holding = '.removing-' + secrets.token_hex(16)
    os.mkdir(holding, 0o700, dir_fd=parent)
    os.fsync(parent)
    with _private_child_at(parent, holding, verify_exit=False) as staging:
        stage_identity = ':'.join(map(str, _descriptor_identity(os.fstat(staging), os.geteuid())))
        # Persist the expected child BEFORE detach. A crash or identity rejection
        # must never let a later traversal adopt the staged replacement.
        record['detachments'][stage_identity] = identity
        rejected = False
        first = None
        try:
            persist()
            try:
                with _private_child_at(parent, name, identity=identity, verify_exit=False):
                    pass
            except (ValueError, OSError) as first:
                rejected = True
                try:
                    info = os.stat(name, dir_fd=parent, follow_symlinks=False)
                    _remember_rejection(record, [info.st_dev, info.st_ino], persist)
                except BaseException as evidence_error:
                    print('Contained rejection persistence failed; detachment custody retained.', file=sys.stderr)
                    raise first from evidence_error
                raise
            os.rename(name, 'tree', src_dir_fd=parent, dst_dir_fd=staging)
            os.fsync(parent)
            os.fsync(staging)
            with _private_child_at(staging, 'tree', verify_exit=False) as descriptor:
                actual = _descriptor_identity(os.fstat(descriptor), os.geteuid())
                if actual != identity:
                    rejected = True
                    _remember_rejection(record, actual, persist)
                    raise ValueError('contained custody folder changed identity')
                yield descriptor
                if before_remove is not None:
                    before_remove()
                _remove_entry_at(staging, 'tree', identity, directory=True)
                os.fsync(staging)
        except BaseException as error:
            first = error
            raise
        finally:
            try:
                if not rejected and not os.listdir(staging):
                    _remove_entry_at(parent, holding, list(map(int, stage_identity.split(':'))), directory=True)
                    os.fsync(parent)
                    record['detachments'].pop(stage_identity)
                    persist()
            except BaseException:
                if first is None:
                    raise
                print('Contained staging cleanup failed; first error retained.', file=sys.stderr)


def _remember_rejection(record, identity, persist):
    _guard_custody()
    if identity not in record['rejections']:
        record['rejections'].append(identity)
    # This is a bounded quarantine, not an eviction cache. Saturation keeps all
    # evidence and blocks every subsequent cleanup attempt until adjudication.
    persist()
    if len(record['rejections']) >= 64:
        print('Contained rejection evidence saturated; retain custody.', file=sys.stderr)
        raise ValueError('contained rejection evidence saturated; retain custody')


def _verify_removal_evidence(parent, name, identity, record, depth, budget, persist):
    """Preflight: incomplete rejection writes cannot permit adoption.

    Only shared-tree traversal is read-only; private intent/evidence is persisted.
    Empty bound staging cannot prove where its source went. Validate all known
    staging encountered in the owned tree before deleting even an ordinary file.
    """
    _guard_custody()
    budget[0] += 1
    if depth > CONTAINED_REMOVE_MAX_DEPTH or budget[0] > CONTAINED_REMOVE_MAX_ENTRIES:
        raise ValueError('contained evidence scan exceeds limit; retain custody')
    if identity in record['rejections']:
        raise ValueError('contained cleanup skips a rejected identity; retain custody')
    previous_phase = record['phase']
    record['phase'] = 'preflight_pending'
    persist()
    with _private_child_at(parent, name, verify_exit=False) as descriptor:
        actual = _descriptor_identity(os.fstat(descriptor), os.geteuid())
        if actual != identity:
            _remember_rejection(record, actual, persist)
            raise ValueError('contained preflight folder changed identity')
        record['phase'] = previous_phase
        persist()
        key = ':'.join(map(str, identity))
        expected = record['detachments'].get(key)
        if expected is not None:
            try:
                info = os.stat('tree', dir_fd=descriptor, follow_symlinks=False)
            except FileNotFoundError:
                raise ValueError('empty contained staging has unresolved custody') from None
            if [info.st_dev, info.st_ino] != expected:
                raise ValueError('contained staging identity rejected; retain custody')
        with os.scandir(descriptor) as entries:
            for entry in entries:
                info = entry.stat(follow_symlinks=False)
                child_identity = [info.st_dev, info.st_ino]
                if expected is not None and entry.name != 'tree':
                    raise ValueError('unexpected contained staging entry; retain custody')
                if child_identity in record['rejections']:
                    raise ValueError('contained cleanup skips a rejected identity; retain custody')
                if stat.S_ISDIR(info.st_mode):
                    _verify_removal_evidence(descriptor, entry.name, child_identity, record, depth+1, budget, persist)
                else:
                    budget[0] += 1
                    if budget[0] > CONTAINED_REMOVE_MAX_ENTRIES:
                        raise ValueError('contained evidence scan exceeds limit; retain custody')
        # Preserve the exit name check, with the same durable refusal window.
        record['phase'] = 'preflight_pending'
        persist()
        named = os.stat(name, dir_fd=parent, follow_symlinks=False)
        if [named.st_dev, named.st_ino] != identity:
            _remember_rejection(record, [named.st_dev, named.st_ino], persist)
            raise ValueError('contained preflight folder changed identity')
        record['phase'] = previous_phase
        persist()


def _remove_contained_tree(parent, name, identity, *, isolated=False, record, persist, before_remove=None):
    """Bounded descriptor-relative deletion; each directory is isolated first."""
    _guard_custody()
    def remove(source, child, expected, depth, budget, isolated=False):
        _guard_custody()
        if depth > CONTAINED_REMOVE_MAX_DEPTH:
            raise ValueError('contained cleanup depth exceeds limit')
        budget[0] += 1
        if budget[0] > CONTAINED_REMOVE_MAX_ENTRIES:
            raise ValueError('contained cleanup entries exceed limit')
        with _detached_contained_child(source, child, expected, isolated=isolated, record=record, persist=persist,
                                       before_remove=before_remove if depth == 0 else None) as descriptor:
            staged_expected = record['detachments'].get(':'.join(map(str, _descriptor_identity(os.fstat(descriptor), os.geteuid()))))
            with os.scandir(descriptor) as entries:
                for entry in entries:
                    info = entry.stat(follow_symlinks=False)
                    if [info.st_dev, info.st_ino] in record['rejections']:
                        raise ValueError('contained cleanup skips a rejected identity; retain custody')
                    if staged_expected is not None and entry.name != 'tree':
                        raise ValueError('unexpected contained staging entry; retain custody')
                    if stat.S_ISDIR(info.st_mode):
                        expected_child = staged_expected if staged_expected is not None else [info.st_dev, info.st_ino]
                        remove(descriptor, entry.name, expected_child, depth+1, budget)
                    elif staged_expected is not None:
                        raise ValueError('contained staged tree changed identity; retain custody')
                    else:
                        budget[0] += 1
                        if budget[0] > CONTAINED_REMOVE_MAX_ENTRIES:
                            raise ValueError('contained cleanup entries exceed limit')
                        # A failed rejection write must leave durable intent that
                        # forbids adopting any leaf on a subsequent attempt.
                        previous_phase = record['phase']
                        record['phase'] = 'leaf_pending'
                        persist()
                        _remove_entry_at(descriptor, entry.name, [info.st_dev, info.st_ino], record=record, persist=persist)
                        os.fsync(descriptor)
                        record['phase'] = previous_phase
                        persist()
        # A resumed staging directory has now been removed with its owned tree.
        key = ':'.join(map(str, expected))
        if key in record['detachments']:
            record['detachments'].pop(key)
            persist()
    remove(parent, name, identity, 0, [0], isolated=isolated)


def _reclaim_empty_run_staging(parent, record, persist):
    """After proven run removal, reclaim only its recorded, empty staging.

    An empty stage alone never proves source absence. This helper is reached
    only after the recorded run was found and removed in this attempt.
    """
    _guard_custody()
    candidates = []
    with os.scandir(parent) as entries:
        for count, entry in enumerate(entries):
            if count >= CONTAINED_REMOVE_MAX_ENTRIES:
                raise ValueError('contained staging scan exceeds limit; retain custody')
            if re.fullmatch(r'\.removing-[0-9a-f]{32}', entry.name) is None:
                continue
            info = entry.stat(follow_symlinks=False)
            identity = [info.st_dev, info.st_ino]
            key = ':'.join(map(str, identity))
            if record['detachments'].get(key) == record['run_identity']:
                candidates.append((entry.name, identity, key))
    for name, identity, key in candidates:
        with _private_child_at(parent, name, identity=identity, verify_exit=False) as staging:
            if os.listdir(staging):
                raise ValueError('nonempty contained staging retains custody')
            _remove_entry_at(parent, name, identity, directory=True)
            os.fsync(parent)
        record['detachments'].pop(key)
        persist()


@contextlib.contextmanager
def _removal_target(parent, record, *, persist=None):
    """Keep a checked staging parent open through resumed removal.

    Only the recorded run identity authorizes deletion. Random staging folders
    are outside child mounts; an interrupted detach is recoverable by identity.
    """
    _guard_custody()
    name = _recorded_run_name(parent, record)
    if name is not None or record['run_identity'] is None:
        yield parent, name, False
        return
    with os.scandir(parent) as entries:
        for count, entry in enumerate(entries):
            if count >= CONTAINED_REMOVE_MAX_ENTRIES:
                raise ValueError('contained custody scan exceeds limit')
            if re.fullmatch(r'\.removing-[0-9a-f]{32}', entry.name) is None:
                continue
            info = entry.stat(follow_symlinks=False)
            expected = [info.st_dev, info.st_ino]
            key = ':'.join(map(str, expected))
            if record['detachments'].get(key) != record['run_identity']:
                continue  # An owned tree does not authorize its unbound parent.
            with _private_child_at(parent, entry.name, identity=expected, verify_exit=False) as staging:
                try:
                    with _private_child_at(staging, 'tree', identity=record['run_identity'], verify_exit=False):
                        pass
                except FileNotFoundError:
                    continue
                except ValueError:
                    continue  # Never adopt another custody's staged directory.
                yield staging, 'tree', True
                if not os.listdir(staging):
                    _remove_entry_at(parent, entry.name, expected, directory=True)
                    os.fsync(parent)
                    record['detachments'].pop(':'.join(map(str, expected)), None)
                    if persist is not None:
                        persist()
                return
    yield parent, None, False


def remove_contained_run(workspace):
    """Prove shared cleanup before private custody is discarded; removed is terminal."""
    refused = _guard_custody(private_only=True)
    record = _contained_record(workspace)
    if record is None:
        return
    if refused:
        print('Contained cleanup retained custody because containers are switched off.', file=sys.stderr)
        return False
    if record['phase'] == 'removed':
        return
    if record['phase'] in {'removal_begun', 'leaf_pending', 'preflight_pending'}:
        raise ValueError('contained removal intent unresolved; retain custody')
    if len(record['rejections']) >= 64:
        print('Contained rejection evidence saturated; retain custody.', file=sys.stderr)
        raise ValueError('contained rejection evidence saturated; retain custody')
    def persist():
        _guard_custody()
        private = open_private_directories(workspace, (), create=False)
        try:
            _write_custody(private, record)
        finally:
            os.close(private)
    def before_run_removal():
        _guard_custody()
        # Persist BEFORE freeing the run inode. No retry may adopt it by inode.
        record['phase'] = 'removal_begun'
        persist()
    with _contained_parent(workspace, record) as (parent, _run):
        with _removal_target(parent, record, persist=persist) as (target, name, isolated):
            if name is None and record['run_identity'] is not None:
                raise ValueError('contained run identity not located; retain custody')
            if name is not None:
                if record['phase'] == 'reserved':
                    # _recorded_run_name carried the empty directory's identity.
                    with _private_child_at(target, name, identity=record['run_identity']):
                        pass
                    record['phase'] = 'allocated'
                    private = open_private_directories(workspace, (), create=False)
                    try:
                        _write_custody(private, record)
                    finally:
                        os.close(private)
                with _private_child_at(target, name, identity=record['run_identity']):
                    if record['detachments']:
                        _verify_removal_evidence(target, name, record['run_identity'], record, 0, [0], persist)
                _remove_contained_tree(target, name, record['run_identity'], isolated=isolated, record=record, persist=persist,
                                       before_remove=before_run_removal)
        if _recorded_run_name(parent, record) is not None:
            raise ValueError('contained run removal unproved')
        if record['detachments']:
            _reclaim_empty_run_staging(parent, record, persist)
        if record['detachments']:
            raise ValueError('contained detachment custody remains unresolved')
        record['phase'] = 'removed'
        private = open_private_directories(workspace, (), create=False)
        try:
            _write_custody(private, record)
        finally:
            os.close(private)


def write_contained_file(export_fd, parts, data):
    """Write one committed blob beneath an already pinned export descriptor."""
    _guard_custody()
    with contextlib.ExitStack() as stack:
        parent = export_fd
        for name in parts[:-1]:
            parent = stack.enter_context(_private_child_at(parent, name, create=True))
        descriptor = os.open(parts[-1], os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW,
                             0o600, dir_fd=parent)
        with os.fdopen(descriptor, 'wb') as handle:
            handle.write(data)


def write_contained_worker_result(export_fd, directory_name, file_name, encoded):
    _guard_custody()
    os.mkdir(directory_name, 0o700, dir_fd=export_fd)
    with _private_child_at(export_fd, directory_name) as directory:
        descriptor = os.open(file_name, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW,
                             0o600, dir_fd=directory)
        with os.fdopen(descriptor, 'wb') as handle:
            handle.write(encoded)
            os.fchmod(handle.fileno(), 0o400)


def discard_contained_marker(workspace, *, identity=None):
    """Called only after both shared cleanup and private absence were proved."""
    _guard_custody()
    parent = open_private_directories(workspace.parent, (), create=False)
    try:
        name = contained_custody_marker(workspace).name
        if identity is None:
            info = os.stat(name, dir_fd=parent, follow_symlinks=False)
            identity = [info.st_dev, info.st_ino]
        _remove_entry_at(parent, name, identity)
        os.fsync(parent)
    finally:
        os.close(parent)


