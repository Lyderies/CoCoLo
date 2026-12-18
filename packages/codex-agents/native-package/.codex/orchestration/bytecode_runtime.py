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
import re
import stat
import sys

FOLDER = '.cocolo-bytecode'
MANIFEST = 'manifest.json'
# Installer process only; no filesystem access or cache construction at import.
_STDLIB_COMPILED = {}


_IDENTITY = {}


def _identity():
    # This process's interpreter does not change while it runs; resolving its path (about 25 lstat
    # calls) once per cache file made one launch verification take a fifth of a second.
    executable = sys.executable
    found = _IDENTITY.get(executable)
    if found is None:
        found = _IDENTITY[executable] = {
            'python': os.path.realpath(executable), 'version': sys.version,
            'magic': importlib.util.MAGIC_NUMBER.hex(), 'optimization': sys.flags.optimize}
    return dict(found)


def _owner(info):
    return info.st_uid


def _production_location_problem(root):
    # Independent bootstrap check: never execute runtime/project policy to decide
    # whether that same runtime may supply executable caches. Fixed roots match
    # host_paths.TRUSTED_INSTALL_ROOTS; no app module has been imported yet.
    import pwd
    root = Path(root)
    if not root.is_absolute() or Path(os.path.realpath(root)) != root:
        return 'runtime location is not canonical'
    home = Path(os.path.realpath(pwd.getpwuid(os.getuid()).pw_dir))
    # Scope metadata reads to this runtime's project. Never enumerate the
    # account's other projects: their count and malformed records are irrelevant.
    container = home / '.codex/agent-orchestration'
    clone = root.parts[-5:] == ('packages', 'codex-agents', 'native-package', '.codex', 'orchestration')
    clone_root = root.parents[4] if clone else None
    trusted_clones = set()
    binding_path = root / 'runtime-binding.json'
    record = None
    if not clone and os.path.lexists(binding_path):
        record = json.loads(_source_bytes(binding_path))
    elif clone:
        project_arg = _project_argument()
        if project_arg is not None:
            project = Path(os.path.realpath(project_arg))
            project_key = _digest(str(project).encode())[:12]
            digest = runtime_digest(root)
            pin = container / project_key / '.pins' / (digest + '.' + interpreter_key() + '.install.json')
            _read(pin.parent, directory=True)
            record = json.loads(_read(pin, readonly=False))
            if (record['project_root'] != str(project) or record['runtime_digest'] != digest):
                return 'bytecode trusted install record differs from this project'
            if isinstance(record.get('clone_root'), str):
                trusted_clones.add(Path(record['clone_root']))
    if record is not None:
        project = Path(record['project_root'])
        if project.is_absolute() and (root == project or project in root.parents):
            return 'bytecode runtime is inside a registered project'
    install_roots = ('/usr/bin', '/bin', '/usr/libexec', '/usr/local', '/opt/homebrew',
                     '/home' '/linuxbrew/.linuxbrew', '/Library/Frameworks/Python.framework',
                     '/Library/Developer/CommandLineTools', '/Applications', '/nix/store')
    # Only the protected container or the installing clone, never arbitrary
    # hidden-home projects. Git worktrees include .git files as well as dirs.
    if clone and clone_root not in trusted_clones:
        return 'bytecode runtime is a project or an unrecorded clone location'
    if clone_root is not None and os.path.lexists(clone_root / '.codex/orchestration/install-manifest.json'):
        return 'bytecode runtime is inside an installed project'
    for ancestor in (root, *root.parents):
        if (ancestor != root.parent.parent
                and os.path.lexists(ancestor / '.codex/orchestration/install-manifest.json')):
            return 'bytecode runtime is inside an installed project'
        if os.path.lexists(ancestor / '.git') and ancestor != clone_root:
            return 'bytecode runtime is inside a project worktree'
    protected = (len(root.parents) > 3 and root.parts[-2:] == ('.codex', 'orchestration')
                 and root.parents[3] == container
                 and len(root.parents[1].name) == 64 and len(root.parents[2].name) == 12
                 and all(set(part) <= set('0123456789abcdef')
                         for part in (root.parents[1].name, root.parents[2].name)))
    if not clone and not protected:
        return 'bytecode runtime location is a project or outside trusted install folders'
    hidden_home = home in root.parents and root.relative_to(home).parts[0].startswith('.')
    if not hidden_home and not any(root == Path(base) or Path(base) in root.parents for base in install_roots):
        return 'runtime location is outside trusted install folders'
    temporary = ['/tmp', '/var/tmp', os.environ.get('TMPDIR') or '']
    if sys.platform == 'darwin':
        try:
            temporary.append(os.confstr(os.confstr_names.get('CS_DARWIN_USER_TEMP_DIR', 65537)) or '')
        except (ValueError, OSError):
            pass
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


_STDLIB = {}


def _stdlib_root():
    # Resolved once per process: realpath of os.__file__ per cache entry was measurable per start.
    found = _STDLIB.get(os.__file__)
    if found is None:
        found = _STDLIB[os.__file__] = Path(os.__file__).resolve().parent
    return found


def _source(root, key):
    kind, name = key.split(':', 1)
    if kind == 'r':
        path = Path(name)
        if path.is_absolute() or '..' in path.parts or not name.endswith('.py'):
            raise ValueError('foreign bytecode source')
        return root / path
    if kind == 's':
        path = Path(name)
        stdlib = _stdlib_root()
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


def declared_runtime_files(source):
    """The RUNTIME_FILES tuple a `codex_agents/runtime_files.py` source declares, read without executing it.

    UPD-0888-1: the installer also reads an OLDER installed version's own list with this, so that version's bytecode
    is judged by the digest it used itself, never by the running release's list."""
    import ast
    tree = ast.parse(source)
    names = next(ast.literal_eval(node.value) for node in tree.body
                 if isinstance(node, ast.Assign)
                 and any(isinstance(t, ast.Name) and t.id == 'RUNTIME_FILES' for t in node.targets))
    if not isinstance(names, tuple) or len(names) != len(set(names)) or not all(isinstance(n, str) for n in names):
        raise ValueError('bytecode runtime file set is invalid')
    return names


def runtime_contents(root):
    """Read our own declared runtime set without executing supplied Python policy."""
    root = Path(root)
    declaration = root / 'codex_agents/runtime_files.py'
    if declaration.exists():
        names = declared_runtime_files(_source_bytes(declaration))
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


def interpreter_key(identity=None):
    return _digest(json.dumps(_identity() if identity is None else identity,
                              sort_keys=True, separators=(',', ':')).encode())


def folder(root):
    return Path(root) / FOLDER / runtime_digest(root) / interpreter_key()


def install_record_path(root, key=None):
    copy = Path(root).parent.parent
    return copy.parent / '.pins' / (copy.name + '.' + (key or interpreter_key()) + '.install.json')


def _protected_root(root):
    copy = Path(root).parent.parent
    return copy.parent.parent.name == 'agent-orchestration'


def _bound(root, digest, key=None):
    if _protected_root(root):
        _read(install_record_path(root, key).parent, directory=True)
        record = json.loads(_read(install_record_path(root, key), readonly=False))
        if record['runtime_digest'] != digest:
            raise ValueError('bytecode trusted install record source digest differs')
        return record['bytecode_digest']
    return json.loads(_read(Path(root) / 'install-manifest.json', readonly=False)).get('bytecode_digest')


def verify_artifacts(cache, sources, digest, bound, *, recompile=True):
    """Read persisted bytes once, then check the in-memory snapshot."""
    cache = Path(cache)
    _read(cache, directory=True)
    return verify_bytes({name: _read(cache / name) for name in os.listdir(cache)},
                        sources, digest, bound, recompile=recompile)


def _canonical_constant(value):
    # Marshal's reference tags depend on object sharing. CPython 3.14 may reuse
    # constants from earlier compilations. Give each value a deterministic graph
    # without discarding any code field, type or constant bits.
    import types
    import struct
    kind = type(value)
    if kind is types.CodeType:
        return value.replace(
            co_consts=tuple(_canonical_constant(item) for item in value.co_consts),
            co_names=tuple(sys.intern(item) for item in value.co_names),
            co_varnames=tuple(sys.intern(item) for item in value.co_varnames),
            co_freevars=tuple(sys.intern(item) for item in value.co_freevars),
            co_cellvars=tuple(sys.intern(item) for item in value.co_cellvars),
            co_filename=sys.intern(value.co_filename), co_name=sys.intern(value.co_name),
            co_qualname=sys.intern(value.co_qualname))
    if kind is tuple:
        return tuple(_canonical_constant(item) for item in value)
    if kind is frozenset:
        return frozenset(_canonical_constant(item) for item in value)
    if kind is slice:
        return slice(_canonical_constant(value.start), _canonical_constant(value.stop),
                     _canonical_constant(value.step))
    if kind is str:
        return sys.intern(value)
    if kind is bytes:
        return memoryview(value).tobytes()
    if kind is int:
        return int(str(value))
    if kind is float:
        return struct.unpack('d', struct.pack('d', value))[0]
    if kind is complex:
        return complex(value.real, value.imag)
    return value  # None, bool and Ellipsis are immutable singletons.


_COMPILED = {}


RUN_VARIABLE = 'COCOLO_SETUP_COMPILED'
_RUN = {}


def _scratch_base():
    """The wizard's private area (attest.scratch_base) or None. Only a clone carries attest.py, and it is executed
    only when this module lies in the clone layout (S13H-S9c); anywhere else (an installed runtime, a protected
    copy) nothing is executed and no run folder is trusted."""
    here = Path(__file__).resolve()
    if here.parent.parts[-5:] != ('packages', 'codex-agents', 'native-package', '.codex', 'orchestration'):
        return None
    path = here.parents[5] / 'scripts' / 'attest.py'
    try:
        spec = importlib.util.spec_from_file_location('cocolo_attest_scratch', path)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return Path(module.scratch_base())
    except Exception:  # any failure: no trusted base, so no run folder
        return None


def _run_layout(parts):
    """S13H-S9d: the run folder is exactly <base>/agent-orchestration-owner/setup-<12 hex>/compiled."""
    return (len(parts) == 3 and parts[0] == 'agent-orchestration-owner' and parts[2] == 'compiled'
            and re.fullmatch(r'setup-[0-9a-f]{12}', parts[1]) is not None)


def _run_folder():
    """S13H-S9: the setup run's private compile folder as ONE directory descriptor, or None. The folder must lie inside
    the wizard's private scratch base; it is reached from that base component by component with O_NOFOLLOW|O_DIRECTORY
    (no later path lookup can be swapped for a symlink), and must be owned by this user with mode 0700."""
    path = os.environ.get(RUN_VARIABLE)
    if not path or not os.path.isabs(path):
        return None
    if path in _RUN:
        return _RUN[path]
    _RUN[path] = None
    base = _scratch_base()
    if base is None:
        return None
    parts = None
    for candidate in {str(base), os.path.realpath(base)}:
        prefix = os.path.normpath(candidate)
        if os.path.normpath(path).startswith(prefix + os.sep):
            parts = os.path.normpath(path)[len(prefix) + 1:].split(os.sep)
            base = prefix
            break
    if not parts or '' in parts or '..' in parts or not _run_layout(parts):
        return None
    descriptor = None
    try:
        descriptor = os.open(os.path.realpath(base), os.O_RDONLY | os.O_DIRECTORY)
        for part in parts:
            child = os.open(part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=descriptor)
            os.close(descriptor)
            descriptor = child
            info = os.fstat(descriptor)  # every component below the base: this user's own, exactly 0700
            if info.st_uid != os.geteuid() or stat.S_IMODE(info.st_mode) != 0o700:
                raise OSError('untrusted run folder')
    except OSError:
        if descriptor is not None:
            os.close(descriptor)
        return None
    _RUN[path] = descriptor
    return descriptor


def _run_read(folder, name, header):
    try:
        descriptor = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=folder)
    except OSError:
        return None
    try:
        info = os.fstat(descriptor)
        if not stat.S_ISREG(info.st_mode) or info.st_uid != os.geteuid() or stat.S_IMODE(info.st_mode) != 0o400:
            return None
        with os.fdopen(os.dup(descriptor), 'rb') as handle:
            result = handle.read()
    except OSError:
        return None
    finally:
        os.close(descriptor)
    return result if result[:16] == header else None


def _run_write(folder, name, result):
    temporary = '.tmp-' + str(os.getpid()) + '-' + name
    try:
        descriptor = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o400, dir_fd=folder)
        with os.fdopen(descriptor, 'wb') as handle:
            handle.write(result)
        os.replace(temporary, name, src_dir_fd=folder, dst_dir_fd=folder)
    except OSError:
        try:
            os.unlink(temporary, dir_fd=folder)
        except OSError:
            pass


def _compiled_bytes(filename, data):
    """Fresh compile of these exact source bytes, done once per process and, inside one setup run, once for all its
    processes (S13H-S9): the key is the filename, the digest of the bytes and the interpreter identity, so a changed
    source or interpreter never reuses an old result. The run folder is a speed-up only: the setup run ends with
    fresh_problem(), which recompiles everything in a process that never reads it."""
    key = (str(filename), _digest(data), sys.flags.optimize,
           _digest(json.dumps(_identity(), sort_keys=True).encode()))
    result = _COMPILED.get(key)
    if result is None:
        header = importlib.util.MAGIC_NUMBER + b'\x03\x00\x00\x00' + importlib.util.source_hash(data)
        folder = _run_folder()
        name = _digest(repr(key).encode()) + '.pyc'
        if folder is not None:
            result = _run_read(folder, name, header)
        if result is None:
            code = _canonical_constant(compile(data, str(filename), 'exec', dont_inherit=True,
                                               optimize=sys.flags.optimize))
            result = header + marshal.dumps(code)
            if folder is not None:
                _run_write(folder, name, result)
        _COMPILED[key] = result
    return result


def fresh_problem(check):
    """S13H-S9 final pass: run `check()` (verifications with recompile) with no run folder and an empty memo, so every
    compare is against this process's own fresh compile. Returns the first plain problem or None."""
    saved = os.environ.pop(RUN_VARIABLE, None)
    _COMPILED.clear()
    try:
        return check()
    finally:
        _COMPILED.clear()
        if saved is not None:
            os.environ[RUN_VARIABLE] = saved


def verify_bytes(files, sources, digest, bound, *, recompile=True, identity=None):
    """Pure verifier; executable bytes never make a round trip through tmp."""
    raw = files[MANIFEST]
    if bound != _digest(raw):
        raise ValueError('bytecode manifest digest is missing or changed')
    manifest = json.loads(raw)
    expected_identity = _identity() if identity is None else identity
    if manifest['format'] != 2 or manifest['interpreter'] != expected_identity:
        raise ValueError('bytecode interpreter differs from this install')
    if manifest['runtime_digest'] != digest:
        raise ValueError('bytecode folder runtime digest differs from source')
    entries = manifest['entries']
    if set(entries) != set(sources):
        raise ValueError('bytecode source inventory differs from this install')
    expected = {MANIFEST} | {_digest(key.encode()) + '.pyc' for key in entries}
    if set(files) != expected:
        raise ValueError('bytecode folder has missing or foreign files')
    verified = {}
    for key, entry in entries.items():
        source, data = sources[key]
        if _digest(data) != entry['source']:
            raise ValueError('bytecode source digest changed')
        code = files[_digest(key.encode()) + '.pyc']
        if (_digest(code) != entry['bytecode'] or code[:4].hex() != expected_identity['magic']
                or code[4:8] != b'\x03\x00\x00\x00'
                or code[8:16] != importlib.util.source_hash(data)):
            raise ValueError('bytecode digest or source hash changed')
        if recompile and code != _compiled_bytes(source, data):
            raise ValueError('bytecode differs from fresh compilation of verified source: ' + key)
        verified[str(source)] = (entry['source'], code)
    return verified


def copy_inventory(root, *, recompile=False, allow_missing_interpreter=False, bytecode_digest=None, contents=None):
    """Exact allowed cache files, vouched for by install records OUTSIDE the copy.

    Inactive interpreter folders remain immutable. Their complete bytes must still
    match their external records; only the current interpreter is executable.
    """
    root = Path(root)
    contents = runtime_contents(root) if contents is None else contents
    digest = contents_digest(contents)
    parent = root / FOLDER
    if not os.path.lexists(parent):
        # S13H-S9i: no cache at all (a failed proof removed it, or none was built) is a source-only copy (S13H-3);
        # activate() then runs it from source. A present folder, even a symlink, is checked in full below.
        return set()
    _read(parent, directory=True)
    if set(os.listdir(parent)) != {digest}:
        raise ValueError('bytecode container has foreign source folders')
    version = parent / digest
    _read(version, directory=True)
    allowed = set()
    bounds = set()
    keys = os.listdir(version)
    if not allow_missing_interpreter and interpreter_key() not in keys:
        raise ValueError('bytecode interpreter folder is missing')
    binding = json.loads(_source_bytes(root / 'runtime-binding.json'))
    for key in keys:
        cache = version / key
        _read(cache, directory=True)
        _read(install_record_path(root, key).parent, directory=True)
        record = json.loads(_read(install_record_path(root, key), readonly=False))
        if record != dict(binding, bytecode_digest=record.get('bytecode_digest')):
            raise ValueError('bytecode trusted install record differs from source binding')
        bound = record['bytecode_digest']
        files = {name: _read(cache / name) for name in os.listdir(cache)}
        raw = files[MANIFEST]
        if key == interpreter_key() and bytecode_digest is not None and _digest(raw) != bytecode_digest:
            raise ValueError('bytecode differs from the collector launch record')
        manifest = json.loads(raw)
        identity = manifest['interpreter']
        if (key != interpreter_key(identity) or _digest(raw) != bound
                or manifest['format'] != 2 or manifest['runtime_digest'] != digest):
            raise ValueError('bytecode trusted install record or interpreter changed')
        entries = manifest['entries']
        if set(files) != {MANIFEST} | {_digest(name.encode()) + '.pyc' for name in entries}:
            raise ValueError('bytecode folder has missing or foreign files')
        required = {'r:' + name for name in contents if name.endswith('.py')}
        if {name for name in entries if name.startswith('r:')} != required:
            raise ValueError('bytecode source inventory differs from release')
        sources = {}
        for name, entry in entries.items():
            if name.startswith('s:') and key != interpreter_key():
                previous_source = Path(name[2:])
                if (not previous_source.is_absolute() or '..' in previous_source.parts
                        or not name.endswith('.py') or 'site-packages' in previous_source.parts):
                    raise ValueError('foreign inactive standard library bytecode')
            else:
                source = _source(root, name)
                if key == interpreter_key():
                    data = contents[name[2:]] if name.startswith('r:') else _source_bytes(source)
                    sources[name] = (source, data)
            if _digest(files[_digest(name.encode()) + '.pyc']) != entry['bytecode']:
                raise ValueError('bytecode digest changed')
        if key == interpreter_key():
            verify_bytes(files, sources, digest, bound, recompile=recompile)
        bounds.add(bound)
        allowed.update((Path(FOLDER) / digest / key / name).as_posix() for name in files)
    if not keys:
        raise ValueError('bytecode interpreter folders are missing')
    if json.loads(_source_bytes(root / 'install-manifest.json')).get('bytecode_digest') not in bounds:
        raise ValueError('bytecode in-copy manifest differs from trusted install records')
    return allowed


def bind_artifacts(compiled, digest):
    compiled = dict(compiled)
    record = json.loads(compiled[MANIFEST])
    record.update(format=2, runtime_digest=digest)
    compiled[MANIFEST] = json.dumps(record, sort_keys=True, separators=(',', ':')).encode()
    return compiled


def _load(root, *, check_location=True, recompile=False):
    root = Path(root)
    if check_location and _location_problem(root):
        raise ValueError('bytecode location is project-writable or untrusted')
    root = Path(os.path.realpath(root))
    _read(root / FOLDER, directory=True)
    digest = runtime_digest(root)
    _read(root / FOLDER / digest, directory=True)
    cache = root / FOLDER / digest / interpreter_key()
    raw = _read(cache / MANIFEST)
    bound = _bound(root, digest)
    manifest = json.loads(raw)
    sources = {key: (_source(root, key), _source_bytes(_source(root, key)))
               for key in manifest['entries']}
    # Require every shipped Python source, even if an attacker removes its entry.
    required = {'r:' + name for name in runtime_contents(root) if name.endswith('.py')}
    if not required <= set(sources):
        raise ValueError('bytecode source inventory is incomplete')
    return verify_artifacts(cache, sources, digest, bound, recompile=recompile)


def installed_inventory(root):
    """Only the installed version's verified, enumerated artifacts are local state."""
    root = Path(root)
    if not os.path.lexists(root / FOLDER):
        return set()
    _load(root, check_location=False, recompile=True)
    cache = folder(root)
    return {(cache.relative_to(root) / name).as_posix() for name in os.listdir(cache)}


def problem(root, *, check_location=True, recompile=True):
    """Plain verification reason; None means the bound cache is safe to consume."""
    try:
        _load(root, check_location=check_location, recompile=recompile)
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
                if not os.path.lexists(parent / digest):
                    continue  # Nothing to retain: a proof with no folder would only be an unknown file.
                descriptor = os.open(proof, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o400) if not os.path.lexists(proof) else None
                if descriptor is not None:
                    try:
                        os.write(descriptor, b'stopped\n')
                        os.fsync(descriptor)
                    finally:
                        os.close(descriptor)
        for path in sorted(parent.iterdir()):
            if path.name.startswith('.stopped-'):
                if not os.path.lexists(parent / path.name[len('.stopped-'):]):
                    try:
                        path.unlink()  # The folder it vouched for is already gone.
                    except OSError:
                        lines.append('Old CoCoLo bytecode stop proof retained: ' + str(path))
                continue
            if path.name == current:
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
        cache_key = (key, _digest(data), str(filename), interpreter_key())
        pyc = _STDLIB_COMPILED.get(cache_key) if key.startswith('s:') else None
        if pyc is None:
            pyc = _compiled_bytes(filename, data)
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
    diagnostic = Path(filename_root) if filename_root is not None else Path(os.path.realpath(root))
    sources = {'r:' + path.relative_to(root).as_posix():
               (diagnostic / path.relative_to(root), _source_bytes(path))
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
        version = parent / digest
        made_version = not os.path.lexists(version)
        version.mkdir(mode=0o700, exist_ok=True)
        _read(version, directory=True)
        destination = version / interpreter_key()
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
        if 'made_version' in locals() and made_version:
            try:
                version.rmdir()
            except OSError:
                pass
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
    except (OSError, ValueError, RecursionError):  # S9-HM4-4: deep JSON is unreadable, never a crash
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


# S13H-S9e: setup's on-disk record that a project's persisted bytecode is not yet proven. Setup writes it before its
# first persisting command and deletes it only after a passed fresh proof, so an exit Python cannot catch (SIGKILL, a
# crash, a closed terminal) leaves it behind. While it exists every entry of that project runs from source.
UNPROVEN = 'bytecode-unproven.json'
UNPROVEN_FIX = 'run ./setup.sh --update'
_CLONE_PARTS = ('packages', 'codex-agents', 'native-package', '.codex', 'orchestration')


def _account_home():
    import pwd
    return Path(os.path.realpath(pwd.getpwuid(os.getuid()).pw_dir))


def record_home():
    """The account home when HOME is it, else None: with another HOME no protected copy or launch pin can be made
    (codex_home refuses), so nothing such a setup run persists can be activated and no record is needed."""
    home = _account_home()
    configured = os.environ.get('HOME')
    if not configured or not os.path.isabs(configured) or Path(os.path.realpath(configured)) != home:
        return None
    return home


def unproven_marker(project_root, home=None):
    """<account home>/.codex/agent-orchestration/<project digest>/.pins/bytecode-unproven.json: beside the project's
    launch pins, keyed like its protected launch copy (sha256 of the resolved project root, first 12 hex digits)."""
    home = _account_home() if home is None else Path(home)
    key = _digest(str(Path(os.path.realpath(project_root))).encode())[:12]
    return home / '.codex' / 'agent-orchestration' / key / '.pins' / UNPROVEN


def _private_folders(home, parts):
    """Open (creating 0700 when missing) each folder below `home` with O_NOFOLLOW; each must be this user's own and
    no one else's to write. Returns the last descriptor."""
    descriptor = os.open(home, os.O_RDONLY | os.O_DIRECTORY)
    try:
        for part in parts:
            try:
                os.mkdir(part, 0o700, dir_fd=descriptor)
            except FileExistsError:
                pass
            child = os.open(part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=descriptor)
            os.close(descriptor)
            descriptor = child
            info = os.fstat(descriptor)
            if info.st_uid != os.geteuid() or info.st_mode & 0o022:
                raise PermissionError('unsafe folder for the bytecode record: ' + part)
    except BaseException:
        os.close(descriptor)
        raise
    return descriptor


def mark_unproven(project_root, home):
    """Setup only: write the project's record atomically (temporary file, fsync, rename, fsync), mode 0600."""
    marker = unproven_marker(project_root, home)
    folder = _private_folders(Path(home), marker.relative_to(Path(home)).parts[:-1])
    try:
        import secrets
        temporary = '.' + UNPROVEN + '.' + secrets.token_hex(8) + '.tmp'
        descriptor = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600, dir_fd=folder)
        try:
            with os.fdopen(descriptor, 'wb') as handle:
                handle.write(json.dumps({'format': 1, 'project_root': str(Path(os.path.realpath(project_root)))},
                                        sort_keys=True).encode() + b'\n')
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(temporary, UNPROVEN, src_dir_fd=folder, dst_dir_fd=folder)
        except BaseException:
            try:
                os.unlink(temporary, dir_fd=folder)
            except OSError:
                pass
            raise
        os.fsync(folder)
    finally:
        os.close(folder)
    return marker


def unproven_recorded(project_root, home=None):
    return _present(unproven_marker(project_root, home))


def clear_unproven(project_root, home):
    """Setup only, after a PASSED fresh proof of the project: delete its record (already gone is fine)."""
    marker = unproven_marker(project_root, home)
    try:
        folder = os.open(marker.parent, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    except FileNotFoundError:
        return
    try:
        try:
            os.unlink(UNPROVEN, dir_fd=folder)
        except FileNotFoundError:
            return
        os.fsync(folder)
    finally:
        os.close(folder)


def _present(path):
    """Fail closed: anything at the path, or a path that cannot be checked, counts as a record."""
    try:
        os.lstat(path)
    except (FileNotFoundError, NotADirectoryError):
        return False
    except OSError:
        return True
    return True


def _project_argument():
    found = None
    for index, arg in enumerate(sys.argv[1:], 1):
        if arg == '--project-root' and index + 1 < len(sys.argv):
            found = sys.argv[index + 1]
        elif arg.startswith('--project-root='):
            found = arg.partition('=')[2]
    return found


def _unproven_record(root):
    """The record that governs this runtime root: a protected launch copy's own project, or the project this clone's
    entry was started for (--project-root). None for any other root, which the location check refuses anyway."""
    root = Path(os.path.realpath(root))
    if root.parts[-5:] == _CLONE_PARTS:
        project = _project_argument()
        return None if project is None else unproven_marker(project)
    if len(root.parents) > 3 and root.parts[-2:] == ('.codex', 'orchestration') and root.parents[3].name == 'agent-orchestration':
        return root.parents[2] / '.pins' / UNPROVEN
    return None


def activate(root):
    """Entry-point call, never import-time I/O. On any failure use source only."""
    sys.dont_write_bytecode = True
    sys.pycache_prefix = '/dev/null'
    try:
        record = _unproven_record(root)
        if record is not None and _present(record):
            raise ValueError('setup has not proven this bytecode yet; ' + UNPROVEN_FIX + ' <project>')
        verified = _load(root)
        reason = None
    except (OSError, ValueError, KeyError, TypeError, AttributeError, RecursionError, EOFError, StopIteration, SyntaxError) as error:
        verified = {}
        reason = 'bytecode ignored: ' + str(error)
    def get_code(loader, fullname):
        path = loader.get_filename(fullname)
        data = loader.get_data(path)
        cached = verified.get(os.path.realpath(path))
        if cached is not None and _digest(data) == cached[0]:
            return marshal.loads(cached[1][16:])
        return compile(data, path, 'exec', dont_inherit=True, optimize=sys.flags.optimize)
    importlib.machinery.SourceFileLoader.get_code = get_code
    def no_sourceless(loader, fullname):
        raise ImportError('unverified source-less bytecode is disabled')
    importlib.machinery.SourcelessFileLoader.get_code = no_sourceless
    return reason
