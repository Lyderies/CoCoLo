"""GL-STORE-4: stopped, owner-side migration; no engine access or activation.

The protected migration.json is the versioned registry entry for runner authority.
Version 1 designates fenced legacy authority; version 2 designates the protected
store. The atomic replacement is the sole commit point. Cleanup is restartable.
Legacy records are evidence to archive, NEVER input to owner/lifetime consumers.

inspect_custody and reconcile are trusted host integration seams, not command-line
options or project inputs. The inspector must independently inventory BOTH domains
and prove settlement while the migration fence is held. A parsed legacy record,
PID lock, reboot, caller JSON or default invocation cannot supply that proof.
Until a reviewed host adapter supplies it, the public default always HOLDS.
Reconciliation approves archival-only retirement, including legacy spend/authority;
it does not import any answer, policy, command, accounting or lifetime request.
"""
from dataclasses import dataclass
import fcntl
import hashlib
import json
import os
from pathlib import Path
import stat
import uuid

from . import runner_records, runner_store

MAX_ENTRIES = 2048
MAX_FILE_BYTES = 32 * 1024 * 1024
MAX_TOTAL_BYTES = 64 * 1024 * 1024
MAX_DEPTH = 32
REGISTRY = 'migration.json'
FENCE = 'MIGRATION_FENCE'
STEPS = ('fenced', 'custody', 'archived', 'reconciled', 'switched', 'cleaned')
HOLD = 'Migration held; nothing switched. Independent custody and owner reconciliation are required.'


@dataclass(frozen=True)
class CustodyProof:
    project_id: str
    fence: str
    host_helpers_gone: bool
    containers_gone: bool
    settled: bool


class MigrationHeld(ValueError):
    """Local administrative hold, not a wire/ledger refusal code."""


def registry(store):
    raw = store.read(REGISTRY)
    if raw is None:
        return None
    try:
        row = json.loads(raw)
        token = row['fence']
        if (type(row) is not dict or type(token) is not str or len(token) != 32
                or any(c not in '0123456789abcdef' for c in token)
                or row['project_id'] != store.project_id
                or (row['version'], row['authority']) not in ((1, 'legacy'), (2, 'protected'))
                or type(row['version']) is not int
                or row['archive'] != str(store.root / 'archives' / ('migration-' + token) / 'files')):
            raise ValueError('invalid registry')
        if row['status'] not in (('fenced',) if row['version'] == 1 else ('cleanup', 'complete')):
            raise ValueError('invalid registry status')
        if row['version'] == 2 or 'manifest' in row:
            manifest = row['manifest']
            if type(manifest) is not dict:
                raise ValueError('invalid manifest')
            for name, digest in manifest.items():
                if (type(name) is not str or '\x00' in name
                        or any(part in ('', '.', '..') for part in name.split('/'))
                        or not (name.startswith('.orch/') or name == '.orch-before-s32.json')
                        or name == '.orch/' + FENCE
                        or type(digest) is not str or len(digest) != 64
                        or any(c not in '0123456789abcdef' for c in digest)):
                    raise ValueError('invalid manifest entry')
        return row
    except (ValueError, KeyError, TypeError, RecursionError):
        raise MigrationHeld('Migration registry cannot be verified; keep the fence and reconcile with the owner.') from None


def pending(store):
    row = registry(store)
    return row is not None and row['authority'] == 'legacy'


def _save(store, row):
    store.write(REGISTRY, json.dumps(row, sort_keys=True) + '\n', confirm=True)


def _stamp(info):
    return (info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns,
            info.st_mode, info.st_nlink)


def _read(parent, name):
    fd = runner_records.open_regular(name, dir_fd=parent)
    try:
        info = os.fstat(fd)
        if info.st_nlink != 1 or info.st_uid != os.geteuid() or info.st_size > MAX_FILE_BYTES:
            raise MigrationHeld('Unsafe or oversized legacy file; keep all evidence.')
        raw = runner_records._read_fd(fd, MAX_FILE_BYTES)
        if len(raw) > MAX_FILE_BYTES or _stamp(info) != _stamp(os.fstat(fd)):
            raise MigrationHeld('Legacy file changed during archival; keep the fence.')
        if _stamp(info) != _stamp(os.stat(name, dir_fd=parent, follow_symlinks=False)):
            raise MigrationHeld('Legacy file was replaced during archival; keep the fence.')
        return raw
    finally:
        os.close(fd)


def _snapshot(project):
    """Bounded descriptor-relative walk; unknown files and binary bytes included."""
    files, count, total = {}, 0, 0

    def visit(parent, name, relative, depth):
        nonlocal count, total
        count += 1
        if count > MAX_ENTRIES or depth > MAX_DEPTH:
            raise MigrationHeld('Legacy archive entry/depth bound exceeded; reconcile a smaller tree.')
        info = os.stat(name, dir_fd=parent, follow_symlinks=False)
        if stat.S_ISDIR(info.st_mode):
            fd = os.open(name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=parent)
            try:
                if _stamp(info) != _stamp(os.fstat(fd)):
                    raise MigrationHeld('Legacy directory changed; keep the fence.')
                with os.scandir(fd) as entries:
                    for entry in entries:
                        child = relative + '/' + entry.name
                        if child != '.orch/' + FENCE:
                            visit(fd, entry.name, child, depth + 1)
                if _stamp(info) != _stamp(os.fstat(fd)):
                    raise MigrationHeld('Legacy directory changed; keep the fence.')
                if _stamp(info) != _stamp(os.stat(name, dir_fd=parent, follow_symlinks=False)):
                    raise MigrationHeld('Legacy directory was replaced; keep the fence.')
            finally:
                os.close(fd)
        elif stat.S_ISREG(info.st_mode):
            raw = _read(parent, name)
            total += len(raw)
            if total > MAX_TOTAL_BYTES:
                raise MigrationHeld('Legacy archive byte bound exceeded; reconcile a smaller tree.')
            files[relative] = raw
        else:
            raise MigrationHeld('Legacy archive refuses links and special files; keep all evidence.')

    with runner_store._directory(project) as root:
        visit(root, '.orch', '.orch', 0)
        try:
            visit(root, '.orch-before-s32.json', '.orch-before-s32.json', 0)
        except FileNotFoundError:
            pass
    return files


def _manifest(files):
    return {name: hashlib.sha256(raw).hexdigest() for name, raw in files.items()}


def _archive(store, row, files):
    prefix = 'archives/migration-' + row['fence'] + '/files/'
    for name, raw in files.items():
        target = store._path(prefix + name)
        # Archive reads support larger binary files than ordinary runner records.
        fd = runner_records.dir_fd(target.parent, store.root)
        try:
            try:
                previous = _read(fd, target.name)
            except FileNotFoundError:
                previous = None
            if previous is not None and previous != raw:
                raise MigrationHeld('An earlier archive differs; preserve both sources and reconcile.')
        finally:
            os.close(fd)
        store.write(prefix + name, raw, confirm=True)
        fd = runner_records.dir_fd(target.parent, store.root, create=False)
        try:
            if _read(fd, target.name) != raw:
                raise MigrationHeld('Archive verification failed; keep the fence.')
        finally:
            os.close(fd)
    manifest = _manifest(files)
    if 'manifest' in row and row['manifest'] != manifest:
        raise MigrationHeld('Legacy inventory changed since archival; keep the fence.')
    row['manifest'] = manifest
    _save(store, row)


def _cleanup(project, store, row):
    from .runner import LEGACY_TOMBSTONE
    # The registry already switched. Never switch back after partial cleanup.
    for name, digest in row['manifest'].items():
        path = project / name
        fd = runner_records.dir_fd(path.parent, project, create=False)
        try:
            preserve = (name == '.orch/runner.lock' or name in runner_store.STAYS_IN_PROJECT
                        or any(name.startswith(p + '/') for p in runner_store.STAYS_IN_PROJECT))
            if not preserve:
                try:
                    raw = _read(fd, path.name)
                except FileNotFoundError:
                    raw = None
                # Recovery accepts only the verified replacement, never other edits.
                if raw is not None and not (name == '.orch/README' and raw == LEGACY_TOMBSTONE):
                    if hashlib.sha256(raw).hexdigest() != digest:
                        raise MigrationHeld('A legacy file changed after the switch; protected authority remains; reconcile cleanup.')
                    os.unlink(path.name, dir_fd=fd)
            # A prior process may have died after unlink and before fsync. Sync
            # every manifest parent again, including absent files and nested paths.
            os.fsync(fd)
        finally:
            os.close(fd)
    from .runner import write_legacy_tombstone
    try:
        write_legacy_tombstone(project, confirm=True)
    except ValueError as error:
        raise MigrationHeld('Migration cleanup held: ' + str(error)) from None
    row['status'] = 'complete'
    _save(store, row)


def abort(project, state_root=None):
    """Owner administrative escape before the switch; preserve legacy bytes and archives.

    Remove the legacy marker first and the registry last, under both locks. An
    interrupted abort still has the v1 registry fence and may safely be retried.
    """
    from .runner_policy import _owner_only
    _owner_only()
    project = Path(project)
    store = runner_store.open_store(project, state_root)
    with store.locked():
        row = registry(store)
        if row is None or (row['version'], row['authority']) != (1, 'legacy'):
            raise MigrationHeld('Migration abort requires legacy authority before the switch; no abort after the switch.')
        marker = project / '.orch' / FENCE
        fd = runner_records.open_lock(project / '.orch' / 'runner.lock', project)
        try:
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                raise MigrationHeld('Legacy runner lock is busy; retry abort when it releases.') from None
            try:
                raw = runner_records.read_bounded(marker)
            except FileNotFoundError:
                raw = None
            if raw is not None and raw != row['fence'].encode():
                raise MigrationHeld('Legacy migration fence differs; preserve it and reconcile.')
            # Keep each removal and its durability barrier on the same parent fd.
            # Retry also syncs an already-absent marker before removing the registry.
            for path, anchor in ((marker, project), (store.root / REGISTRY, store.check_anchor(store.root))):
                parent = runner_records.dir_fd(path.parent, anchor, create=False)
                try:
                    try:
                        os.unlink(path.name, dir_fd=parent)
                    except FileNotFoundError:
                        pass
                    os.fsync(parent)
                finally:
                    os.close(parent)
        finally:
            os.close(fd)
    return {'status': 'aborted', 'authority': 'legacy', 'version': 1}


def migrate(project, state_root=None, *, inspect_custody=None, reconcile=None, checkpoint=lambda _step: None):
    """Migrate with fresh independent host proof; failures hold, exceptions at checkpoints simulate crashes.

    The callbacks run synchronously under the shared store and legacy runner locks.
    No inspection, process signalling, ledger writes or legacy request replay is
    performed here. Callers must not provide child-controlled callbacks/evidence.
    """
    from .runner_policy import _owner_only
    _owner_only()
    project = Path(project)
    store = runner_store.open_store(project, state_root)
    row = None
    try:
        with store.locked():
            row = registry(store)
            if row is not None and row.get('status') == 'complete':
                return row
            if row is None:
                token = uuid.uuid4().hex
                row = dict(version=1, authority='legacy', project_id=store.project_id, fence=token,
                           archive=str(store.root / 'archives' / ('migration-' + token) / 'files'), status='fenced')
                _save(store, row)  # fence protected consumers before touching project records
            legacy = project / '.orch'
            fd = runner_records.open_lock(legacy / 'runner.lock', project)
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                marker = legacy / FENCE
                try:
                    raw = runner_records.read_bounded(marker)
                except FileNotFoundError:
                    raw = None
                if raw is not None and raw != row['fence'].encode():
                    raise MigrationHeld('Legacy migration fence differs; preserve it and reconcile.')
                runner_records.atomic_write(marker, row['fence'], durable=True, anchor=project, confirm=True)
                checkpoint('fenced')
                if row['authority'] == 'protected':
                    _cleanup(project, store, row)
                    checkpoint('cleaned')
                    return row
                # A new challenge each attempt prevents reuse of a pre-crash inspection.
                challenge = row['fence'] + ':' + uuid.uuid4().hex
                try:
                    proof = inspect_custody(store.project_id, challenge) if inspect_custody is not None else None
                except Exception:
                    raise MigrationHeld('Migration held: independent custody inspection failed; nothing switched.') from None
                if (type(proof) is not CustodyProof or proof.project_id != store.project_id or proof.fence != challenge
                        or proof.host_helpers_gone is not True or proof.containers_gone is not True
                        or proof.settled is not True):
                    raise MigrationHeld('Migration held: independent custody evidence is insufficient; nothing switched.')
                checkpoint('custody')
                files = _snapshot(project)
                _archive(store, row, files)
                checkpoint('archived')
                try:
                    reconciled = reconcile(dict(row['manifest'])) if reconcile is not None else False
                except Exception:
                    raise MigrationHeld('Migration held: owner reconciliation failed; nothing switched.') from None
                if reconciled is not True:
                    raise MigrationHeld('Migration held: owner reconciliation is required; nothing switched.')
                checkpoint('reconciled')
                if _snapshot(project) != files:
                    raise MigrationHeld('Legacy records changed during reconciliation; nothing switched.')
                # Only restrictive controls survive as active data; everything else is archival only.
                for name in ('STOP', 'PAUSE'):
                    raw = files.get('.orch/' + name)
                    if raw is not None and not store.exists(name):
                        store.write(name, raw, confirm=True)
                row.update(version=2, authority='protected', status='cleanup')
                _save(store, row)  # sole authority switch; archive and reconciliation already durable
                checkpoint('switched')
                _cleanup(project, store, row)
                checkpoint('cleaned')
                return row
            finally:
                os.close(fd)
    except InterruptedError:
        raise
    except (MigrationHeld, OSError, runner_store.StoreRefused) as error:
        try:
            committed = registry(store)
        except (MigrationHeld, OSError, runner_store.StoreRefused):
            committed = None
        return {**(committed or {}), 'status': 'held', 'message': str(error) or HOLD}
