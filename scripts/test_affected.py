"""Executed-file dependencies for the test runner (stdlib plus optional coverage.py)."""
from __future__ import annotations

import json
from pathlib import Path, PurePosixPath
import re
import subprocess
import sys


CACHE = '.cocolo-test-cache/coverage-map.json'
# Run-control metadata the preflight of EVERY run validates (so a broken edit still fails the affected run itself):
# a change selects the test modules that read the file, not the whole suite (T-FAST, owner 2026-12-03).
METADATA = ('scripts/test-timings.json', 'scripts/test-requirements.json', 'scripts/test-budget-debt.json',
            'scripts/test-budget-debt-0850.json', 'scripts/test-ci-only.json')
METADATA_DIRECTORY = 'tests/requirements/'


def shared_cache(root):
    """The coverage map kept in the repository's common Git directory, shared by all of its worktrees.

    Read from files only (a worktree's .git file names its gitdir, whose commondir names the shared one)."""
    dotgit = Path(root) / '.git'
    try:
        if dotgit.is_dir():
            common = dotgit
        else:
            gitdir = Path(dotgit.read_text().split('gitdir:', 1)[1].strip())
            gitdir = gitdir if gitdir.is_absolute() else (Path(root) / gitdir)
            pointer = gitdir / 'commondir'
            common = (gitdir / pointer.read_text().strip()) if pointer.is_file() else gitdir
    except (OSError, IndexError):
        return None
    return common.resolve() / 'cocolo-test-cache' / 'coverage-map.json'


def map_path(root):
    """This worktree's map if present, else the shared one (one refresh serves every worktree)."""
    local = Path(root) / CACHE
    if local.exists():
        return local
    shared = shared_cache(root)
    return shared if shared is not None and shared.exists() else local


def metadata_change(name):
    return name in METADATA or (name.startswith(METADATA_DIRECTORY) and name.endswith('.json'))


def reads_metadata(path, names):
    try:
        text = Path(path).read_text()
    except OSError:
        return []
    return [name for name in names if (METADATA_DIRECTORY.rstrip('/') if name.startswith(METADATA_DIRECTORY)
                                       else PurePosixPath(name).name) in text]


def git(root, *args):
    return subprocess.run(['git', *args], cwd=root, check=True,
                          capture_output=True, text=True).stdout


def changed_files(root, base):
    # BASE to the working tree includes staged and unstaged edits; add new files too.
    return set(git(root, 'diff', '--name-only', '--no-renames', '-z', base, '--').split('\0')) - {''}


_REDUCED_ENV = re.compile(r'env\s*=\s*\{(?![^}]*\*\*)')


def reduced_env_children(path):
    """True when a test starts children with an env dict that drops the coverage variable (review MED-1)."""
    try:
        return bool(_REDUCED_ENV.search(Path(path).read_text()))
    except OSError:
        return False  # a deleted test module has no children to measure


def affected(root, base, sources):
    """Return module -> selection reasons, plus reasons requiring the whole suite."""
    def full(reason):
        return {module: ['full run: ' + reason] for module in sources}, [reason]

    try:
        record = json.loads(map_path(root).read_text())
        commit, modules = record['commit'], record['modules']
        if not isinstance(commit, str) or not re.fullmatch(r'[0-9a-f]{40,64}', commit):
            raise ValueError('invalid commit')
        if not isinstance(modules, dict) or not modules:
            raise ValueError('missing module dependencies')
        opaque = record.get('opaque', [])
        if not isinstance(opaque, list) or not all(isinstance(name, str) for name in opaque):
            raise ValueError('invalid opaque module list')
        for module, files in modules.items():
            if not isinstance(files, list) or (not files and module not in opaque):
                raise ValueError('missing dependencies for ' + module)
            for name in files:
                if (not isinstance(name, str) or not name or PurePosixPath(name).is_absolute()
                        or '..' in PurePosixPath(name).parts):
                    raise ValueError('invalid repository-relative dependency')
    except (OSError, ValueError, KeyError, TypeError) as error:
        return full('no usable coverage map: ' + str(error))
    try:
        git(root, 'merge-base', '--is-ancestor', commit, 'HEAD')
    except subprocess.CalledProcessError:
        return full('coverage map commit is not an ancestor of HEAD: ' + commit)
    except OSError as error:
        return full('cannot check coverage map ancestry: ' + str(error))
    try:
        changed = changed_files(root, base) | changed_files(root, commit)
        changed.update(set(git(root, 'ls-files', '--others', '--exclude-standard', '-z').split('\0')) - {''})
    except (OSError, subprocess.CalledProcessError) as error:
        return full('cannot determine changed files: ' + str(error))
    seen = {name for files in modules.values() for name in files}
    uncertain = []
    for name in sorted(changed):
        if name.endswith('.py') and name not in seen:
            uncertain.append('changed Python file was never recorded: ' + name)
        elif metadata_change(name):
            continue
        elif not name.endswith('.py') and not (name.endswith('.md') and not name.startswith('tests/')):
            # Coverage sees only Python: fixtures, JSON, shell, config and CI files may change any test (review HIGH-1).
            uncertain.append('changed non-Python file: ' + name)
    for module, source in sources.items():
        if module not in modules and source not in changed:
            uncertain.append('module missing from coverage map: ' + module)
    if uncertain:
        return {module: ['full run: ' + reason for reason in uncertain] for module in sources}, uncertain
    python_changed = any(name.endswith('.py') for name in changed)
    selected = {}
    for module, source in sorted(sources.items()):
        reasons = []
        if python_changed and module in opaque:
            reasons.append('opaque in the coverage map (failed under coverage): any Python change')
        if python_changed and reduced_env_children(root / source):
            reasons.append('starts children with a reduced environment (unmeasured): any Python change')
        if source in changed:
            reasons.append('changed or new test module: ' + source)
        reasons += ['executed changed file: ' + name for name in sorted(changed & set(modules.get(module, [])))]
        reasons += ['reads changed test metadata: ' + name
                    for name in reads_metadata(root / source, sorted(filter(metadata_change, changed)))]
        if reasons:
            selected[module] = reasons
    return selected, []


class CoverageRecorder:
    """Keep each worker's subprocess data together, then union split module fragments."""

    def __init__(self, root, directory, modules):
        # Ordinary runs never import or start coverage.
        import coverage
        self.coverage = coverage
        self.root, self.directory = root.resolve(), directory / 'coverage'
        self.directory.mkdir()
        self.dependencies = {module: set() for module in modules}
        self.opaque = set()
        self.bootstrap = self.directory / 'worker.py'
        self.bootstrap.write_text(
            'import sys\n' + f'sys.path.insert(0, {str(root / "scripts")!r})\n'
            'from test_worker import main\nraise SystemExit(main())\n')

    def command(self, folder, names):
        directory = self.directory / folder.name
        directory.mkdir()
        config = directory / 'coverage.ini'
        config.write_text('[run]\npatch = subprocess\nparallel = true\n'
                          f'data_file = {directory / ".coverage"}\ninclude = {self.root}/*\n')
        return [sys.executable, '-B', '-m', 'coverage', 'run', '--rcfile', str(config),
                str(self.bootstrap), *names]

    def collect(self, folder, module):
        directory = self.directory / folder.name
        measured = self.coverage.Coverage(data_file=str(directory / '.coverage'), config_file=False)
        measured.combine(data_paths=[str(directory)], strict=True)
        data = measured.get_data()
        for filename in data.measured_files():
            try:
                relative = Path(filename).resolve().relative_to(self.root).as_posix()
            except ValueError:
                continue
            if data.lines(filename):
                self.dependencies[module].add(relative)

    def write(self, commit, seconds):
        missing = [module for module, files in self.dependencies.items() if not files and module not in self.opaque]
        if missing:
            raise ValueError('no recorded files for: ' + ', '.join(sorted(missing)))
        destination = self.root / CACHE
        text = json.dumps({'commit': commit, 'recording_seconds': seconds,
                           'opaque': sorted(self.opaque),
                           'modules': {key: sorted(files) for key, files in self.dependencies.items()}},
                          indent=1, sort_keys=True) + '\n'
        shared = shared_cache(self.root)
        for target in [destination] + ([shared] if shared is not None else []):
            target.parent.mkdir(parents=True, exist_ok=True)
            temporary = target.with_suffix('.tmp')
            temporary.write_text(text)
            temporary.replace(target)
        return destination
