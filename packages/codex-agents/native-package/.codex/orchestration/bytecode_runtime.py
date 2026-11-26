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


def runtime_contents(root):
    """Read our own declared runtime set without executing supplied Python policy."""
    import ast
    root = Path(root)
    declaration = root / 'codex_agents/runtime_files.py'
    if declaration.exists():
        tree = ast.parse(_source_bytes(declaration))
        names = next(ast.literal_eval(node.value) for node in tree.body
                     if isinstance(node, ast.Assign)
                     and any(isinstance(t, ast.Name) and t.id == 'RUNTIME_FILES' for t in node.targets))
        if not isinstance(names, tuple) or len(names) != len(set(names)):
            raise ValueError('bytecode runtime file set is invalid')
    else:
        # Small source-only installs also have a deterministic identity.
        names = sorted(path.relative_to(root).as_posix() for path in root.rglob('*.py')
                       if FOLDER not in path.parts and '__pycache__' not in path.parts)
    result = {}
    for name in names:
        path = Path(name)
        if path.is_absolute() or '..' in path.parts:
            raise ValueError('bytecode runtime path is invalid')
        result[name] = _source_bytes(root / path)
    return result


def contents_digest(contents):
    hasher = hashlib.sha256()
    for name, data in contents.items():
        encoded = name.encode('utf-8')
        hasher.update(len(encoded).to_bytes(4, 'big'))
        hasher.update(encoded)
        hasher.update(len(data).to_bytes(8, 'big'))
        hasher.update(data)
    return hasher.hexdigest()


def runtime_digest(root):
    return contents_digest(runtime_contents(root))


def folder(root):
    return Path(root) / FOLDER / runtime_digest(root)


def verify_artifacts(cache, sources, digest, bound):
    """Independently verify persisted output before publication or activation."""
    cache = Path(cache)
    _read(cache, directory=True)
    raw = _read(cache / MANIFEST)
    if bound != _digest(raw):
        raise ValueError('bytecode manifest digest is missing or changed')
    manifest = json.loads(raw)
    if manifest['format'] != 2 or manifest['interpreter'] != _identity():
        raise ValueError('bytecode interpreter differs from this install')
    if manifest['runtime_digest'] != digest:
        raise ValueError('bytecode folder runtime digest differs from source')
    entries = manifest['entries']
    if set(entries) != set(sources):
        raise ValueError('bytecode source inventory differs from this install')
    expected = {MANIFEST} | {_digest(key.encode()) + '.pyc' for key in entries}
    if set(os.listdir(cache)) != expected:
        raise ValueError('bytecode folder has missing or foreign files')
    verified = {}
    for key, entry in entries.items():
        source, data = sources[key]
        if _digest(data) != entry['source']:
            raise ValueError('bytecode source digest changed')
        code = _read(cache / (_digest(key.encode()) + '.pyc'))
        if (_digest(code) != entry['bytecode'] or code[:4] != importlib.util.MAGIC_NUMBER
                or code[4:8] != b'\x03\x00\x00\x00'
                or code[8:16] != importlib.util.source_hash(data)):
            raise ValueError('bytecode digest or source hash changed')
        # A matching header/hash is insufficient if the marshal payload is broken.
        import types
        if not isinstance(marshal.loads(code[16:]), types.CodeType):
            raise ValueError('bytecode payload is not executable code')
        verified[str(source)] = (entry['source'], code)
    return verified


def bind_artifacts(compiled, digest):
    compiled = dict(compiled)
    record = json.loads(compiled[MANIFEST])
    record.update(format=2, runtime_digest=digest)
    compiled[MANIFEST] = json.dumps(record, sort_keys=True, separators=(',', ':')).encode()
    return compiled


def _load(root, *, check_location=True):
    root = Path(root)
    if check_location and _location_problem(root):
        raise ValueError('bytecode location is project-writable or untrusted')
    _read(root / FOLDER, directory=True)
    digest = runtime_digest(root)
    cache = root / FOLDER / digest
    raw = _read(cache / MANIFEST)
    bound = json.loads(_read(root / 'install-manifest.json', readonly=False))
    manifest = json.loads(raw)
    sources = {key: (_source(root, key), _source_bytes(_source(root, key)))
               for key in manifest['entries']}
    # Require every shipped Python source, even if an attacker removes its entry.
    required = {'r:' + name for name in runtime_contents(root) if name.endswith('.py')}
    if not required <= set(sources):
        raise ValueError('bytecode source inventory is incomplete')
    return verify_artifacts(cache, sources, digest, bound.get('bytecode_digest'))


def problem(root, *, check_location=True):
    """Plain verification reason; None means the bound cache is safe to consume."""
    try:
        _load(root, check_location=check_location)
    except FileNotFoundError:
        return 'bytecode folder or file for this source digest is missing'
    except (OSError, ValueError, KeyError, TypeError, AttributeError, RecursionError, EOFError, StopIteration, SyntaxError) as error:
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


def prune(root, *, stopped=()):
    """Remove old versions only with durable stop proof; return plain leftovers."""
    import shutil
    root = Path(root)
    parent = root / FOLDER
    if not os.path.lexists(parent):
        return []
    lines = []
    try:
        _read(parent, directory=True)
        current = runtime_digest(root)
        for digest in stopped:
            if isinstance(digest, str) and len(digest) == 64 and set(digest) <= set('0123456789abcdef'):
                proof = parent / ('.stopped-' + digest)
                descriptor = os.open(proof, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o400) if not os.path.lexists(proof) else None
                if descriptor is not None:
                    try:
                        os.write(descriptor, b'stopped\n')
                        os.fsync(descriptor)
                    finally:
                        os.close(descriptor)
        for path in sorted(parent.iterdir()):
            if path.name == current or path.name.startswith('.stopped-'):
                continue
            proof = parent / ('.stopped-' + path.name)
            try:
                if _read(proof) != b'stopped\n':
                    raise ValueError('stop proof is invalid')
                if path.is_symlink():
                    path.unlink()
                elif path.is_dir():
                    shutil.rmtree(path)
                else:
                    raise ValueError('old entry is not a version folder')
                proof.unlink()
            except (OSError, ValueError):
                lines.append('Old CoCoLo bytecode folder retained: ' + str(path)
                             + ' (stop not proven or removal could not finish).')
    except (OSError, ValueError) as error:
        lines.append('Old CoCoLo bytecode folder cleanup could not finish: ' + str(error))
    return lines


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
    """Compile and verify privately, then publish an immutable digest folder."""
    import tempfile
    root = Path(root)
    if root.is_symlink() or not root.is_dir():
        raise ValueError('bytecode install root must be a real directory')
    sources = {'r:' + path.relative_to(root).as_posix():
               ((Path(filename_root) / path.relative_to(root)) if filename_root is not None else path, _source_bytes(path))
               for path in root.rglob('*.py')
               if FOLDER not in path.parts and '__pycache__' not in path.parts}
    if include_stdlib:
        sources.update(standard_library_sources())
    digest = runtime_digest(root)
    compiled = bind_artifacts(artifacts(sources), digest)
    bound = _digest(compiled[MANIFEST])
    parent = root / FOLDER
    if parent.is_symlink():
        raise ValueError('bytecode folder is symlinked')
    made_parent = not parent.exists()
    try:
        parent.mkdir(mode=0o700, exist_ok=True)
        _read(parent, directory=True)
        destination = parent / digest
        if os.path.lexists(destination):
            verify_artifacts(destination, sources, digest, bound)
            return bound
        with tempfile.TemporaryDirectory(prefix='.building-', dir=parent) as temporary:
            staged = Path(temporary) / digest
            staged.mkdir(mode=0o700)
            for name, data in compiled.items():
                (staged / name).write_bytes(data)
                (staged / name).chmod(0o400)
            verify_artifacts(staged, sources, digest, bound)
            os.rename(staged, destination)
        return bound
    except BaseException:
        if made_parent:
            try:
                parent.rmdir()
            except OSError:
                pass
        raise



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
    except (OSError, ValueError, KeyError, TypeError, AttributeError, RecursionError, EOFError, StopIteration, SyntaxError) as error:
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
