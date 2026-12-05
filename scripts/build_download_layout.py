#!/usr/bin/env python3
"""ONE-A: lay out ONE download for ONE platform: the CoCoLo folder with that platform's terminal at the top as `cocolo`.

The release builds and the catalogue keep the names `cocolo-terminal-<target>` (terminal_release.py, terminal_launch_cleanup.py are
unchanged); only the shipped copy is named `cocolo`. It holds the very bytes the catalogue's digest names, so the terminal's own
check (by digest, not by name) and `./setup.sh` both keep working. Nothing is installed; the destination must be new or empty."""
import argparse
import ast
import os
import stat
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from setup_wizard import terminal_release  # noqa: E402

# The distribution manifest: exactly what a person needs in the download, and nothing else. Anything not named here (tests,
# reviews, build and full-run logs, requirement notes, review responses, extra terminal builds, untracked files) is not shipped.
# Exact paths only, except the directory prefixes below, which are matched against files Git tracks.
TOP_FILES = ('setup.sh', 'README.md', 'LICENSE', 'NOTICE', 'CHANGELOG.md', 'SECURITY.md')
# scripts/enforce.py: the installer loads it to install the orchestration guard (S53g), and the owner runs it for exceptions.
SCRIPT_FILES = ('scripts/install.py', 'scripts/setup-wizard.py', 'scripts/attest.py', 'scripts/cocolo-terminal.py',
                'scripts/terminal_supervisor.py', 'scripts/enforce.py')
PUBLIC_DOCS = ('docs/README.md', 'docs/getting-started.md', 'docs/using-it.md', 'docs/setup-wizard.md', 'docs/how-it-works.md',
               'docs/troubleshooting.md', 'docs/faq.md', 'docs/configuration.md', 'docs/manual-setup.md', 'docs/routing-table.md',
               'docs/run-states.md', 'docs/security-model.md', 'docs/service-api-development.md', 'docs/images/setup-welcome.svg',
               'docs/standard/COCOLO-STANDARD-0.1.md')
PACKAGE_FILES = ('packages/terminal/catalogue.json', 'packages/codex-agents/runtime-releases.json',
                 'packages/codex-agents/scripts/package_files.py',
                 'packages/claude-agents/previous-releases.json', 'packages/claude-agents/pyproject.toml',
                 'packages/claude-agents/scripts/package.py')
# Runtime and its data: the installer's own runtime file list (runtime_files.RUNTIME_FILES) plus the package's data files, the
# agent definitions and skills; prefixes of tracked files with fixed suffixes.
NATIVE = 'packages/codex-agents/native-package/'
ORCHESTRATION = NATIVE + '.codex/orchestration/'
PREFIXES = ((NATIVE + '.agents/', None), (NATIVE + '.claude/', None), (NATIVE + '.codex/agents/', None),
            (ORCHESTRATION + 'config/', '.json'), (ORCHESTRATION + 'schemas/', '.json'),
            ('scripts/setup_wizard/', '.py'), ('docs/standard/schemas/', '.json'), ('packages/claude-agents/src/', '.py'))
EXTRA_EXACT = (NATIVE + 'VERSION', NATIVE + '.codex/.gitignore', ORCHESTRATION + 'learning_hook.py')


def _runtime_names(source):
    """The installer's RUNTIME_FILES, read as a literal from the source's runtime_files.py (never executed)."""
    path = Path(source) / ORCHESTRATION / 'codex_agents' / 'runtime_files.py'
    if not path.is_file() or path.is_symlink():
        return ()
    for node in ast.parse(path.read_text()).body:
        if isinstance(node, ast.Assign) and any(getattr(t, 'id', '') == 'RUNTIME_FILES' for t in node.targets):
            return tuple(ORCHESTRATION + name for name in ast.literal_eval(node.value))
    return ()


def _preloaded_names(source):
    """The files the engine's initialize preloads (inproc.preload): every `CLONE / "a" / "b"` path written in that function, read from
    the source's own inproc.py (never executed), so the manifest follows what the engine loads instead of a hand list."""
    path = Path(source) / 'scripts' / 'setup_wizard' / 'inproc.py'
    if not path.is_file() or path.is_symlink():
        return ()
    found = []

    def parts(node):
        if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Div):
            left = parts(node.left)
            if left is not None and isinstance(node.right, ast.Constant) and isinstance(node.right.value, str):
                return left + [node.right.value]
        if isinstance(node, ast.Name) and node.id == 'CLONE':
            return []
        return None
    for node in ast.parse(path.read_text()).body:
        if isinstance(node, ast.FunctionDef) and node.name == 'preload':
            for sub in ast.walk(node):
                chain = parts(sub) if isinstance(sub, ast.BinOp) else None
                if chain:
                    found.append('/'.join(chain))
    return tuple(found)


def in_manifest(name, runtime):
    if '__pycache__' in name or '/tests/' in name or name.startswith('tests/'):
        return False
    if name in TOP_FILES or name in SCRIPT_FILES or name in PUBLIC_DOCS or name in PACKAGE_FILES or name in EXTRA_EXACT:
        return True
    if name in runtime:
        return True
    return any(name.startswith(prefix) and (suffix is None or name.endswith(suffix)) for prefix, suffix in PREFIXES)


def shipped_files(source):
    """The tracked files of `source` that the manifest names. Untracked files never ship; there is no Git-less fallback."""
    source = Path(source)
    if not (source / '.git').exists():
        raise ValueError('the source is not a Git checkout: only tracked files can be shipped')
    listed = subprocess.run(['git', '-C', str(source), 'ls-files', '-z'], check=True, capture_output=True).stdout
    runtime = _runtime_names(source) + _preloaded_names(source)
    return sorted(name for name in (item.decode() for item in listed.split(b'\0') if item) if in_manifest(name, runtime))


_DIR = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | getattr(os, 'O_CLOEXEC', 0)


def _open_chain(path):
    """Open an absolute path as a directory one component at a time, never following a symlink; return the fd."""
    path = Path(os.path.abspath(path))
    fd = os.open('/', _DIR)
    try:
        for part in path.parts[1:]:
            try:
                nxt = os.open(part, _DIR, dir_fd=fd)
            except OSError as error:
                raise ValueError('a folder on the path is a symlink or not a folder: %s' % path) from error
            os.close(fd)
            fd = nxt
        return fd
    except BaseException:
        os.close(fd)
        raise


def _read_tracked(root_fd, name):
    parts = name.split('/')
    fd = os.dup(root_fd)
    try:
        for part in parts[:-1]:
            try:
                nxt = os.open(part, _DIR, dir_fd=fd)
            except OSError as error:
                raise ValueError('a symlink or missing folder on the path of %s' % name) from error
            os.close(fd)
            fd = nxt
        try:
            file_fd = os.open(parts[-1], os.O_RDONLY | os.O_NOFOLLOW | getattr(os, 'O_CLOEXEC', 0), dir_fd=fd)
        except OSError as error:
            raise ValueError('%s is a symlink or cannot be opened' % name) from error
        with os.fdopen(file_fd, 'rb') as handle:
            if not stat.S_ISREG(os.fstat(handle.fileno()).st_mode):
                raise ValueError('%s is not a regular file' % name)
            return handle.read(), os.fstat(handle.fileno()).st_mode & 0o755
    finally:
        os.close(fd)


def _write(root_fd, name, data, mode):
    parts = name.split('/')
    fd = os.dup(root_fd)
    try:
        for part in parts[:-1]:
            try:
                os.mkdir(part, 0o755, dir_fd=fd)
            except FileExistsError:
                pass
            nxt = os.open(part, _DIR, dir_fd=fd)
            os.close(fd)
            fd = nxt
        file_fd = os.open(parts[-1], os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, mode, dir_fd=fd)
        with os.fdopen(file_fd, 'wb') as handle:
            handle.write(data)
            os.fchmod(handle.fileno(), mode)
    finally:
        os.close(fd)


def lay_out(source, release_dir, target, destination):
    """Copy the shipped files of `source`, then the verified terminal for `target` to <destination>/cocolo (0755).

    Symlinks are refused anywhere on the source or destination paths; every file is read (no-follow, by directory descriptors)
    and checked before anything is written."""
    source, destination = Path(os.path.abspath(source)), Path(os.path.abspath(destination))
    if target not in terminal_release.TARGETS:
        raise ValueError('unknown target')
    binary = Path(release_dir) / ('cocolo-terminal-' + target)
    # Verify first: nothing is written when the binary is not the catalogue's.
    terminal_release.verified_bytes(binary, terminal_release.read_catalogue(), target)
    source_fd = _open_chain(source)
    try:
        names = shipped_files(source)
        contents = [(name,) + _read_tracked(source_fd, name) for name in names]  # validate everything before writing
    finally:
        os.close(source_fd)
    # The destination: new, or an existing real empty folder; its parent chain holds no symlink.
    parent_fd = _open_chain(destination.parent)
    try:
        try:
            dest_fd = os.open(destination.name, _DIR, dir_fd=parent_fd)
        except FileNotFoundError:
            dest_fd = None
        except OSError as error:
            raise ValueError('the destination is a symlink or not a folder') from error
        if dest_fd is not None:
            try:
                if os.listdir(dest_fd):
                    raise ValueError('the destination folder is not empty')
            finally:
                os.close(dest_fd)
        else:
            os.mkdir(destination.name, 0o755, dir_fd=parent_fd)
        dest_fd = os.open(destination.name, _DIR, dir_fd=parent_fd)
    finally:
        os.close(parent_fd)
    try:
        for name, data, mode in contents:
            _write(dest_fd, name, data, mode)
    finally:
        os.close(dest_fd)
    terminal_release.install(binary, destination / 'cocolo', target)
    return destination


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('release_dir', type=Path, help='folder with the four cocolo-terminal-<target> builds')
    parser.add_argument('target', choices=terminal_release.TARGETS)
    parser.add_argument('destination', type=Path)
    args = parser.parse_args()
    lay_out(Path(__file__).resolve().parent.parent, args.release_dir, args.target, args.destination)


if __name__ == '__main__':
    main()
