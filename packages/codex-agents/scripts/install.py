#!/usr/bin/env python3
# ruff: noqa: E402 -- source-only bootstrap/import-path setup precedes application imports.
"""Install, verify, update, or remove the native Codex package."""

from __future__ import annotations

# S13H-2: entry-only activation; importing an owner tool performs no cache I/O.
if __name__ == '__main__':
    import os as _bc_os
    import sys as _bc_sys
    _bc_sys.dont_write_bytecode = True
    _bc_sys.pycache_prefix = '/dev/null'
    if _bc_sys.argv[1:2] == ['verify-bytecode']:  # S13H-S9: the final proof never sees the setup run folder
        _bc_os.environ.pop('COCOLO_SETUP_COMPILED', None)
    _bc_root = _bc_os.path.realpath(_bc_os.path.join(_bc_os.path.dirname(_bc_os.path.dirname(__file__)), 'native-package/.codex/orchestration'))
    _bc_file = _bc_os.path.join(_bc_root, 'bytecode_runtime.py')
    _bc_namespace = {'__name__': '_cocolo_bytecode', '__file__': _bc_file}
    with open(_bc_file, 'rb') as _bc_handle:
        exec(compile(_bc_handle.read(), _bc_file, 'exec'), _bc_namespace)
    if _bc_sys.argv[1:2] != ['verify-bytecode']:  # S13H-S9: the final proof runs from source, never from cached bytes
        _bc_namespace['activate'](_bc_namespace['Path'](_bc_root))


import argparse
import errno
import fcntl
import hashlib
import importlib.util
import json
import os
import re
import secrets
import stat
import subprocess
import sys
from pathlib import Path
from string import hexdigits


REPOSITORY_ROOT = Path(__file__).resolve().parent.parent
BUNDLE_ROOT = REPOSITORY_ROOT / "native-package"
MANIFEST_PATH = Path(".codex/orchestration/install-manifest.json")
PENDING_PATH = Path(".codex/orchestration/install-pending.json")
PROJECT_AGENT_ROUTING_PATH = Path(
    ".codex/orchestration/project-agent-routing.json"
)
OPERATIONAL_CHECKS_PATH = Path(".codex/orchestration/operational-checks.json")
ORCHESTRATION_ROOT = BUNDLE_ROOT / ".codex" / "orchestration"
_PACKAGE_SPEC = importlib.util.spec_from_file_location(
    "cocolo_package_files", Path(__file__).resolve().with_name("package_files.py"))
package_files = importlib.util.module_from_spec(_PACKAGE_SPEC)
_PACKAGE_SPEC.loader.exec_module(package_files)
sys.path.insert(0, str(ORCHESTRATION_ROOT))

import bytecode_runtime
from codex_agents import hook_config  # noqa: E402 - source-tree bootstrap above
from codex_agents.git_plumbing import git_executable, repository_layout_problem, run_git
from codex_agents.host_commands import (  # noqa: E402
    HostCommandError,
    interpreter_path,
    project_extra_files,
    installed_bytecode_files,
)
from codex_agents.learning_engine import (  # noqa: E402
    validate_operational_check_configuration_input,
)
from codex_agents.routing import validate_project_agent_mapping  # noqa: E402
from codex_agents.validation import validate_package  # noqa: E402


class InstallError(RuntimeError):
    """Raised when an install action would overwrite or remove unknown content."""


INSTALL_REFUSAL_CODES = frozenset({'codex_install_pending'})


class PendingInstallError(InstallError):
    code = 'codex_install_pending'

    def __init__(self, pending, reason):
        version = pending.get('version') if isinstance(pending, dict) else None
        version = ('v' + version if isinstance(version, str)
                   and re.fullmatch(r'\d{1,5}\.\d{1,5}\.\d{1,5}', version) else 'an unknown version')
        python = pending.get('python') if isinstance(pending, dict) else None
        original = (f' with the original Python at {python} first on PATH'
                    if isinstance(python, str) and python.startswith('/') and len(python) < 4096
                    and not any(ord(c) < 32 or ord(c) >= 127 for c in python) else ' with the original Python first on PATH')
        reason = re.sub(r'[\x00-\x1f\x7f-\x9f]', '', reason)[:200]
        super().__init__(f'An update to {version} did not finish. Rerun ./setup.sh --update from {version}{original}. '
                         'If that download or Python is no longer available, follow "Interrupted package update" in '
                         f'docs/troubleshooting.md to recover using this download. (invalid pending install: {reason})')


class _WriterUnavailable(InstallError):
    """No permission to mutate this target, including proof failure cleanup."""


def _publication_receipt(folder, name, limit=256):
    fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=folder)
    with os.fdopen(fd, "rb") as stream:
        info = os.fstat(fd)
        if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.geteuid()
                or info.st_mode & 0o077 or info.st_nlink != 1 or info.st_size > limit):
            raise ValueError("unsafe handover record")
        data = stream.read(limit + 1)
        if len(data) != info.st_size:
            raise ValueError("truncated handover record")
        return data


def _active_handover(folder, project):
    """An entered private pair needs completion even if both side files were lost."""
    active = _publication_receipt(folder, "active", 97)
    if not re.fullmatch(rb"[a-f0-9]{32}:[a-f0-9]{64}", active):
        raise ValueError("invalid handover pointer")
    run, digest = active.decode("ascii").split(":")
    data = _publication_receipt(folder, run + ".json", 16384)
    if hashlib.sha256(data).hexdigest() != digest:
        raise ValueError("changed handover record")
    record = json.loads(data)
    if (not isinstance(record, dict) or record.get("format") != 1 or record.get("project") != project
            or record.get("run") != run or record.get("phase") not in {"preparing", "prepared", "entered", "fenced"}):
        raise ValueError("unrelated handover record")
    if record["phase"] == "entered" and "stage" in record:
        return run
    return None


class _PublicationUnconfirmed(Exception):
    """A `.promoting` marker was found whose publication was never confirmed (no matching `.published` marker)."""


def _check_wizard_publication(root):
    """Under the project write lock, refuse a partial handover even after process exit."""
    flags = os.O_DIRECTORY | os.O_RDONLY | os.O_NOFOLLOW
    project = hashlib.sha256(str(root).encode()).hexdigest()
    try:
        # Use the same account home as the wizard, even with a changed HOME.
        folder = os.open(bytecode_runtime._account_home(), flags)
        try:
            for part in (".codex", "cocolo-setup", project):
                try:
                    child = os.open(part, flags, dir_fd=folder)
                except FileNotFoundError:
                    return
                os.close(folder)
                folder = child
                info = os.fstat(folder)
                if info.st_uid != os.geteuid() or info.st_mode & (0o022 if part == ".codex" else 0o077):
                    raise ValueError("unsafe wizard folder")
            names = os.listdir(folder)
            runs = {n.split(".")[0] for n in names if n.endswith((".promoting", ".published"))}
            if names:
                active = _active_handover(folder, project)
                if active is not None:
                    runs.add(active)
            for run in runs:
                if not re.fullmatch("[a-f0-9]{32}", run):
                    raise ValueError("invalid handover run")
                start = _publication_receipt(folder, run + ".promoting")
                decision = _publication_receipt(folder, run + ".json", 16384)
                expected = project + ":" + run + ":" + hashlib.sha256(decision).hexdigest()
                # Only from here is it known that a publication began (its `.promoting` marker was read).
                if start != expected.encode():
                    raise _PublicationUnconfirmed
                try:
                    complete = _publication_receipt(folder, run + ".published")
                except FileNotFoundError:
                    raise _PublicationUnconfirmed from None
                if complete != hashlib.sha256(start).hexdigest().encode():
                    raise _PublicationUnconfirmed
        finally:
            os.close(folder)
    except _PublicationUnconfirmed:
        raise _WriterUnavailable("An earlier handover could not be confirmed: an earlier update was interrupted during "
                                 "publication, so CoCoLo stops to protect the project. Keep the installation files "
                                 "unchanged and contact support, or follow \"An interrupted update publication\" in "
                                 "docs/troubleshooting.md. Automatic recovery arrives in 0.5.0.") from None
    except (OSError, ValueError, TypeError, RecursionError):
        raise _WriterUnavailable("An earlier handover could not be checked: its records could not be read safely, so "
                                 "CoCoLo stops to protect the project. Keep the installation files unchanged and "
                                 "contact support, or follow \"An interrupted update publication\" in "
                                 "docs/troubleshooting.md. Automatic recovery arrives in 0.5.0.") from None


class TargetRoot:
    """One validated target directory pinned by an open no-follow descriptor."""

    def __init__(self, path: Path, descriptor: int) -> None:
        self.path = path
        self.descriptor = descriptor

    def claim_write(self, writer: int | None = None) -> None:
        """Serialize this installer operation on the already opened project.

        Closing the target releases the lock. This does not establish ownership
        of a previous writer's files or cover the later service handover.
        """
        try:
            # Even an inherited descriptor must lock the actual project.
            fd = self.descriptor if writer is None else writer
            if not os.path.samestat(os.fstat(fd), os.fstat(self.descriptor)):
                raise _WriterUnavailable("The installation lock belongs to another project.")
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise _WriterUnavailable("An installation is in progress for this project. Retry when it finishes.") from None
        except OSError as exc:
            raise _WriterUnavailable("Cannot lock the project for installation. Retry setup.") from exc

    def claim_package_write(self, writer: int | None = None) -> None:
        self.claim_write(writer)
        _check_wizard_publication(self.path)

    def close(self) -> None:
        os.close(self.descriptor)


Target = Path | TargetRoot


class _Ledger:
    """Every write this run made, as the installer itself made it: per path, the sha256 before its first write and
    after its last one; the folders it created (with their identity) and removed. The umbrella installer builds
    its undo journal from this report (printed with every reply), never from reading files back."""

    def __init__(self) -> None:
        self.files: dict[str, list[str | None]] = {}
        self.modes: dict[str, int | None] = {}
        self.before_modes: dict[str, int | None] = {}
        self.created: list[dict] = []
        self.removed: list[str] = []

    def wrote(self, relative: str, before: bytes | None, after: bytes | None, mode: int | None = None,
              before_mode: int | None = None) -> None:
        digests = [None if content is None else hashlib.sha256(content).hexdigest() for content in (before, after)]
        if relative in self.files:
            self.files[relative][1] = digests[1]
        else:
            self.files[relative] = digests
            self.before_modes[relative] = before_mode
        self.modes[relative] = mode

    def report(self) -> dict:
        return {"writes": [{"path": path, "before": before, "after": after, "mode": self.modes[path]}
                           for path, (before, after) in sorted(self.files.items())
                           if before != after or self.before_modes[path] != self.modes[path]],
                "folders_created": list(self.created), "folders_removed": list(self.removed)}


_LEDGER = _Ledger()


def _new_ledger() -> None:
    global _LEDGER
    _LEDGER = _Ledger()


# The only path under .claude this package owns: the Claude orchestration skill.
# Everything else under .claude belongs to the Claude package or the project.
CLAUDE_SKILL_PREFIX = (".claude", "skills", "agent-orchestration")


def _safe_relative(
    raw: str, *, allow_manifest: bool = False, allow_directory: bool = False
) -> Path:
    path = Path(raw)
    if not raw or path.is_absolute() or any(part in {"", ".", ".."} for part in path.parts):
        raise InstallError(f"unsafe manifest path: {raw!r}")
    claude_skill = (
        len(path.parts) > len(CLAUDE_SKILL_PREFIX)
        and path.parts[: len(CLAUDE_SKILL_PREFIX)] == CLAUDE_SKILL_PREFIX
    )
    # Removing emptied directories may also walk the prefix's own ancestors.
    claude_ancestor = allow_directory and path.parts == CLAUDE_SKILL_PREFIX[: len(path.parts)]
    if (
        path.parts[0] not in {".agents", ".codex"}
        and raw != "VERSION"
        and not claude_skill
        and not claude_ancestor
    ):
        raise InstallError(f"unsupported package path: {raw!r}")
    if path in {MANIFEST_PATH, PENDING_PATH} and not allow_manifest:
        raise InstallError(f"unsupported package path: {raw!r}")
    return path


def _open_parent_fd(
    target: Target,
    relative: str,
    *,
    create: bool = False,
    allow_manifest: bool = False,
    allow_directory: bool = False,
) -> tuple[int, str]:
    path = _safe_relative(
        relative, allow_manifest=allow_manifest, allow_directory=allow_directory
    )
    descriptor = (
        os.dup(target.descriptor)
        if isinstance(target, TargetRoot)
        else os.open(target, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    )
    try:
        for index, part in enumerate(path.parent.parts):
            made = False
            if create:
                try:
                    os.mkdir(part, mode=0o755, dir_fd=descriptor)
                    made = True
                except FileExistsError:
                    pass
            if made:
                os.fsync(descriptor)
            try:
                next_descriptor = os.open(
                    part,
                    os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW,
                    dir_fd=descriptor,
                )
            except FileNotFoundError:
                raise
            except OSError as exc:
                raise InstallError(
                    f"refusing symlinked install path or non-directory component: {relative}"
                ) from exc
            os.close(descriptor)
            descriptor = next_descriptor
            if made:
                info = os.fstat(descriptor)
                _LEDGER.created.append({"path": "/".join(path.parent.parts[: index + 1]),
                                        "device": info.st_dev, "inode": info.st_ino})
        return descriptor, path.name
    except BaseException:
        os.close(descriptor)
        raise


def _read_from_parent(parent_fd: int, name: str, relative: str, *, with_mode: bool = False):
    try:
        descriptor = os.open(name, os.O_RDONLY | os.O_NOFOLLOW, dir_fd=parent_fd)
    except FileNotFoundError:
        return None
    except OSError as exc:
        raise InstallError(f"refusing symlinked install path: {relative}") from exc
    try:
        info = os.fstat(descriptor)
        if not stat.S_ISREG(info.st_mode):
            raise InstallError(f"managed path is not a regular file: {relative}")
        with os.fdopen(descriptor, "rb") as handle:
            content = handle.read()
            return (content, stat.S_IMODE(info.st_mode)) if with_mode else content
    except BaseException:
        try:
            os.close(descriptor)
        except OSError:
            pass
        raise


def _read_managed_bytes(
    target: Target, relative: str, *, allow_manifest: bool = False
) -> bytes | None:
    try:
        parent_fd, name = _open_parent_fd(
            target, relative, allow_manifest=allow_manifest
        )
    except FileNotFoundError:
        return None
    try:
        return _read_from_parent(parent_fd, name, relative)
    finally:
        os.close(parent_fd)


def _managed_digest(
    target: Target, relative: str, *, allow_manifest: bool = False
) -> str | None:
    content = _read_managed_bytes(target, relative, allow_manifest=allow_manifest)
    return None if content is None else hashlib.sha256(content).hexdigest()


def _atomic_write_managed(
    target: Target,
    relative: str,
    content: bytes,
    *,
    mode: int,
    allow_manifest: bool = False,
) -> None:
    parent_fd, name = _open_parent_fd(
        target,
        relative,
        create=True,
        allow_manifest=allow_manifest,
    )
    temporary_name = f".{name}.{secrets.token_hex(8)}.tmp"
    try:
        before, before_mode = _read_from_parent(parent_fd, name, relative, with_mode=True) or (None, None)
        descriptor = os.open(
            temporary_name,
            os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW,
            mode,
            dir_fd=parent_fd,
        )
        try:
            with os.fdopen(descriptor, "wb") as handle:
                handle.write(content)
                handle.flush()
                os.fsync(handle.fileno())
                written_mode = stat.S_IMODE(os.fstat(handle.fileno()).st_mode)
        except BaseException:
            try:
                os.unlink(temporary_name, dir_fd=parent_fd)
            except FileNotFoundError:
                pass
            raise
        os.replace(
            temporary_name,
            name,
            src_dir_fd=parent_fd,
            dst_dir_fd=parent_fd,
        )
        _LEDGER.wrote(relative, before, content, written_mode, before_mode)
        os.fsync(parent_fd)
    finally:
        try:
            os.unlink(temporary_name, dir_fd=parent_fd)
        except FileNotFoundError:
            pass
        os.close(parent_fd)


def _unlink_managed(
    target: Target,
    relative: str,
    *,
    expected_digest: str | None = None,
    allow_manifest: bool = False,
) -> bool:
    try:
        parent_fd, name = _open_parent_fd(
            target, relative, allow_manifest=allow_manifest
        )
    except FileNotFoundError:
        return False
    try:
        content = _read_from_parent(parent_fd, name, relative)
        if content is None:
            return False
        if expected_digest is not None:
            current = hashlib.sha256(content).hexdigest()
            if current != expected_digest:
                raise InstallError(f"managed file changed before removal: {relative}")
        try:
            os.unlink(name, dir_fd=parent_fd)
        except FileNotFoundError:
            return False
        except IsADirectoryError as exc:
            raise InstallError(f"managed path is not a regular file: {relative}") from exc
        _LEDGER.wrote(relative, content, None)
        os.fsync(parent_fd)
        return True
    finally:
        os.close(parent_fd)


def _rmdir_managed(target: Target, relative: str) -> None:
    try:
        parent_fd, name = _open_parent_fd(target, relative, allow_directory=True)
    except (FileNotFoundError, InstallError):
        return
    try:
        try:
            os.rmdir(name, dir_fd=parent_fd)
            _LEDGER.removed.append(relative)
            os.fsync(parent_fd)
        except OSError as exc:
            if exc.errno not in {errno.ENOENT, errno.ENOTEMPTY, errno.ENOTDIR}:
                raise
    finally:
        os.close(parent_fd)


def _digest(path: Path) -> str:
    hasher = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(65536), b""):
            hasher.update(chunk)
    return hasher.hexdigest()


def _bundle_files() -> dict[str, Path]:
    try:
        return package_files.bundle_files(BUNDLE_ROOT)
    except package_files.BundleError as exc:
        raise InstallError(str(exc)) from exc


def _load_manifest(target: Target) -> dict | None:
    raw = _read_managed_bytes(
        target, MANIFEST_PATH.as_posix(), allow_manifest=True
    )
    if raw is None:
        return None
    try:
        manifest = json.loads(raw)
    except (UnicodeDecodeError, json.JSONDecodeError, RecursionError) as exc:
        raise InstallError(f"invalid install manifest: {exc}") from exc
    if (
        not isinstance(manifest, dict)
        or manifest.get("format") != 1
        or not isinstance(manifest.get("version"), str)
        or not isinstance(manifest.get("files"), dict)
    ):
        raise InstallError("install manifest is missing its file map")
    for relative, digest in manifest["files"].items():
        if not isinstance(relative, str):
            raise InstallError("install manifest paths must be strings")
        _safe_relative(relative)
        if (
            not isinstance(digest, str)
            or len(digest) != 64
            or any(character not in hexdigits for character in digest)
        ):
            raise InstallError(f"invalid manifest digest: {relative}")
    return manifest


def _load_pending(target: Target, files: dict[str, Path]) -> dict | None:
    """Durable publication intent, bound to this bundle, never a blanket overwrite permit."""
    raw = _read_managed_bytes(target, PENDING_PATH.as_posix(), allow_manifest=True)
    if raw is None:
        return None
    pending = None
    try:
        pending = json.loads(raw)
        if (not isinstance(pending, dict) or pending.get('format') != 1
                or pending.get('version') != (BUNDLE_ROOT / 'VERSION').read_text().strip()
                or not isinstance(pending.get('files'), dict)):
            raise ValueError('wrong version or file map')
        desired = pending['files']
        for relative, digest in desired.items():
            if not isinstance(relative, str):
                raise ValueError('invalid path')
            _safe_relative(relative, allow_manifest=True)
            if relative == PENDING_PATH.as_posix():
                raise ValueError('marker cannot own itself')
            if digest is not None and (not isinstance(digest, str) or len(digest) != 64
                                       or any(c not in hexdigits for c in digest)):
                raise ValueError('invalid digest')
        for relative, source in files.items():
            if desired.get(relative) != _digest(source):
                raise ValueError('bundle differs from unfinished install')
        local = _render_local(target)
        interpreter = str(hook_interpreter(target))
        if pending.get('python', interpreter) != interpreter:
            raise ValueError('Python differs from unfinished install')
        for relative, content in local.items():
            if desired.get(relative) != hashlib.sha256(content).hexdigest():
                raise ValueError('local hooks differ from unfinished install')
        _, _, candidate_digest, bound = _prepare_bytecode(target, files)
        manifest_bytes = _manifest_bytes(files, bound)
        if desired.get(MANIFEST_PATH.as_posix()) != hashlib.sha256(manifest_bytes).hexdigest():
            raise ValueError('completion manifest differs from unfinished install')
        cache = pending.get('obsolete_bytecode', {})
        if not isinstance(cache, dict):
            raise ValueError('invalid obsolete bytecode map')
        for relative, digest in cache.items():
            match = re.fullmatch(r'\.codex/orchestration/\.cocolo-bytecode/([0-9a-f]{64})/[0-9a-f]{64}/'
                                 r'(?:[0-9a-f]{64}\.pyc|manifest\.json)', relative)
            # This namespace is disposable installed bytecode, never source or
            # project configuration. A marker cannot authorize candidate caches:
            # those always require independent compilation and verification.
            if (match is None or match[1] == candidate_digest or not isinstance(digest, str)
                    or re.fullmatch('[0-9a-f]{64}', digest) is None):
                raise ValueError('unexpected obsolete bytecode path')
            current = _managed_digest(target, relative)
            if current is not None and current != digest:
                raise ValueError('modified obsolete bytecode')
        extra = set(desired) - set(files) - set(local) - {
            MANIFEST_PATH.as_posix(), PROJECT_AGENT_ROUTING_PATH.as_posix(), OPERATIONAL_CHECKS_PATH.as_posix()}
        if any(desired[relative] is not None for relative in extra):
            raise ValueError('unexpected install path')
        obsolete = {relative for relative, digest in desired.items() if digest is None}
        if obsolete:
            previous = _load_manifest(target) or {}
            if _read_managed_bytes(target, MANIFEST_PATH.as_posix(), allow_manifest=True) == manifest_bytes:
                # Publication replaced the old manifest. Only the owner's committed
                # predecessor can authorize its obsolete paths after that point.
                root = target.path if isinstance(target, TargetRoot) else target
                executable = git_executable([root])
                if executable is None or repository_layout_problem(executable, root):
                    raise ValueError('cannot read the committed predecessor manifest')
                result = run_git(executable, root, 'cat-file', 'blob', 'HEAD:' + MANIFEST_PATH.as_posix(),
                                 timeout=10, max_output_bytes=1_048_576)
                if result.returncode:
                    raise ValueError('cannot read the committed predecessor manifest')
                previous = json.loads(result.stdout)
            if (not isinstance(previous, dict) or not isinstance(previous.get('files'), dict)
                    or not obsolete <= (set(previous['files']) - set(files) - set(local) - {
                        PROJECT_AGENT_ROUTING_PATH.as_posix(), OPERATIONAL_CHECKS_PATH.as_posix()})):
                raise ValueError('deletion is not an obsolete installed path')
    except (ValueError, TypeError, RecursionError, InstallError) as exc:
        raise PendingInstallError(pending, str(exc)) from None
    except (OSError, subprocess.SubprocessError):
        raise PendingInstallError(pending, 'cannot verify the committed predecessor manifest') from None
    return pending


def pending_install_paths(target_path: Path) -> set[str]:
    """Only unfinished install paths already at their intended digest (or intended deletion)."""
    target = _target_root(target_path)
    try:
        pending = _load_pending(target, _bundle_files())
        if pending is None:
            return set()
        return {PENDING_PATH.as_posix(), *(relative for relative, digest in pending['files'].items()
                if relative not in {PROJECT_AGENT_ROUTING_PATH.as_posix(), OPERATIONAL_CHECKS_PATH.as_posix()}
                if _managed_digest(target, relative, allow_manifest=True) == digest)}
    finally:
        target.close()


def _target_root(path: Path) -> TargetRoot:
    target = path.resolve()
    try:
        descriptor = os.open(
            target,
            os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW,
        )
    except OSError as exc:
        raise InstallError(f"target is not a stable directory: {target}") from exc
    try:
        try:
            git_descriptor = os.open(".git", os.O_RDONLY | os.O_NOFOLLOW, dir_fd=descriptor)
        except OSError as exc:
            raise InstallError(f"target is not a Git working tree: {target}") from exc
        try:
            git_mode = os.fstat(git_descriptor).st_mode
            if not (stat.S_ISDIR(git_mode) or stat.S_ISREG(git_mode)):
                raise InstallError(f"target has unsupported .git entry: {target}")
        finally:
            os.close(git_descriptor)
        return TargetRoot(target, descriptor)
    except BaseException:
        os.close(descriptor)
        raise


def hook_interpreter(target: TargetRoot) -> Path:
    """The interpreter the rendered hooks name: the vetted one this installer runs under.

    ./setup.sh and scripts/install.py start this installer with the Python setup.sh
    selected (attest.trusted_python), so the hooks run that same interpreter.
    """

    try:
        interpreter = Path(interpreter_path(project_root=target.path))
    except HostCommandError as exc:
        raise InstallError(f"cannot install the learning hooks: {exc}") from None
    problem = hook_config.interpreter_problem(interpreter, target.path)
    if problem is not None:
        raise InstallError(
            f"cannot install the learning hooks: this Python cannot be named in them ({problem}); "
            "run setup with a Python from a trusted installation folder"
        )
    return interpreter


def _render_local(target: TargetRoot) -> dict[str, bytes]:
    """This checkout's rendered hooks and the local record that names their interpreter."""

    interpreter = hook_interpreter(target)
    try:
        hooks = hook_config.render_hooks(interpreter, target.path)
    except hook_config.HookConfigError as exc:
        raise InstallError(f"cannot install the learning hooks: {exc}; move the project") from None
    return {
        hook_config.HOOKS_RELATIVE: hooks,
        hook_config.LOCAL_MANIFEST_RELATIVE: hook_config.render_local_manifest(interpreter, hooks),
    }


def _load_local_manifest(target: Target) -> dict[str, str] | None:
    """The digests the local install record owns, or None when there is none."""

    raw = _read_managed_bytes(target, hook_config.LOCAL_MANIFEST_RELATIVE)
    if raw is None:
        return None
    try:
        _interpreter, files = hook_config.parse_local_manifest(raw)
    except hook_config.HookConfigError as exc:
        raise InstallError(f"{exc}: {hook_config.LOCAL_MANIFEST_RELATIVE}") from None
    return {**files, hook_config.LOCAL_MANIFEST_RELATIVE: hashlib.sha256(raw).hexdigest()}


def _local_conflicts(target: Target, manifest: dict | None, pending: dict | None = None) -> list[str]:
    """Conflicts at the checkout-local paths: only files the installer wrote are replaced.

    A hooks file is the installer's when the local record (or, for a 0.8.x install that
    committed the static file, the install manifest) holds its current digest.
    """

    owned = _load_local_manifest(target) or {}
    committed = {} if manifest is None else manifest["files"]
    conflicts = []
    for relative in hook_config.LOCAL_FILES:
        current = _managed_digest(target, relative)
        if pending is not None and current == pending['files'].get(relative):
            continue
        if current is None or relative in committed:
            continue  # a file the install manifest owns is checked as an obsolete file
        if relative not in owned:
            conflicts.append(f"existing unmanaged file: {relative}")
        elif current != owned[relative]:
            conflicts.append(f"modified installed file: {relative}")
    return conflicts


ORCHESTRATION_PREFIX = ".codex/orchestration/"


def orchestration_extras(target: TargetRoot, manifest: dict | None, candidate_files=None) -> list[str]:
    """Entries in the project's `.codex/orchestration` that no install puts there.

    Allowed: this package's runtime and data files, the project's own files, and files
    the existing install manifest owns (an update removes the obsolete ones). Anything
    else (a planted `socket.py`, bytecode, a package) would be imported by code that
    runs outside the sandbox, so the installer refuses before it writes anything.
    """

    owned = {
        relative.removeprefix(ORCHESTRATION_PREFIX)
        for relative in (manifest or {}).get("files", {})
        if relative.startswith(ORCHESTRATION_PREFIX)
    }
    if candidate_files is not None:
        pending = _load_pending(target, candidate_files)
        owned.update(relative.removeprefix(ORCHESTRATION_PREFIX)
                     for relative in (pending or {}).get('obsolete_bytecode', {}))
        sources, compiled, digest, bound = _prepare_bytecode(target, candidate_files)
        staged, directories = _staged_bytecode(target, digest, refuse_overlap=True)
        owned.update(relative.removeprefix(ORCHESTRATION_PREFIX) for relative in staged)
        # The interruption may precede the staging folder's first file.
        owned.update(relative.removeprefix(ORCHESTRATION_PREFIX) + '/' + bytecode_runtime.MANIFEST
                     for relative in directories)
        cache = MANIFEST_PATH.parent / bytecode_runtime.FOLDER / digest / bytecode_runtime.interpreter_key()
        if os.path.lexists(target.path / cache):
            parent, name = _open_parent_fd(target, cache.as_posix())
            try:
                descriptor = os.open(name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=parent)
                try:
                    _verify_bytecode_fd(descriptor, sources, digest, bound)
                except (OSError, ValueError, KeyError, TypeError, EOFError) as error:
                    raise InstallError('bytecode verification failed: ' + str(error)) from None
                finally:
                    os.close(descriptor)
            finally:
                os.close(parent)
            owned.update((cache.relative_to(MANIFEST_PATH.parent) / name).as_posix() for name in compiled)
    return project_extra_files(target.path, owned)


def extras_message(target: TargetRoot, extras: list[str]) -> str:
    shown = [re.sub(r"[\x00-\x1f\x7f-\x9f]", "", name)[:120] for name in extras[:5]]
    more = " and more" if len(extras) > 5 else ""
    return (
        f"{target.path}/.codex/orchestration holds files the orchestrator does not install: "
        f"{', '.join(shown)}{more}; remove them and run ./setup.sh again"
    )


def _plan_install(target: Target, update: bool) -> tuple[dict[str, Path], dict | None]:
    files = _bundle_files()
    manifest = _load_manifest(target)
    pending = _load_pending(target, files)
    if update and manifest is None:
        raise InstallError("cannot update: package is not installed")
    if not update and manifest is not None:
        raise InstallError("package is already installed; use update")
    old_files = {} if manifest is None else manifest["files"]
    conflicts: list[str] = []
    for relative, source in files.items():
        current = _managed_digest(target, relative)
        if current is None:
            continue
        if pending is not None and current == pending['files'][relative]:
            continue
        if relative in old_files:
            if current != old_files[relative]:
                conflicts.append(f"modified installed file: {relative}")
        else:
            # A file the previous manifest does not own is never claimed, even
            # with identical bytes: it belongs to the project or another package.
            conflicts.append(f"existing unmanaged file: {relative}")
    if update:
        for relative, old_digest in old_files.items():
            if relative in files:
                continue
            current = _managed_digest(target, relative)
            if pending is not None and relative in pending['files'] and current == pending['files'][relative]:
                continue
            if current is not None and current != old_digest:
                conflicts.append(f"modified obsolete file: {relative}")
    conflicts.extend(_local_conflicts(target, manifest, pending))
    if conflicts:
        raise InstallError("install conflicts:\n- " + "\n- ".join(sorted(conflicts)))
    return files, manifest


def _bytecode_tree(target: Target, only: str | None = None):
    """Every path and folder below the installed `.cocolo-bytecode` folder, or below its one digest folder `only`."""
    cache = (MANIFEST_PATH.parent / bytecode_runtime.FOLDER).as_posix()
    if only is not None:
        cache += '/' + only
    paths, directories = [], []
    try:
        parent, name = _open_parent_fd(target, cache)
    except FileNotFoundError:
        return paths, directories
    def walk(parent, name, relative):
        info = os.stat(name, dir_fd=parent, follow_symlinks=False)
        if not stat.S_ISDIR(info.st_mode):
            paths.append(relative)  # unlink symlinks themselves, never their targets
            return
        descriptor = os.open(name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=parent)
        try:
            for child in os.listdir(descriptor):
                walk(descriptor, child, relative + '/' + child)
        finally:
            os.close(descriptor)
        directories.append(relative)
    try:
        try:
            walk(parent, name, cache)
        except FileNotFoundError:
            pass
    finally:
        os.close(parent)
    return paths, directories


def _bytecode_paths(target: Target, files: dict[str, Path] | None = None) -> list[str]:
    paths, _directories = _bytecode_tree(target)
    if files is not None:
        prefix = MANIFEST_PATH.parent.as_posix() + '/'
        from codex_agents.runtime_files import RUNTIME_FILES, runtime_digest
        contents = {name: files[prefix + name].read_bytes() for name in RUNTIME_FILES
                    if prefix + name in files}
        if len(contents) == len(RUNTIME_FILES):
            cache = (prefix + bytecode_runtime.FOLDER + '/' + runtime_digest(contents) + '/'
                     + bytecode_runtime.interpreter_key() + '/')
            paths += [cache + bytecode_runtime.MANIFEST]
            paths += [cache + hashlib.sha256(('r:' + relative[len(prefix):]).encode()).hexdigest() + '.pyc'
                      for relative in files if relative.startswith(prefix) and relative.endswith('.py')]
    return sorted(set(paths))


def _staged_bytecode(target: Target, digest: str, *, refuse_overlap: bool = False) -> tuple[list[str], list[str]]:
    """Interrupted private staging folders, never a published cache or a symlink target."""
    prefix = (MANIFEST_PATH.parent / bytecode_runtime.FOLDER / digest).as_posix() + '/'
    paths, directories = _bytecode_tree(target)
    def staged(relative):
        return relative.startswith(prefix) and re.fullmatch(
            r'\.building-[0-9a-f]{16}', relative[len(prefix):].split('/')[0]) is not None
    files = [p for p in paths if staged(p)]
    folders = [p for p in directories if staged(p)]
    # Publication renames a staging directory to the interpreter key. Reuse
    # never stages again, so a second directory has no established owner.
    # Use the same descriptor-based inventory for both sides of the check.
    if refuse_overlap and (files or folders):
        published = prefix + bytecode_runtime.interpreter_key()
        if published in directories or published in paths:
            raise InstallError("unfinished setup files beside an existing bytecode cache")
    return files, folders


def _remove_bytecode(target: Target, only: str | None = None) -> None:
    paths, directories = _bytecode_tree(target, only)
    for relative in paths:
        parent, name = _open_parent_fd(target, relative)
        try:
            info = os.stat(name, dir_fd=parent, follow_symlinks=False)
            if stat.S_ISLNK(info.st_mode):
                content = os.fsencode(os.readlink(name, dir_fd=parent))
                os.unlink(name, dir_fd=parent)
                _LEDGER.wrote(relative, content, None)
                os.fsync(parent)
            else:
                _unlink_managed(target, relative)
        finally:
            os.close(parent)
    for relative in directories:
        _rmdir_managed(target, relative)


def _prepare_bytecode(target: Target, files: dict[str, Path]):
    """No target writes: compile candidate bundle bytes, then verify persisted output."""
    root = target.path if isinstance(target, TargetRoot) else target
    prefix = MANIFEST_PATH.parent.as_posix() + '/'
    sources = {'r:' + relative[len(prefix):]: (root / relative, source.read_bytes())
               for relative, source in files.items()
               if relative.startswith(prefix) and relative.endswith('.py')}
    from codex_agents.runtime_files import RUNTIME_FILES, runtime_digest
    contents = {name: files[prefix + name].read_bytes() for name in RUNTIME_FILES if prefix + name in files}
    digest = (runtime_digest(contents) if len(contents) == len(RUNTIME_FILES)
              else bytecode_runtime.contents_digest({key[2:]: value[1] for key, value in sorted(sources.items())}))
    try:
        compiled = bytecode_runtime.bind_artifacts(bytecode_runtime.artifacts(sources), digest)
    except (SyntaxError, ValueError, TypeError) as error:
        raise InstallError('bytecode compilation failed: ' + str(error)) from None
    bound = hashlib.sha256(compiled[bytecode_runtime.MANIFEST]).hexdigest()
    try:
        bytecode_runtime.verify_bytes(compiled, sources, digest, bound)
    except (OSError, ValueError, KeyError, TypeError, EOFError) as error:
        raise InstallError('bytecode verification failed: ' + str(error)) from None
    return sources, compiled, digest, bound


def _cache_directory(target, relative):
    parent, name = _open_parent_fd(target, relative, create=True)
    try:
        try:
            os.mkdir(name, mode=0o700, dir_fd=parent)
            info = os.stat(name, dir_fd=parent, follow_symlinks=False)
            _LEDGER.created.append({'path': relative, 'device': info.st_dev, 'inode': info.st_ino})
            os.fsync(parent)
        except FileExistsError:
            pass
        descriptor = os.open(name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=parent)
        info = os.fstat(descriptor)
        if info.st_uid != os.geteuid() or stat.S_IMODE(info.st_mode) != 0o700:
            os.close(descriptor)
            raise InstallError('bytecode folder owner or mode is unsafe')
        return descriptor
    finally:
        os.close(parent)


def _write_bytecode(target: Target, files: dict[str, Path], prepared=None) -> str:
    sources, compiled, digest, bound = prepared or _prepare_bytecode(target, files)
    staged, directories = _staged_bytecode(target, digest, refuse_overlap=True)
    for relative in staged:
        _unlink_managed(target, relative)
    for relative in directories:
        _rmdir_managed(target, relative)
    cache = (MANIFEST_PATH.parent / bytecode_runtime.FOLDER).as_posix()
    created_before = len(_LEDGER.created)
    removed_before = len(_LEDGER.removed)
    outer = _cache_directory(target, cache)
    os.close(outer)
    cache += '/' + digest
    container = _cache_directory(target, cache)
    interpreter_name = bytecode_runtime.interpreter_key()
    staging = '.building-' + secrets.token_hex(8)
    staged = cache + '/' + staging
    created = False
    try:
        try:
            os.stat(interpreter_name, dir_fd=container, follow_symlinks=False)
        except FileNotFoundError:
            pass
        else:
            folder = os.open(interpreter_name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=container)
            try:
                _verify_bytecode_fd(folder, sources, digest, bound)
            finally:
                os.close(folder)
            return bound
        folder = _cache_directory(target, staged)
        created = True
        try:
            for name, data in compiled.items():
                _atomic_write_managed(target, staged + '/' + name, data, mode=0o400)
            _verify_bytecode_fd(folder, sources, digest, bound)
        finally:
            os.close(folder)
        os.rename(staging, interpreter_name, src_dir_fd=container, dst_dir_fd=container)
        created = False
        # Re-key the undo journal to the published paths.
        old = staged + '/'
        new = cache + '/' + interpreter_name + '/'
        for record in (_LEDGER.files, _LEDGER.modes, _LEDGER.before_modes):
            for key in list(record):
                if key.startswith(old):
                    record[new + key[len(old):]] = record.pop(key)
        for entry in _LEDGER.created:
            if entry['path'] == staged:
                entry['path'] = cache + '/' + interpreter_name
        os.fsync(container)
        return bound
    except (OSError, ValueError, KeyError, TypeError, EOFError) as error:
        raise InstallError('bytecode verification failed: ' + str(error)) from None
    finally:
        if created:
            for name in compiled:
                _unlink_managed(target, staged + '/' + name)
            _rmdir_managed(target, staged)
            for entry in reversed(_LEDGER.created[created_before:]):
                _rmdir_managed(target, entry['path'])
            del _LEDGER.created[created_before:]
            del _LEDGER.removed[removed_before:]
            for record in (_LEDGER.files, _LEDGER.modes, _LEDGER.before_modes):
                for key in list(record):
                    if key.startswith(staged + '/'):
                        del record[key]
        os.close(container)


def _verify_bytecode_fd(descriptor, sources, digest, bound):
    # Owner, type, mode and bytes all belong to the exact opened inode.
    info = os.fstat(descriptor)
    if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.geteuid() or stat.S_IMODE(info.st_mode) != 0o700:
        raise ValueError('bytecode folder owner or mode is unsafe')
    files = {}
    for name in os.listdir(descriptor):
        child = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=descriptor)
        try:
            info = os.fstat(child)
            if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.geteuid()
                    or stat.S_IMODE(info.st_mode) not in (0o400, 0o444)):
                raise ValueError('bytecode file type, owner or mode is unsafe')
            with os.fdopen(os.dup(child), 'rb') as handle:
                files[name] = handle.read()
        finally:
            os.close(child)
    return bytecode_runtime.verify_bytes(files, sources, digest, bound)


def _installed_runtime_digest(contents: dict[str, bytes]) -> str:
    """UPD-0888-1: the runtime digest the INSTALLED version itself named its bytecode folder by.

    `contents` are the installed files the install manifest owns (paths under `.codex/orchestration/`). The installing
    version computed the folder name in `_prepare_bytecode` from ITS OWN runtime file list, which ships as the
    installed `codex_agents/runtime_files.py`; that list is read here without executing it. Judging an older install
    by this release's list (0.8.87 adds three runtime files 0.8.85 never had) named a folder the old install never
    used, so setup's proof failed and removed valid bytecode. The digest only names the folder: the bytecode there must
    still be bound by the install manifest's `bytecode_digest`, record this same digest, list exactly the installed
    Python sources and equal a fresh compilation of each, so nothing in the installed list can make foreign bytecode
    pass."""
    declaration = contents.get('codex_agents/runtime_files.py')
    names = () if declaration is None else bytecode_runtime.declared_runtime_files(declaration)
    if names and set(names) <= set(contents):
        return bytecode_runtime.contents_digest({name: contents[name] for name in names})
    return bytecode_runtime.contents_digest({name: data for name, data in sorted(contents.items()) if name.endswith('.py')})


def _private_folder(name, parent):
    """Open a bytecode folder below `parent` without following a symlink; it must be this user's and mode 0700."""
    descriptor = os.open(name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=parent)
    info = os.fstat(descriptor)
    if info.st_uid != os.geteuid() or stat.S_IMODE(info.st_mode) != 0o700:
        os.close(descriptor)
        raise ValueError('bytecode folder owner or mode is unsafe')
    return descriptor


def _proven_digest_folder(outer, name, sources, digest, bound):
    """UPD-0888-5: a digest folder below `.cocolo-bytecode` holds exactly this interpreter's bytecode folder, and that
    folder equals a fresh compilation bound by `bound`. A missing interpreter folder beside other entries, an empty
    digest folder, another interpreter's folder or staging leftovers cannot be proven by this interpreter, so they are
    a problem (the proof removes them; launch then uses source)."""
    version = _private_folder(name, outer)
    try:
        key = bytecode_runtime.interpreter_key()
        if os.listdir(version) != [key]:
            raise ValueError('a bytecode digest folder holds entries other than this interpreter\'s proven bytecode')
        folder = _private_folder(key, version)
        try:
            _verify_bytecode_fd(folder, sources, digest, bound)
        finally:
            os.close(folder)
    finally:
        os.close(version)


def _proven_bytecode_tree(target, sources, digest, bound):
    """Setup's proof (verify-bytecode) of the WHOLE installed `.cocolo-bytecode` folder; raises on the first problem.

    UPD-0888-3/-5: absence is only ever the whole folder missing or the bound digest folder missing (a previous proof
    removed it): an installed project folder never activates, launch uses source. When the bound digest folder exists,
    everything beneath it is judged (`_proven_digest_folder`).
    UPD-0888-6: every sibling digest folder is judged too, whether or not the bound one verified: the only sibling an
    install or prepare-bytecode leaves is this release's prepared candidate (S13H-U2), proven against a fresh compilation
    of the candidate bundle. Anything else is a problem, so the proof removes it."""
    parent, name = _open_parent_fd(target, (MANIFEST_PATH.parent / bytecode_runtime.FOLDER).as_posix())
    try:
        try:
            outer = _private_folder(name, parent)
        except FileNotFoundError:  # O_NOFOLLOW: a symlink, even a dangling one, is ELOOP, never absent
            return  # no installed bytecode at all
    finally:
        os.close(parent)
    try:
        entries = set(os.listdir(outer))
        if digest in entries:
            _proven_digest_folder(outer, digest, sources, digest, bound)
        others = entries - {digest}
        if others:
            candidate_sources, _compiled, candidate, candidate_bound = _prepare_bytecode(target, _bundle_files())
            if others != {candidate}:
                raise ValueError('the installed bytecode folder holds folders no install binds')
            _proven_digest_folder(outer, candidate, candidate_sources, candidate, candidate_bound)
    finally:
        os.close(outer)


def _bytecode_problem(target, manifest, *, absent_is_proven=False):
    """Why the installed bytecode folder the manifest binds is not proven, or None.

    Without `absent_is_proven` (installer verify) the bound interpreter folder must exist and verify. With it (setup's
    proof, verify-bytecode) the whole `.cocolo-bytecode` folder is judged by `_proven_bytecode_tree`: a missing folder
    or missing bound digest folder is nothing to prove (UPD-0888-3), anything present is judged in full (UPD-0888-5/-6)."""
    try:
        prefix = MANIFEST_PATH.parent.as_posix() + '/'
        contents = {relative[len(prefix):]: _read_managed_bytes(target, relative)
                    for relative in manifest['files'] if relative.startswith(prefix)}
        digest = _installed_runtime_digest(contents)
        sources = {'r:' + name: (target.path / prefix / name, data)
                   for name, data in contents.items() if name.endswith('.py')}
        if absent_is_proven:
            _proven_bytecode_tree(target, sources, digest, manifest.get('bytecode_digest'))
            return None
        parent, first = _open_parent_fd(target, prefix + bytecode_runtime.FOLDER)
        try:
            for part in (first, digest, bytecode_runtime.interpreter_key()):
                descriptor = _private_folder(part, parent)
                os.close(parent)
                parent = descriptor
            _verify_bytecode_fd(parent, sources, digest, manifest.get('bytecode_digest'))
        finally:
            os.close(parent)
    except (OSError, ValueError, KeyError, TypeError, EOFError, InstallError,
            SyntaxError, StopIteration, RecursionError) as error:  # an unreadable installed runtime list fails closed
        return 'bytecode verification failed: ' + (str(error) or type(error).__name__)
    return None


def verify_bytecode(path: Path) -> dict:
    """S13H-S9 final pass of a setup run: recompile every module fresh, with no run folder and an empty memo, and
    compare byte for byte with the release folder, the installed folder and the protected launch copy. A folder that
    fails is removed, so no installed bytecode that was not proven is left to run (launch then uses source).
    S13H-S9b/S9f: every step that can fail (the target root, the install manifest, the checks) is inside the fail-closed
    block; an unexpected error removes everything it could not prove and says plainly that the check failed.
    S13H-S9a/S9f: a project with no install manifest (a failed first install) still has its release folder and any
    protected copy proven, and an installed bytecode folder that no manifest binds is removed."""
    target = None
    manifest = None
    copy_runtime = []

    def check():
        found = []
        if (not bytecode_runtime._location_problem(ORCHESTRATION_ROOT)
                and os.path.lexists(ORCHESTRATION_ROOT / bytecode_runtime.FOLDER)):
            reason = bytecode_runtime.problem(ORCHESTRATION_ROOT)
            found += [('release', reason)] if reason else []
        if manifest is not None:
            reason = _bytecode_problem(target, manifest, absent_is_proven=True)
            found += [('installed', reason)] if reason else []
        elif os.path.lexists(target.path / MANIFEST_PATH.parent / bytecode_runtime.FOLDER):
            found.append(('installed', 'no install manifest binds this bytecode folder'))
        from codex_agents.host_commands import runtime_copy_problem, runtime_copy_root
        try:
            copy = runtime_copy_root(target.path)
        except HostCommandError:
            return found  # no protected copy for this project (the commands step reports its own refusal)
        if os.path.lexists(copy):
            reason = runtime_copy_problem(copy, target.path)
            if reason:
                copy_runtime.append(copy / '.codex/orchestration')
                found.append(('protected copy', reason))
        return found

    def remove_copy():
        from codex_agents.host_commands import runtime_copy_root
        try:
            copy = runtime_copy_root(target.path if target is not None else Path(path))
        except HostCommandError:
            return
        if os.path.lexists(copy):
            bytecode_runtime.remove(copy / '.codex/orchestration')

    def remove_all(problems):
        """Remove each failed folder; the names of any removal that itself failed."""
        stuck = []
        for kind, _reason in problems:
            try:
                if kind == 'installed':
                    _remove_bytecode(target)
                elif kind == 'release':
                    bytecode_runtime.remove(ORCHESTRATION_ROOT)
                else:
                    bytecode_runtime.remove(copy_runtime[0])
            except Exception:
                stuck.append(kind)
        return stuck
    try:
        try:
            target = _target_root(path)
            target.claim_write()
            manifest = _load_manifest(target)
            problems = bytecode_runtime.fresh_problem(check)
        except _WriterUnavailable:
            # Proof never started. Do not clear the persisted unproven marker
            # or run failure cleanup against another operation's active files.
            raise
        except Exception as error:  # fail closed: whatever could not be proven goes
            stuck = []
            # The installed folder is removed without the manifest (it may be the part that failed to load).
            for kind, remover in (('installed', lambda: _remove_bytecode(target) if target is not None else None),
                                  ('release', lambda: bytecode_runtime.remove(ORCHESTRATION_ROOT)
                                   if os.path.lexists(ORCHESTRATION_ROOT / bytecode_runtime.FOLDER) else None),
                                  ('protected copy', lambda: remove_copy())):
                try:
                    remover()
                except Exception:
                    stuck.append(kind)
            raise InstallError('the bytecode check failed (' + type(error).__name__ + ': ' + str(error)[:200] + '); the '
                               'bytecode that could not be proven was removed'
                               + ('' if not stuck else ', except these, which could not be removed: ' + ', '.join(stuck))
                               + '; run setup again') from None
        stuck = remove_all(problems)
    finally:
        if target is not None:
            target.close()
    if problems:
        raise InstallError('installed bytecode was not proven against a fresh compilation (unproven bytecode removed'
                           + ('' if not stuck else '; NOT removed: ' + ', '.join(stuck)) + '): '
                           + '; '.join(f'{kind}: {reason}' for kind, reason in problems))
    return {'ready': True, 'verified': 'fresh compilation'}


def discard_candidate_bytecode(path: Path, writer: int | None = None) -> dict:
    """A failed update leaves the project as it was: remove the prepared candidate of THIS release's bytecode (setup
    prepared it before the hand-over) when the installed manifest, which a rollback has put back, does not bind it. The
    bytecode the manifest binds is never touched."""
    target = _target_root(path)
    try:
        target.claim_write(writer)
        from codex_agents.runtime_files import RUNTIME_FILES, runtime_digest
        files = _bundle_files()
        prefix = MANIFEST_PATH.parent.as_posix() + '/'
        candidate = runtime_digest({name: files[prefix + name].read_bytes() for name in RUNTIME_FILES})
        manifest = _load_manifest(target)
        if manifest is not None:
            contents = {relative[len(prefix):]: _read_managed_bytes(target, relative)
                        for relative in manifest['files'] if relative.startswith(prefix)}
            if _installed_runtime_digest(contents) == candidate:
                return {'ready': True, 'discarded': False}  # the installed version is the candidate: nothing to discard
        if not os.path.lexists(target.path / MANIFEST_PATH.parent / bytecode_runtime.FOLDER / candidate):
            return {'ready': True, 'discarded': False}
        _remove_bytecode(target, candidate)
        return {'ready': True, 'discarded': True}
    finally:
        target.close()


def _write_manifest(target: Target, files: dict[str, Path], bytecode_digest=None) -> None:
    if bytecode_digest is None:
        bytecode_digest = _write_bytecode(target, files)
    _atomic_write_managed(target, MANIFEST_PATH.as_posix(), _manifest_bytes(files, bytecode_digest),
                          mode=0o600, allow_manifest=True)


def _manifest_bytes(files: dict[str, Path], bytecode_digest: str) -> bytes:
    manifest = {
        "bytecode_digest": bytecode_digest,
        "format": 1,
        "version": (BUNDLE_ROOT / "VERSION").read_text().strip(),
        "files": {relative: _digest(source) for relative, source in sorted(files.items())},
    }
    return (json.dumps(manifest, indent=2, sort_keys=True) + "\n").encode()


def _read_explicit_configuration(path: Path, label: str) -> bytes:
    try:
        if path.is_symlink() or not path.is_file():
            raise InstallError(f"{label} input is not a regular file")
        content = path.read_bytes()
    except OSError as exc:
        raise InstallError(f"cannot read {label} input") from exc
    if len(content) > 65_536:
        raise InstallError(f"{label} input is too large")
    return content


def _project_configuration_plan(
    target: TargetRoot,
    *,
    project_agent_routing: Path | None,
    operational_checks: Path | None,
    replace_project_config: bool,
) -> tuple[dict[str, bytes], dict[str, str]]:
    inputs = {
        PROJECT_AGENT_ROUTING_PATH.as_posix(): (
            project_agent_routing,
            "project agent routing",
        ),
        OPERATIONAL_CHECKS_PATH.as_posix(): (
            operational_checks,
            "operational checks",
        ),
    }
    selected: dict[str, bytes] = {}
    actions: dict[str, str] = {}
    for relative, (source, label) in inputs.items():
        existing = _read_managed_bytes(target, relative)
        supplied = (
            _read_explicit_configuration(source, label) if source is not None else None
        )
        if existing is None and supplied is None:
            raise InstallError(
                f"required {label} configuration is missing; provide --{label.replace(' ', '-')}"
            )
        if existing is not None and supplied is None:
            selected[relative] = existing
            actions[relative] = "preserve"
            continue
        assert supplied is not None
        if existing is not None and existing != supplied and not replace_project_config:
            raise InstallError(
                f"existing project-owned configuration differs: {relative}; "
                "use --replace-project-config to replace it explicitly"
            )
        selected[relative] = supplied
        if existing == supplied:
            actions[relative] = "preserve"
        elif existing is None:
            actions[relative] = "create"
        else:
            actions[relative] = "replace"

    try:
        validate_project_agent_mapping(
            target.path,
            selected[PROJECT_AGENT_ROUTING_PATH.as_posix()],
            ORCHESTRATION_ROOT / "config" / "routing-policy.json",
            ORCHESTRATION_ROOT / "config" / "discovery-policy.json",
            fallback_root=BUNDLE_ROOT,
        )
        validate_operational_check_configuration_input(
            target.path, selected[OPERATIONAL_CHECKS_PATH.as_posix()]
        )
    except (ValueError, OSError) as exc:
        raise InstallError(f"project configuration is invalid: {exc}") from exc
    return selected, actions


def install(
    target_path: Path,
    apply: bool,
    update: bool = False,
    *,
    project_agent_routing: Path | None = None,
    operational_checks: Path | None = None,
    replace_project_config: bool = False,
    writer: int | None = None,
) -> dict:
    target = _target_root(target_path)
    try:
        if apply:
            target.claim_package_write(writer)
        project_configuration, configuration_actions = _project_configuration_plan(
            target,
            project_agent_routing=project_agent_routing,
            operational_checks=operational_checks,
            replace_project_config=replace_project_config,
        )
        files, manifest = _plan_install(target, update)
        extras = orchestration_extras(target, manifest, files)
        if extras:
            raise InstallError(extras_message(target, extras))
        local = _render_local(target)
        action = "update" if update else "install"
        report = {
            "action": action,
            "apply": apply,
            "target": str(target.path),
            "files": sorted({*files, *_bytecode_paths(target, files)}),
            "local_files": sorted(local),
            "project_configuration": configuration_actions,
        }
        if not apply:
            return report
        old_cache = installed_bytecode_files(target.path) if manifest is not None else set()
        prepared = _prepare_bytecode(target, files)
        pending = _load_pending(target, files)
        started = pending is None
        if pending is None:
            desired = {relative: _digest(source) for relative, source in files.items()}
            desired.update({relative: hashlib.sha256(content).hexdigest()
                            for relative, content in {**local, **project_configuration}.items()})
            desired[MANIFEST_PATH.as_posix()] = hashlib.sha256(_manifest_bytes(files, prepared[3])).hexdigest()
            desired.update({relative: None for relative in (manifest or {}).get('files', {})
                            if relative not in files and relative not in local})
            obsolete_cache = {relative for relative in old_cache
                              if not relative.startswith(bytecode_runtime.FOLDER + '/' + prepared[2] + '/')}
            pending = {'format': 1, 'version': (BUNDLE_ROOT / 'VERSION').read_text().strip(),
                       'python': str(hook_interpreter(target)), 'files': desired,
                       'obsolete_bytecode': {ORCHESTRATION_PREFIX + name: _managed_digest(target, ORCHESTRATION_PREFIX + name)
                                            for name in sorted(obsolete_cache)}}
            # Same durable control-file pattern as the Claude package: intent first,
            # source/bytecode publication next, completion manifest last.
            _atomic_write_managed(target, PENDING_PATH.as_posix(),
                                  (json.dumps(pending, sort_keys=True) + '\n').encode(),
                                  mode=0o600, allow_manifest=True)
        try:
            bytecode_digest = _write_bytecode(target, files, prepared)
        except InstallError:
            # A handled bytecode failure removes its staging output before it
            # returns. No source was attempted: preserve the existing no-change
            # failure contract, but never erase intent from an earlier crash.
            if started and not any(_staged_bytecode(target, prepared[2])):
                _unlink_managed(target, PENDING_PATH.as_posix(), allow_manifest=True)
            raise
        for relative, source in files.items():
            source_mode = stat.S_IMODE(source.stat().st_mode)
            _atomic_write_managed(
                target,
                relative,
                source.read_bytes(),
                mode=source_mode,
            )
        if update and manifest is not None:
            for relative, old_digest in manifest["files"].items():
                if relative in files:
                    continue
                if relative in local and _managed_digest(target, relative) == pending['files'][relative]:
                    continue  # a resumed legacy static hook was already replaced by its new local hook
                _unlink_managed(target, relative, expected_digest=old_digest)
        # Rendered for this checkout after the old static hooks file (0.8.x) is gone; the
        # local record goes last, so it only ever names hooks that are in place.
        _atomic_write_managed(
            target, hook_config.HOOKS_RELATIVE, local[hook_config.HOOKS_RELATIVE], mode=0o644
        )
        _atomic_write_managed(
            target,
            hook_config.LOCAL_MANIFEST_RELATIVE,
            local[hook_config.LOCAL_MANIFEST_RELATIVE],
            mode=0o600,
        )
        for relative, content in project_configuration.items():
            if configuration_actions[relative] in {"create", "replace"}:
                _atomic_write_managed(target, relative, content, mode=0o600)
        _write_manifest(target, files, bytecode_digest)
        # Installed project caches cannot activate (S13H-S3). After source
        # publication the previous source folder cannot serve this version,
        # and every listed old artifact was independently verified above.
        # Protected predecessor launch copies remain untouched until stop proof.
        current_prefix = bytecode_runtime.FOLDER + '/' + prepared[2] + '/'
        old_cache.update(name.removeprefix(ORCHESTRATION_PREFIX) for name in pending.get('obsolete_bytecode', {}))
        obsolete = {name for name in old_cache if not name.startswith(current_prefix)}
        for name in sorted(obsolete):
            relative = (MANIFEST_PATH.parent / name).as_posix()
            _unlink_managed(target, relative, expected_digest=pending.get('obsolete_bytecode', {}).get(relative))
        directories = {str(parent) for name in obsolete for parent in Path(name).parents
                       if str(parent) not in ('.', bytecode_runtime.FOLDER)}
        for name in sorted(directories, key=lambda name: (-len(Path(name).parts), name)):
            _rmdir_managed(target, (MANIFEST_PATH.parent / name).as_posix())
        _unlink_managed(target, PENDING_PATH.as_posix(), allow_manifest=True)
        verification = verify(target.path)
        report.update(verification)
        report["action"] = action
        report["apply"] = True
        report["project_configuration"] = configuration_actions
        report["local_files"] = sorted(local)
        return report
    finally:
        target.close()


def verify(target_path: Path) -> dict:
    target = _target_root(target_path)
    try:
        manifest = _load_manifest(target)
        if manifest is None:
            raise InstallError("package is not installed")
        missing: list[str] = []
        modified: list[str] = []
        for relative, expected in manifest["files"].items():
            current = _managed_digest(target, relative)
            if current is None:
                missing.append(relative)
            elif current != expected:
                modified.append(relative)
        unknown_package_files = sorted(set(_bundle_files()) - set(manifest["files"]))
        extras = orchestration_extras(target, manifest)
        runtime = validate_package(target.path)
        manifest_errors = [
            *(f"missing managed file: {item}" for item in missing),
            *(f"modified managed file: {item}" for item in modified),
            *(
                f"package file absent from manifest: {item}"
                for item in unknown_package_files
            ),
            *([extras_message(target, extras)] if extras else []),
        ]
        bytecode_problem = _bytecode_problem(target, manifest)
        package_errors = [*manifest_errors, *runtime["package_errors"],
                          *([bytecode_problem] if bytecode_problem else [])]
        project_errors = list(runtime["project_errors"])
        package_ready = not package_errors
        project_ready = not project_errors
        report = {
            "ready": package_ready and project_ready,
            "package_ready": package_ready,
            "project_ready": project_ready,
            "target": str(target.path),
            "version": manifest.get("version"),
            "missing": missing,
            "modified": modified,
            "package_files_not_in_manifest": unknown_package_files,
            "errors": [*package_errors, *project_errors],
            "package_errors": package_errors,
            "project_errors": project_errors,
            "warnings": runtime["warnings"],
        }
        if any("not committed and clean" in error for error in project_errors):
            report["required_action"] = (
                "commit both project configuration files, their mapped agents, and "
                "any project-relative check executables, then rerun installer verify"
            )
        return report
    finally:
        target.close()


def remove(target_path: Path, apply: bool, *, writer: int | None = None) -> dict:
    target = _target_root(target_path)
    try:
        if apply:
            target.claim_package_write(writer)
        manifest = _load_manifest(target)
        if manifest is None:
            raise InstallError("package is not installed")
        modified: list[str] = []
        removable: list[str] = []
        for relative, expected in manifest["files"].items():
            current = _managed_digest(target, relative)
            if current is None:
                continue
            if current == expected:
                removable.append(relative)
            else:
                modified.append(relative)
        local_owned = _load_local_manifest(target) or {}
        local_removable: dict[str, str] = {}
        for relative, expected in local_owned.items():
            if relative in manifest["files"]:
                continue
            current = _managed_digest(target, relative)
            if current is None:
                continue
            if current == expected:
                local_removable[relative] = expected
            else:
                modified.append(relative)
        if modified:
            raise InstallError(
                "refusing to remove modified installed files:\n- "
                + "\n- ".join(sorted(modified))
            )
        report = {
            "action": "remove",
            "apply": apply,
            "target": str(target.path),
            "files": sorted({*removable, *_bytecode_paths(target)}),
            "local_files": sorted(local_removable),
        }
        if not apply:
            return report
        _remove_bytecode(target)
        directories: set[Path] = set()
        for relative in removable:
            path = Path(relative)
            directory = path.parent
            while directory != Path("."):
                directories.add(directory)
                directory = directory.parent
            _unlink_managed(
                target, relative, expected_digest=manifest["files"][relative]
            )
        # The hooks first, the record that owns them last.
        for relative in sorted(local_removable, key=hook_config.LOCAL_FILES.index):
            _unlink_managed(target, relative, expected_digest=local_removable[relative])
        manifest_directory = MANIFEST_PATH.parent
        while manifest_directory != Path("."):
            directories.add(manifest_directory)
            manifest_directory = manifest_directory.parent
        _unlink_managed(
            target,
            MANIFEST_PATH.as_posix(),
            allow_manifest=True,
        )
        for directory in sorted(
            directories, key=lambda item: len(item.parts), reverse=True
        ):
            _rmdir_managed(target, directory.as_posix())
        return report
    finally:
        target.close()


def main(*, stage=None, project_writer=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    subparsers = parser.add_subparsers(dest="command", required=True)
    for command in ("install", "update", "remove", "prepare-bytecode"):
        child = subparsers.add_parser(command)
        child.add_argument("--target", required=True, type=Path)
        child.add_argument("--apply", action="store_true", help="perform the displayed action")
        if command != "prepare-bytecode":
            child.add_argument("--project-lock-fd", type=int, help=argparse.SUPPRESS)
        if command in {"install", "update"}:
            child.add_argument("--project-agent-routing", type=Path)
            child.add_argument("--operational-checks", type=Path)
            child.add_argument("--replace-project-config", action="store_true")
    verify_parser = subparsers.add_parser("verify")
    verify_parser.add_argument("--target", required=True, type=Path)
    proof_parser = subparsers.add_parser("verify-bytecode")
    proof_parser.add_argument("--target", required=True, type=Path)
    discard_parser = subparsers.add_parser("discard-candidate-bytecode")
    discard_parser.add_argument("--target", required=True, type=Path)
    args = parser.parse_args()
    _new_ledger()
    try:
        if args.command in {'install', 'update'} and args.apply:
            try:
                bytecode_runtime.prepare_release(ORCHESTRATION_ROOT,
                    {relative: _digest(path) for relative, path in _bundle_files().items()},
                    (BUNDLE_ROOT / 'VERSION').read_text().strip())
            except (SyntaxError, ValueError) as error:
                raise InstallError('bytecode preparation failed: ' + str(error)) from None
        if args.command == 'prepare-bytecode':
            if not args.apply:
                raise InstallError('bytecode preparation needs --apply')
            target = _target_root(args.target)
            try:
                target.claim_package_write(project_writer)
                files, manifest = _plan_install(target, update=_load_manifest(target) is not None)
                extras = orchestration_extras(target, manifest, files)
                if extras:
                    raise InstallError(extras_message(target, extras))
                prepared = _prepare_bytecode(target, files)
                copy = None
                outcome = None
                # Preparing installed caches must not turn the optional commands
                # copy's location policy into a new install/update refusal.
                from codex_agents.host_commands import project_cli, codex_home
                eligible = False
                if manifest is not None:
                    try:
                        project_cli(target.path)
                        codex_home()
                        eligible = True
                    except HostCommandError:
                        pass  # The existing commands step reports its own refusal.
                if stage is not None:
                    from codex_agents.host_paths import HostPathError
                    if not eligible:
                        raise InstallError("the private bytecode destination is unavailable")
                    try:
                        stage(target, files, prepared)
                    except (HostCommandError, HostPathError, OSError, SyntaxError, ValueError,
                            KeyError, TypeError, EOFError):
                        raise InstallError("Private bytecode preparation failed. Check the earlier setup before retrying.") from None
                    print(json.dumps({"ready": True, "bytecode_digest": prepared[3], **_LEDGER.report()}))
                    return 0
                if eligible:
                    from codex_agents.host_commands import install_runtime_copy
                    from codex_agents.runtime_files import RUNTIME_FILES
                    prefix = MANIFEST_PATH.parent.as_posix() + '/'
                    contents = {name: files[prefix + name].read_bytes() for name in RUNTIME_FILES}
                    version = (BUNDLE_ROOT / 'VERSION').read_text().strip()
                    try:
                        copy, outcome = install_runtime_copy(target.path,
                            clone_root=REPOSITORY_ROOT.parents[1], candidate=(version, contents))
                    except (HostCommandError, SyntaxError, ValueError) as error:
                        raise InstallError('bytecode launch-copy preparation failed: ' + str(error)) from None
                try:
                    bound = _write_bytecode(target, files, prepared)
                except BaseException:
                    if copy is not None and outcome == 'created':
                        from codex_agents.host_commands import discard_prepared_copy
                        discard_prepared_copy(copy)
                    raise
                report = {'ready': True, 'bytecode_digest': bound}
            finally:
                target.close()
        elif args.command == "install":
            report = install(
                args.target,
                args.apply,
                project_agent_routing=args.project_agent_routing,
                operational_checks=args.operational_checks,
                replace_project_config=args.replace_project_config,
                writer=args.project_lock_fd,
            )
        elif args.command == "update":
            report = install(
                args.target,
                args.apply,
                update=True,
                project_agent_routing=args.project_agent_routing,
                operational_checks=args.operational_checks,
                replace_project_config=args.replace_project_config,
                writer=args.project_lock_fd,
            )
        elif args.command == "remove":
            report = remove(args.target, args.apply, writer=args.project_lock_fd)
        elif args.command == "verify-bytecode":
            report = verify_bytecode(args.target)
        elif args.command == "discard-candidate-bytecode":
            report = discard_candidate_bytecode(args.target, project_writer)
        else:
            report = verify(args.target)
    except (InstallError, OSError) as exc:
        # Even a failure says what this run wrote, so the caller undoes exactly that and nothing else.
        report = {"ready": False, "error": str(exc), **_LEDGER.report()}
        if getattr(exc, 'code', None) in INSTALL_REFUSAL_CODES:
            report['reason_code'] = exc.code
        print(json.dumps(report, indent=2))
        return 2
    if args.command != "verify" and getattr(args, "apply", False):
        report.update(_LEDGER.report())
    print(json.dumps(report, indent=2, sort_keys=True))
    return 0 if report.get("ready", True) else 1


if __name__ == "__main__":
    raise SystemExit(main())
