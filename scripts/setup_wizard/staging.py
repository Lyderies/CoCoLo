"""Prepare a private pair for a wizard handover. No standalone installer state."""

import contextlib
import hashlib
import os
from pathlib import Path
import stat

_DIRECTORY = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW


def _keep(stack, fd):
    stack.callback(os.close, fd)
    return fd


def _private(fd, mode):
    info = os.fstat(fd)
    if info.st_uid != os.geteuid() or info.st_mode != mode:
        raise ValueError("unsafe staging entry")
    return info


def _directory(stack, parent, name, create):
    if create:
        os.mkdir(name, 0o700, dir_fd=parent)
        os.fsync(parent)
    fd = _keep(stack, os.open(name, _DIRECTORY, dir_fd=parent))
    _private(fd, stat.S_IFDIR | 0o700)
    return fd


def _files(folder, expected, mode, *, create, ledger=None):
    """Reopen every persisted artifact. No links, extra entries or overwrites."""
    for name, data in expected.items():
        if create:
            fd = os.open(name, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, mode, dir_fd=folder)
            with os.fdopen(fd, "wb") as stream:
                stream.write(data)
                stream.flush()
                os.fsync(fd)
            if ledger is not None:
                ledger(name, data)
        fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=folder)
        with os.fdopen(fd, "rb") as stream:
            info = _private(fd, stat.S_IFREG | mode)
            if info.st_nlink != 1 or info.st_size != len(data) or stream.read(len(data) + 1) != data:
                raise ValueError("staged bytecode or source changed")
    if create:
        os.fsync(folder)


def _tree(folder, contents, cache_path, cache, verify, *, create):
    """Visit only known directories and files, keeping each parent open."""
    if not cache_path and cache is not None:
        if contents:
            raise ValueError("unexpected protected source")
        _files(folder, cache, 0o400, create=create)
        verify(folder)
        return
    files, children = {}, {}
    for path, data in contents.items():
        name, sep, rest = path.partition("/")
        if sep:
            children.setdefault(name, {})[rest] = data
        else:
            files[name] = data
    if cache_path:
        children.setdefault(cache_path[0], {})
    _files(folder, files, 0o600, create=create)
    for name, nested in children.items():
        follow = cache_path and name == cache_path[0]
        with contextlib.ExitStack() as stack:
            child = _directory(stack, folder, name, create)
            _tree(child, nested, cache_path[1:] if follow else (), cache if follow else None, verify, create=create)
    if set(os.listdir(folder)) != files.keys() | children.keys():
        raise ValueError("unexpected protected staging inventory")


class Pair:
    """Own the descriptors only during this attempt. A retry must verify all bytes again."""

    def __init__(self, stack, store, root, home, intent, snapshot):
        self.stack = stack
        self.store = store
        self.root = root
        self.home = home
        self.intent = intent
        self.snapshot = snapshot
        self.name = intent["stage"]
        self.publish = None

    def prepare(self, native, target, files, prepared):
        from codex_agents import host_commands as host
        from codex_agents.collector_client import COLLECTOR_RUNTIME_DIGEST, PACKAGE_VERSION
        from codex_agents.runtime_files import runtime_digest

        sources, compiled, runtime, bound = prepared
        bc = native.bytecode_runtime
        key = bc.interpreter_key()
        version = (native.BUNDLE_ROOT / "VERSION").read_text().strip()
        prefix = host.ORCHESTRATION_PREFIX
        content = {name: files[prefix + name].read_bytes() for name in host.RUNTIME_FILES}
        if (target.path != self.root or runtime != self.intent["runtime"] or runtime != runtime_digest(content)
                or runtime != COLLECTOR_RUNTIME_DIGEST or version != PACKAGE_VERSION or key != self.intent["interpreter"]):
            raise ValueError("different bytecode candidate")
        copy = host._copy_root(self.root, runtime, None)
        if copy.parent != self.home / ".codex/agent-orchestration" / self.intent["project"][:12]:
            raise ValueError("different protected project")
        # Preserve the native installer's lock even after its target handle closes.
        project = _keep(self.stack, os.dup(target.descriptor))
        target = native.TargetRoot(self.root, project)
        parent = _keep(self.stack, os.open(".codex", _DIRECTORY, dir_fd=project))
        container = host.open_private_directories(self.home / ".codex", (host.RUNTIME_CONTAINER, copy.parent.name),
                                                  create=False)
        if container is None:
            raise ValueError("missing protected project")
        _keep(self.stack, container)
        runtime_root = copy / prefix
        protected = {"r:" + name: (runtime_root / name, data) for name, data in content.items() if name.endswith(".py")}
        protected.update(bc.standard_library_sources())
        cache = bc.bind_artifacts(bc.artifacts(protected), runtime)
        binding = hashlib.sha256(cache[bc.MANIFEST]).hexdigest()
        expected = {prefix + name: data for name, data in content.items()}
        expected[host.MANIFEST_RELATIVE] = host._copy_manifest(version, content, binding)
        clone = native.REPOSITORY_ROOT.parents[1].resolve()
        expected[host.BINDING_RELATIVE] = host._binding_bytes(self.root, runtime, version, clone)
        path = (*Path(prefix).parts, bc.FOLDER, runtime, key)
        create = self.intent["before"]["project_stage"][-1] is None
        relative = ".codex/" + self.name

        def wrote(name, data):
            native._LEDGER.wrote(relative + "/" + name, None, data, mode=0o400)

        def verify_cache(fd):
            native._verify_bytecode_fd(fd, protected, runtime, binding)

        def compare():
            native._verify_bytecode_fd(local, sources, runtime, bound)
            _tree(remote, expected, path, cache, verify_cache, create=False)

        def check_parents():
            for descriptor, entry in ((project, self.root), (parent, self.root / ".codex"),
                                      (container, copy.parent), (self.store, self.home / ".codex/cocolo-setup"
                                                                / self.intent["project"])):
                if not os.path.samestat(os.fstat(descriptor), entry.lstat()):
                    raise ValueError("different bytecode parent")
            host._check_detached_record(container, copy)
            if any(native._staged_bytecode(target, runtime, refuse_overlap=True)):
                raise ValueError("unfinished native bytecode preparation")

        def check_stages():
            check_parents()
            for fd, directory in ((local, parent), (remote, self.store)):
                if not os.path.samestat(os.fstat(fd), os.stat(self.name, dir_fd=directory, follow_symlinks=False)):
                    raise ValueError("replaced staging directory")

        with host._project_locked(container):
            check_parents()
            if self.snapshot() != self.intent["before"]:
                raise ValueError("changed before staging")
            local = _directory(self.stack, parent, self.name, create)
            remote = _directory(self.stack, self.store, self.name, create)
            if create:
                info = os.fstat(local)
                native._LEDGER.created.append(dict(path=relative, device=info.st_dev, inode=info.st_ino))
                _files(local, compiled, 0o400, create=True, ledger=wrote)
                _tree(remote, expected, path, cache, verify_cache, create=True)
                native._verify_bytecode_fd(local, sources, runtime, bound)
            else:
                compare()
            check_stages()
            after = self.snapshot()
            for name, before in self.intent["before"].items():
                if not (create and name in ("project_stage", "protected_stage")) and before != after[name]:
                    raise ValueError("changed during staging")
            self.after = after

        def publish():
            with host._project_locked(container):
                check_parents()
                compare()
                if self.snapshot() != after:
                    raise ValueError("changed before publication")
                check_stages()
                outer = (native.MANIFEST_PATH.parent / bc.FOLDER).as_posix()
                os.close(native._cache_directory(target, outer))
                destination = _keep(self.stack, native._cache_directory(target, outer + "/" + runtime))
                if key in os.listdir(destination) or runtime in os.listdir(container):
                    raise ValueError("unexpected published candidate")
                os.rename(self.name, key, src_dir_fd=parent, dst_dir_fd=destination)
                os.fsync(destination)
                os.fsync(parent)
                os.rename(self.name, runtime, src_dir_fd=self.store, dst_dir_fd=container)
                os.fsync(container)
                os.fsync(self.store)
                host._record_bytecode_install(container, copy, binding)
                pins = _keep(self.stack, host._pins_directory(container, create=True))
                host._write_new_file(pins, runtime + ".lifetime", b"")
                os.fsync(pins)
                native._verify_bytecode_fd(local, sources, runtime, bound)
                if host.runtime_copy_problem(copy, self.root, _candidate=(version, content)) is not None:
                    raise ValueError("published bytecode could not be verified")
            self.stack.close()

        def finish():
            try:
                publish()
            except (host.HostCommandError, host.HostPathError, native.InstallError, KeyError, TypeError, EOFError) as exc:
                raise ValueError("bytecode publication failed") from exc
        self.publish = finish
