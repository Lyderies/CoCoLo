"""Explicit test-only installed-engine pins; never imported by production."""
import contextlib
import hashlib
import atexit
import ctypes
from pathlib import Path
import shutil
import tempfile
from unittest import mock
import tests.support  # noqa: F401 - bootstrap the fixed package before helper imports
from codex_agents import container_runtime, host_commands as _host_commands, installed_helpers

# The production copy location, kept before any fixture patches it.
_PRODUCTION_COPY_ROOT = _host_commands._copy_root
from codex_agents import collector_client as _collector_client  # noqa: E402
# Computed from the files, never read from the module: this module may first load while a test has patched them.
_REAL_RUNTIME_DIGEST = _collector_client._collector_runtime_digest()
_REAL_PACKAGE_VERSION = _collector_client._package_version()


def _load_fixture_modules():
    """Import the fixture modules under the true identity.

    They bind the package version when first imported; a first import inside a
    test that plays an earlier version would install every fixture as that one.
    """
    with contextlib.ExitStack() as identity:
        for patch in _real_runtime_identity():
            identity.enter_context(patch)
        import tests.test_host_commands  # noqa: F401


def _located(owner):
    """The owner's account and temporary-root policy, as plain patches.

    Unlike a generator context, an abandoned stack of patches is never unwound
    by garbage collection, which would undo these in the middle of another
    fixture's installation when a test leaves a nested fixture's cleanups unrun.
    """
    import os
    stack = contextlib.ExitStack()
    stack.enter_context(mock.patch.object(_host_commands, 'account_home', lambda: owner.home))
    stack.enter_context(mock.patch.object(_host_commands, 'temp_roots', lambda: set()))
    stack.enter_context(mock.patch.dict(os.environ, {'HOME': str(owner.home)}))
    os.environ.pop('CODEX_HOME', None)
    return stack


def _real_runtime_identity():
    """Patches that give every loaded module this package's true runtime digest.

    A fixture is installed lazily, possibly while a test has swapped the digest
    to play an earlier version; the installation must still be of this package.
    """
    import sys
    patches = []
    for name, module in list(sys.modules.items()):
        if module is None or not (name.startswith('codex_agents.') or name in ('cli', 'tests.test_bridge')):
            continue
        for attribute, real in (('COLLECTOR_RUNTIME_DIGEST', _REAL_RUNTIME_DIGEST),
                                ('PACKAGE_VERSION', _REAL_PACKAGE_VERSION)):
            if getattr(module, attribute, real) != real:
                patches.append(mock.patch.object(module, attribute, real))
    return patches


_fixture_workspace = None
_fixture_paths = {}
_fixture_users = set()
_clonefile = getattr(ctypes.CDLL(None, use_errno=True), 'clonefile', None)
if _clonefile is not None:
    _clonefile.argtypes = (ctypes.c_char_p, ctypes.c_char_p, ctypes.c_int)
    _clonefile.restype = ctypes.c_int


def _clone_file(source, target):
    if _clonefile is not None and _clonefile(str(source).encode(), str(target).encode(), 0) == 0:
        return target
    return shutil.copy2(source, target)


def _clone_tree(source, target):
    """Independent files at the same absolute names, using APFS clones when available."""
    shutil.copytree(source, target, symlinks=True, copy_function=_clone_file)


def _fixed_fixture(slot):
    global _fixture_workspace
    if slot in _fixture_paths:
        return _fixture_paths[slot]
    _load_fixture_modules()
    from tests import test_dupd1_service_launch as fixture
    from tests.support import TEMP_ROOT
    from codex_agents import host_commands, host_paths
    from codex_agents.learning_store import LearningState
    from codex_agents.collector_paths import default_state_root
    if _fixture_workspace is None:
        _fixture_workspace = tempfile.TemporaryDirectory(dir=TEMP_ROOT)
    slot_root = Path(_fixture_workspace.name).resolve() / ('fixture' if slot == 0 else f'fixture-{slot}')
    slot_root.mkdir()
    owner = fixture.ServiceLaunchTests()
    owner.base = slot_root / 'working'
    owner.base.mkdir()
    owner.home = owner.base / 'home'
    owner.home.mkdir()
    owner.state = LearningState(owner.base / 'state')
    with contextlib.ExitStack() as identity:
        for patch in _real_runtime_identity():
            identity.enter_context(patch)
        return _install_fixture(slot, slot_root, owner, host_commands, host_paths, LearningState, default_state_root)


def _install_fixture(slot, slot_root, owner, host_commands, host_paths, LearningState, default_state_root):
    try:
        project = owner.installed()
        # A fixture built while another pin is active must not install through
        # that pin's lazy preparation (it would use the outer fixture's home).
        with owner.located(), mock.patch.object(host_paths, 'account_home', lambda: owner.home), \
                mock.patch.object(host_commands, '_copy_root', _PRODUCTION_COPY_ROOT):
            LearningState(default_state_root())
            copy = owner.protected(project)  # Full install and verification, once per process.
            # Include the unlocked pin file in the template. On APFS, the first
            # two workers can race on O_CREAT if a restore leaves it missing.
            with host_commands.pin_runtime_copy(copy):
                pass
        template = slot_root / 'template'
        _clone_tree(owner.base, template)
    except BaseException:
        shutil.rmtree(slot_root)
        raise
    _fixture_paths[slot] = (owner, project, copy, template)
    return _fixture_paths[slot]


FIXTURE_AUTHORITY_ENV = 'COCOLO_TEST_FIXTURE_AUTHORITY'
_SHARED_SLOT = 99  # Never handed out by _reset_fixed_fixture, which takes the lowest free slot.


def shared_fixture_authority():
    """D1758: one installed fixture for the fresh CLI processes of a test class, built once per process.

    Every fresh CLI of dispatch_cli_fixture otherwise installs and verifies its own full runtime (about 3.6 s
    unloaded on Linux, where no APFS clone exists; the bytecode compile alone is 1.3 s). A test that starts several
    CLIs passes this authority in FIXTURE_AUTHORITY_ENV; each child then selects the already installed copy through
    the same `authority` path the nested helper processes use, still verified by production code. Nothing is patched
    in this process.
    """
    import json
    owner, project, _copy, _template = _fixed_fixture(_SHARED_SLOT)
    return json.dumps({'home': str(owner.home), 'project': str(project)})


def _reset_fixed_fixture(case):
    # Nested unittest fixtures share process-wide patches in stack order, but
    # need independent installations. Reuse only a slot whose owner finished.
    slot = 0
    while slot in _fixture_users:
        slot += 1
    _fixture_users.add(slot)
    case.addCleanup(_fixture_users.discard, slot)
    owner, project, copy, template = _fixed_fixture(slot)
    shutil.rmtree(owner.base)
    _clone_tree(template, owner.base)
    return owner, project, copy


@atexit.register
def _clear_fixed_fixture():
    if _fixture_workspace is not None:
        _fixture_workspace.cleanup()


def pin_engine(case, path=None):
    if path is None:
        folder = case.enterContext(tempfile.TemporaryDirectory())
        path = Path(folder).resolve() / 'podman'
        path.write_text('#!/bin/sh\nexit 99\n')
        path.chmod(0o700)
    path = str(path)
    case.enterContext(mock.patch.object(container_runtime, 'PODMAN_PATHS', (path,)))
    case.enterContext(mock.patch.dict(installed_helpers.ENGINE_DIGESTS,
                                    {path: hashlib.sha256(Path(path).read_bytes()).hexdigest()}))
    return path


def engine_bootstrap(path):
    """Literal trusted pins in a test child, never a runtime environment bypass."""
    digest = hashlib.sha256(Path(path).read_bytes()).hexdigest()
    root = str(Path(container_runtime.__file__).parent.parent)
    return (f'import sys; sys.path.insert(0, {root!r}); '
            'from codex_agents import container_runtime as cr, installed_helpers; '
            f'cr.PODMAN_PATHS = ({str(path)!r},); '
            f'installed_helpers.ENGINE_DIGESTS = {{{str(path)!r}: {digest!r}}}; ')


def protected_runtime(test):
    """A real verified copy for tests of otherwise unregistered source workers."""
    _load_fixture_modules()
    from tests import test_dupd1_service_launch as fixture
    from codex_agents import installed_helpers
    owner = fixture.ServiceLaunchTests()
    owner.setUp()
    test.addCleanup(owner.doCleanups)
    project = owner.installed()
    copy = owner.protected(project)
    test.enterContext(_located(owner))
    test.enterContext(mock.patch.object(installed_helpers, 'RUNTIME_ROOT', copy / '.codex/orchestration'))
    return copy


def pin_installed_runtime_processes(case, project):
    """Real installed trust, with only the disposable account location substituted.

    Carry the ServiceLaunchTests location seam into this fixture's exact installed
    CLI, protected helpers and backup tool. Selection, manifests, digests and pins
    remain production code; no source helper is substituted for an installed one.
    """
    import subprocess
    import sys
    from tests import test_dupd1_service_launch as fixture
    from tests.support import REPOSITORY_ROOT

    owner = fixture.ServiceLaunchTests()
    owner.setUp()
    case.addCleanup(owner.doCleanups)
    copy = owner.protected(project)
    case.enterContext(_located(owner))
    installed = project / '.codex/orchestration'
    protected = copy / '.codex/orchestration'
    backup = REPOSITORY_ROOT / 'scripts/backup_installed_project.py'
    entries = {str(root / name): str(root)
               for root in (installed, protected)
               for name in ('cli.py', 'collector_host.py', 'project_host.py')}
    entries[str(backup)] = str(installed)
    # D1758: each installed program runs as a fresh interpreter and sees only the located account (the bootstrap
    # below), never the in-process patches. Give that account the prepared, empty 0700 owner state the session guard
    # needs, as a fresh runner account has none; without it the guard refuses the collector start
    # ("cannot rule out a session"), as it does for any account without state.
    state = owner.home
    for folder in ('.local', 'state', 'codex-agents'):
        state = state / folder
        state.mkdir(mode=0o700, exist_ok=True)
    bootstrap = owner.base / 'installed-location.py'
    bootstrap.write_text(
        'import os, runpy, subprocess, sys\n'
        'from pathlib import Path\n'
        f'entries = {entries!r}\n'
        f'bootstrap = {str(bootstrap)!r}\n'
        'entry = sys.argv[1]\n'
        'sys.argv = sys.argv[1:]\n'
        'sys.path.insert(0, entries[entry])\n'
        'from codex_agents import host_commands\n'
        f'host_commands.account_home = lambda: Path({str(owner.home)!r})\n'
        'host_commands.temp_roots = lambda: set()\n'
        'from codex_agents import host_paths\n'
        f'host_paths.account_home = lambda: Path({str(owner.home)!r})\n'
        f'os.environ["HOME"] = {str(owner.home)!r}\n'
        'os.environ.pop("CODEX_HOME", None)\n'
        'popen, execv = subprocess.Popen, os.execv\n'
        'def command(argv):\n'
        '    if not isinstance(argv, (list, tuple)) or not argv or argv[0] != sys.executable:\n'
        '        return argv\n'
        '    if "-c" in argv or "-m" in argv:\n'
        '        return argv\n'
        '    for index, value in enumerate(argv):\n'
        '        if str(value) in entries:\n'
        '            return [sys.executable, "-I", "-B", "-S", "-X", "pycache_prefix=/dev/null", bootstrap, *argv[index:]]\n'
        '    return argv\n'
        'subprocess.Popen = lambda argv, *a, **kw: popen(command(argv), *a, **kw)\n'
        'os.execv = lambda path, argv: execv(path, command(argv))\n'
        'runpy.run_path(entry, run_name="__main__")\n'
    )
    popen = subprocess.Popen

    def start(command, *args, **kwargs):
        if (isinstance(command, (list, tuple)) and command and command[0] == sys.executable
                and '-c' not in command and '-m' not in command):
            for index, value in enumerate(command):
                if str(value) in entries:
                    command = [sys.executable, '-I', '-B', '-S', '-X', 'pycache_prefix=/dev/null',
                               str(bootstrap), *command[index:]]
                    break
        return popen(command, *args, **kwargs)

    case.enterContext(mock.patch.object(subprocess, 'Popen', start))
    return copy


def pin_helpers(case, *, digests=None, root=None, authority=None):
    """Install real fixture copies; retain the unpatched production selector.

    Only account location and temporary-root policy are test seams. Bare fixture
    projects are installed lazily at the copy lookup, before selection verifies
    their manifest, binding, full runtime digest, bytecode and shared pin.
    """
    import sys
    from tests.support import ORCHESTRATION_ROOT, REPOSITORY_ROOT
    case.enterContext(mock.patch.object(sys, 'path', [*sys.path, str(REPOSITORY_ROOT.parents[1] / 'scripts')]))
    _load_fixture_modules()
    from tests import test_dupd1_service_launch as fixture
    from tests.test_host_commands import install_package
    from codex_agents import host_commands, host_paths
    # Each patch context restores exactly its caller's selection, including
    # a surrounding fixture or a caller-supplied override.
    source = ORCHESTRATION_ROOT if root is None else Path(root)
    if digests is not None:
        for name, digest in digests.items():
            installed_helpers.checked_digest(source / name, digest)
    if source != ORCHESTRATION_ROOT:
        raise ValueError('custom bodies require an explicit caller-specific test double')
    if authority is None:
        owner, project, copy = _reset_fixed_fixture(case)
    else:
        owner = fixture.ServiceLaunchTests()
        owner.setUp()
        case.addCleanup(owner.doCleanups)
        owner.home = Path(authority['home'])
        project = Path(authority['project'])
        copy = owner.protected(project)
    case.enterContext(_located(owner))
    case.enterContext(mock.patch.object(host_paths, 'account_home', lambda: owner.home))
    from codex_agents.learning_store import LearningState
    from codex_agents.collector_paths import default_state_root
    LearningState(default_state_root())
    runtime = copy / '.codex/orchestration'
    case.enterContext(mock.patch.object(installed_helpers, 'RUNTIME_ROOT', runtime))
    original = host_commands._copy_root
    prepared = {project}
    preparing = set()

    def prepare(root, digest, environ):
        root = Path(root).resolve()
        # A test playing an earlier version swaps the recorded digest; the only
        # copy that exists is this package's own, so its lookup stands for it.
        digest = _REAL_RUNTIME_DIGEST
        target = original(root, digest, environ)
        if root not in prepared and root not in preparing and not target.exists():
            # Only disposable test projects may acquire fixture authority.
            if not root.is_relative_to(Path(tempfile.gettempdir()).resolve()):
                return target
            preparing.add(root)
            try:
                if not (root / host_commands.MANIFEST_RELATIVE).exists():
                    install_package(root)
                owner.protected(root)
                prepared.add(root)
            finally:
                preparing.remove(root)
        return target

    case.enterContext(mock.patch.object(host_commands, '_copy_root', prepare))
    return runtime


def helper_process_command(command, *, digests=None):
    """Carry literal fixture pins across isolated Python launches, never via env.

    Only the three exact source service entries are wrapped. Arbitrary project
    scripts, Python -c/-m programs, engines and protected installed copies retain
    their original command and production enforcement.
    """
    import os
    import sys
    from tests.support import ORCHESTRATION_ROOT
    if not isinstance(command, (list, tuple)) or not command or command[0] != sys.executable:
        return command
    if '-c' in command or '-m' in command:
        return command
    root = ORCHESTRATION_ROOT.resolve()
    entries = {str(root / name) for name in ('cli.py', 'collector_host.py', 'project_host.py')}
    def fixture_entry(value):
        path = Path(os.fspath(value))
        return (str(path) in entries or
                path.name in ('cli.py', 'collector_host.py', 'project_host.py')
                and path.parent.name == 'orchestration'
                and path.is_relative_to(Path(os.environ.get('HOME', '/nonexistent')) / '.codex/agent-orchestration'))

    index = next((i for i, value in enumerate(command) if fixture_entry(value)), None)
    if index is None:
        return command
    if digests is None:
        names = ('cli.py', 'collector_host.py', 'project_host.py',
                 'codex_agents/signature_process.py', 'codex_agents/process_tree.py')
        digests = {name: hashlib.sha256((root / name).read_bytes()).hexdigest() for name in names}
    from codex_agents import host_commands
    bound = host_commands.bound_project_root(installed_helpers.RUNTIME_ROOT)
    authority = None if bound is None else {'home': str(host_commands.account_home()), 'project': str(bound)}
    bootstrap = (f'import os,sys; fixture_env=dict(os.environ); sys.path.insert(0, {str(Path(__file__).resolve().parent.parent)!r}); '
                 'from tests.helper_pins import _run_helper_process; '
                 'os.environ.clear(); os.environ.update(fixture_env); '
                 f'_run_helper_process({digests!r}, {authority!r})')
    return [*command[:index], '-c', bootstrap, *command[index:]]


def pin_helper_processes(case, *, digests=None, authority=None):
    """Opt in a fixture's CLI, collector exec and subsequent helper selections."""
    import os
    import subprocess
    root = pin_helpers(case, digests=digests, authority=authority)
    if digests is None:
        names = ('cli.py', 'collector_host.py', 'project_host.py',
                 'codex_agents/signature_process.py', 'codex_agents/process_tree.py')
        digests = {name: hashlib.sha256((root / name).read_bytes()).hexdigest() for name in names}
    from codex_agents import project_host_client
    popen, execv, spawn = subprocess.Popen, os.execv, os.posix_spawn

    def start(command, *args, **kwargs):
        return popen(helper_process_command(command, digests=digests), *args, **kwargs)

    def replace(path, command):
        return execv(path, helper_process_command(command, digests=digests))

    def spawn_service(path, command, env, **kwargs):
        return spawn(path, helper_process_command(command, digests=digests), env, **kwargs)

    def project_entry(_entry, project):
        return installed_helpers.protected_helper('project_host.py', project)

    case.enterContext(mock.patch.object(project_host_client, '_service_entry', project_entry))
    case.enterContext(mock.patch.object(os, 'posix_spawn', spawn_service))
    case.enterContext(mock.patch.object(subprocess, 'Popen', start))
    case.enterContext(mock.patch.object(os, 'execv', replace))
    return root


def _run_helper_process(digests, authority=None):
    import runpy
    import sys
    import unittest
    case = unittest.TestCase()
    pin_helper_processes(case, digests=digests, authority=authority)
    sys.argv = sys.argv[1:]
    entry = Path(sys.argv[0])
    installed_helpers.checked_digest(entry, digests.get(entry.name))
    try:
        runpy.run_path(str(entry), run_name='__main__')
    finally:
        case.doCleanups()


def helper_bootstrap():
    """Literal source-fixture pins for the two detached bridge test drivers."""
    from tests.support import ORCHESTRATION_ROOT
    names = ('cli.py', 'collector_host.py', 'project_host.py',
             'codex_agents/signature_process.py', 'codex_agents/process_tree.py')
    digests = {name: hashlib.sha256((ORCHESTRATION_ROOT / name).read_bytes()).hexdigest() for name in names}
    return (f'import os,sys,unittest,atexit; _fixture_env=dict(os.environ); '
            f'sys.path.insert(0, {str(Path(__file__).resolve().parent.parent)!r}); '
            'from tests.helper_pins import pin_helpers; '
            'os.environ.clear(); os.environ.update(_fixture_env); '
            '_fixture_case=unittest.TestCase(); '
            f'pin_helpers(_fixture_case, digests={digests!r}); '
            'atexit.register(_fixture_case.doCleanups)\n')
