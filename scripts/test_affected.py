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
            'scripts/test-budget-debt-0850.json', 'scripts/test-ci-only.json',
            'scripts/test-budget-policy.json')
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


# Non-Python files that cannot change product or test behaviour by location: they select only the test
# modules whose source names them (owner process 2026-12-03, coordinator T-FAST 1(b)).
INERT_DIRECTORIES = ('docs/', 'measurements/', 'images/', 'reviews/')
WORKFLOWS = '.github/'


def inert_change(name):
    """Documentation, run evidence and notes: docs/, measurements/, images/, reviews/, or a top-level non-code file."""
    if name.startswith(INERT_DIRECTORIES):
        return True
    return '/' not in name and PurePosixPath(name).suffix in ('.md', '.txt', '.json') and not name.startswith('requirements')


def workflow_change(name):
    return name.startswith(WORKFLOWS)


def readers(path, tokens):
    """True when the test module's source names any token (a file it reads, or the .github folder)."""
    try:
        text = Path(path).read_text()
    except OSError:
        return False
    return any(token in text for token in tokens)


_IDENTIFIER = re.compile(r'[A-Za-z_][A-Za-z0-9_]*')


_IMPORT_LINES = re.compile(r'^[ \t]*(?:from[ \t]+[\w.]+[ \t]+import[ \t]*(?:\([^)]*\)|[^\n]*)|import[ \t]+[^\n]*)', re.M)
_FILE_NAMES = re.compile(r'[A-Za-z0-9_]+\.py\b')


def _references(text):
    """Identifiers on import lines, plus every *.py file name the text mentions."""
    found = set()
    for statement in _IMPORT_LINES.findall(text):
        found.update(_IDENTIFIER.findall(statement))
    found.update(_FILE_NAMES.findall(text))
    return found


def reference_index(root, candidates):
    """token -> files whose import lines name it or whose text names it as a *.py file."""
    index = {}
    for candidate in candidates:
        try:
            text = (Path(root) / candidate).read_text(errors='replace')
        except OSError:
            continue
        for token in _references(text):
            index.setdefault(token, set()).add(candidate)
    return index


def import_referrers(index, names):
    """Python files that import (or name by file) any of `names`, transitively: the static import graph of
    new or never-recorded Python files. A module is matched by its stem on an import line, or by its file
    name anywhere (scripts started by path)."""
    found, frontier = set(), list(names)
    while frontier:
        path = PurePosixPath(frontier.pop())
        stem = path.parent.name if path.stem == '__init__' else path.stem
        for candidate in index.get(stem, set()) | index.get(path.name, set()):
            if candidate not in found and candidate != path.as_posix():
                found.add(candidate)
                frontier.append(candidate)
    return found


# T-FAST review r2: correct over narrow. A static import graph cannot prove what reads files as folders (test
# helpers that list test names, installers copying the package, hash manifests, source guards), so a never-recorded
# Python file anywhere forces the full set. The one exception is a brand-new test module file that nothing imports:
# no other test can be affected by it, so it runs itself (if anything imports it, the full set runs).


def python_files(root):
    """Every Python file under the repository (no Git call), repository-relative."""
    root = Path(root)
    return sorted(path.relative_to(root).as_posix() for path in root.rglob('*.py')
                  if '.git' not in path.relative_to(root).parts and '__pycache__' not in path.parts)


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


# Per-module registries: an entry decides only its own module's stage or layer (its guards and budget), and every
# run's preflight validates the whole file; a change selects the modules whose entries changed (T-FAST follow-up).
ENTRY_REGISTRIES = ('scripts/test-layers.json', 'scripts/test-stages.json')


def changed_entries(root, merged, name):
    """Module keys whose entry differs between `merged` and the working tree (added, removed or changed)."""
    try:
        old = json.loads(git(root, 'show', f'{merged}:{name}'))
    except subprocess.CalledProcessError:
        old = {}  # the registry is new on this branch
    path = Path(root) / name
    new = json.loads(path.read_text()) if path.exists() else {}
    if not isinstance(old, dict) or not isinstance(new, dict):
        raise ValueError(name + ' is not an object')
    return {key for key in set(old) | set(new) if old.get(key) != new.get(key)}


def own_base(root, base):
    """The merge-base of BASE and HEAD: an integration tip that moved on after the branch started must not
    count other builders' changes as this branch's (coordinator T-FAST 1(b))."""
    return git(root, 'merge-base', base, 'HEAD').strip()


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
        merged = own_base(root, base)
        mine = changed_files(root, merged)
        mine.update(set(git(root, 'ls-files', '--others', '--exclude-standard', '-z').split('\0')) - {''})
        # Python changed since the map was recorded counts too, so an older map cannot hide dependencies;
        # non-Python files count only from this branch's own diff (they are classified, not mapped).
        changed = mine | {name for name in changed_files(root, commit) if name.endswith('.py')}
    except (OSError, subprocess.CalledProcessError) as error:
        return full('cannot determine changed files: ' + str(error))
    entries = {}
    for name in ENTRY_REGISTRIES:
        if name in mine:
            try:
                for key in changed_entries(root, merged, name):
                    entries.setdefault(key, []).append(name)
            except (OSError, ValueError, subprocess.CalledProcessError) as error:
                return full(f'cannot compare {name}: {error}')
    seen = {name for files in modules.values() for name in files}
    uncertain, unrecorded, named = [], [], {}
    for name in sorted(changed):
        if name.endswith('.py') and name not in seen:
            unrecorded.append(name)
        elif name.endswith('.py') or metadata_change(name) or (name in ENTRY_REGISTRIES and name in mine):
            continue
        elif workflow_change(name):
            named[name] = ('.github', PurePosixPath(name).name)
        elif inert_change(name):
            named[name] = (PurePosixPath(name).name,)
        elif name.endswith('.md') and not name.startswith('tests/'):
            continue
        else:
            # Coverage sees only Python: fixtures, JSON, shell, config and code-side files may change any test (review HIGH-1).
            uncertain.append('changed non-Python file: ' + name)
    if uncertain:
        return {module: ['full run: ' + reason for reason in uncertain] for module in sources}, uncertain
    # New or never-recorded Python files: only a brand-new test module nothing imports runs alone (see above).
    test_sources = set(sources.values())
    if unrecorded:
        index = reference_index(root, python_files(root))
        for name in unrecorded:
            importers = import_referrers(index, [name]) - {name}
            if name in test_sources and not importers:
                continue  # selected below as 'changed or new test module'
            reason = 'changed Python file was never recorded: ' + name
            if importers:
                reason += ' (imported by ' + ', '.join(sorted(importers)[:3]) + ')'
            uncertain.append(reason)
    if uncertain:
        return {module: ['full run: ' + reason for reason in uncertain] for module in sources}, uncertain
    python_changed = any(name.endswith('.py') for name in changed)
    # A child process runs product or script code, never another test module: a change to test modules
    # alone does not select the reduced-environment modules (T-FAST 1(b)).
    code_changed = any(name.endswith('.py') and not PurePosixPath(name).name.startswith('test_') for name in changed)
    selected = {}
    for module, source in sorted(sources.items()):
        reasons = []
        if python_changed and module in opaque:
            reasons.append('opaque in the coverage map (failed under coverage): any Python change')
        if code_changed and reduced_env_children(root / source):
            reasons.append('starts children with a reduced environment (unmeasured): any Python change')
        if source in changed:
            reasons.append('changed or new test module: ' + source)
        elif module not in modules:
            # T-FAST 1(b): a module added after the map was recorded has no recorded dependencies; it runs
            # itself instead of forcing the whole suite (refresh the map to narrow this).
            reasons.append('module missing from coverage map (runs itself): ' + module)
        reasons += ['executed changed file: ' + name for name in sorted(changed & set(modules.get(module, [])))]
        reasons += [f'its entry changed in {name}' for name in entries.get(module, [])]
        reasons += ['reads changed test metadata: ' + name
                    for name in reads_metadata(root / source, sorted(filter(metadata_change, changed)))]
        reasons += ['names changed ' + ('workflow' if workflow_change(name) else 'document') + ': ' + name
                    for name, tokens in sorted(named.items()) if readers(root / source, tokens)]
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
