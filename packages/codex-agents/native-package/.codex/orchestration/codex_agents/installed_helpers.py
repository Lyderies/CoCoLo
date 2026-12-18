"""GL-STORE-12: installed helper names and recorded digests, never PATH lookup.

External helper pins are intentionally empty in the switched-off build. A reviewed
installation must record its fixed engine executable before container activation.
"""
import contextlib
import hashlib
import os
import stat
from pathlib import Path
from .immutable_import import snapshot

RUNTIME_ROOT = Path(__file__).parent.parent
HELPER_DIGESTS = {
    'project_host.py': '6c8217533963ad63622023f2ddcb6d6cd0b4d4190fedb576178c0e8a4f6bbc28',
    'cli.py': '2fdc2521e40509bbee56a0130ade09f320357a92c0ed3f9d7d7b9fe1f289f23c',
    'codex_agents/process_tree.py': '7d22256a2720532e6c8d0b7fd50c95924821a08d9cbe88dc32b2d2763bc23595',
}
# Earlier recorded digests, kept so the old record is preserved (0.8.96 combined CLI; 0.8.104 CLI before 110-S).
HELPER_DIGEST_HISTORY = {
    'cli.py': ('1343ef5a4f5c4e7dc0d97130a3e59fc56289be1c2bfe4c82c2802f336ee9d5d4',
               'b95843c2e1b69824b5e5af8e8dcc86e16e38146c6199bde26a83000d5408700b',
               'ca326098489d1b06ef3fb80e657cbbef3e75ed85d519e5b256ffa3a9eef4e771',
               'fc246b6e88b1c1bd71d71b8c0c64c646394825ef5302f9ab704d765813bbc799'),
}
ENGINE_DIGESTS = {}


def checked_helper(name, project=None):
    if name not in HELPER_DIGESTS:
        raise ValueError('unregistered installed helper')
    helper = (RUNTIME_ROOT / name).resolve()
    if project is not None and helper.is_relative_to(Path(project).resolve()):
        raise ValueError('installed helper is inside child-writable project')
    checked_digest(helper, HELPER_DIGESTS[name])
    return helper


def checked_runtime_helper(copy, name, project):
    """Read helper provenance from a verified protected copy, held by its caller.

    launch_target_problem must have verified the full runtime against its
    externally selected digest before this call. Its manifest is therefore
    provenance, not a self-authorizing digest table. The account's protected
    ~/.codex tree excludes child writes; the shared pin excludes every owner
    setup/prune replacement until the launched service takes its lifetime pin.
    """
    from .host_commands import _manifest_files, _require_manifest
    from .host_paths import trusted_location_problem
    from .runtime_files import ORCHESTRATION_PREFIX
    if name not in ('project_host.py', 'cli.py', 'collector_host.py',
                    'codex_agents/signature_process.py', 'codex_agents/process_tree.py'):
        raise ValueError('unregistered protected runtime helper')
    copy = Path(copy)
    helper = (copy / ORCHESTRATION_PREFIX / name).resolve()
    if helper.is_relative_to(Path(project).resolve()):
        raise ValueError('installed helper is inside child-writable project')
    files = _manifest_files(_require_manifest(copy))
    # Include transitive source imports and provenance, not merely the entry.
    # All directories on each path must also exclude writes by other users.
    for relative in (*files, '.codex/orchestration/install-manifest.json'):
        path = copy / relative
        if trusted_location_problem(path, [project]) is not None:
            raise ValueError('protected runtime path is not owner-controlled')
        info = path.stat()
        if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1
                or info.st_uid != os.geteuid() or info.st_mode & 0o022):
            raise ValueError('protected runtime file is not owner-controlled')
    checked_digest(helper, files.get(ORCHESTRATION_PREFIX + name))
    return helper


def checked_digest(path, expected):
    if not isinstance(expected, str) or len(expected) != 64:
        raise ValueError('installed helper has no recorded digest')
    content = snapshot(path, 64 << 20)
    if hashlib.sha256(content).hexdigest() != expected:
        raise ValueError('installed helper digest mismatch')
    return str(path)


def checked_engine(path, candidates):
    if path not in candidates:
        raise ValueError('engine is not at a fixed installed path')
    return checked_digest(path, ENGINE_DIGESTS.get(path))


@contextlib.contextmanager
def protected_helper(name, project=None):
    """Select this build's protected copy; retain its pin through the caller's use.

    A helper without a project argument must already run from a bound protected
    runtime. Source trees have no implicit execution authority. All transitive
    runtime files and the external bytecode binding are checked before yielding.
    """
    from .collector_client import COLLECTOR_RUNTIME_DIGEST
    from .host_commands import (HostCommandError, _copy_root, bound_project_root, launch_target_problem,
                                pin_runtime_copy)
    try:
        root = Path(project).resolve() if project is not None else bound_project_root(RUNTIME_ROOT)
        if root is None:
            raise ValueError('no trusted protected runtime copy')
        copy = _copy_root(root, COLLECTOR_RUNTIME_DIGEST, None)
        with pin_runtime_copy(copy):
            problem = launch_target_problem(copy, root)
            if problem is not None:
                raise ValueError(problem)
            yield checked_runtime_helper(copy, name, root)
    except HostCommandError as exc:
        raise ValueError('no trusted protected runtime copy') from exc
