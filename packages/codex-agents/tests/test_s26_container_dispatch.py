"""S26: real launch, network and custody code with injected engines only."""
from dataclasses import replace
import contextlib
import fcntl
import importlib.util
import io
import json
import os
from pathlib import Path
import re
import sys
from types import SimpleNamespace
import time
import threading
import unittest
from unittest import mock

import tests.support  # noqa: F401
from test_framework import requirements
from tests.login_identity_support import PLACEHOLDER, observed_sign_in
from tests import golive_native_paths
from tests.helper_pins import pin_engine
from tests.test_container_launch_journal import deadline_ms, fake_launcher
from tests.test_run_network import FakeNetPodman
from tests.test_golive_activation import launch_module_definitions, launch_namespace_imports
from codex_agents import bridge, container_launch, health_containers, run_network
from codex_agents import container_runtime as cr
from codex_agents.adapters.codex import CodexAdapter
from codex_agents.adapters.claude import ClaudeAdapter
from codex_agents.login_store import LoginStore
from codex_agents.launch_journal import LaunchJournal
from codex_agents.owned_execution import OwnedExecutionKey, OwnedExecutionRegistry


SEAM_NAMES = ('launcher_for', 'ContainerLauncher')


def launcher_seam_references(path, *roots):
    """GL-ACT-2: every way a module could reach `launcher_for` or `ContainerLauncher`, as (relative path, form, ...).
    A plain call is ('call', positional count, keyword names) so its arguments can be checked; anything else is
    reported by form: an imported name or alias, a reference that is not the callee of a call, or a string naming
    the seam (getattr, setattr, vars)."""
    import ast
    relative = next(str(path.relative_to(root)) for root in roots if path.is_relative_to(root))
    tree = ast.parse(path.read_text(encoding='utf-8'))
    hits, callees = [], set()

    def named(node):
        return getattr(node, 'attr', getattr(node, 'id', None))
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and named(node.func) in SEAM_NAMES:
            callees.add(id(node.func))
            hits.append((relative, 'call' if named(node.func) == 'launcher_for' else 'construct', len(node.args),
                         [keyword.arg for keyword in node.keywords]))
    for node in ast.walk(tree):
        if isinstance(node, (ast.Name, ast.Attribute)) and named(node) in SEAM_NAMES and id(node) not in callees:
            hits.append((relative, 'reference', named(node)))
        elif isinstance(node, ast.alias) and node.name.rsplit('.', 1)[-1] in SEAM_NAMES:
            hits.append((relative, 'import', node.name, node.asname))
        elif isinstance(node, ast.Constant) and node.value in SEAM_NAMES:
            hits.append((relative, 'string', node.value))
    return hits


PROBE = 'probe_s26_container.py'
SEAM_MODULE = 'container_launch'
OWN_PACKAGES = ('codex_agents',)
NAME_LOOKUPS = ('getattr', 'setattr', 'delattr', 'hasattr')
NAMESPACES = ('globals', 'locals', 'vars', 'dir')
MODULE_LOADERS = ('import_module', '__import__', 'clone_module', 'reload', 'find_spec', 'spec_from_file_location',
                  'run_path', 'run_module')
REFLECTIVE_ATTRIBUTES = ('__dict__', '__globals__', '__subclasses__', '__closure__')
# The reviewed computed loads/lookups that exist today (U1 fix round 1), plus N094's private-folder validator.
# None reaches a launcher seam; a new access fails the pin until it is reviewed and added here.
REVIEWED_COMPUTED_ACCESS = [
    ('codex_agents/adapters/runner_transport.py', 'computed-import', 'sys.modules.get(_SEAM_MODULE)'),
    ('codex_agents/collector_exit.py', 'computed-import', 'sys.modules.get(module_name)'),
    ('codex_agents/contained_custody.py', 'module-use', 'container_launch._require_private_folder'),
    ('codex_agents/process_tree.py', 'computed-import', 'sys.modules.get(spec.name)'),
    ('codex_agents/result_persistence.py', 'computed-lookup', 'getattr(memory_holds, operation)'),
    ('attest.py', 'computed-import', "importlib.import_module(f'codex_agents.{name}')"),
    ('cocolo_conformance.py', 'computed-import', 'importlib.import_module(module)'),
    ('cocolo_standard.py', 'computed-import', "importlib.import_module(package + '.' + name)"),
    ('linux_limits_check.py', 'computed-import',
     "importlib.util.spec_from_file_location(name, target / '__init__.py')"),
    ('linux_limits_check.py', 'computed-import', "importlib.import_module(name + '.container_runtime')"),
    # D1768 (owner Q1722b; D1727 both reviewers SAFE): D1707 probe-copy helper load and D1710 test worker fixed targets.
    ('linux_limits_check.py', 'computed-import', "importlib.import_module(cr.__package__ + '.installed_helpers')"),
    # D1771 (owner Q1770): D1735 LL-2 admission_binding loads the fixed git_admission module of the probe copy.
    ('linux_limits_check.py', 'computed-import', "importlib.import_module(package + '.git_admission')"),
    ('setup_wizard/effects.py', 'computed-import',
     'importlib.util.spec_from_file_location(name, path, loader=SourceOnly(name, str(path)))'),
    ('setup_wizard/inproc.py', 'computed-import', 'importlib.machinery.PathFinder.find_spec(name, path)'),
    ('setup_wizard/inproc.py', 'computed-import', 'importlib.import_module(name)'),
    ('test_worker.py', 'computed-import', 'importlib.machinery.PathFinder.find_spec(name, path)'),
    ('test_worker.py', 'computed-import', 'sys.modules.get(name)'),
]


def seam_dynamic_access(path, *roots):
    """GL-ACT-2, U1 fix round 1 (M1): the computed ways to reach the seam without writing its name, as
    (relative path, form, source). To call `launcher_for` or `ContainerLauncher` by a computed name a module needs the
    launch module object, which it can get only:
    - by its literal name (an import, `pkg.container_launch`, a 'container_launch' string): then that object may only
      be read as `<module>.<literal public name>` ('module-use' otherwise: getattr/vars/__dict__ on it, an alias, an
      argument, a write such as `container_launch.SETTINGS = ...`, a private name; 'names-module' for any other
      string naming it; 'star-import');
    - or by a computed name: a module loader or `sys.modules` with a non-literal name ('computed-import'), a
      non-literal getattr/setattr/delattr/hasattr on one of this repository's own modules ('computed-lookup'),
      globals()/locals()/vars()/dir() in a module that holds the launch module, or __dict__/__globals__-style
      reflection on an own module ('namespace').
    Every such form is reported; the test pins the reviewed existing ones exactly, so any new one fails. A static scan,
    not a proof of Python reachability: it covers the named forms above."""
    import ast
    relative = next(str(path.relative_to(root)) for root in roots if path.is_relative_to(root))
    tree = ast.parse(path.read_text(encoding='utf-8'))
    parent = {id(child): node for node in ast.walk(tree) for child in ast.iter_child_nodes(node)}
    imported, own, module_names, reached, hits = set(), set(), set(), [], []

    def names_module(value):
        return isinstance(value, str) and (value == SEAM_MODULE or value.endswith('.' + SEAM_MODULE))

    def root(node):
        while isinstance(node, (ast.Attribute, ast.Subscript)):
            node = node.value
        return node.id if isinstance(node, ast.Name) else None

    def literal(node):
        return isinstance(node, ast.Constant) and isinstance(node.value, str)

    def sys_modules(node):
        return isinstance(node, ast.Attribute) and node.attr == 'modules' and root(node) == 'sys'

    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                bound = alias.asname or alias.name.split('.')[0]
                imported.add(bound)
                if alias.name.split('.')[0] in OWN_PACKAGES:
                    own.add(bound)
                if alias.asname and names_module(alias.name):
                    module_names.add(bound)
        elif isinstance(node, ast.ImportFrom):
            source = node.module or ''
            ours = bool(node.level) or source.split('.')[0] in OWN_PACKAGES
            for alias in node.names:
                if alias.name == '*':
                    if ours or names_module(source):
                        hits.append((relative, 'star-import', '.' * node.level + source))
                    continue
                bound = alias.asname or alias.name
                imported.add(bound)
                if ours:
                    own.add(bound)
                if alias.name == SEAM_MODULE:
                    module_names.add(bound)
    for node in ast.walk(tree):
        if isinstance(node, ast.Name) and node.id in module_names:
            reached.append(node)
        elif isinstance(node, ast.Attribute) and node.attr == SEAM_MODULE and root(node.value) in imported:
            reached.append(node)
        elif isinstance(node, ast.Constant) and names_module(node.value):
            carrier = parent.get(id(node))
            if isinstance(carrier, ast.Call) and node in carrier.args or isinstance(carrier, ast.Subscript):
                reached.append(carrier)
            else:
                hits.append((relative, 'names-module', ast.unparse(carrier if carrier is not None else node)))
    for node in reached:
        up = parent.get(id(node))
        # U1 acceptance correction K1: only a name the launch module defines itself (not a module or other name it
        # imports, such as `container_launch.sys`, nor a dunder or private name) may be read off it.
        if not (isinstance(up, ast.Attribute) and up.value is node and isinstance(up.ctx, ast.Load)
                and not up.attr.startswith('_') and up.attr in launch_module_definitions()):
            hits.append((relative, 'module-use', ast.unparse(up if up is not None else node)))
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            func = getattr(node.func, 'attr', getattr(node.func, 'id', None))
            if func in NAME_LOOKUPS and len(node.args) >= 2 and not literal(node.args[1]) \
                    and root(node.args[0]) in own:
                hits.append((relative, 'computed-lookup', ast.unparse(node)))
            elif func in NAMESPACES and (module_names or reached) and (not node.args or root(node.args[0]) in own):
                hits.append((relative, 'namespace', ast.unparse(node)))
            elif func in MODULE_LOADERS and not (node.args and literal(node.args[0])):
                hits.append((relative, 'computed-import', ast.unparse(node)))
            elif func == 'get' and sys_modules(node.func.value) and not (node.args and literal(node.args[0])):
                hits.append((relative, 'computed-import', ast.unparse(node)))
        elif isinstance(node, ast.Attribute) and node.attr in REFLECTIVE_ATTRIBUTES and root(node.value) in own:
            hits.append((relative, 'namespace', ast.unparse(node)))
        elif isinstance(node, ast.Subscript) and isinstance(node.ctx, ast.Load) and sys_modules(node.value) \
                and not literal(node.slice) and not (isinstance(node.slice, ast.Name) and node.slice.id == '__name__'):
            hits.append((relative, 'computed-import', ast.unparse(node)))
    # U1 acceptance correction K1: a dunder, private or namespace object imported from the launch module, or a star
    # import of it (`from codex_agents.container_launch import __dict__ as ns`).
    return hits + launch_namespace_imports(tree, relative)


def seam_pin_sources(orchestration, scripts, launch_source):
    """GL-ACT-2: the files the seam pin scans: the whole installed orchestration tree except the launch module
    itself, and the whole repository scripts root except the primary probe at its exact path (U1 fix round 1, L1).
    A missing root, or an exemption naming a file that is not there, fails instead of scanning nothing."""
    for directory in (orchestration, scripts):
        if not directory.is_dir():
            raise AssertionError(f'GL-ACT-2 seam pin root is missing: {directory}')
    probe = (scripts / PROBE).resolve()
    if not probe.is_file():
        raise AssertionError(f'GL-ACT-2 exempt probe is not at its exact path: {probe}')
    sources = [path for path in sorted(orchestration.rglob('*.py')) if path.resolve() != launch_source.resolve()]
    sources += [path for path in sorted(scripts.rglob('*.py')) if path.resolve() != probe]
    return sources


def seam_pin_hits(path, *roots):
    """Every GL-ACT-2 seam hit of one file: named seam references and computed access."""
    return launcher_seam_references(path, *roots) + seam_dynamic_access(path, *roots)


# U1 fix round 2 (M2): the only reviewed seam sites inside container_launch.py itself: the two definitions and the one
# gated construction inside `launcher_for`.
REVIEWED_LAUNCH_MODULE_SITES = [
    ('define', 'launcher_for'),
    ('define', 'ContainerLauncher'),
    ('construct', 'launcher_for', 3, ['resolve', 'runtime_options']),
]


def launch_module_seam_sites(path):
    """GL-ACT-2, U1 fix round 2 (M2): every seam site inside the launch module itself, as (form, enclosing scope, ...).
    The cross-module pin skips container_launch.py because it defines the seam, so a re-export or a gate-free wrapper
    there (`open_launcher = launcher_for`, a def calling launcher_for(settings=...) or building ContainerLauncher, a
    subclass, a partial, `__all__`, a second definition) would be handed out under a name no scan checks.
    Reported: each definition of a seam name ('define'); each call or construction ('call'/'construct', with argument
    shape); any other reference, import or string naming it; `__all__`; indirect construction (`cls(...)`,
    `type(x)(...)`, `__class__`, `__new__`); and computed reach (namespace calls, exec/eval/compile, module loaders,
    `sys.modules`, reflective attributes, non-literal getattr-family names). The test pins the reviewed sites exactly.
    A static scan of the named forms, not a proof of Python reachability."""
    import ast
    tree = ast.parse(path.read_text(encoding='utf-8'))
    hits, scope_of = [], {}

    def walk(node, scope):
        for child in ast.iter_child_nodes(node):
            scope_of[id(child)] = scope
            inner = scope
            if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                inner = child.name if scope == '<module>' else scope + '.' + child.name
            walk(child, inner)
    walk(tree, '<module>')

    def named(node):
        return getattr(node, 'attr', getattr(node, 'id', None))
    callees = {id(node.func) for node in ast.walk(tree) if isinstance(node, ast.Call) and named(node.func) in SEAM_NAMES}
    for node in ast.walk(tree):
        scope = scope_of.get(id(node), '<module>')
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) and node.name in SEAM_NAMES:
            hits.append(('define', node.name if scope == '<module>' else scope + '.' + node.name))
        elif isinstance(node, ast.Call) and named(node.func) in SEAM_NAMES:
            hits.append(('call' if named(node.func) == 'launcher_for' else 'construct', scope, len(node.args),
                         [keyword.arg for keyword in node.keywords]))
        elif isinstance(node, (ast.Name, ast.Attribute)) and named(node) in SEAM_NAMES and id(node) not in callees:
            hits.append(('reference', scope, named(node)))
        elif isinstance(node, ast.alias) and node.name.rsplit('.', 1)[-1] in SEAM_NAMES:
            hits.append(('import', scope, node.name, node.asname))
        elif isinstance(node, ast.Constant) and isinstance(node.value, str) and node.value in SEAM_NAMES:
            hits.append(('string', scope, node.value))
        elif isinstance(node, ast.Name) and node.id == '__all__':
            hits.append(('export', scope, ast.unparse(node)))
        elif isinstance(node, ast.Call):
            func = named(node.func)
            if func in ('cls', '__new__') or isinstance(node.func, ast.Call) and named(node.func.func) == 'type':
                hits.append(('construct-indirect', scope, ast.unparse(node)))
            elif func in NAMESPACES + ('exec', 'eval', 'compile') + MODULE_LOADERS:
                hits.append(('namespace', scope, ast.unparse(node)))
            elif func in NAME_LOOKUPS and not (len(node.args) >= 2 and isinstance(node.args[1], ast.Constant)
                                               and isinstance(node.args[1].value, str)):
                hits.append(('computed-lookup', scope, ast.unparse(node)))
        elif isinstance(node, ast.Attribute) and (node.attr in REFLECTIVE_ATTRIBUTES + ('__class__',) or
                                                  node.attr == 'modules' and named(node.value) == 'sys'):
            hits.append(('namespace', scope, ast.unparse(node)))
    return hits


class DispatchTests(unittest.TestCase):
    __why_not_scenario__ = 'Injected engines and process factory exercise actual journal, launch, network and HM-1 code.'

    def setUp(self):
        golive_native_paths.account_home(self)  # D1718: a runner has no ~/.codex for the personal-instructions check
        fixture = fake_launcher(self)
        state = fixture.runtime.state_root
        project = 'prj_' + 'a' * 32
        for directory in (state, state / 'projects', state / 'projects' / project):
            directory.mkdir(mode=0o700, exist_ok=True)
        self.journal = LaunchJournal(state / 'projects' / project / 'launches')
        self.addCleanup(self.journal.release)
        config = replace(fixture.config, login_names=(('codex', 'reader'), ('claude', 'reader')),
                         workspace_base=str(Path(self.workspace).parent))
        self.enterContext(mock.patch.object(container_launch, 'SETTINGS', config))
        # Injected engines close activation gates ONLY inside this fixture; shipped gates stay open.
        self.enterContext(mock.patch.object(container_launch, 'ACTIVATION_BLOCKERS', ()))
        # Simulate Linux's unbound engine answer; every command still goes to the injected fake.
        self.enterContext(mock.patch.object(container_launch, 'machine_for', return_value=None))
        self.launcher = container_launch.launcher_for(project, self.journal, runtime_options={
            'runner': self.podman, 'host_files': self.host, 'monotonic': self.clock.monotonic,
            'sleep': self.clock.sleep, 'platform': 'linux'})
        self.addCleanup(self.launcher.close)
        # S26 go-live U2 (GL-ID-1): the owner's sign-in stand-in binds the logins and, as no run driver observes here,
        # the before observation at admission (fixture only, no assertion change; tests/login_identity_support.py).
        observed_sign_in(self.launcher, observe_on_admit=PLACEHOLDER)
        self.netpod = FakeNetPodman()
        records = Path(self.workspace).parent / 'records'
        records.mkdir(mode=0o700)
        self.networks = run_network.RunNetworks(self.launcher.runtime.project_id, str(records),
            self.launcher.config.image, runner=self.netpod, state_root=str(self.launcher.runtime.state_root))
        self.launcher.networks_for = lambda runtime: self.networks
        self.store = LoginStore(self.launcher.runtime.state_root)
        self.codex_home = self.store.login('codex', 'reader').path
        self.admit()
        original = type(self.podman).__call__

        def call(runner, args, timeout):
            if list(args[:2]) in (['network', 'inspect'], ['network', 'ls']):
                return self.netpod(args, timeout)
            if list(args[:2]) == ['volume', 'ls']:
                # This injected engine creates no volumes; the probe now requires the inventory.
                return cr.PodmanResult(0, '[]', '')
            return original(runner, args, timeout)
        self.enterContext(mock.patch.object(type(self.podman), '__call__', call))

    def admit(self):
        from tests.test_container_recovery import complete_recovery_intent
        self.token = complete_recovery_intent(self.launcher, identity_decided=False)
        self.bridge_id = 'brg_' + self.token[4:]
        self.journal.admitted(self.token, self.bridge_id, deadline_ms())

    def start(self, adapter):
        return self.launcher.start_dispatch(self.bridge_id, adapter, {'prompt': 'S26_TASK_ONLY_ON_STDIN'},
            workspace=self.workspace, run_tag='a' * 32, deadline_ns=time.monotonic_ns() + 60_000_000_000)

    def ticket(self):
        registry = OwnedExecutionRegistry()
        registry.container_launch = self.launcher
        ticket = registry.issue(OwnedExecutionKey('prj_' + 'a' * 32, 'b' * 64,
            'run:' + 'c' * 64, self.bridge_id), deadline_ns=time.monotonic_ns() + 60_000_000_000)
        return registry, ticket

    @requirements('S26-REFUSAL')
    def test_login_unavailable_refuses_registration_before_any_slot(self):
        from codex_agents import client_runtime, project_driver, refusal_steps
        from codex_agents.history_contracts import HistoryError
        driver = project_driver.RunDriver.__new__(project_driver.RunDriver)
        driver._containers, driver._runs = self.launcher, {}
        driver._dispatch = SimpleNamespace(_jobs={})
        driver._scope = object()
        prospective = SimpleNamespace(route={'provider': 'codex'}, snapshot=lambda: None)
        values = dict.fromkeys(project_driver._REGISTER_FIELDS)
        values.update(purpose='register', host_client='codex-host-v1', assignment={'attempt': 1}, run_id='run-1')
        with mock.patch.object(project_driver, 'open_inputs_digest', return_value='digest'), \
                mock.patch.object(project_driver, 'OpenScopeContext', return_value=prospective), \
                mock.patch.object(self.launcher, 'config', replace(self.launcher.config, login_names=())), \
                mock.patch.object(driver, '_submit_registration') as submit:
            with self.assertRaises(HistoryError) as caught:
                driver._register(('hrn_' + '1' * 48, 1), 'digest', values, 'codex-host-v1')
        self.assertEqual('cocolo_login_unavailable', caught.exception.reason_code)
        self.assertIn('selected CoCoLo login is unavailable', str(caught.exception))
        self.assertIn('selected CoCoLo login', refusal_steps.next_step(caught.exception.reason_code))
        self.assertEqual({}, driver._runs)
        self.assertEqual({}, driver._dispatch._jobs)
        self.assertEqual({}, self.launcher._admissions)
        submit.assert_not_called()
        self.assertEqual([], self.podman.commands('create'))
        reply = {'protocol': 1, 'state': 'refused', 'reason_code': caught.exception.reason_code,
                 'message': str(caught.exception)}
        with mock.patch.object(client_runtime, 'exchange_frame', return_value=json.dumps(reply).encode()):
            self.assertEqual(reply, client_runtime._run_driver({}, '/tmp/control.sock', 'run.register',
                'hrn_' + '1' * 48, 1, 'digest', {}, timeout=1))

    @requirements('S26-REFUSAL')
    def test_login_reasons_survive_stored_result_read_validation(self):
        from tests.test_project_history import binding
        from codex_agents import refusal_steps, result_read_api
        from codex_agents.history_contracts import HistoryError
        request = result_read_api.result_read_request(binding(), 'a' * 64)
        for code in ('cocolo_login_unavailable', 'cocolo_login_busy'):
            with self.subTest(code=code):
                reply = {'protocol_version': 1, 'request_id': request.request_id,
                         'request_digest': result_read_api.result_read_request_digest(request),
                         'binding': request.binding.as_data(), 'ready': False, 'result': None, 'reason_code': code}
                with self.assertRaises(HistoryError) as caught:
                    result_read_api.decode_result_read_response(json.dumps(reply).encode(), request)
                self.assertEqual(code, caught.exception.reason_code)
                self.assertNotEqual(refusal_steps.DEFAULT, refusal_steps.next_step(code))
        self.assertIn('writer', refusal_steps.next_step('cocolo_login_busy'))

    @requirements('S26-REFUSAL')
    def test_med1_precreate_errors_release_owned_custody_without_host_spawn(self):
        for stage in ('lookup', 'lock', 'stdin'):
            with self.subTest(stage=stage):
                registry, ticket = self.ticket()
                adapter = CodexAdapter()
                ticket.prepare_container(adapter, {'prompt': 'task'}, self.workspace)
                if stage == 'lookup':
                    patch = mock.patch.object(LoginStore, 'login', side_effect=ValueError('unsafe login'))
                elif stage == 'lock':
                    from codex_agents.login_store import LoginBusy
                    patch = mock.patch.object(LoginStore, 'start', side_effect=LoginBusy('login already has a writer'))
                else:
                    patch = mock.patch.object(adapter, 'container_stdin', side_effect=ValueError('stdin too large'))
                with patch, mock.patch.object(registry, '_create') as create, \
                        mock.patch.object(bridge, 'tracking_available', return_value=True):
                    outcome = bridge.run_child(['/host/forbidden'], environment={}, cwd=Path(self.workspace),
                        deadline_seconds=1, on_frame=lambda frame: None, _execution=ticket)
                self.assertEqual('launch_failed', outcome['abort'])
                self.assertIn('no child was started', outcome.get('launch_refusal', ''))
                self.assertTrue(registry.ticket_ended(ticket))
                self.assertTrue(registry.children_ended())
                self.assertFalse(registry._entry(ticket).child_possible)
                create.assert_not_called()
        self.assertEqual([], self.podman.commands('create'))
        self.assertEqual(['podman'], list(self.netpod.networks))

    @requirements('S26-REFUSAL')
    def test_med1_concurrent_same_login_refused_before_registration_or_any_slot(self):
        from codex_agents.project_driver import RunDriver
        from codex_agents.history_contracts import HistoryError
        # Two independent launchers share the OS writer lock, as two projects/services do.
        other = container_launch.ContainerLauncher(self.launcher.runtime, self.journal, self.launcher.config)
        outcomes = []
        reasons = []
        barrier = threading.Barrier(2)
        release = threading.Event()

        def admit(launcher, handle):
            barrier.wait(timeout=2)
            try:
                launcher.admit_dispatch(handle, 'codex', PLACEHOLDER)
                outcomes.append('admitted')
                release.wait(timeout=2)
            except container_launch.ContainerLaunchRefused as error:
                outcomes.append(str(error))
                reasons.append(error.reason)
                release.set()

        threads = [threading.Thread(target=admit, args=(launcher, 'hrn_' + digit * 48))
                   for launcher, digit in ((self.launcher, '1'), (other, '2'))]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=3)
            self.assertFalse(thread.is_alive())
        self.addCleanup(other.close)
        self.assertEqual(1, outcomes.count('admitted'))
        self.assertTrue(any('login already has a writer' in value for value in outcomes))
        self.assertEqual(['cocolo_login_busy'], reasons)
        # The driver checks admission before it inserts a run or submits any preparation.
        driver = RunDriver.__new__(RunDriver)
        driver._containers = self.launcher
        with mock.patch.object(self.launcher, 'admit_dispatch', side_effect=container_launch.ContainerLaunchRefused(
                'cocolo_login_busy', 'CoCoLo login already has a writer; retry when it finishes.')):
            with self.assertRaises(HistoryError) as caught:
                driver._admit_container('hrn_' + '3' * 48, 'codex', PLACEHOLDER)
        self.assertIn('login already has a writer', str(caught.exception))
        self.assertEqual('cocolo_login_busy', caught.exception.reason_code)
        self.assertEqual([], self.podman.commands('create'))

    @requirements('S26-REFUSAL')
    def test_med1_busy_registration_takes_no_host_slot_and_client_accepts_plain_reason(self):
        from codex_agents import client_runtime, project_driver
        from codex_agents.history_contracts import HistoryError
        driver = project_driver.RunDriver.__new__(project_driver.RunDriver)
        driver._containers, driver._runs = self.launcher, {}
        driver._dispatch = SimpleNamespace(_jobs={})
        driver._scope = object()
        prospective = SimpleNamespace(route={'provider': 'codex'}, snapshot=lambda: None)
        values = dict.fromkeys(project_driver._REGISTER_FIELDS)
        values.update(purpose='register', host_client='codex-host-v1', assignment={'attempt': 1}, run_id='run-1')
        reason = 'CoCoLo login already has a writer; retry when it finishes.'
        with mock.patch.object(project_driver, 'open_inputs_digest', return_value='digest'), \
                mock.patch.object(project_driver, 'OpenScopeContext', return_value=prospective), \
                mock.patch.object(self.launcher, 'admit_dispatch', side_effect=container_launch.ContainerLaunchRefused(
                    'cocolo_login_busy', reason)), mock.patch.object(driver, '_submit_registration') as submit:
            with self.assertRaises(HistoryError):
                driver._register(('hrn_' + '1' * 48, 1), 'digest', values, 'codex-host-v1')
        self.assertEqual({}, driver._runs)
        self.assertEqual({}, driver._dispatch._jobs)
        submit.assert_not_called()
        reply = {'protocol': 1, 'state': 'refused', 'reason_code': 'cocolo_login_busy', 'message': reason}
        with mock.patch.object(client_runtime, 'exchange_frame', return_value=json.dumps(reply).encode()):
            self.assertEqual(reply, client_runtime._run_driver({}, '/tmp/control.sock', 'run.register',
                'hrn_' + '1' * 48, 1, 'digest', {}, timeout=1))

    @requirements('S26-REFUSAL')
    def test_med1_open_refuses_plainly_when_container_registration_is_busy(self):
        from codex_agents import client_runtime as client
        reason = 'CoCoLo login already has a writer; retry when it finishes.'
        scope = SimpleNamespace(project_id='project', runtime_digest='a' * 64)
        route = {'provider': 'codex', 'dispatch': 'bridge', 'sandbox_mode': 'read-only'}
        assigned = {'attempt': 1, 'permissions': {'network': False, 'filesystem': []}}
        opened = {'state': 'opened', 'run_handle': 'hrn_' + '1' * 48, 'run_id': 'run-1', 'recorded_at_ms': 1}
        patches = {
            'CollectorPaths': mock.Mock(return_value=SimpleNamespace(root=Path(self.workspace))),
            '_hint_cause': mock.Mock(return_value=None),
            '_read_runtime_endpoints': mock.Mock(return_value=(scope, ('/tmp/control', '/tmp/history', '/tmp/account'))),
            '_check_new_run': mock.Mock(), 'enroll_clients': mock.Mock(return_value={}),
            'OrchestrationScope': mock.Mock(return_value=SimpleNamespace(as_data=lambda: {})),
            'open_inputs_digest': mock.Mock(return_value='a' * 64),
            'api_keys_present': mock.Mock(return_value=False),
            'HistoryClient': mock.Mock(return_value=SimpleNamespace(
                original_open_scope=lambda *args: {'facts': {'client_version': 'codex-host-v1'}})),
            'AccountClient': mock.Mock(return_value=SimpleNamespace(open_host_run=lambda *args, **kwargs: opened)),
            'AccountOpenInput': mock.Mock(return_value=SimpleNamespace(payload=lambda: {})),
            '_run_driver': mock.Mock(return_value={'state': 'refused', 'reason_code': 'cocolo_login_busy',
                                                  'message': reason}),
        }
        with mock.patch.multiple(client, **patches), \
                mock.patch.object(client.user_settings, 'load', return_value=SimpleNamespace(warning=None)):
            with self.assertRaises(client.RuntimeOpenError) as caught:
                client.open_codex_client('/tmp/state', '/tmp/project', 'orchestration', {}, route, assigned, {},
                                         host_client='codex-host-v1')
        self.assertEqual(reason, caught.exception.message)
        self.assertEqual('cocolo_login_busy', caught.exception.reason_code)

    @requirements('S26-GONE')
    @requirements('U18-I3')
    def test_med2_restart_active_login_unlocks_only_after_recorded_container_gone(self):
        from codex_agents.container_recovery import ContainerRecovery
        (self.launcher.runtime.state_root / 'projects' / self.launcher.runtime.project_id / 'egress').mkdir(mode=0o700)
        started = self.launcher.start_dispatch(self.bridge_id, CodexAdapter(), {'prompt': 'fixture'},
            workspace=self.workspace, run_tag='a' * 32, deadline_ns=time.monotonic_ns() + 60_000_000_000)
        lease = next(iter(self.launcher._runtimes.values()))._login_leases[started.name]
        # Model OS fd closure on process death, retaining the durable active marker.
        os.close(lease._fd)
        lease._fd = None
        self.journal.release()
        # Model host OS descriptor closure; listener resources remain recoverable.
        for owner in self.launcher._network_runs.values():
            owner.transport._unlock()
        journal = LaunchJournal(self.journal.directory)
        self.addCleanup(journal.release)
        runtime = container_launch.TrustedContainerRuntime(self.launcher.runtime.project_id, runner=self.podman,
            host_files=self.host, workspace_base=str(Path(self.workspace).parent),
            state_root=self.launcher.runtime.state_root, platform=self.launcher.runtime.platform,
            monotonic=self.clock.monotonic, sleep=self.clock.sleep)
        launcher = container_launch.ContainerLauncher(runtime, journal, self.launcher.config,
                                                       clock=self.clock.monotonic)
        launcher.networks_for = lambda runtime: self.networks
        from codex_agents.project_driver import RunDriver
        from tests.login_identity_support import install_after_observer
        observer = object.__new__(RunDriver)
        observations = install_after_observer(self, observer, launcher, journal)
        recovery = ContainerRecovery(launcher, journal, fence=lambda entry: None,
            settle=lambda entry: {'state': 'settled'}, remove_workspace=lambda path: True,
            observe_after=observer._observe_recovered_after, clock=self.clock.monotonic)
        self.podman.stop_does_nothing = self.podman.rm_fails = True
        self.assertEqual({}, recovery.recover(journal.entries(), orphans=False))
        self.assertEqual([], observations)
        with self.assertRaisesRegex(RuntimeError, 'unsettled writer'):
            self.store.start(CodexAdapter(), 'reader', request={'prompt': 'x'}, run=lambda plan: None)
        self.podman.stop_does_nothing = self.podman.rm_fails = False
        self.clock.sleep(10)
        self.assertEqual({self.token: 'settled'}, recovery.recover(journal.entries(), orphans=False))
        next_lease = self.store.start(CodexAdapter(), 'reader', request={'prompt': 'x'}, run=lambda plan: None)
        next_lease.finish(gone=True)
        self.assertNotIn(self.networks.network_name(self.token), self.netpod.networks)
        self.assertEqual(1, len(observations))

    @requirements('S26-GONE')
    def test_low2_no_effect_custody_transition_holds_registry_lock(self):
        registry, ticket = self.ticket()
        ticket.prepare_container(CodexAdapter(), {'prompt': 'task'}, self.workspace)
        entry = registry._entry(ticket)
        original = type(entry).__setattr__
        writes = []

        def observed(value, name, data):
            if value is entry and name == 'child_possible' and data is False:
                writes.append(registry._lock._is_owned())
            original(value, name, data)

        self.netpod.missing = True
        with mock.patch.object(type(entry), '__setattr__', observed):
            with self.assertRaises(RuntimeError):
                ticket.spawn(['/host/forbidden'], start_new_session=True, cwd=self.workspace,
                             env={'COCOLO_RUN_TAG': 'a' * 32})
        self.assertEqual([True], writes)

    @requirements('S26-GONE')
    def test_networked_dispatch_cancel_and_deadline_keep_login_and_network_until_os_gone(self):
        for reason in ('cancel_requested', 'absolute_deadline'):
            with self.subTest(reason=reason):
                registry, ticket = self.ticket()
                ticket.prepare_container(CodexAdapter(), {'prompt': 'task'}, self.workspace)
                self.launcher.attach_arguments = lambda started: ['fake-attach']
                process = SimpleNamespace(pid=os.getpid())
                with mock.patch.object(registry, '_create', return_value=process), \
                        mock.patch('codex_agents.owned_execution.ProcessTree'):
                    ticket.spawn(['/host/forbidden'], start_new_session=True, cwd=self.workspace,
                                 env={'COCOLO_RUN_TAG': 'a' * 32})
                entry = registry._entry(ticket)
                self.podman.cgroup_stays_populated = True
                # Synchronous injected helper uses exactly the registry's normal stop request.
                def stop(started, why, *, on_gone):
                    return self.launcher.stop(started, why, on_gone=on_gone)
                with mock.patch.object(self.launcher, 'request_stop', side_effect=stop):
                    registry._request_stop(entry, reason)
                self.assertFalse(entry.container_gone)
                self.assertIn(self.networks.network_name(self.token), self.netpod.networks)
                self.assertEqual(reason, self.journal.entry(self.token)['stop_reason'])
                self.host.files.pop('/sys/fs/cgroup' + entry.container.cgroup_path + '/cgroup.events')
                self.assertTrue(self.launcher.stop(entry.container, reason, now=True))
                self.assertTrue(entry.container_gone)
                self.assertNotIn(self.networks.network_name(self.token), self.netpod.networks)
                lease = self.store.start(CodexAdapter(), 'reader', request={'prompt': 'x'}, run=lambda plan: None)
                lease.finish(gone=True)
                self.podman.cgroup_stays_populated = False
                self.admit()

    @requirements('S26-DISPATCH')
    def test_low3_health_and_launch_share_network_policy_lock(self):
        runtime = self.launcher.runtime
        self.assertIs(self.launcher._network_lock, container_launch.NETWORK_LOCK)
        seen = []
        manager = mock.Mock()
        manager.sweep_networks.side_effect = lambda live: seen.append(container_launch.NETWORK_LOCK._is_owned()) or \
            SimpleNamespace(refusal=None, kept=1, entries=[])
        manager.ensure_proxy.side_effect = lambda: seen.append(container_launch.NETWORK_LOCK._is_owned())
        path = runtime.state_root / 'projects' / runtime.project_id / 'egress'
        path.mkdir(mode=0o700)
        manager.authority_dir = str(path)  # H-N09: the policy lock's protected folder
        check = health_containers.ContainerCheck(runtime.state_root, runner=self.podman, host_files=self.host)
        with mock.patch.object(container_launch, 'networks_for_runtime', return_value=manager):
            check._network_maintenance(self.launcher.config, self.podman, None)
        self.assertEqual([True, True], seen)

    @requirements('S26-DISPATCH')
    def test_low3_network_policy_lock_excludes_other_process_descriptors(self):
        # flock on an independent open file description has the same exclusion as another process.
        with container_launch.network_policy(self.networks):
            fd = os.open(Path(self.networks.authority_dir) / 'policy.lock', os.O_RDWR)
            try:
                with self.assertRaises(BlockingIOError):
                    fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            finally:
                os.close(fd)

    @requirements('S26-DISPATCH')
    def test_low4_stdin_maps_json_escaped_unicode_paths(self):
        root = '/scratch/quote"and\\slash/é'
        raw = json.dumps({'path': root + '/export/context.json'}).encode()
        mapped = ClaudeAdapter().container_stdin({'bridge_argv': (), 'workspace': root, 'bridge_stdin': raw})
        self.assertEqual({'path': '/workspace/export/context.json'}, json.loads(mapped))

    @requirements('S26-REFUSAL')
    def test_low4_refusal_summary_does_not_publish_podman_host_paths(self):
        from tests.learning_support import assignment
        result, *_ = bridge.prepare_dispatch_result(assignment(), None, {'outcome': 'launch_failed',
            'launch_refusal': 'podman cannot mount /Users/x/project or /var/private/login'})
        self.assertNotIn('/Users/x', result['summary'])
        self.assertNotIn('/var/private', result['summary'])

    def probe(self):
        source = Path(__file__).resolve().parents[3] / 'scripts/probe_s26_container.py'
        spec = importlib.util.spec_from_file_location('s26_fix_probe', source)
        probe = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(probe)
        return probe

    @requirements('S26-DISPATCH')
    def test_med3_probe_binds_real_bridge_plan_through_owned_dispatch(self):
        probe = self.probe()
        root = Path(self.workspace).parent / 'probe'
        root.mkdir(mode=0o700)
        observed = []

        def dispatch(launcher, bridge_id, adapter, request, **kwargs):
            selected = LoginStore(launcher.current_runtime().state_root).login(
                adapter.provider_id, dict(launcher.config.login_names)[adapter.provider_id])
            command = adapter.container_command(request, container_home=selected.path)
            actual = CodexAdapter().container_command(request, container_home=selected.path)
            self.assertEqual(actual[:4], command[:4])
            self.assertEqual(actual[4:], command[-len(actual[4:]):])
            command = actual
            self.assertIn('cd /workspace/export', command[2])
            self.assertIn('/workspace/control/result.schema.json', command)
            self.assertIn('-s', command)
            self.assertIn('read-only', command)
            self.assertNotIn(str(root), ' '.join(command))
            self.assertIn(b'/workspace/export/context.json', adapter.container_stdin(request))
            observed.append(adapter.provider_id)
            raise container_launch.ContainerLaunchRefused('invalid_spec', 'dispatch reached')

        options = SimpleNamespace(machine=None, image=self.launcher.config.image)
        with mock.patch.object(probe.cr, 'ContainerRuntime', return_value=self.launcher.runtime), \
                mock.patch.object(container_launch, 'networks_for_runtime', return_value=self.networks), \
                mock.patch.object(container_launch.ContainerLauncher, 'start_dispatch', dispatch), \
                mock.patch.object(container_launch.ContainerLauncher, 'start_provider',
                                  side_effect=RuntimeError('old path reached')), \
                contextlib.redirect_stdout(io.StringIO()):
            with self.assertRaisesRegex(RuntimeError, 'dispatch reached'):
                probe.run(options, root)
        self.assertEqual(['codex'], observed)

    @requirements('S26-ORPHAN')
    def test_low1_probe_attempts_all_cleanup_steps_even_when_each_raises(self):
        probe = self.probe()
        root = Path(self.workspace).parent / 'cleanup-probe'
        root.mkdir(mode=0o700)
        options = SimpleNamespace(machine=None, image=self.launcher.config.image)
        with mock.patch.object(probe.cr, 'ContainerRuntime', return_value=self.launcher.runtime), \
                mock.patch.object(container_launch, 'networks_for_runtime', return_value=self.networks), \
                mock.patch.object(container_launch.ContainerLauncher, 'start_provider', side_effect=RuntimeError('start')), \
                mock.patch.object(self.launcher.runtime, 'stop', side_effect=RuntimeError('stop')) as stop, \
                mock.patch.object(self.networks, 'release_run', side_effect=RuntimeError('release')) as release, \
                mock.patch.object(self.networks, 'stop_proxy', side_effect=RuntimeError('proxy')) as proxy, \
                mock.patch.object(container_launch.ContainerLauncher, 'close') as close, \
                mock.patch.object(probe.LaunchJournal, 'release') as journal_release:
            with self.assertRaisesRegex(RuntimeError, 'cleanup incomplete:'):
                probe.run(options, root)
        stop.assert_called_once()
        release.assert_called_once()
        proxy.assert_called_once()
        close.assert_called_once()
        journal_release.assert_called_once()

    @requirements('S26-DISPATCH')
    def test_both_providers_use_labelled_read_only_containers_and_distinct_networks(self):
        names = []
        for adapter in (CodexAdapter(), ClaudeAdapter()):
            started = self.start(adapter)
            create = self.podman.commands('create')[-1]
            network = self.networks.network_name(self.token)
            names.append(network)
            self.assertIn('--network=' + network, create)
            self.assertIn('--volume=' + self.workspace + ':/workspace:ro', create)
            self.assertIn('--label=cocolo.run=' + self.token, create)
            self.assertIn('--label=cocolo.kind=run', create)
            self.assertIn('--env=HTTPS_PROXY=', '\n'.join(create))
            self.assertNotIn('S26_TASK_ONLY_ON_STDIN', ' '.join(create))
            self.assertIn(b'S26_TASK_ONLY_ON_STDIN', self.podman.find(started.name).stdin_data)
            self.assertEqual(adapter.provider_id, self.netpod.networks[network]['labels']['cocolo.provider'])
            self.assertTrue(self.launcher.stop(started))
            self.assertNotIn(network, self.netpod.networks)
            self.admit()
        self.assertNotEqual(*names)

    @requirements('S26-GONE')
    def test_populated_os_cgroup_keeps_custody_and_network_until_proven_gone(self):
        started = self.start(CodexAdapter())
        self.podman.cgroup_stays_populated = True
        self.assertFalse(self.launcher.stop(started))
        self.assertEqual('stop_failed', self.journal.entry(self.token)['state'])
        self.assertIn(self.networks.network_name(self.token), self.netpod.networks)
        self.host.files.pop('/sys/fs/cgroup' + started.cgroup_path + '/cgroup.events')
        self.assertTrue(self.launcher.stop(started, now=True))
        self.assertEqual('gone', self.journal.entry(self.token)['state'])
        self.assertNotIn(self.networks.network_name(self.token), self.netpod.networks)

    @requirements('S26-ORPHAN')
    def test_hm1_removes_engine_orphan_and_leaves_live_container(self):
        started = self.start(ClaudeAdapter())
        project = 'prj_' + 'a' * 32
        directory = self.launcher.runtime.state_root / 'projects' / project / 'launches'
        directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        runtime = cr.ContainerRuntime(project, runner=self.podman, host_files=self.host)
        orphan = runtime.identity('lnc_' + 'd' * 32)
        self.podman.add_container(orphan.name, orphan.labels)
        check = health_containers.ContainerCheck(self.launcher.runtime.state_root,
            runner=self.podman, host_files=self.host)
        findings = check._sweep(self.launcher.config)
        self.assertIn('orphan_removed', [item.reason_code for item in findings])
        self.assertIsNone(self.podman.find(orphan.name))
        self.assertIsNotNone(self.podman.find(started.name))
        self.launcher.stop(started)

    @requirements('S26-REFUSAL')
    def test_missing_podman_refuses_plainly_without_process_fallback(self):
        self.netpod.missing = True
        with self.assertRaises(container_launch.ContainerLaunchRefused) as caught:
            self.start(CodexAdapter())
        self.assertEqual('podman_missing', caught.exception.reason)
        self.assertIn('podman is not installed', str(caught.exception))
        self.assertEqual([], self.podman.commands('create'))

    @requirements('S26-REFUSAL')
    def test_plain_refusal_survives_fixed_worker_result_fencing(self):
        from tests.learning_support import assignment
        assigned = assignment()
        result, report, *_ = bridge.prepare_dispatch_result(assigned, None, {
            'outcome': 'launch_failed', 'launch_refusal': 'podman is not installed; no child was started'})
        self.assertIn('podman is not installed', result['summary'])
        self.assertEqual('failed', result['execution_state'])
        self.assertEqual('launch_failed', report['outcome'])

    @requirements('S26-REFUSAL')
    def test_owned_bridge_missing_podman_returns_reason_and_never_spawns_host_client(self):
        registry = OwnedExecutionRegistry()
        registry.container_launch = self.launcher
        ticket = registry.issue(OwnedExecutionKey('prj_' + 'a' * 32, 'b' * 64,
            'run:' + 'c' * 64, self.bridge_id), deadline_ns=time.monotonic_ns() + 60_000_000_000)
        ticket.prepare_container(CodexAdapter(), {'prompt': 'stdin only'}, self.workspace)
        # Production admits the run's login before dispatch (project_driver._admit_container); D1259: the scrubber now
        # requires that admission, so the fixture admits as production does instead of relying on the removed fallback.
        self.launcher.admit_dispatch(self.journal.container_entry(self.bridge_id)['run_handle'], 'codex')
        self.netpod.missing = True
        with mock.patch.object(bridge, 'tracking_available', return_value=True), \
                mock.patch.object(registry, '_create') as create:
            outcome = bridge.run_child(['/forbidden/host/client'], environment={}, cwd=Path(self.workspace),
                deadline_seconds=10, on_frame=lambda frame: None, _execution=ticket)
        self.assertEqual('launch_failed', outcome['abort'])
        self.assertIn('podman is not installed', outcome['launch_refusal'])
        create.assert_not_called()
        self.assertTrue(registry.ticket_ended(ticket))
        self.assertFalse(registry._entry(ticket).child_possible)

    @requirements('S26-DISPATCH')
    def test_owned_spawn_uses_adapter_command_instead_of_host_command(self):
        registry = OwnedExecutionRegistry()
        registry.container_launch = self.launcher
        ticket = registry.issue(OwnedExecutionKey('prj_' + 'a' * 32, 'b' * 64, 'run:' + 'c' * 64, self.bridge_id),
                                deadline_ns=time.monotonic_ns() + 60_000_000_000)
        self.assertTrue(ticket.container_enabled())
        ticket.prepare_container(CodexAdapter(), {'prompt': 'S26_TASK_ONLY_ON_STDIN'}, self.workspace)
        self.launcher.attach_arguments = lambda started: ['fake-attach']
        process = SimpleNamespace(pid=os.getpid())
        with mock.patch.object(registry, '_create', return_value=process) as create:
            with mock.patch('codex_agents.owned_execution.ProcessTree'):
                ticket.spawn(['/forbidden/host/client'], start_new_session=True, cwd=self.workspace,
                             env={'COCOLO_RUN_TAG': 'a' * 32})
        self.assertEqual(['fake-attach'], create.call_args.args[1])
        self.assertNotIn('/forbidden/host/client', ' '.join(self.podman.commands('create')[0]))

    @requirements('S26-DISPATCH')
    def test_d1673_the_attach_child_runs_with_the_runners_podman_environment(self):
        changed = {'HOME': '/runner/home', 'CONTAINER_HOST': 'unix:///runner/sock', 'XDG_RUNTIME_DIR': '/runner/run'}
        with mock.patch.dict(os.environ, changed):
            os.environ.pop('CONTAINER_SSHKEY', None)  # F5: the fixture never relies on an ambient key
            runner = cr.SubprocessPodman()
        snapshot = runner.client_environment()
        self.assertEqual(changed, {name: snapshot[name] for name in changed})
        snapshot['HOME'] = 'edited'
        self.assertEqual('/runner/home', runner.client_environment()['HOME'])  # a copy
        registry = OwnedExecutionRegistry()
        registry.container_launch = self.launcher
        ticket = registry.issue(OwnedExecutionKey('prj_' + 'a' * 32, 'b' * 64, 'run:' + 'c' * 64, self.bridge_id),
                                deadline_ns=time.monotonic_ns() + 60_000_000_000)
        ticket.prepare_container(CodexAdapter(), {'prompt': 'task'}, self.workspace)
        self.launcher.attach_arguments = lambda started: ['fake-attach']
        process = SimpleNamespace(pid=os.getpid())
        later = {'HOME': '/changed/later', 'CONTAINER_HOST': 'unix:///later/sock', 'XDG_RUNTIME_DIR': '/later/run',
                 'CONTAINER_SSHKEY': '/later/key', 'D1673_PLAIN_NAME': 'kept'}
        with mock.patch.dict(os.environ, later), \
                mock.patch.object(self.launcher, 'runtime_of', return_value=SimpleNamespace(runner=runner)), \
                mock.patch.object(registry, '_create', return_value=process) as create, \
                mock.patch('codex_agents.owned_execution.ProcessTree'):
            ticket.spawn(['/host/forbidden'], start_new_session=True, cwd=self.workspace,
                         env={'COCOLO_RUN_TAG': 'a' * 32})
        env = create.call_args.args[2]['env']
        for name in cr.PODMAN_ENVIRONMENT:
            self.assertEqual(runner.client_environment().get(name), env.get(name), name)
        self.assertNotIn('CONTAINER_SSHKEY', env)  # a name the runner never held is absent, not inherited
        self.assertEqual('kept', env['D1673_PLAIN_NAME'])
        self.assertEqual('a' * 32, env['COCOLO_RUN_TAG'])

    @requirements('S26-DISPATCH')
    def test_d1680_the_watchdog_config_environment_is_the_runners_snapshot_and_a_copy(self):
        engine = pin_engine(self)
        snapshot_names = {'HOME': '/runner/home', 'XDG_RUNTIME_DIR': '/runner/run'}
        with mock.patch.dict(os.environ, snapshot_names):
            runner = cr.SubprocessPodman(engine)
        started = SimpleNamespace(token='lnc_' + '1' * 32, name='cocolo-run-' + '2' * 32, cgroup_path=None)
        with mock.patch.dict(os.environ, {'HOME': '/changed/later', 'XDG_RUNTIME_DIR': '/later/run'}), \
                mock.patch.object(self.launcher, 'runtime_of',
                                  return_value=SimpleNamespace(runner=runner, project_id='prj', name_prefix='p-')):
            config = self.launcher.watchdog_config(started)
        self.assertEqual(runner.client_environment(), config['environment'])
        self.assertEqual('/runner/home', config['environment']['HOME'])
        self.assertEqual('/runner/run', config['environment']['XDG_RUNTIME_DIR'])
        config['environment']['HOME'] = 'edited'
        self.assertEqual('/runner/home', runner.client_environment()['HOME'])  # a copy

    @requirements('S26-DISPATCH')
    def test_d1680_an_injected_runner_leaves_the_attach_environment_unchanged(self):
        base = {'HOME': '/base/home', 'PLAIN': 'kept'}
        with mock.patch.object(self.launcher, 'runtime_of', return_value=SimpleNamespace(runner=object())):
            self.assertIsNone(self.launcher.client_environment(None))
            result = self.launcher.attach_environment(None, base)
        self.assertEqual(base, result)
        self.assertIsNot(base, result)

    @requirements('S26-DISPATCH')
    def test_d1680_the_podman_names_never_overlap_the_names_the_child_launch_strips(self):
        from codex_agents.child_launch import without_cocolo_variables
        stripped = set(cr.PODMAN_ENVIRONMENT) - set(without_cocolo_variables({name: '1' for name in cr.PODMAN_ENVIRONMENT}))
        self.assertEqual(set(), stripped)
        self.assertFalse([name for name in cr.PODMAN_ENVIRONMENT if name.upper().startswith('COCOLO_')])

    @requirements('S26-DISPATCH')
    def test_actual_bridge_adapters_bind_plans_and_codex_reads_stdout_result(self):
        from tests.learning_support import assignment
        root = Path(self.workspace)
        for folder in ('control', 'export'):
            (root / folder).mkdir(mode=0o700)
        for adapter in (CodexAdapter(), ClaudeAdapter()):
            registry = OwnedExecutionRegistry()
            registry.container_launch = self.launcher
            ticket = registry.issue(OwnedExecutionKey('prj_' + 'a' * 32, 'b' * 64,
                'run:' + 'c' * 64, self.bridge_id), deadline_ns=time.monotonic_ns() + 60_000_000_000)

            def run(arguments, **kwargs):
                owner, request, workspace = registry._entry(ticket).provider_container
                self.assertIs(owner, adapter)
                self.assertEqual(root, workspace)
                self.assertNotIn('_codex_home', request)
                boundary = mock.Mock(return_value='inert-handle')
                lease = self.store.start(adapter, 'reader', request=request, run=boundary)
                try:
                    command = boundary.call_args.args[0].command
                finally:
                    lease.finish(gone=True)
                self.assertIn('/usr/local/bin/' + adapter.provider_id, command)
                self.assertNotIn(str(root), ' '.join(command))
                if adapter.provider_id == 'codex':
                    kwargs['on_frame']({'type': 'item.completed', 'item': {
                        'id': 'final', 'type': 'agent_message', 'text': '{"summary":"contained"}'}})
                return {'returncode': 0, 'abort': None}

            options = dict(ledger=object(), project_id='probe', route={'model': 'fixture', 'effort': 'high'},
                assignment=assignment(), role_prompt='verified role', export=root / 'export',
                control=root / 'control', environ={}, deadline_seconds=5, executable='/host/client',
                worker_result_path=None, schema=b'{"type":"object","properties":{"summary":{"type":"string"}},"required":["summary"],"additionalProperties":false}',
                _execution=ticket, raw_answer={})
            if adapter.provider_id == 'claude':
                options.update(run_handle='probe', max_turns=1)
            with mock.patch.object(bridge, 'run_child', side_effect=run):
                result, report = getattr(adapter, 'bridge_run_' + adapter.provider_id)(bridge, **options)
            if adapter.provider_id == 'codex':
                self.assertEqual({'summary': 'contained'}, result)
                self.assertEqual('result', report['outcome'])
                self.assertFalse((root / 'control/last-message.json').exists())

    @requirements('S26-DISPATCH')
    def test_adapter_maps_bridge_control_files_and_stdin_to_read_only_mount(self):
        root = Path(self.workspace)
        for adapter in (CodexAdapter(), ClaudeAdapter()):
            options = (('--output-schema', str(root / 'control/settings.json'), '-o',
                        str(root / 'control/last-message.json')) if adapter.provider_id == 'codex' else
                       ('--settings', str(root / 'control/settings.json')))
            request = {'prompt': 'S26_TASK_ONLY_ON_STDIN', 'bridge_argv': ('/host/client', *options),
                'bridge_stdin': b'read ' + str(root / 'export/context.json').encode(), 'workspace': str(root)}
            command = adapter.container_command(request, **(
                {'container_home': self.codex_home} if adapter.provider_id == 'codex' else {}))
            self.assertIn('/usr/local/bin/' + adapter.provider_id, command)
            self.assertIn('/workspace/control/settings.json', command)
            if adapter.provider_id == 'codex':
                self.assertIn('/tmp/cocolo-last-message.json', command)
            else:
                with self.assertRaisesRegex(ValueError, 'contained bridge'):
                    adapter.container_command({**request, 'bridge_argv': (*request['bridge_argv'], '-o',
                                              str(root / 'control/last-message.json'))})
            self.assertNotIn(str(root), ' '.join(command))
            self.assertEqual(b'read /workspace/export/context.json', adapter.container_stdin(request))
            with self.assertRaisesRegex(ValueError, 'owner fields'):
                adapter.container_command({**request, '_codex_home': str(self.codex_home)}, **(
                    {'container_home': self.codex_home} if adapter.provider_id == 'codex' else {}))

    @requirements('S26-DISPATCH')
    def test_bridge_stdin_cap_rejects_oversize_before_and_after_path_mapping(self):
        adapter = CodexAdapter()
        request = {'bridge_argv': (), 'workspace': '/r', 'bridge_stdin': b'abcd'}
        with mock.patch.object(bridge, 'MAX_STDIN_BYTES', 4):
            self.assertEqual(b'abcd', adapter.container_stdin(request))
            with self.assertRaises(ValueError):
                adapter.container_stdin({**request, 'bridge_stdin': b'abcde'})
            with self.assertRaises(ValueError):
                adapter.container_stdin({**request, 'bridge_stdin': b'/r/a'})

    @requirements('S26-REFUSAL')
    def test_failed_launch_releases_network_after_cleanup_proves_gone(self):
        self.podman.start_fails = True
        with self.assertRaises(container_launch.ContainerLaunchRefused):
            self.start(ClaudeAdapter())
        self.assertNotIn(self.networks.network_name(self.token), self.netpod.networks)

    @requirements('S26-GONE')
    def test_timeout_after_engine_create_retains_network_and_login_until_stop_proof(self):
        launch = self.launcher.runtime.launch

        def uncertain(spec, record):
            launched = launch(spec, record)
            self.assertIsInstance(launched, cr.Launched)
            return cr.Refusal('podman_timeout', 'podman stopped answering after create')
        self.podman.stop_does_nothing = self.podman.rm_fails = True
        with mock.patch.object(self.launcher, 'current_runtime', return_value=self.launcher.runtime), \
                mock.patch.object(self.launcher.runtime, 'launch', side_effect=uncertain):
            with self.assertRaises(container_launch.ContainerLaunchRefused) as caught:
                self.start(CodexAdapter())
        self.assertTrue(caught.exception.may_exist)
        self.assertFalse(caught.exception.refusal.cleanup.gone)
        self.assertTrue(caught.exception.login_lease.active)
        self.assertIn(self.networks.network_name(self.token), self.netpod.networks)
        self.assertEqual('stop_failed', self.journal.entry(self.token)['state'])

    @requirements('S26-DISPATCH')
    def test_network_sweep_reads_live_intents_after_listing(self):
        network = self.networks.prepare_run(self.token, 'codex')
        observed = []

        def live():
            observed.append(self.netpod.calls[-1][:2])
            return {self.token}
        report = self.networks.sweep_networks(live)
        self.assertEqual([('network', 'ls')], observed)
        self.assertEqual(1, report.kept)
        self.assertIn(network.name, self.netpod.networks)

    @requirements('S26-DISPATCH')
    def test_health_repairs_proxy_and_sweeps_network_without_a_container(self):
        # HM-1 only adopts canonical project ids, so use its real project shape here.
        project = 'prj_' + 'a' * 32
        directory = self.launcher.runtime.state_root / 'projects' / project / 'launches'
        directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        (directory.parent / 'egress').mkdir(mode=0o700)
        self.journal.remove(self.token)
        self.networks.project_id = project
        network = self.networks.prepare_run(self.token, 'codex')
        check = health_containers.ContainerCheck(self.launcher.runtime.state_root,
            runner=self.podman, host_files=self.host)
        with mock.patch.object(container_launch, 'networks_for_runtime', return_value=self.networks):
            check._sweep(self.launcher.config)
        self.assertNotIn(network.name, self.netpod.networks)
        # A live intent keeps its network and HM-1 restores a stopped shared proxy.
        network = self.networks.prepare_run(self.token, 'codex')
        (directory / (self.token + '.json')).write_text('{}')
        self.netpod.containers[self.networks.proxy_name]['status'] = 'exited'
        with mock.patch.object(container_launch, 'networks_for_runtime', return_value=self.networks):
            check._sweep(self.launcher.config)
        proxy = self.netpod.containers[self.networks.proxy_name]
        self.assertEqual('running', proxy['status'])
        self.assertIn(network.name, proxy['networks'])

    @requirements('S26-ORPHAN')
    def test_primary_probe_cleans_effects_when_start_reply_is_lost(self):
        source = Path(__file__).resolve().parents[3] / 'scripts/probe_s26_container.py'
        spec = importlib.util.spec_from_file_location('s26_primary_probe', source)
        probe = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(probe)
        root = Path(self.workspace).parent / 'probe'
        root.mkdir(mode=0o700)
        original = container_launch.ContainerLauncher.start_provider
        created = []

        def lost_reply(launcher, *args, **kwargs):
            created.append(original(launcher, *args, **kwargs).handle)
            raise RuntimeError('lost start reply after engine effect')
        options = SimpleNamespace(machine=None, image=self.launcher.config.image)
        def probe_runtime(*args, **kwargs):
            # This fake runtime retains its fixture project identity; prepare that
            # project's private parent too, alongside the probe's random project.
            (root / 'state' / 'projects' / self.launcher.runtime.project_id).mkdir(mode=0o700, exist_ok=True)
            return self.launcher.runtime
        with mock.patch.object(self.launcher.runtime, 'state_root', root / 'state'), \
                mock.patch.object(self.networks, 'state_root', root / 'state'), \
                mock.patch.object(self.networks, 'authority_dir',
                    str(root / 'state' / 'projects' / self.launcher.runtime.project_id / 'egress')), \
                mock.patch.object(probe.cr, 'ContainerRuntime', side_effect=probe_runtime), \
                mock.patch.object(container_launch, 'networks_for_runtime', return_value=self.networks), \
                mock.patch.object(container_launch.ContainerLauncher, 'start_provider', lost_reply), \
                contextlib.redirect_stdout(io.StringIO()):
            with self.assertRaisesRegex(RuntimeError, 'cleanup still needs OS death proof'):
                probe.run(options, root)
        self.assertEqual(1, len(created))
        self.assertEqual({}, self.podman.containers)
        self.assertEqual({}, self.netpod.containers)
        self.assertEqual(['podman'], list(self.netpod.networks))

    @requirements('GL-CUS-8')
    def test_probe_finishes_lease_after_hm1_orphan_removal(self):
        """BLK-12: HM-1 removes the probe's Claude orphan with a runtime of its own, so the login lease the launcher's
        runtime holds is finished by the probe, and only once the OS has proven the container gone."""
        probe = self.probe()
        started = self.start(ClaudeAdapter())
        runtime = self.launcher.runtime_of(started)
        lease = runtime._login_leases[started.name]
        # custody until death proof: while the container runs, the lease is never finished
        self.assertFalse(runtime.finish_login_lease(started.name, cgroup_path=started.cgroup_path))
        self.assertTrue(lease.active)
        self.assertIn(started.name, runtime._login_leases)
        with mock.patch.object(container_launch, 'networks_for_runtime', return_value=self.networks), \
                contextlib.redirect_stdout(io.StringIO()):
            probe.hm1_removes_orphan(self.launcher, self.journal, runtime.state_root, started, None,
                                     self.launcher.config)
        self.assertNotIn(started.name, self.podman.containers)
        self.assertFalse(lease.active)
        self.assertNotIn(started.name, runtime._login_leases)
        # the login is free again: a new writer can be reserved
        self.store.reserve('claude', 'reader').writer.finish(gone=True)
        # a second finish finds nothing left to finish
        self.assertFalse(runtime.finish_login_lease(started.name, cgroup_path=started.cgroup_path))

    @requirements('GL-CUS-8')
    def test_a_lease_whose_finish_fails_stays_owned_and_a_retry_with_fresh_proof_finishes_it(self):
        """U4 fix round 1 M2: the runtime keeps its ownership handle until the lease is finished. A finalizer that
        raises once leaves the lease active AND still held by the runtime; a retry asks the OS again and finishes it.
        The runtime's own stop keeps it the same way (its gone answer never fails, the lease stays retryable)."""
        started = self.start(ClaudeAdapter())
        runtime = self.launcher.runtime_of(started)
        lease = runtime._login_leases[started.name]
        finish = type(lease).finish
        failures = []

        def flaky(this, *, gone):
            if not failures:
                failures.append(gone)
                raise OSError('the lease file could not be synced')
            return finish(this, gone=gone)
        proof = cr.GoneState('gone', 'the OS proved it gone')
        with mock.patch.object(runtime, 'gone', return_value=proof) as gone, \
                mock.patch.object(type(lease), 'finish', flaky):
            with self.assertRaises(OSError):
                runtime.finish_login_lease(started.name, cgroup_path=started.cgroup_path)
            self.assertTrue(lease.active)
            self.assertIs(lease, runtime._login_leases.get(started.name))
        # the runtime's own stop: a failing finish is noted, the stop stays "gone", and the lease stays held
        failures.clear()
        with mock.patch.object(type(lease), 'finish', flaky):
            result = runtime.stop(started.name, grace_seconds=0, cgroup_path=started.cgroup_path)
        self.assertEqual('gone', result.outcome)
        self.assertIn('login lease could not be finished', result.detail)
        self.assertTrue(lease.active)
        self.assertIs(lease, runtime._login_leases.get(started.name))
        # Spy on the real gone method: the retry must request a new OS proof before it finishes the lease.
        with mock.patch.object(runtime, 'gone', wraps=runtime.gone) as retry_gone:
            self.assertTrue(runtime.finish_login_lease(started.name, cgroup_path=started.cgroup_path))
        retry_gone.assert_called_once_with(started.name, cgroup_path=started.cgroup_path)
        self.assertFalse(lease.active)
        self.assertNotIn(started.name, runtime._login_leases)
        self.assertEqual(1, gone.call_count)  # the first try used the injected proof; the retry used the real method

    @requirements('GL-CUS-8')
    def test_probe_refuses_when_hm1_leaves_the_lease_unfinished(self):
        """The probe fails (never reports success) when the lease cannot be finished after HM-1."""
        probe = self.probe()
        started = self.start(ClaudeAdapter())
        runtime = self.launcher.runtime_of(started)
        with mock.patch.object(container_launch, 'networks_for_runtime', return_value=self.networks), \
                mock.patch.object(type(runtime), 'finish_login_lease', return_value=False, create=True), \
                contextlib.redirect_stdout(io.StringIO()):
            with self.assertRaisesRegex(RuntimeError, 'login lease was not finished'):
                probe.hm1_removes_orphan(self.launcher, self.journal, runtime.state_root, started, None,
                                         self.launcher.config)

    @requirements('GL-CUS-8')
    def test_probe_keeps_lease_when_hm1_finding_names_another_container(self):
        probe = self.probe()
        started = self.start(ClaudeAdapter())
        runtime = self.launcher.runtime_of(started)
        lease = runtime._login_leases[started.name]
        check_type = health_containers.ContainerCheck
        sweep = check_type._sweep

        def sweep_with_unrelated_finding(check, config):
            # Leave the engine effects and the target's OS death proof intact.
            return [replace(row, subject='another-container') if row.reason_code == 'orphan_removed' else row
                    for row in sweep(check, config)]

        with mock.patch.object(container_launch, 'networks_for_runtime', return_value=self.networks), \
                mock.patch.object(check_type, '_sweep', sweep_with_unrelated_finding), \
                contextlib.redirect_stdout(io.StringIO()):
            with self.assertRaisesRegex(RuntimeError, 'HM-1 did not remove the real orphan'):
                probe.hm1_removes_orphan(self.launcher, self.journal, runtime.state_root, started, None,
                                         self.launcher.config)
        self.assertTrue(runtime.gone(started.name, cgroup_path=started.cgroup_path).gone)
        self.assertTrue(lease.active)
        self.assertIs(lease, runtime._login_leases.get(started.name))

    # -- S26 fix round 1 (review 040-s26-review-run-20261205-093608: worker and verifier MEDIUMs, native-adjacent LOWs)
    @contextlib.contextmanager
    def held_policy(self):
        """Another process holding the shared policy flock (an independent open file description)."""
        Path(self.networks.authority_dir).mkdir(mode=0o700, parents=True, exist_ok=True)  # H-N09: protected folder
        fd = os.open(Path(self.networks.authority_dir) / 'policy.lock', os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX)
            yield
        finally:
            os.close(fd)

    def bounded(self, action, seconds=5.0):
        """Run `action` on a thread for at most `seconds`: (finished, {'value'|'error'}, thread)."""
        box = {}

        def target():
            try:
                box['value'] = action()
            except BaseException as error:
                box['error'] = error
        thread = threading.Thread(target=target, daemon=True)
        thread.start()
        thread.join(seconds)
        return not thread.is_alive(), box, thread

    @requirements('S26-DISPATCH')
    def test_r1_network_policy_wait_is_bounded_when_another_process_holds_it(self):
        def enter():
            with container_launch.network_policy(self.networks):
                return 'entered'
        with mock.patch.object(container_launch, 'NETWORK_POLICY_WAIT_SECONDS', 0.2, create=True), \
                self.held_policy():
            started = time.monotonic()
            finished, box, thread = self.bounded(enter)
            self.assertTrue(finished, 'network_policy blocked past its bound')
            self.assertLess(time.monotonic() - started, 3.0)
        thread.join(5)
        self.assertIsInstance(box.get('error'), container_launch.NetworkPolicyBusy)
        self.assertFalse(container_launch.NETWORK_LOCK._is_owned())

    @requirements('S26-REFUSAL')
    def test_r1_busy_network_policy_refuses_launch_without_create_or_held_network(self):
        with mock.patch.object(container_launch, 'NETWORK_POLICY_WAIT_SECONDS', 0.2, create=True), \
                self.held_policy():
            finished, box, thread = self.bounded(lambda: self.start(CodexAdapter()))
            self.assertTrue(finished, 'a launch waited unbounded on the network policy lock')
        thread.join(5)
        self.assertIsInstance(box.get('error'), container_launch.ContainerLaunchRefused)
        self.assertEqual([], self.podman.commands('create'))
        self.assertEqual({}, self.launcher._network_runs)
        self.assertNotIn(self.networks.network_name(self.token), self.netpod.networks)
        self.assertEqual('intent', self.journal.entry(self.token)['state'])
        # Nothing was held: the same run launches once the policy is free, and stops clean.
        started = self.start(CodexAdapter())
        self.assertTrue(self.launcher.stop(started))

    @requirements('S26-GONE')
    def test_r1_gone_stop_is_recorded_promptly_and_hm1_keeps_network_retry_when_policy_busy(self):
        project = self.launcher.runtime.project_id
        started = self.start(CodexAdapter())
        network = self.networks.network_name(self.token)
        with mock.patch.object(container_launch, 'NETWORK_RELEASE_WAIT_SECONDS', 0.2, create=True), \
                self.held_policy():
            finished, box, thread = self.bounded(lambda: self.launcher.stop(started))
            self.assertTrue(finished, 'a proven-gone stop waited unbounded on the network policy lock')
        thread.join(5)
        self.assertIs(True, box.get('value'))
        self.assertEqual('gone', self.journal.entry(self.token)['state'])
        self.assertIn(network, self.netpod.networks)  # durable retry work kept for HM-1
        self.assertTrue(self.launcher.stop(started))  # proven gone: never stopped again
        self.journal.remove(self.token)
        (self.launcher.runtime.state_root / 'projects' / project / 'egress').mkdir(mode=0o700, exist_ok=True)
        check = health_containers.ContainerCheck(self.launcher.runtime.state_root, runner=self.podman,
                                                 host_files=self.host)
        with mock.patch.object(container_launch, 'networks_for_runtime', return_value=self.networks):
            check._network_maintenance(self.launcher.config, self.podman, None)
        self.assertNotIn(network, self.netpod.networks)

    @requirements('S26-GONE')
    def test_r1_unsafe_login_lock_never_turns_proven_gone_into_stop_failed(self):
        started = self.start(CodexAdapter())
        unsafe = self.launcher.runtime.state_root / 'login-locks' / 'claude-other.lock'
        unsafe.write_text('container:someone-else\n')
        os.chmod(unsafe, 0o644)
        self.assertTrue(self.launcher.stop(started))
        self.assertEqual('gone', self.journal.entry(self.token)['state'])
        self.assertNotIn(self.networks.network_name(self.token), self.netpod.networks)
        self.assertEqual('container:someone-else\n', unsafe.read_text())  # skipped, never cleared
        from codex_agents.login_store import LoginBusy
        with self.assertRaises(LoginBusy):
            self.store.start(CodexAdapter(), 'reader', request={'prompt': 'x'}, run=lambda plan: None)
        os.chmod(unsafe, 0o600)
        self.assertFalse(self.launcher.complete_custody(started))  # noted inode still needs reconciliation
        with self.assertRaises(LoginBusy):
            self.store.start(CodexAdapter(), 'reader', request={'prompt': 'x'}, run=lambda plan: None)
        replacement = unsafe.with_suffix('.replacement')
        replacement.write_text(unsafe.read_text())
        os.chmod(replacement, 0o600)
        os.replace(replacement, unsafe)  # a new private inode alone is not reconciliation (F2d, GL-ID-4)
        self.assertFalse(self.launcher.complete_custody(started))
        note = unsafe.parent.parent / 'login-reconcile' / 'claude-other.json'
        recorded = json.loads(note.read_text())
        self.assertEqual((unsafe.stat().st_dev, unsafe.stat().st_ino),
                         (recorded['device'], recorded['inode']))
        self.assertEqual('unknown', recorded['container'])  # refusal cannot attribute the replacement marker
        os.remove(unsafe.with_suffix('.refused'))
        self.assertFalse(self.launcher.complete_custody(started))  # the matching note still refuses this inode
        self.assertTrue(unsafe.with_suffix('.refused').exists())  # that skip persists refusal again
        # Model complete owner reconciliation after checking no run uses this login:
        # remove the matching note as well as the independent record, keeping the safe replacement.
        os.remove(note)
        os.remove(unsafe.with_suffix('.refused'))
        self.assertTrue(self.launcher.complete_custody(started))
        self.assertEqual('container:someone-else\n', unsafe.read_text())
        lease = self.store.start(CodexAdapter(), 'reader', request={'prompt': 'x'}, run=lambda plan: None)
        lease.finish(gone=True)

    @requirements('S26-GONE')
    @requirements('U18-I3')
    def test_r1_login_marker_recovery_failure_never_blocks_c4_settlement(self):
        from codex_agents.container_recovery import ContainerRecovery
        (self.launcher.runtime.state_root / 'projects' / self.launcher.runtime.project_id / 'egress').mkdir(mode=0o700)
        self.launcher.start_dispatch(self.bridge_id, CodexAdapter(), {'prompt': 'fixture'},
            workspace=self.workspace, run_tag='a' * 32, deadline_ns=time.monotonic_ns() + 60_000_000_000)
        self.journal.release()
        # Model host OS descriptor closure; listener resources remain recoverable.
        for owner in self.launcher._network_runs.values():
            owner.transport._unlock()
        journal = LaunchJournal(self.journal.directory)
        self.addCleanup(journal.release)
        runtime = container_launch.TrustedContainerRuntime(self.launcher.runtime.project_id, runner=self.podman,
            host_files=self.host, workspace_base=str(Path(self.workspace).parent),
            state_root=self.launcher.runtime.state_root, platform=self.launcher.runtime.platform,
            monotonic=self.clock.monotonic, sleep=self.clock.sleep)
        launcher = container_launch.ContainerLauncher(runtime, journal, self.launcher.config,
                                                       clock=self.clock.monotonic)
        launcher.networks_for = lambda runtime: self.networks
        settled = []
        from codex_agents.project_driver import RunDriver
        from tests.login_identity_support import install_after_observer
        observer = object.__new__(RunDriver)
        observations = install_after_observer(self, observer, launcher, journal)
        recovery = ContainerRecovery(launcher, journal, fence=lambda entry: None,
            settle=lambda entry: settled.append(entry['token']) or {'state': 'settled'},
            remove_workspace=lambda path: True, observe_after=observer._observe_recovered_after,
            clock=self.clock.monotonic)
        with mock.patch.object(cr.ContainerRuntime, 'recover_login', side_effect=OSError('racing lock file')):
            # F2d fix 1: arbitrary recovery errors do not establish durable login custody.
            self.assertEqual({}, recovery.recover(journal.entries(), orphans=False))
        self.assertEqual([], settled)
        self.assertEqual('gone', journal.entry(self.token)['state'])
        self.clock.now += container_launch.stop_retry_delay(1)
        with mock.patch.object(cr.ContainerRuntime, 'recover_login', return_value=()):
            self.assertEqual({self.token: 'settled'}, recovery.recover(journal.entries(), orphans=False))
        self.assertEqual([self.token], settled)
        self.assertNotIn(self.networks.network_name(self.token), self.netpod.networks)
        self.assertEqual(1, len(observations))

    @requirements('S26-OFF', 'S26-ORPHAN')
    def test_r1_hm1_switched_off_orphan_stop_never_touches_login_locks(self):
        project = 'prj_' + 'a' * 32
        directory = self.launcher.runtime.state_root / 'projects' / project / 'launches'
        directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        (self.launcher.runtime.state_root / 'login-locks').mkdir(mode=0o700, exist_ok=True)
        orphan = cr.ContainerRuntime(project, runner=self.podman, host_files=self.host).identity('lnc_' + 'd' * 32)
        self.podman.add_container(orphan.name, orphan.labels)
        check = health_containers.ContainerCheck(self.launcher.runtime.state_root, settings=lambda: None,
                                                 runner=self.podman, host_files=self.host)
        with mock.patch.object(LoginStore, 'recover_container',
                               side_effect=AssertionError('login-locks touched while switched off')) as recover:
            findings = check._sweep(None)
        self.assertIn('orphan_removed', [item.reason_code for item in findings])
        self.assertIsNone(self.podman.find(orphan.name))
        recover.assert_not_called()

    def probe_main(self, probe, base):
        argv = ['probe_s26_container.py', '--workspace-base', str(base), '--machine', 'cocolo',
                '--image', self.launcher.config.image]
        environment = {key: value for key, value in os.environ.items() if key != 'COCOLO_SKIP_REAL_PODMAN'}
        errors = io.StringIO()
        with mock.patch.object(sys, 'argv', argv), mock.patch.dict(os.environ, environment, clear=True), \
                mock.patch.object(probe.cr, 'reviewed_image_problems', return_value=[]), \
                contextlib.redirect_stderr(errors), contextlib.redirect_stdout(io.StringIO()):
            code = probe.main()
        return code, errors.getvalue()

    @requirements('S26-ORPHAN')
    def test_r1_probe_main_keeps_recovery_root_when_cleanup_is_incomplete(self):
        probe = self.probe()
        base = Path(self.workspace).parent / 'probe-base'
        base.mkdir(mode=0o700)
        with mock.patch.object(probe.cr, 'ContainerRuntime', return_value=self.launcher.runtime), \
                mock.patch.object(container_launch, 'networks_for_runtime', return_value=self.networks), \
                mock.patch.object(container_launch.ContainerLauncher, 'start_provider', side_effect=RuntimeError('start')), \
                mock.patch.object(self.launcher.runtime, 'stop', side_effect=RuntimeError('stop')), \
                mock.patch.object(self.networks, 'release_run', side_effect=RuntimeError('release')), \
                mock.patch.object(self.networks, 'stop_proxy', side_effect=RuntimeError('proxy')), \
                mock.patch.object(container_launch.ContainerLauncher, 'close'), \
                mock.patch.object(probe.LaunchJournal, 'release'):
            code, errors = self.probe_main(probe, base)
        self.assertEqual(1, code)
        kept = list(base.iterdir())
        self.assertEqual(1, len(kept), 'the recovery root was deleted with effects possibly alive')
        self.assertTrue(any((kept[0] / 'state' / 'projects').iterdir()))  # journal records survive
        self.assertIn('cleanup incomplete', errors)
        self.assertIn(str(kept[0]), errors)

    @requirements('S26-ORPHAN')
    def test_r1_probe_main_removes_root_only_after_cleanup_is_proven(self):
        probe = self.probe()
        for name, outcome in (('success', 0), ('refused', RuntimeError('ordinary refusal after clean cleanup'))):
            with self.subTest(outcome=name):
                base = Path(self.workspace).parent / ('probe-' + name)
                base.mkdir(mode=0o700)

                def run(args, root, outcome=outcome):
                    (root / 'state').mkdir(mode=0o700)
                    if isinstance(outcome, Exception):
                        raise outcome
                    return outcome
                with mock.patch.object(probe, 'run', run):
                    code, _ = self.probe_main(probe, base)
                self.assertEqual(0 if outcome == 0 else 1, code)
                self.assertEqual([], list(base.iterdir()))


class DefaultTests(unittest.TestCase):
    __why_not_scenario__ = 'The shipped switch is a source constant, independent of child environment.'

    @requirements('S26-OFF')
    def test_default_stays_off_even_with_child_environment_switches(self):
        # A fresh copy of the shipped source, never importlib.reload: a reload would replace the module's classes
        # and NETWORK_LOCK for every later test in the process (review r1, verifier LOW).
        name = 'codex_agents._s26_fresh_container_launch'
        spec = importlib.util.spec_from_file_location(name, container_launch.__file__)
        fresh = importlib.util.module_from_spec(spec)
        with mock.patch.dict(os.environ, {'COCOLO_CONTAINERS': '1', 'COCOLO_CONTAINER_IMAGE': 'evil'}), \
                mock.patch.dict(sys.modules, {name: fresh}):
            spec.loader.exec_module(fresh)
            self.assertIsNone(fresh.SETTINGS)
            self.assertIsNone(fresh.launcher_for('project', None))
        self.assertIs(sys.modules['codex_agents.container_launch'], container_launch)

    @requirements('S26-REFUSAL')
    def test_read_only_configuration_refuses_writable_workspace(self):
        config = container_launch.ContainerLaunchConfig('image', 'profile', workspace_writable=True)
        with self.assertRaises(ValueError):
            container_launch.read_only_config(config)

    @requirements('S26-OFF', 'S26-REFUSAL', 'GL-ACT-1')
    def test_each_open_ipc_blocker_refuses_activation_before_state_or_engine_access(self):
        config = container_launch.ContainerLaunchConfig('image', 'profile')
        # GL-ACT-1 (S26 go-live U1): the five runner gates join the eight S26 review gates.
        self.assertEqual({'vm_share_layout', 'identity_login_binding', 's20_low_d', 's20_low_b', 's20_low_c',
                          'choice6_seccomp_review', 'reviewed_image', 's29a', 'runner_write_profile', 'runner_store',
                          'independent_deadline', 'runner_transport', 'login_confidentiality'},
                         {key for key, _ in container_launch.ACTIVATION_BLOCKERS})
        for blocker, reason in (
                ('vm_share_layout', 'VM share layout'),
                ('identity_login_binding', 'identity to login binding'),
                ('s20_low_d', 'S20 LOW-D')):
            with self.subTest(blocker=blocker), \
                    mock.patch.object(container_launch, 'SETTINGS', config), \
                    mock.patch.object(container_launch, 'ACTIVATION_BLOCKERS', ((blocker, reason),), create=True), \
                    mock.patch.object(container_launch, 'machine_for') as machine, \
                    mock.patch.object(container_launch, 'runtime_for') as runtime:
                with self.assertRaisesRegex(container_launch.ContainerLaunchRefused, reason):
                    container_launch.launcher_for('project', None)
                machine.assert_not_called()
                runtime.assert_not_called()
        # GL-ACT-1: EVERY shipped gate, alone, refuses before machine, state (the journal's state root) or engine.
        for blocker, reason in container_launch.ACTIVATION_BLOCKERS:
            with self.subTest(shipped=blocker), \
                    mock.patch.object(container_launch, 'SETTINGS', config), \
                    mock.patch.object(container_launch, 'ACTIVATION_BLOCKERS', ((blocker, reason),)), \
                    mock.patch.object(container_launch, 'journal_state_root') as state, \
                    mock.patch.object(container_launch, 'machine_for') as machine, \
                    mock.patch.object(container_launch, 'runtime_for') as runtime:
                with self.assertRaisesRegex(container_launch.ContainerLaunchRefused, re.escape(reason)):
                    container_launch.launcher_for('project', object())
                state.assert_not_called()
                machine.assert_not_called()
                runtime.assert_not_called()

    @requirements('S26-OFF', 'S26-REFUSAL')
    def test_r1_review_gates_are_activation_blockers_in_code(self):
        """Review r1 (verifier): S20 LOW-B/C, the Choice 6 seccomp review, the reviewed image, S29a and the
        admitted-identity binding are refused in code, not only by SETTINGS staying None."""
        blockers = dict(container_launch.ACTIVATION_BLOCKERS)
        for key in ('identity_login_binding', 's20_low_b', 's20_low_c', 'choice6_seccomp_review', 'reviewed_image',
                    's29a'):
            self.assertIn(key, blockers)
            self.assertTrue(blockers[key].strip())
        config = container_launch.ContainerLaunchConfig('image', 'profile')
        with mock.patch.object(container_launch, 'SETTINGS', config), \
                mock.patch.object(container_launch, 'machine_for') as machine, \
                mock.patch.object(container_launch, 'runtime_for') as runtime:
            with self.assertRaises(container_launch.ContainerLaunchRefused) as caught:
                container_launch.launcher_for('project', None)
        for reason in blockers.values():
            self.assertIn(reason, str(caught.exception))
        machine.assert_not_called()
        runtime.assert_not_called()

    @requirements('S26-OFF', 'GL-ACT-2')
    def test_r1_production_launcher_call_never_passes_explicit_settings(self):
        """Review r1 (verifier LOW): explicit `settings` skips the activation gates (tests and the primary probe
        only). Every product call of launcher_for passes no settings, so the gates always apply in production."""
        import ast
        package = Path(container_launch.__file__).parent
        calls = []
        for path in sorted(package.rglob('*.py')):
            for node in ast.walk(ast.parse(path.read_text(encoding='utf-8'))):
                if isinstance(node, ast.Call) and getattr(node.func, 'attr', getattr(node.func, 'id', None)) == 'launcher_for':
                    calls.append((path.name, len(node.args), [keyword.arg for keyword in node.keywords]))
        self.assertEqual([('project_driver.py', 2, [])], calls)
        # GL-ACT-2 (S26 go-live U1), extended to the runner modules and every product route: the whole installed
        # orchestration tree and the repository scripts. Any form that could reach the gate-skipping seam counts:
        # an aliased import, a reference that is not a plain call (partial, a stored callable), getattr by name,
        # extra positional or ** arguments, and direct ContainerLauncher construction (no gates at all). Only the
        # primary probe may use the seam; container_launch.py itself defines it.
        orchestration = package.parent
        scripts = Path(__file__).resolve().parents[3] / 'scripts'
        runner_modules = sorted(str(path.relative_to(orchestration)) for path in package.rglob('*.py')
                                if 'runner' in path.name and 'review_runner' not in path.name)
        for name in ('codex_agents/runner.py', 'codex_agents/adapters/runner_transport.py',
                     'codex_agents/adapters/codex_runner.py', 'codex_agents/adapters/claude_runner.py'):
            self.assertIn(name, runner_modules)
        sources = seam_pin_sources(orchestration, scripts, Path(container_launch.__file__))
        self.assertTrue(set(orchestration / name for name in runner_modules) <= set(sources))
        self.assertEqual([('codex_agents/project_driver.py', 'call', 2, [])],
                         [hit for path in sources for hit in launcher_seam_references(path, orchestration, scripts)])
        # U1 fix round 1 (L1): the scripts root is really scanned, nested scripts included, the probe only at its
        # exact path. (M1): computed access fails closed; these are the reviewed existing computed loads, none of
        # which reaches a launcher seam (test seams, exception typing, bytecode loading, owner tools, and N094's
        # private-folder validation).
        self.assertIn(scripts / 'setup_wizard' / 'effects.py', sources)
        self.assertNotIn(scripts / PROBE, sources)
        self.assertEqual(REVIEWED_COMPUTED_ACCESS,
                         [hit for path in sources for hit in seam_dynamic_access(path, orchestration, scripts)])

    @requirements('GL-ACT-2')
    def test_u1r1_seam_pin_reports_computed_access_to_the_launch_module(self):
        """U1 fix round 1, M1 (review 040-s26-u1-review): a computed name (getattr(container_launch, 'launcher_' +
        'for'), vars(...)[...], __dict__, globals(), a module loaded by a computed name) reaches the gate-skipping
        seam without naming it, so the pin must report every such form. Planted files only; nothing is imported."""
        import tempfile
        planted = {
            'computed_getattr': "from codex_agents import container_launch\n"
                                "getattr(container_launch, 'launcher_' + 'for')(p, j, settings=c)\n",
            'computed_construct': "from . import container_launch\n"
                                  "getattr(container_launch, 'Container' + 'Launcher')(r, j, c)\n",
            'vars_lookup': "from . import container_launch\nvars(container_launch)['launcher_' + 'for'](p, j, settings=c)\n",
            'dict_lookup': "from . import container_launch\ncontainer_launch.__dict__[name](p, j, settings=c)\n",
            'module_alias': "from . import container_launch as cl\nseam = cl\n",
            'module_passed': "from . import container_launch\nopen_seam(container_launch)\n",
            'dotted_import': "import codex_agents.container_launch as cl\ngetattr(cl, name)(p, j, settings=c)\n",
            'package_attribute': "import codex_agents\ngetattr(codex_agents.container_launch, name)(p, j, settings=c)\n",
            'globals_lookup': "from . import container_launch\nglobals()['container_' + 'launch'].SETTINGS\n",
            'computed_import': "import importlib\nimportlib.import_module('codex_agents.' + name)\n",
            'computed_sys_modules': "import sys\nsys.modules['codex_agents.container_' + 'launch']\n",
            'computed_sys_modules_get': "import sys\nsys.modules.get(name)\n",
            'repository_module_lookup': "from . import project_driver\ngetattr(project_driver, 'container_' + 'launch')\n",
            'star_import': "from .container_launch import *\n",
            'module_by_name_unused': "import importlib\nseam = importlib.import_module('codex_agents.container_launch')\n",
            'switch_write': "from . import container_launch\ncontainer_launch.SETTINGS = config\n",
            'private_access': "from . import container_launch\ncontainer_launch._launcher(p, j, c)\n",
        }
        allowed = ("from . import container_launch\nimport signal\n"
                   "off = container_launch.SETTINGS is None or bool(container_launch.ACTIVATION_BLOCKERS)\n"
                   "clone_module('container_launch').SETTINGS\ngetattr(signal, name)\ngetattr(self, name)\n")
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / 'allowed.py').write_text(allowed, encoding='utf-8')
            self.assertEqual([], seam_pin_hits(root / 'allowed.py', root))
            for name, text in planted.items():
                with self.subTest(form=name):
                    path = root / (name + '.py')
                    path.write_text(text, encoding='utf-8')
                    self.assertTrue(seam_pin_hits(path, root), name)

    @requirements('GL-ACT-2')
    def test_u1k1_seam_pin_reports_namespace_and_star_imports_from_the_launch_module(self):
        """U1 acceptance correction K1 (confirm review 040-s26-u1-confirm, MEDIUM): `from codex_agents.container_launch
        import __dict__ as ns` then ns['launcher_' + 'for'](p, j, settings=c) reaches the gate-skipping seam with no
        form the pin knew. Importing any dunder, private name or namespace object (anything the launch module does
        not define itself, e.g. a module it imports) from it, reading such a name off the module, and any star import
        of it, is reported. Planted files only; nothing is imported."""
        import tempfile
        planted = {
            'dict_import_call': "from codex_agents.container_launch import __dict__ as ns\n"
                                "ns['launcher_' + 'for'](p, j, settings=c)\n",
            'deferred_dict_import': "def later(name):\n    from .container_launch import __dict__ as ns\n"
                                    "    return ns[name](p, j, settings=c)\n",
            'getattribute_import': "from codex_agents.container_launch import __getattribute__ as read\n"
                                   "read('launcher_' + 'for')(p, j, settings=c)\n",
            'builtins_import': "from .container_launch import __builtins__ as b\n",
            'loader_import': "from codex_agents.container_launch import __loader__, __spec__\n",
            'private_import': "from .container_launch import _private\n",
            'module_object_import': "from codex_agents.container_launch import sys as s\n"
                                    "getattr(s.modules['codex_agents.container_' + n], name)(p, j, settings=c)\n",
            'imported_module_import': "from .container_launch import user_settings\n",
            'module_object_read': "from codex_agents import container_launch\n"
                                  "container_launch.sys.modules['codex_agents.container_' + n]\n",
            'mixed_import': "from codex_agents.container_launch import ContainerLaunchConfig, __dict__\n",
            'star_import': "from codex_agents.container_launch import *\n",
        }
        allowed = ("from codex_agents.container_launch import ContainerLaunchConfig, ContainerLaunchRefused\n"
                   "from .container_launch import StartedContainer, stop_retry_delay\n"
                   "from . import container_launch\n"
                   "off = container_launch.SETTINGS is None or bool(container_launch.ACTIVATION_BLOCKERS)\n")
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / 'allowed.py').write_text(allowed, encoding='utf-8')
            self.assertEqual([], seam_pin_hits(root / 'allowed.py', root))
            for name, text in planted.items():
                with self.subTest(form=name):
                    path = root / (name + '.py')
                    path.write_text(text, encoding='utf-8')
                    self.assertIn(('namespace-import' if 'import' in name else 'module-use'),
                                  [hit[1] for hit in seam_pin_hits(path, root)], name)

    @requirements('GL-ACT-2')
    def test_u1r1_seam_pin_exempts_only_the_exact_probe_and_needs_the_scripts_root(self):
        """U1 fix round 1, L1: only `scripts/probe_s26_container.py` itself is exempt (a same-named file elsewhere is
        scanned), and a missing scripts or orchestration root fails instead of scanning nothing."""
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            orchestration, scripts = root / 'orchestration', root / 'scripts'
            (orchestration / 'codex_agents').mkdir(parents=True)
            (scripts / 'production').mkdir(parents=True)
            launch = orchestration / 'codex_agents' / 'container_launch.py'
            launch.write_text('', encoding='utf-8')
            (orchestration / 'codex_agents' / 'product.py').write_text('x = 1\n', encoding='utf-8')
            call = 'from codex_agents.container_launch import launcher_for\nlauncher_for(p, j, settings=c)\n'
            (scripts / PROBE).write_text(call, encoding='utf-8')
            (scripts / 'production' / PROBE).write_text(call, encoding='utf-8')
            sources = seam_pin_sources(orchestration, scripts, launch)
            self.assertNotIn(scripts / PROBE, sources)
            self.assertNotIn(launch, sources)
            self.assertIn(scripts / 'production' / PROBE, sources)
            self.assertIn(('production/probe_s26_container.py', 'call', 2, ['settings']),
                          [hit for path in sources for hit in seam_pin_hits(path, orchestration, scripts)])
            for missing in ((orchestration, root / 'no-scripts'), (root / 'no-orchestration', scripts)):
                with self.subTest(missing=missing), self.assertRaises(AssertionError):
                    seam_pin_sources(*missing, launch)
            (scripts / PROBE).unlink()
            with self.assertRaises(AssertionError):     # the exemption names a file that is not there any more
                seam_pin_sources(orchestration, scripts, launch)

    @requirements('GL-ACT-2')
    def test_u1r2_launch_module_has_only_the_reviewed_seam_sites(self):
        """U1 fix round 2, M2 (verifier, review 040-s26-u1-review): container_launch.py itself is scanned too. Inside
        it the seam may appear only at its reviewed sites: `def launcher_for`, `class ContainerLauncher` and the one
        gated construction inside launcher_for. A re-export, alias, wrapper, subclass or computed reach fails."""
        launch = Path(container_launch.__file__)
        self.assertEqual('container_launch.py', launch.name)
        self.assertEqual(REVIEWED_LAUNCH_MODULE_SITES, launch_module_seam_sites(launch))

    @requirements('GL-ACT-2')
    def test_u1r2_launch_module_scan_reports_reexports_and_wrappers(self):
        """U1 fix round 2, M2: planted forms in a copy of the launch module (never imported) each change the sites,
        so the pin above fails on them; the shipped source alone matches the reviewed sites."""
        import tempfile
        shipped = Path(container_launch.__file__).read_text(encoding='utf-8')
        planted = {
            'alias': 'open_launcher = launcher_for\n',
            'wrapper_call': 'def open_launcher(p, j, c):\n    return launcher_for(p, j, settings=c)\n',
            'wrapper_positional': 'def open_launcher(p, j, c):\n    return launcher_for(p, j, c)\n',
            'wrapper_construct': 'def open_launcher(r, j, c):\n    return ContainerLauncher(r, j, c)\n',
            'subclass': 'class FreeLauncher(ContainerLauncher):\n    pass\n',
            'partial': 'import functools\nopen_launcher = functools.partial(launcher_for, settings=None)\n',
            'export_list': "__all__ = ['launcher_for']\n",
            'export_string': "EXPORTED = 'ContainerLauncher'\n",
            'redefinition': 'def launcher_for(project_id, journal, settings=None):\n    return None\n',
            'class_builder': 'class Builder:\n    @classmethod\n    def make(cls, r, j, c):\n        return cls(r, j, c)\n',
            'type_copy': 'def again(launcher, r, j, c):\n    return type(launcher)(r, j, c)\n',
            'class_attribute': 'def again(launcher, r, j, c):\n    return launcher.__class__(r, j, c)\n',
            'new': 'def blank(kind):\n    return kind.__new__(kind)\n',
            'globals_lookup': "def find(name):\n    return globals()['launcher_' + name]\n",
            'own_module': 'def find(name):\n    return getattr(sys.modules[__name__], name)\n',
            'computed_getattr': 'def find(module, name):\n    return getattr(module, name)\n',
            'exec': "exec('open_launcher = launcher_' + 'for')\n",
            'module_loader': "import importlib\nme = importlib.import_module(__name__)\n",
        }
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'container_launch.py'
            path.write_text(shipped, encoding='utf-8')
            self.assertEqual(REVIEWED_LAUNCH_MODULE_SITES, launch_module_seam_sites(path))
            for name, text in planted.items():
                with self.subTest(form=name):
                    path.write_text(shipped + '\n\n' + text, encoding='utf-8')
                    self.assertNotEqual(REVIEWED_LAUNCH_MODULE_SITES, launch_module_seam_sites(path), name)
