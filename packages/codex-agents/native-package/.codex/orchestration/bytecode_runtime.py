"""Verified install-local bytecode; importing this module performs no I/O.

Bootstrap stays source-only. The loader consumes digest-checked bytes, never
CPython's pathname cache. Invalid caches fall back to source as a whole.
"""
from __future__ import annotations
import hashlib
import importlib.machinery
import importlib.util
import json
import marshal
import os
from pathlib import Path
import stat
import sys

FOLDER = '.cocolo-bytecode'
MANIFEST = 'manifest.json'
# Installer process only; no filesystem access or cache construction at import.
_STDLIB_COMPILED = {}


def _identity():
    return {'python': os.path.realpath(sys.executable), 'version': sys.version,
            'magic': importlib.util.MAGIC_NUMBER.hex(), 'optimization': sys.flags.optimize}


def _owner(info):
    return info.st_uid


def _production_location_problem(root):
    # Independent bootstrap check: never execute runtime/project policy to decide
    # whether that same runtime may supply executable caches. Fixed roots match
    # host_paths.TRUSTED_INSTALL_ROOTS; no app module has been imported yet.
    import pwd
    import tempfile
    root = Path(root)
    if not root.is_absolute() or Path(os.path.realpath(root)) != root:
        return 'runtime location is not canonical'
    home = Path(os.path.realpath(pwd.getpwuid(os.getuid()).pw_dir))
    install_roots = ('/usr/bin', '/bin', '/usr/libexec', '/usr/local', '/opt/homebrew',
                     '/home' '/linuxbrew/.linuxbrew', '/Library/Frameworks/Python.framework',
                     '/Library/Developer/CommandLineTools', '/Applications', '/nix/store')
    hidden_home = (home in root.parents and root.relative_to(home).parts[0].startswith('.'))
    if not hidden_home and not any(root == Path(base) or Path(base) in root.parents for base in install_roots):
        return 'runtime location is outside trusted install folders'
    temporary = ['/tmp', '/var/tmp', tempfile.gettempdir(), os.environ.get('TMPDIR') or '']
    for name in temporary:
        if name and os.path.isabs(name):
            base = Path(os.path.realpath(name))
            if root == base or base in root.parents:
                return 'runtime location is temporary'
    current = Path(root.anchor)
    for part in root.parts[1:]:
        current = current / part
        info = os.lstat(current)
        group_writable = info.st_mode & stat.S_IWGRP and not (sys.platform == 'darwin' and info.st_gid == 80)
        if (not stat.S_ISDIR(info.st_mode) or stat.S_ISLNK(info.st_mode)
                or info.st_uid not in (0, os.geteuid()) or info.st_mode & stat.S_IWOTH or group_writable):
            return 'runtime location ownership, mode or symlink is unsafe'
    return None


_location_problem = _production_location_problem


def _digest(data):
    return hashlib.sha256(data).hexdigest()


def _read(path, *, directory=False, readonly=True):
    descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | (os.O_DIRECTORY if directory else 0))
    try:
        info = os.fstat(descriptor)
        if _owner(info) != os.geteuid():
            raise ValueError('bytecode owner differs from this user')
        if directory:
            if not stat.S_ISDIR(info.st_mode) or stat.S_IMODE(info.st_mode) != 0o700:
                raise ValueError('bytecode directory mode must be 0700')
            return b''
        if not stat.S_ISREG(info.st_mode):
            raise ValueError('bytecode entry is not a regular file')
        if (readonly and stat.S_IMODE(info.st_mode) not in (0o400, 0o444)) or info.st_mode & 0o022:
            raise ValueError('bytecode file mode is unsafe')
        with os.fdopen(os.dup(descriptor), 'rb') as handle:
            return handle.read()
    finally:
        os.close(descriptor)


def _source(root, key):
    kind, name = key.split(':', 1)
    if kind == 'r':
        path = Path(name)
        if path.is_absolute() or '..' in path.parts or not name.endswith('.py'):
            raise ValueError('foreign bytecode source')
        return root / path
    if kind == 's':
        path = Path(name)
        stdlib = Path(os.__file__).resolve().parent
        if not path.is_absolute() or stdlib not in path.parents or 'site-packages' in path.parts:
            raise ValueError('foreign standard library bytecode')
        return path
    raise ValueError('foreign bytecode source')


def _source_bytes(path):
    descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
    try:
        if not stat.S_ISREG(os.fstat(descriptor).st_mode):
            raise ValueError('bytecode source is not a regular file')
        with os.fdopen(os.dup(descriptor), 'rb') as handle:
            return handle.read()
    finally:
        os.close(descriptor)


def _load(root, *, check_location=True):
    root = Path(root)
    if check_location and _location_problem(root):
        raise ValueError('bytecode location is project-writable or untrusted')
    folder = root / FOLDER
    _read(folder, directory=True)
    raw = _read(folder / MANIFEST)
    bound = json.loads(_read(root / 'install-manifest.json', readonly=False))
    if bound.get('bytecode_digest') != _digest(raw):
        raise ValueError('bytecode manifest digest is missing or changed')
    manifest = json.loads(raw)
    if manifest['format'] != 1 or manifest['interpreter'] != _identity():
        raise ValueError('bytecode interpreter differs from this install')
    entries = manifest['entries']
    expected = {MANIFEST} | {_digest(key.encode()) + '.pyc' for key in entries}
    if set(os.listdir(folder)) != expected:
        raise ValueError('bytecode folder has missing or foreign files')
    verified = {}
    for key, entry in entries.items():
        source = _source(root, key)
        data = _source_bytes(source)
        if _digest(data) != entry['source']:
            raise ValueError('bytecode source digest changed')
        code = _read(folder / (_digest(key.encode()) + '.pyc'))
        if (_digest(code) != entry['bytecode'] or code[:4] != importlib.util.MAGIC_NUMBER
                or code[4:8] != b'\x03\x00\x00\x00'
                or code[8:16] != importlib.util.source_hash(data)):
            raise ValueError('bytecode digest or source hash changed')
        verified[str(source)] = (entry['source'], code)
    return verified


def problem(root, *, check_location=True):
    """Plain verification reason; None means the bound cache is safe to consume."""
    try:
        _load(root, check_location=check_location)
    except FileNotFoundError:
        return 'bytecode folder or file is missing'
    except (OSError, ValueError, KeyError, TypeError, AttributeError, RecursionError) as error:
        return 'bytecode verification failed: ' + str(error)
    return None


def remove(root):
    """Install/remove only: unlink a symlink itself; never follow it."""
    import shutil
    folder = Path(root) / FOLDER
    if folder.is_symlink():
        folder.unlink()
    elif folder.exists():
        shutil.rmtree(folder)


def artifacts(sources):
    """Pure compilation: keys map to (diagnostic filename, source bytes)."""
    entries = {}
    result = {}
    for key, (filename, data) in sorted(sources.items()):
        cache_key = (key, _digest(data), str(filename), sys.flags.optimize)
        pyc = _STDLIB_COMPILED.get(cache_key) if key.startswith('s:') else None
        if pyc is None:
            code = compile(data, str(filename), 'exec', dont_inherit=True, optimize=sys.flags.optimize)
            pyc = (importlib.util.MAGIC_NUMBER + b'\x03\x00\x00\x00'
                   + importlib.util.source_hash(data) + marshal.dumps(code))
            if key.startswith('s:'):
                _STDLIB_COMPILED[cache_key] = pyc
        result[_digest(key.encode()) + '.pyc'] = pyc
        entries[key] = {'source': _digest(data), 'bytecode': _digest(pyc)}
    result[MANIFEST] = json.dumps({'format': 1, 'interpreter': _identity(), 'entries': entries},
                                 sort_keys=True, separators=(',', ':')).encode()
    return result


def standard_library_sources():
    stdlib = Path(os.__file__).resolve().parent
    excluded = {'site-packages', '__pycache__', 'test', 'tests', 'idlelib', 'tkinter', 'ensurepip'}
    result = {}
    for current, directories, files in os.walk(stdlib):
        directories[:] = [name for name in directories if name not in excluded
                          and not os.path.islink(os.path.join(current, name))]
        for name in files:
            if name.endswith('.py'):
                real = Path(current, name).resolve()
                if stdlib in real.parents:
                    result['s:' + str(real)] = (real, _source_bytes(real))
    return result


def build(root, *, include_stdlib=True, filename_root=None):
    """Install/update only. Return the digest the install manifest must bind."""
    root = Path(root)
    if root.is_symlink() or not root.is_dir():
        raise ValueError('bytecode install root must be a real directory')
    sources = {'r:' + path.relative_to(root).as_posix():
               ((Path(filename_root) / path.relative_to(root)) if filename_root is not None else path, _source_bytes(path))
               for path in root.rglob('*.py')
               if FOLDER not in path.parts and '__pycache__' not in path.parts}
    if include_stdlib:
        sources.update(standard_library_sources())
    compiled = artifacts(sources)
    remove(root)
    folder = root / FOLDER
    folder.mkdir(mode=0o700)
    folder.chmod(0o700)
    for name, data in compiled.items():
        (folder / name).write_bytes(data)
        (folder / name).chmod(0o400)
    return _digest(compiled[MANIFEST])


def prepare_release(root, files, version):
    """Setup only: compile a trusted release, once per source/interpreter update."""
    root = Path(root)
    if _location_problem(root):
        return  # Development/project checkouts always run from source.
    try:
        existing = json.loads((root / 'install-manifest.json').read_bytes())
    except (OSError, ValueError):
        existing = {}
    if existing.get('files') == files and existing.get('version') == version and problem(root) is None:
        return
    digest = build(root)
    record = {'format': 1, 'version': version, 'files': files, 'bytecode_digest': digest}
    destination = root / 'install-manifest.json'
    import secrets
    temporary = root / ('.bytecode-install.' + secrets.token_hex(8) + '.tmp')
    with open(temporary, 'xb') as handle:
        os.fchmod(handle.fileno(), 0o600)
        handle.write(json.dumps(record, sort_keys=True, indent=2).encode() + b'\n')
    os.replace(temporary, destination)


def activate(root):
    """Entry-point call, never import-time I/O. On any failure use source only."""
    sys.dont_write_bytecode = True
    sys.pycache_prefix = '/dev/null'
    try:
        verified = _load(root)
        reason = None
    except (OSError, ValueError, KeyError, TypeError, AttributeError, RecursionError) as error:
        verified = {}
        reason = 'bytecode ignored: ' + str(error)
    def get_code(loader, fullname):
        path = loader.get_filename(fullname)
        data = loader.get_data(path)
        cached = verified.get(path)
        if cached is not None and _digest(data) == cached[0]:
            return marshal.loads(cached[1][16:])
        return compile(data, path, 'exec', dont_inherit=True, optimize=sys.flags.optimize)
    importlib.machinery.SourceFileLoader.get_code = get_code
    def no_sourceless(loader, fullname):
        raise ImportError('unverified source-less bytecode is disabled')
    importlib.machinery.SourcelessFileLoader.get_code = no_sourceless
    return reason
