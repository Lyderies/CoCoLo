"""S26 go-live U1 (GL-ACT-1..3): the runner gates are closed ACTIVATION_BLOCKERS in code, no flag closes a gate, and
the runner stays off while any gate is open.

Nothing here switches anything on: the shipped gates stay in place and SETTINGS stays None. The runner start is
exercised through its public entry (`runner.main`) with the Runner, its lifetime and its process group replaced, so no
child, record, socket or engine is ever used.
"""
import ast
import contextlib
import functools
import importlib.util
import io
import os
from pathlib import Path
import sys
import unittest
from unittest import mock

import tests.support  # noqa: F401  (puts the installed orchestration package on the path)
from test_framework import requirements
from codex_agents import container_launch

RUNNER_GATES = ('runner_write_profile', 'runner_store', 'independent_deadline', 'runner_transport',
                'login_confidentiality')
RUNNER_OFF = "Runner sessions need S26 containers (owner decision 1048); not offered in 0.8.87."
SOURCE = Path(container_launch.__file__)
ORCHESTRATION = SOURCE.parents[1]
SCRIPTS = Path(__file__).resolve().parents[3] / 'scripts'


def shipped_blockers_literal():
    """The ACTIVATION_BLOCKERS value exactly as written in the reviewed source (every module-level binding)."""
    tree = ast.parse(SOURCE.read_text(encoding='utf-8'))
    bound = [node for node in tree.body if isinstance(node, (ast.Assign, ast.AnnAssign, ast.AugAssign))
             and any(isinstance(target, ast.Name) and target.id == 'ACTIVATION_BLOCKERS'
                     for target in (node.targets if isinstance(node, ast.Assign) else [node.target]))]
    return bound


# U1 fix round 2 (L2): the gate and the switch, by name.
GATE_NAMES = ('ACTIVATION_BLOCKERS', 'SETTINGS')
NAMESPACE_CALLS = ('globals', 'locals', 'vars')
NAMESPACE_MUTATORS = ('update', 'setdefault', 'pop', 'popitem', 'clear', '__setitem__', '__delitem__')
# The reviewed computed writes that exist today: none names a gate or reaches container_launch (bytecode loaders of the
# entry files, argparse/exception/dataclass field copies, module aliasing in sys.modules, test-worker socket guards,
# setup-wizard in-process stand-ins). A new one fails until it is reviewed and added here.
REVIEWED_COMPUTED_WRITES = [
    ('cli.py', 'run-code', "exec(compile(_bc_handle.read(), _bc_file, 'exec'), _bc_namespace)"),
    ('cli.py', 'computed-write', 'setattr(args, name, BUNDLE_ROOT)'),
    ('codex_agents/claude_activity.py', 'namespace-write', 'sys.modules[__name__]'),
    ('codex_agents/claude_host.py', 'namespace-write', 'sys.modules[__name__]'),
    ('codex_agents/codex_activity.py', 'namespace-write', 'sys.modules[__name__]'),
    ('codex_agents/core_api.py', 'run-code', "exec(compile(_bc_handle.read(), _bc_file, 'exec'), _bc_namespace)"),
    ('codex_agents/egress_proxy.py', 'run-code', "exec(compile(_bc_handle.read(), _bc_file, 'exec'), _bc_namespace)"),
    ('codex_agents/health_spiral.py', 'namespace-write', "check.__dict__.pop('status_summary', None)"),
    ('codex_agents/ledger_owner.py', 'computed-write', 'setattr(error, key, value)'),
    ('codex_agents/process_tree.py', 'run-code', "exec(compile(_bc_handle.read(), _bc_file, 'exec'), _bc_namespace)"),
    ('codex_agents/process_tree.py', 'namespace-write', 'sys.modules[spec.name]'),
    ('codex_agents/project_cleanup.py', 'namespace-write', "store.__dict__.setdefault('_verified_cleanups', {})"),
    ('codex_agents/project_driver.py', 'computed-write', 'setattr(restored, name, value[name])'),
    ('codex_agents/service_record.py', 'namespace-write', 'globals()[name]'),
    ('codex_agents/session_guard.py', 'namespace-write', 'sys.modules[__name__]'),
    ('codex_agents/signature_process.py', 'run-code',
     "exec(compile(_bc_handle.read(), _bc_file, 'exec'), _bc_namespace)"),
    ('collector_host.py', 'run-code', "exec(compile(_bc_handle.read(), _bc_file, 'exec'), _bc_namespace)"),
    ('gate_hook.py', 'run-code', "exec(compile(_bc_handle.read(), _bc_file, 'exec'), _bc_namespace)"),
    ('learning_hook.py', 'run-code', "exec(compile(_bc_handle.read(), _bc_file, 'exec'), _bc_namespace)"),
    ('project_host.py', 'run-code', "exec(compile(_bc_handle.read(), _bc_file, 'exec'), _bc_namespace)"),
    ('scripts/attest.py', 'run-code', "exec(compile(_bc_handle.read(), _bc_file, 'exec'), _bc_namespace)"),
    ('scripts/e2e_lifecycle.py', 'namespace-write', "globals()['requirements']"),
    ('scripts/e2e_lifecycle.py', 'namespace-write', "globals()['requirements']"),
    ('scripts/install.py', 'run-code', "exec(compile(_bc_handle.read(), _bc_file, 'exec'), _bc_namespace)"),
    ('scripts/linux_limits_check.py', 'namespace-write', 'sys.modules[name]'),
    ('scripts/linux_limits_check.py', 'namespace-write', 'sys.modules[name]'),
    ('scripts/linux_limits_check.py', 'namespace-write', 'sys.modules[key]'),
    ('scripts/setup-wizard.py', 'run-code', "exec(compile(_bc_handle.read(), _bc_file, 'exec'), _bc_namespace)"),
    ('scripts/setup_wizard/inproc.py', 'namespace-write', "sys.modules['cocolo_clone_cli']"),
    ('scripts/setup_wizard/inproc.py', 'computed-write', 'setattr(target, name, value)'),
    ('scripts/setup_wizard/inproc.py', 'namespace-write', "sys.modules.pop('cocolo_clone_cli', None)"),
    ('scripts/setup_wizard/inproc.py', 'computed-write', 'setattr(module, name, checkpointed(step))'),
    ('scripts/setup_wizard/inproc.py', 'computed-write', 'setattr(target, name, old)'),
    ('scripts/test_worker.py', 'computed-write', 'setattr(select, name, Poll)'),
    ('scripts/test_worker.py', 'computed-write',
     "setattr(socket.socket, name, refused('socket.' + name, getattr(socket.socket, name)))"),
    ('scripts/test_worker.py', 'computed-write', "setattr(socket, name, refused('socket.' + name, getattr(socket, name)))"),
]


LAUNCH_MODULE = 'container_launch'


@functools.cache
def launch_module_definitions():
    """U1 acceptance correction K1: the public names container_launch.py binds itself at module level (a def, a
    class, an assignment target), read from the shipped source. Not the names it imports (modules such as sys or
    user_settings are namespaces), not dunders, not private names."""
    names = set()
    for node in ast.parse(SOURCE.read_text(encoding='utf-8')).body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            names.add(node.name)
        elif isinstance(node, (ast.Assign, ast.AnnAssign, ast.AugAssign)):
            for target in node.targets if isinstance(node, ast.Assign) else [node.target]:
                names.update(name.id for name in ast.walk(target) if isinstance(name, ast.Name))
    return frozenset(name for name in names if not name.startswith('_'))


def launch_namespace_imports(tree, relative):
    """U1 acceptance correction K1 (confirm review 040-s26-u1-confirm, MEDIUM): `from codex_agents.container_launch
    import __dict__ as ns` (also `__getattribute__`, `__builtins__`, a module the launch module imports, any private
    name) hands out the launch module's namespace under a local name no scan follows. Every `from ... import` of the
    launch module (absolute or relative, at any depth, deferred inside a function too) may import only names the
    launch module defines itself; anything else, and any star import of it, is a 'namespace-import' hit. A static
    pin of these named forms, not a proof: the real guard is the closed gate checked at run time."""
    hits = []
    for node in ast.walk(tree):
        module = node.module if isinstance(node, ast.ImportFrom) else None
        if module and (module == LAUNCH_MODULE or module.endswith('.' + LAUNCH_MODULE)):
            for alias in node.names:
                if alias.name == '*' or alias.name not in launch_module_definitions():
                    hits.append((relative, 'namespace-import', f"from {'.' * node.level}{module} import {alias.name}"))
    return hits


def folded_string(node):
    """The value of a string expression built only from literals ('A' + 'B', f-strings of literals, '%s' %, join,
    upper/lower/strip, constant slices), else None."""
    if isinstance(node, ast.Constant):
        return node.value if isinstance(node.value, str) else None
    if isinstance(node, ast.BinOp) and isinstance(node.op, (ast.Add, ast.Mod)):
        left = folded_string(node.left)
        if isinstance(node.op, ast.Add):
            right = folded_string(node.right)
            return None if left is None or right is None else left + right
        parts = [folded_string(part) for part in (node.right.elts if isinstance(node.right, ast.Tuple) else [node.right])]
        try:
            return None if left is None or None in parts else left % tuple(parts)
        except (TypeError, ValueError):
            return None
    if isinstance(node, ast.JoinedStr):
        parts = [folded_string(value.value) if isinstance(value, ast.FormattedValue) and value.format_spec is None
                 and value.conversion == -1 else folded_string(value) for value in node.values]
        return None if None in parts else ''.join(parts)
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and not node.keywords:
        owner = folded_string(node.func.value)
        if owner is not None and node.func.attr == 'join' and len(node.args) == 1 and \
                isinstance(node.args[0], (ast.List, ast.Tuple)):
            parts = [folded_string(part) for part in node.args[0].elts]
            return None if None in parts else owner.join(parts)
        if owner is not None and node.func.attr in ('upper', 'lower', 'strip') and not node.args:
            return getattr(owner, node.func.attr)()
        return None
    if isinstance(node, ast.Subscript) and isinstance(node.slice, ast.Slice):
        owner = folded_string(node.value)
        bounds = [None if bound is None else ast.literal_eval(bound) if isinstance(bound, (ast.Constant, ast.UnaryOp))
                  and isinstance(getattr(bound, 'operand', bound), ast.Constant) else ...
                  for bound in (node.slice.lower, node.slice.upper, node.slice.step)]
        if owner is None or not all(bound is None or type(bound) is int for bound in bounds):
            return None
        try:
            return owner[slice(*bounds)]
        except ValueError:
            return None
    return None


def computed_gate_access(path, *roots):
    """GL-ACT-1, U1 fix round 2 (L2): the computed ways a module could rebind the gates or the switch without writing
    their names, as (relative path, form, source). Reported: a string expression folding to a gate name
    ('computed-name'; the bare 'SETTINGS' literal too, as 'names'); setattr/delattr/__setattr__/__delattr__ with a
    non-literal or gate name on anything but self/cls ('computed-write'); a store, delete or mutating call on a
    namespace (globals()/locals()/vars(...), `x.__dict__`/`__globals__` other than self's, `sys.modules`)
    ('namespace-write'); and exec/eval ('run-code'). The test pins the reviewed existing ones exactly, so any new form
    fails closed. A static scan of these forms, not a proof of Python reachability."""
    root = next(root for root in roots if path.is_relative_to(root))
    relative = ('scripts/' if root == SCRIPTS else '') + str(path.relative_to(root))
    tree = ast.parse(path.read_text(encoding='utf-8'))
    hits = []

    def own(node):
        return isinstance(node, ast.Name) and node.id in ('self', 'cls')

    def namespace(node):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id in NAMESPACE_CALLS:
            return not (node.args and own(node.args[0]))
        if isinstance(node, ast.Attribute) and node.attr in ('__dict__', '__globals__'):
            return not own(node.value)
        return isinstance(node, ast.Attribute) and node.attr == 'modules' and isinstance(node.value, ast.Name) \
            and node.value.id == 'sys'

    def written(node):
        """(target, name) of a setattr-style call, else None."""
        func = node.func
        if isinstance(func, ast.Name) and func.id in ('setattr', 'delattr'):
            args = list(node.args)
        elif isinstance(func, ast.Attribute) and func.attr in ('__setattr__', '__delattr__'):
            static = isinstance(func.value, ast.Name) and func.value.id in ('object', 'type')
            args = list(node.args) if static else [func.value] + list(node.args)
        else:
            return None
        return (args + [None, None])[:2]
    for node in ast.walk(tree):
        if isinstance(node, ast.Constant):
            if node.value in GATE_NAMES:
                hits.append((relative, 'names', node.value))
        elif folded_string(node) in GATE_NAMES:
            hits.append((relative, 'computed-name', ast.unparse(node)))
        if isinstance(node, ast.Call):
            target_name = written(node)
            if target_name is not None:
                target, name = target_name
                value = None if name is None else folded_string(name)
                if value is None and not own(target) or value in GATE_NAMES:
                    hits.append((relative, 'computed-write', ast.unparse(node)))
            elif isinstance(node.func, ast.Name) and node.func.id in ('exec', 'eval'):
                hits.append((relative, 'run-code', ast.unparse(node)))
            elif isinstance(node.func, ast.Attribute) and node.func.attr in NAMESPACE_MUTATORS and \
                    namespace(node.func.value):
                hits.append((relative, 'namespace-write', ast.unparse(node)))
        elif isinstance(node, ast.Subscript) and not isinstance(node.ctx, ast.Load) and namespace(node.value):
            hits.append((relative, 'namespace-write', ast.unparse(node)))
    return hits + launch_namespace_imports(tree, relative)


# U1 acceptance correction C1: the reviewed ways the shipped tree reaches the runner's start (see runner_start_sites);
# the same two sites the round-2 pin allows. No module imports or non-call references exist today.
REVIEWED_RUNNER_SITES = [
    ('cli.py', 'entry', 'main', 'main'),
    ('codex_agents/runner.py', 'construct', '_owner_command', 'Runner'),   # U8 (D1232): main -> _owner_command only
]


def runner_start_sites(*roots):
    """GL-ACT-3 / RUNNER-OFF-1: every way a module under `roots` reaches the runner's start, as (path relative to its
    root, form, enclosing function or None, detail). 'construct': a `Runner(...)` call; 'entry': `from <...>runner
    import main|Runner|*`; C1 adds 'module-import': the runner module itself imported (`from . import runner`,
    `from codex_agents import runner`, `import codex_agents.runner`, aliased or deferred) and 'reference': a non-call
    `Runner` (`R = runner.Runner`, `make = Runner`) or any `<...>runner.main`. A static pin of these named forms, not a
    reachability proof; the run-time guard is runner_refused, which `run` calls first."""
    def runner_module(node):
        return isinstance(node, ast.Name) and node.id == 'runner' or \
            isinstance(node, ast.Attribute) and node.attr == 'runner'
    hits = []
    for root in roots:
        for path in sorted(root.rglob('*.py')):
            tree = ast.parse(path.read_text(encoding='utf-8'))
            scope = {id(child): node.name for node in ast.walk(tree)
                     if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) for child in ast.walk(node)}
            relative = str(path.relative_to(root))
            called = {id(node.func) for node in ast.walk(tree) if isinstance(node, ast.Call)}
            for node in ast.walk(tree):
                if isinstance(node, ast.Call) and getattr(node.func, 'id', getattr(node.func, 'attr', None)) == 'Runner':
                    hits.append((relative, 'construct', scope.get(id(node)), 'Runner'))
                elif isinstance(node, ast.ImportFrom) and (node.module or '').split('.')[-1] == 'runner' and \
                        any(alias.name in ('main', 'Runner', '*') for alias in node.names):
                    hits.append((relative, 'entry', scope.get(id(node)), ','.join(alias.name for alias in node.names)))
                elif isinstance(node, ast.ImportFrom) and any(alias.name == 'runner' for alias in node.names):
                    hits.append((relative, 'module-import', scope.get(id(node)),
                                 '.' * node.level + (node.module or '') + ':runner'))
                elif isinstance(node, ast.Import):
                    hits.extend((relative, 'module-import', scope.get(id(node)), alias.name) for alias in node.names
                                if alias.name.split('.')[-1] == 'runner')
                elif isinstance(node, (ast.Name, ast.Attribute)) and id(node) not in called and \
                        isinstance(node.ctx, ast.Load) and getattr(node, 'id', getattr(node, 'attr', None)) == 'Runner':
                    hits.append((relative, 'reference', scope.get(id(node)), ast.unparse(node)))
                elif isinstance(node, ast.Attribute) and node.attr == 'main' and runner_module(node.value):
                    hits.append((relative, 'reference', scope.get(id(node)), ast.unparse(node)))
    return hits


class ActivationGateTests(unittest.TestCase):
    __why_not_scenario__ = 'The gates are reviewed source constants; the checks read the source and the refusal seam.'

    @requirements('GL-ACT-1')
    def test_runner_gates_are_activation_blockers_in_code(self):
        bound = shipped_blockers_literal()
        self.assertEqual(1, len(bound), 'ACTIVATION_BLOCKERS is bound exactly once, as a reviewed literal')
        self.assertIsInstance(bound[0], ast.Assign)
        literal = ast.literal_eval(bound[0].value)      # a plain literal: nothing computes or reads a setting
        self.assertIsInstance(literal, tuple)
        self.assertTrue(all(isinstance(row, tuple) and len(row) == 2 and all(isinstance(part, str) for part in row)
                            for row in literal))
        self.assertEqual(literal, container_launch.ACTIVATION_BLOCKERS, 'the running value is the reviewed literal')
        keys = [key for key, _ in literal]
        self.assertEqual(len(keys), len(set(keys)))
        reasons = dict(literal)
        for gate in RUNNER_GATES:
            with self.subTest(gate=gate):
                self.assertIn(gate, reasons)
                self.assertTrue(reasons[gate].strip())
        # The shipped gates, unpatched, refuse activation naming every runner gate, before machine, state or engine.
        config = container_launch.ContainerLaunchConfig('image', 'profile')
        with mock.patch.object(container_launch, 'SETTINGS', config), \
                mock.patch.object(container_launch, 'journal_state_root') as state, \
                mock.patch.object(container_launch, 'machine_for') as machine, \
                mock.patch.object(container_launch, 'runtime_for') as runtime:
            with self.assertRaises(container_launch.ContainerLaunchRefused) as caught:
                container_launch.launcher_for('project', object())
        for gate in RUNNER_GATES:
            self.assertIn(reasons[gate], str(caught.exception))
        state.assert_not_called()
        machine.assert_not_called()
        runtime.assert_not_called()

    @requirements('GL-ACT-1')
    def test_no_flag_environment_or_setting_closes_a_gate(self):
        """A gate closes only by a reviewed edit of the literal: no product module rebinds, deletes or names the
        blockers for getattr/setattr, no environment variable changes them, and no launch configuration skips them."""
        offenders, binding = [], shipped_blockers_literal()[0].lineno
        # U1 fix round 1 (L1): both roots exist and are really scanned (a missing root must not scan nothing).
        self.assertTrue(ORCHESTRATION.is_dir() and SCRIPTS.is_dir(), (ORCHESTRATION, SCRIPTS))
        sources = sorted(ORCHESTRATION.rglob('*.py')) + sorted(SCRIPTS.rglob('*.py'))
        self.assertIn(SOURCE, sources)
        self.assertIn(SCRIPTS / 'setup_wizard' / 'effects.py', sources)
        for path in sources:
            tree = ast.parse(path.read_text(encoding='utf-8'))
            for node in ast.walk(tree):
                if isinstance(node, (ast.Name, ast.Attribute)) and \
                        getattr(node, 'attr', getattr(node, 'id', None)) == 'ACTIVATION_BLOCKERS' and \
                        not isinstance(node.ctx, ast.Load) and not (path == SOURCE and isinstance(node, ast.Name)
                                                                     and node.lineno == binding):
                    offenders.append((path.name, node.lineno, 'rebinds'))
                elif isinstance(node, ast.Constant) and node.value == 'ACTIVATION_BLOCKERS':
                    offenders.append((path.name, node.lineno, 'names'))
                elif isinstance(node, ast.Global) and 'ACTIVATION_BLOCKERS' in node.names:
                    offenders.append((path.name, node.lineno, 'global'))
        self.assertEqual([], offenders)
        # A fresh copy of the shipped source under hostile variables keeps every gate (never importlib.reload).
        name = 'codex_agents._golive_fresh_container_launch'
        spec = importlib.util.spec_from_file_location(name, SOURCE)
        fresh = importlib.util.module_from_spec(spec)
        hostile = {'COCOLO_CONTAINERS': '1', 'COCOLO_ACTIVATION_BLOCKERS': '', 'COCOLO_GO_LIVE': '1',
                   'COCOLO_RUNNER': '1', 'COCOLO_RUNNER_GATES': 'closed', 'COCOLO_CONTAINER_IMAGE': 'evil'}
        with mock.patch.dict(os.environ, hostile), mock.patch.dict(sys.modules, {name: fresh}):
            spec.loader.exec_module(fresh)
            self.assertEqual(container_launch.ACTIVATION_BLOCKERS, fresh.ACTIVATION_BLOCKERS)
            self.assertIsNone(fresh.SETTINGS)
        self.assertIs(sys.modules['codex_agents.container_launch'], container_launch)
        for gate in RUNNER_GATES:
            self.assertIn(gate, dict(fresh.ACTIVATION_BLOCKERS))
        # No launch configuration closes a gate: every field set away from its default still refuses.
        config = container_launch.ContainerLaunchConfig(
            'image', 'profile', workspace_writable=True, grace_seconds=1, name_prefix='other', seccomp_sha256='0' * 64,
            login_names=(('codex', 'reader'), ('claude', 'reader')), workspace_base='/nonexistent')
        with mock.patch.object(container_launch, 'SETTINGS', config), \
                mock.patch.object(container_launch, 'machine_for') as machine, \
                mock.patch.object(container_launch, 'runtime_for') as runtime:
            with self.assertRaises(container_launch.ContainerLaunchRefused):
                container_launch.launcher_for('project', None)
        machine.assert_not_called()
        runtime.assert_not_called()


    @requirements('GL-ACT-1')
    def test_u1r2_no_computed_name_or_namespace_write_can_close_a_gate(self):
        """U1 fix round 2, L2 (verifier, review 040-s26-u1-review): the no-flag scan above sees written names only;
        setattr(sys.modules[__name__], 'ACTIVATION_' + 'BLOCKERS', ()) or globals()[...] = () would pass it. Every
        computed write, namespace write, exec/eval and folded gate name in both roots (the launch module included)
        must be one of the reviewed existing ones, none of which names a gate."""
        self.assertTrue(ORCHESTRATION.is_dir() and SCRIPTS.is_dir(), (ORCHESTRATION, SCRIPTS))
        sources = sorted(ORCHESTRATION.rglob('*.py')) + sorted(SCRIPTS.rglob('*.py'))
        self.assertIn(SOURCE, sources)
        hits = [hit for path in sources for hit in computed_gate_access(path, ORCHESTRATION, SCRIPTS)]
        self.assertEqual([], [hit for hit in hits if hit[0] == 'codex_agents/container_launch.py'])
        self.assertEqual(REVIEWED_COMPUTED_WRITES, hits)

    @requirements('GL-ACT-1')
    def test_u1r2_gate_scan_reports_computed_names_and_namespace_writes(self):
        """U1 fix round 2, L2: planted files (never imported) for each computed form are reported; plain reads of
        the gates and literal attribute writes are not."""
        import tempfile
        planted = {
            'own_module_setattr': "import sys\nsetattr(sys.modules[__name__], 'ACTIVATION_' + 'BLOCKERS', ())\n",
            'computed_setattr': "from codex_agents import container_launch as c\nsetattr(c, name, ())\n",
            'literal_gate_setattr': "setattr(launch, 'SETTINGS', config)\n",
            'object_setattr': "object.__setattr__(launch, name, ())\n",
            'bound_setattr': "launch.__setattr__(name, ())\n",
            'delattr': "delattr(launch, 'ACTIVATION_BLOCKERS'[:])\n",
            'globals_store': "globals()['ACTIVATION_' + 'BLOCKERS'] = ()\n",
            'globals_update': "globals().update({key: ()})\n",
            'vars_store': "vars(launch)[key] = None\n",
            'dict_store': "launch.__dict__[key] = None\n",
            'dict_delete': "del launch.__dict__[key]\n",
            'sys_modules_swap': "import sys\nsys.modules[name] = fake\n",
            'sys_modules_update': "import sys\nsys.modules.update(fakes)\n",
            'exec': "exec(source, namespace)\n",
            'eval': "eval(text)\n",
            'fstring_name': "key = f'{\"ACTIVATION\"}_BLOCKERS'\n",
            'join_name': "key = '_'.join(['ACTIVATION', 'BLOCKERS'])\n",
            'upper_name': "key = 'settings'.upper()\n",
            'format_name': "key = '%s_%s' % ('ACTIVATION', 'BLOCKERS')\n",
            'reversed_name': "key = 'SREKCOLB_NOITAVITCA'[::-1]\n",
            'settings_string': "key = 'SETTINGS'\n",
        }
        allowed = ("from codex_agents import container_launch\nimport sys\n"
                   "off = container_launch.SETTINGS is None or bool(container_launch.ACTIVATION_BLOCKERS)\n"
                   "setattr(sys, 'stdin', stream)\nsetattr(self, name, value)\nself.__dict__.setdefault('_x', 1)\n"
                   "value = getattr(thing, name)\nnames = globals()['__name__']\n")
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / 'allowed.py').write_text(allowed, encoding='utf-8')
            self.assertEqual([], computed_gate_access(root / 'allowed.py', root))
            for name, text in planted.items():
                with self.subTest(form=name):
                    path = root / (name + '.py')
                    path.write_text(text, encoding='utf-8')
                    self.assertTrue(computed_gate_access(path, root), name)

    @requirements('GL-ACT-1')
    def test_u1k1_gate_scan_reports_namespace_and_star_imports_from_the_launch_module(self):
        """U1 acceptance correction K1 (confirm review 040-s26-u1-confirm, MEDIUM): `from codex_agents.container_launch
        import __dict__ as ns` hands out the launch module's namespace under a local name, so ns[prefix + 'BLOCKERS'] =
        () rebinds a gate with no form the scan knew. Importing any dunder, private name or namespace object (anything
        the launch module does not define itself, e.g. a module it imports) from it, and any star import of it, is
        reported. Planted files only; nothing is imported."""
        import tempfile
        planted = {
            'dict_import_write': "from codex_agents.container_launch import __dict__ as ns\n"
                                 "ns[prefix + 'BLOCKERS'] = ()\nns[switch + 'INGS'] = config\n",
            'deferred_dict_import': "def later(prefix):\n    from .container_launch import __dict__ as ns\n"
                                    "    ns[prefix + 'BLOCKERS'] = ()\n",
            'getattribute_import': "from codex_agents.container_launch import __getattribute__ as read\n",
            'builtins_import': "from .container_launch import __builtins__ as b\n",
            'loader_import': "from codex_agents.container_launch import __loader__, __spec__\n",
            'private_import': "from .container_launch import _private\n",
            'module_object_import': "from codex_agents.container_launch import sys as s\ns.modules[name].SETTINGS\n",
            'imported_module_import': "from .container_launch import user_settings\n",
            'mixed_import': "from codex_agents.container_launch import ContainerLaunchConfig, __dict__\n",
            'star_import': "from codex_agents.container_launch import *\n",
            'relative_star_import': "from .container_launch import *\n",
        }
        allowed = ("from codex_agents.container_launch import ContainerLaunchConfig, ContainerLaunchRefused\n"
                   "from .container_launch import StartedContainer, stop_retry_delay\n"
                   "from codex_agents import container_launch\nfrom .other import __version__\n")
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / 'allowed.py').write_text(allowed, encoding='utf-8')
            self.assertEqual([], computed_gate_access(root / 'allowed.py', root))
            for name, text in planted.items():
                with self.subTest(form=name):
                    path = root / (name + '.py')
                    path.write_text(text, encoding='utf-8')
                    self.assertIn('namespace-import', [hit[1] for hit in computed_gate_access(path, root)], name)


class RunnerGateTests(unittest.TestCase):
    __why_not_scenario__ = 'The runner entry is driven with its Runner, lifetime and process group replaced.'

    def setUp(self):
        import tempfile
        from codex_agents import runner
        self.mod = runner
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.project = Path(tmp.name)
        self.state = self.project / 'state-root'
        self.argv = ('run', '--project', str(self.project), '--message', 'go', '--state-root', str(self.state),
                     '--host-client', 'fixture-host')

    def main(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            try:
                rc = self.mod.main(list(argv))
            except SystemExit as stop:
                rc = stop.code
        return rc, out.getvalue(), err.getvalue()

    def assert_refused(self):
        before = sorted(path.name for path in self.project.iterdir())
        with mock.patch.object(self.mod, 'Runner', side_effect=AssertionError('a runner was constructed')), \
                mock.patch.object(self.mod.orch_proc, 'ProcGroup', side_effect=AssertionError('a child started')), \
                mock.patch('codex_agents.runner_lifetime.Lifetime', side_effect=AssertionError('a lifetime opened')):
            rc, out, err = self.main(*self.argv)
        self.assertNotEqual(0, rc)
        self.assertEqual([RUNNER_OFF], (out + err).strip().splitlines())
        self.assertEqual(before, sorted(path.name for path in self.project.iterdir()), 'records were written')

    @requirements('GL-ACT-3', 'RUNNER-OFF-1')
    def test_runner_start_refuses_while_any_runner_gate_is_open(self):
        shipped = dict(container_launch.ACTIVATION_BLOCKERS)
        for gate in RUNNER_GATES:
            self.assertIn(gate, shipped)
        config = container_launch.ContainerLaunchConfig('image', 'profile')
        # Each go-live gate, alone and with containers configured, keeps the runner off.
        for gate, reason in container_launch.ACTIVATION_BLOCKERS:
            with self.subTest(gate=gate), mock.patch.object(container_launch, 'SETTINGS', config), \
                    mock.patch.object(container_launch, 'ACTIVATION_BLOCKERS', ((gate, reason),)):
                self.assert_refused()
        # Containers switched off keeps the runner off even with every gate closed (D1048 A: containers only).
        with self.subTest(gate='containers off'), mock.patch.object(container_launch, 'SETTINGS', None), \
                mock.patch.object(container_launch, 'ACTIVATION_BLOCKERS', ()):
            self.assert_refused()
        # As shipped.
        with self.subTest(gate='shipped'):
            self.assertIsNone(container_launch.SETTINGS)
            self.assert_refused()

    @requirements('GL-ACT-3', 'RUNNER-OFF-1')
    def test_u1r2_runner_refused_fails_closed_when_gates_are_open_unreadable_or_malformed(self):
        """U1 fix round 2, L3 (verifier): runner_refused's fail-closed side. The runner is on ONLY with containers
        configured (a ContainerLaunchConfig) and the gates exactly an empty tuple. A gate open with SETTINGS present,
        gates or switch missing, unreadable or of the wrong shape, or a launch module that cannot be read: refused."""
        import codex_agents
        from types import SimpleNamespace
        refused = self.mod.runner_refused
        config = container_launch.ContainerLaunchConfig('image', 'profile')
        with mock.patch.object(container_launch, 'SETTINGS', config), \
                mock.patch.object(container_launch, 'ACTIVATION_BLOCKERS', ()):
            self.assertFalse(refused(), 'the one on state: containers configured and no gate left')
        with self.subTest(case='SETTINGS present, a gate open'), mock.patch.object(container_launch, 'SETTINGS', config), \
                mock.patch.object(container_launch, 'ACTIVATION_BLOCKERS', (('runner_store', 'not verified'),)):
            self.assertTrue(refused())

        class Exploding(tuple):
            def __bool__(self):
                raise RuntimeError('gates unreadable')

            def __len__(self):
                raise RuntimeError('gates unreadable')
        for malformed in (None, [], {}, '', 0, False, frozenset(), set(), [('runner_store', 'x')], Exploding(),
                          SimpleNamespace()):
            with self.subTest(gates=repr(malformed)), mock.patch.object(container_launch, 'SETTINGS', config), \
                    mock.patch.object(container_launch, 'ACTIVATION_BLOCKERS', malformed):
                self.assertTrue(refused())
        for switch in (True, 1, 'on', {'image': 'image'}, object(), SimpleNamespace(image='image', profile='p')):
            with self.subTest(switch=repr(switch)), mock.patch.object(container_launch, 'SETTINGS', switch), \
                    mock.patch.object(container_launch, 'ACTIVATION_BLOCKERS', ()):
                self.assertTrue(refused())
        for missing in ('SETTINGS', 'ACTIVATION_BLOCKERS', 'ContainerLaunchConfig'):
            with self.subTest(missing=missing), mock.patch.object(container_launch, 'SETTINGS', config), \
                    mock.patch.object(container_launch, 'ACTIVATION_BLOCKERS', ()), \
                    mock.patch.dict(container_launch.__dict__):
                del container_launch.__dict__[missing]
                self.assertTrue(refused())

        class Unreadable:
            def __getattr__(self, name):
                raise RuntimeError('the launch module cannot be read')
        with self.subTest(case='launch module unreadable'), mock.patch.object(codex_agents, 'container_launch',
                                                                              Unreadable()):
            self.assertTrue(refused())
        # And through the public entry: a malformed gate value keeps `orch run` off with the plain line.
        with mock.patch.object(container_launch, 'SETTINGS', config), \
                mock.patch.object(container_launch, 'ACTIVATION_BLOCKERS', None):
            self.assert_refused()

    @requirements('GL-ACT-3')
    def test_removing_the_last_gate_is_the_change_that_turns_the_runner_on(self):
        """The runner is held off BY the gates, not by a separate switch: with containers configured and no gate
        left, the start reaches the Runner (replaced here; nothing runs). So the reviewed change that removes the
        last gate is the one that turns the runner on."""
        class TurnedOn(Exception):
            pass
        # The owner context now validates its state root before constructing Lifetime. Supply a real private
        # root, outside the project, while retaining every runner/child trap and activation assertion below.
        from tempfile import TemporaryDirectory
        state_temp = TemporaryDirectory()
        self.addCleanup(state_temp.cleanup)
        self.state = Path(state_temp.name).resolve()
        argv = ('run', '--project', str(self.project), '--message', 'go', '--state-root', str(self.state),
                '--host-client', 'fixture-host')
        config = container_launch.ContainerLaunchConfig('image', 'profile')
        with mock.patch.object(container_launch, 'SETTINGS', config), \
                mock.patch.object(container_launch, 'ACTIVATION_BLOCKERS', ()), \
                mock.patch('codex_agents.runner_lifetime.Lifetime') as lifetime, \
                mock.patch('codex_agents.runner_lifetime.ProductEndpoint'), \
                mock.patch.object(self.mod, 'load_policy', return_value={}), \
                mock.patch.object(self.mod.orch_proc, 'ProcGroup', side_effect=AssertionError('a child started')), \
                mock.patch.object(self.mod, 'Runner', side_effect=TurnedOn) as runner:
            with self.assertRaises(TurnedOn):
                self.mod.main(list(argv))
        runner.assert_called_once()
        lifetime.assert_called_once()


class OrchSubcommandTests(unittest.TestCase):
    """U1 fix round 2, Q (verifier OPEN): every `orch` subcommand is classified. Only `run` can start a runner session
    and it passes runner_refused; every other subcommand only reads or writes control files under .orch and cannot
    start a runner, a child or a container, even with every gate closed and containers configured."""
    __why_not_scenario__ = 'The orch entry is driven with every runner, child and container start replaced by a trap.'

    # Subcommand -> why it cannot start a runner/container session (also listed in docs/requirements/s26/STATUS.md).
    CONTROL = {
        'policy': 'reads or updates validated owner policy in the registry store; starts nothing',
        'record': 'writes a step/decision/question/answer (or spiral project) record under .orch/records',
        'handoff-get': 'prints the recorded hand-off',
        'say': 'appends one line to .orch/inbox.jsonl for a runner that is already running',
        'status': 'prints .orch/state.json',
        'stop': 'writes the .orch/STOP marker',
        'pause': 'writes the .orch/PAUSE marker',
        'resume': 'removes the .orch/PAUSE marker; a running runner continues, none is started',
        'phase-done': 'writes the .orch/PHASE_DONE marker',
        'handoff-now': 'writes the .orch/HANDOFF_NOW marker',
        'release-custody': 'checks recorded processes are gone and clears custody.json; signals and starts nothing',
    }
    START = ('run',)

    def setUp(self):
        import json
        import tempfile
        from codex_agents import runner
        self.mod = runner
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.project = Path(tmp.name)
        state = self.project / '.orch'
        state.mkdir()
        # Leftover state from an earlier session (as a version that offered the runner could have left it).
        (state / 'state.json').write_text(json.dumps({'unfinished_groups': [], 'phase': 'build'}), encoding='utf-8')
        (state / 'custody.json').write_text(json.dumps({'version': runner.orch_proc.CUSTODY_VERSION, 'boot': None,
                                                        'groups': []}), encoding='utf-8')
        (state / 'inbox.jsonl').write_text('{"ts": 0, "text": "earlier"}\n', encoding='utf-8')
        (state / 'PAUSE').write_text('paused by owner', encoding='utf-8')
        (state / 'HANDOFF_NOW').write_text('', encoding='utf-8')
        (state / 'lifetime.json').write_text('{}', encoding='utf-8')
        # Run-only arguments are passed to every subcommand too: none may turn them into a session.
        self.run_args = ('--project', str(self.project), '--message', 'go', '--state-root', str(self.project / 'sr'),
                         '--host-client', 'fixture-host')

    def shipped_choices(self):
        tree = ast.parse(Path(self.mod.__file__).read_text(encoding='utf-8'))
        main = next(node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name == 'main')
        found = [ast.literal_eval(keyword.value) for node in ast.walk(main) if isinstance(node, ast.Call)
                 and getattr(node.func, 'attr', None) == 'add_argument' and node.args
                 and isinstance(node.args[0], ast.Constant) and node.args[0].value == 'cmd'
                 for keyword in node.keywords if keyword.arg == 'choices']
        self.assertEqual(1, len(found))
        return found[0]

    @contextlib.contextmanager
    def traps(self):
        """Every way a runner session, child or container could start raises; the gate is replaced by an open one."""
        import subprocess
        from codex_agents import runner_lifetime

        def trap(what):
            return AssertionError(what + ' was started')
        config = container_launch.ContainerLaunchConfig('image', 'profile')
        with mock.patch.object(container_launch, 'SETTINGS', config), \
                mock.patch.object(container_launch, 'ACTIVATION_BLOCKERS', ()), \
                mock.patch.object(self.mod, 'runner_refused', return_value=False) as gate, \
                mock.patch.object(self.mod, 'Runner', side_effect=trap('a runner')) as runner, \
                mock.patch.object(self.mod.orch_proc, 'ProcGroup', side_effect=trap('a child')) as group, \
                mock.patch.object(runner_lifetime, 'Lifetime', side_effect=trap('a runner lifetime')) as lifetime, \
                mock.patch.object(runner_lifetime, 'ProductEndpoint', side_effect=trap('a product endpoint')) as end, \
                mock.patch.object(container_launch, 'launcher_for', side_effect=trap('a launcher')) as launcher, \
                mock.patch.object(container_launch, 'ContainerLauncher', side_effect=trap('a container')) as built, \
                mock.patch.object(subprocess, 'Popen', side_effect=trap('a process')) as popen:
            yield gate, (runner, group, lifetime, end, launcher, built, popen)

    def main(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            try:
                rc = self.mod.main(list(argv))
            except SystemExit as stop:
                rc = stop.code
        return rc, out.getvalue() + err.getvalue()

    @requirements('GL-ACT-3', 'RUNNER-OFF-1')
    def test_u1r2_every_orch_subcommand_is_classified(self):
        self.assertEqual(sorted(self.START + tuple(self.CONTROL)), sorted(self.shipped_choices()))
        self.assertTrue(all(reason.strip() for reason in self.CONTROL.values()))

    @requirements('GL-ACT-3', 'RUNNER-OFF-1')
    def test_u1r2_control_subcommands_never_start_a_runner_child_or_container(self):
        """Even with every gate closed, containers configured and runner_refused saying "on", no control subcommand
        reaches a Runner, its lifetime, a process group, a launcher, a container or any process."""
        argv = {
            'record': [('record', 'step building'), ('record', 'decision keep'), ('record', 'question why'),
                       ('record', 'answer q-1'), ('record', 'project not-json'), ('record', 'settings {}'),
                       ('record', 'other')],
            'say': [('say', 'hello')],
        }
        for command in self.CONTROL:
            for args in argv.get(command, [(command,)]):
                with self.subTest(argv=args), self.traps() as (gate, starts):
                    rc, text = self.main(*args, *self.run_args)
                    for start in starts:
                        start.assert_not_called()
                    gate.assert_not_called()
                    self.assertNotIn('Traceback', text)

    @requirements('GL-ACT-3', 'RUNNER-OFF-1')
    def test_u1k2_each_control_route_succeeds_with_its_effect_and_starts_nothing(self):
        """U1 acceptance correction K2 (confirm review 040-s26-u1-confirm, LOW): the test above never asserts a status
        and its `record project not-json` stops at the parser, so a start added after a successful decode would
        escape it. Here every control route runs its SUCCESSFUL path (a valid versioned project record included),
        with its exit status and its effect asserted, under the same traps; the three refusing record forms give
        status 2 with their plain message and write nothing."""
        import json
        from codex_agents import runner_records
        state = self.project / '.orch'
        records = state / 'records'
        (state / 'HANDOFF_NOW').unlink()        # the setUp leftovers; these routes must create them again
        snapshot = dict(v=1, steps=[dict(id='S26', merged=False)], reviews=[], runs=[], last_merge_ms=None, usage={})

        def recorded():
            return json.loads((records / 'state.json').read_text(encoding='utf-8'))

        def run(*args, rc=0):
            with self.subTest(argv=args), self.traps() as (gate, starts):
                code, text = self.main(*args, *self.run_args)
                for start in starts:
                    start.assert_not_called()
                gate.assert_not_called()
                self.assertNotIn('Traceback', text)
                self.assertEqual(rc, code, text)
            return text
        run('record', 'step building')
        self.assertEqual('building', recorded()['step'])
        run('record', 'decision keep')
        self.assertEqual('keep', recorded()['decisions'][-1]['text'])
        run('record', 'question why')
        [question] = recorded()['questions']
        self.assertEqual('why', question['text'])
        run('record', 'answer ' + question['id'])
        self.assertEqual([], recorded()['questions'])
        run('record', 'project ' + json.dumps(snapshot))
        self.assertEqual(snapshot, json.loads((records / 'project.json').read_text(encoding='utf-8')))
        self.assertEqual(dict(v=1, steps=snapshot['steps']),
                         json.loads((records / 'priority.json').read_text(encoding='utf-8')))
        refusals = {'project not-json': 'record project needs a valid versioned project JSON object',
                    'settings {}': 'the spiral limits are changed only in user-settings.json',
                    'other': 'record needs step|decision|question|answer TEXT or project JSON'}
        before = sorted((path.name, path.read_bytes()) for path in records.iterdir())
        for args, message in refusals.items():
            self.assertIn(message, run('record', args, rc=2))
        self.assertEqual(before, sorted((path.name, path.read_bytes()) for path in records.iterdir()))
        self.assertEqual(runner_records.handoff_get(records), json.loads(run('handoff-get')))
        run('say', 'hello')
        lines = (state / 'inbox.jsonl').read_text(encoding='utf-8').splitlines()
        self.assertEqual(['earlier', 'hello'], [json.loads(line)['text'] for line in lines])
        self.assertEqual({'unfinished_groups': [], 'phase': 'build'}, json.loads(run('status')))
        run('resume')
        self.assertFalse((state / 'PAUSE').exists())
        run('pause')
        self.assertEqual('paused by owner', (state / 'PAUSE').read_text(encoding='utf-8'))
        for command, marker in (('stop', 'STOP'), ('phase-done', 'PHASE_DONE'), ('handoff-now', 'HANDOFF_NOW')):
            self.assertFalse((state / marker).exists())
            run(command)
            self.assertTrue((state / marker).is_file(), marker)
        text = run('release-custody')
        self.assertTrue(text.startswith('Released the record of 0 earlier process(es)'), text)
        custody = json.loads((state / 'custody.json').read_text(encoding='utf-8'))
        self.assertEqual([], custody['groups'])
        self.assertIsNotNone(custody['boot'])
        events = [json.loads(line) for line in (state / 'events.jsonl').read_text(encoding='utf-8').splitlines()]
        self.assertEqual(['custody_released'], [event['kind'] for event in events])
        # Nothing but the control files appeared: no runner state, lifetime use, child or container record.
        self.assertEqual({'state.json', 'custody.json', 'inbox.jsonl', 'PAUSE', 'HANDOFF_NOW', 'lifetime.json',
                          'records', 'STOP', 'PHASE_DONE', 'events.jsonl', 'runner.lock'},
                         {path.name for path in state.iterdir()})
        self.assertEqual('{}', (state / 'lifetime.json').read_text(encoding='utf-8'))

    @requirements('GL-ACT-3', 'RUNNER-OFF-1')
    def test_u1r2_run_is_the_only_start_and_passes_runner_refused(self):
        """`run` consults runner_refused before anything else; and no other module constructs the Runner or calls the
        runner's entry except the `cocolo orch` route, which hands its arguments to the same `runner.main`."""
        with mock.patch.object(self.mod, 'runner_refused', return_value=True) as gate, \
                mock.patch.object(self.mod, 'Runner', side_effect=AssertionError('a runner was constructed')), \
                mock.patch.object(self.mod.orch_proc, 'ProcGroup', side_effect=AssertionError('a child started')):
            rc, text = self.main('run', *self.run_args)
        gate.assert_called_once_with()
        self.assertEqual(2, rc)
        self.assertEqual([RUNNER_OFF], text.strip().splitlines())
        starts, entries, owner_calls = [], [], []
        for root in (ORCHESTRATION, SCRIPTS):
            for path in sorted(root.rglob('*.py')):
                tree = ast.parse(path.read_text(encoding='utf-8'))
                scope = {id(child): node.name for node in ast.walk(tree)
                         if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) for child in ast.walk(node)}
                relative = str(path.relative_to(root))
                for node in ast.walk(tree):
                    if isinstance(node, ast.Call) and getattr(node.func, 'id', getattr(node.func, 'attr', None)) == 'Runner':
                        starts.append((relative, scope.get(id(node))))
                    if isinstance(node, ast.Call) and getattr(node.func, 'id', getattr(node.func, 'attr', None)) == '_owner_command':
                        owner_calls.append((relative, scope.get(id(node))))
                    elif isinstance(node, ast.ImportFrom) and (node.module or '').split('.')[-1] == 'runner' and \
                            any(alias.name in ('main', 'Runner', '*') for alias in node.names):
                        entries.append((relative, [alias.name for alias in node.names]))
        # U8 (D1232): the runner is built in _owner_command, which only runner.main calls (one reviewed path).
        self.assertEqual([('codex_agents/runner.py', '_owner_command')], starts)
        self.assertEqual([('codex_agents/runner.py', 'main')], owner_calls)
        self.assertEqual([('cli.py', ['main'])], entries)

    @requirements('GL-ACT-3', 'RUNNER-OFF-1')
    def test_u1c1_runner_start_pin_reports_module_imports_and_non_call_references(self):
        """U1 acceptance correction C1 (independent decision 040-s26-u1-independent): the "run is the only start" pin
        saw only `Runner(...)` calls and `from <...>runner import main|Runner`, so `from . import runner`, `import
        codex_agents.runner` and a non-call reference such as `R = runner.Runner; R(...)` reached the start unseen.
        Each is now reported. Planted files only; nothing is imported."""
        import tempfile
        planted = {
            'relative_module_import': "from . import runner\nrunner.main(['run'])\n",
            'package_module_import': "from codex_agents import runner as r\n",
            'deferred_module_import': "def later():\n    from .. import other, runner\n",
            'absolute_module_import': "import codex_agents.runner\n",
            'aliased_absolute_import': "import codex_agents.runner as r\n",
            'non_call_reference': "R = runner.Runner\nR(project, policy)\n",
            'non_call_name_reference': "make = Runner\n",
            'deep_reference': "start = codex_agents.runner.Runner\n",
            'entry_reference': "entry = codex_agents.runner.main\n",
            'entry_call': "runner.main(argv)\n",
        }
        allowed = ("from . import runner_proc, runner_records as records\nimport codex_agents.runner_intake\n"
                   "from .runner_events import emit\nproc.main(argv)\nrunner_proc.Runnable = None\n")
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / 'allowed.py').write_text(allowed, encoding='utf-8')
            self.assertEqual([], runner_start_sites(root))
            (root / 'allowed.py').unlink()
            for name, text in planted.items():
                with self.subTest(form=name):
                    path = root / (name + '.py')
                    path.write_text(text, encoding='utf-8')
                    try:
                        hits = runner_start_sites(root)
                    finally:
                        path.unlink()
                    self.assertTrue([hit for hit in hits if hit[1] in ('module-import', 'reference')], (name, hits))

    @requirements('GL-ACT-3', 'RUNNER-OFF-1')
    def test_u1c1_runner_is_reached_only_through_the_reviewed_sites(self):
        """C1 on the shipped tree: the reviewed sites only. The one Runner construction is in runner.main and the one
        entry import is the `cocolo orch` route in cli.py; no module imports the runner module or holds a non-call
        reference to Runner or runner.main. (scripts/e2e_checks_s32_runner.py imports codex_agents.runner only inside
        the text of a separate test program; source held in strings is not parsed, a documented limit.)"""
        self.assertTrue(ORCHESTRATION.is_dir() and SCRIPTS.is_dir())
        self.assertEqual(REVIEWED_RUNNER_SITES, sorted(runner_start_sites(ORCHESTRATION, SCRIPTS), key=str))


class ExplicitSettingsAndProtectedEntryTests(unittest.TestCase):
    """Batch 0.8.108 fix round 1 (M1, M2): the production factory refuses every open gate whatever settings it is
    handed, and `orch run` through the protected CLI entry reaches runner_refused before any start."""
    __why_not_scenario__ = 'The factory is called with fakes for the machine and engine; the CLI entry with every start trapped.'

    @requirements('GL-ACT-1')
    def test_m1_explicit_settings_are_refused_while_any_gate_is_open(self):
        config = container_launch.ContainerLaunchConfig('image', 'profile')
        self.assertTrue(container_launch.ACTIVATION_BLOCKERS)
        for gate, reason in container_launch.ACTIVATION_BLOCKERS:
            with self.subTest(gate=gate), \
                    mock.patch.object(container_launch, 'ACTIVATION_BLOCKERS', ((gate, reason),)), \
                    mock.patch.object(container_launch, 'journal_state_root') as state, \
                    mock.patch.object(container_launch, 'machine_for') as machine, \
                    mock.patch.object(container_launch, 'runtime_for') as runtime, \
                    mock.patch.object(container_launch, 'ContainerLauncher') as built:
                with self.assertRaises(container_launch.ContainerLaunchRefused) as caught:
                    container_launch.launcher_for('project', object(), config)
                with self.assertRaises(container_launch.ContainerLaunchRefused):
                    container_launch.launcher_for('project', object(), settings=config)
                self.assertIn(reason, str(caught.exception))
                for start in (state, machine, runtime, built):
                    start.assert_not_called()

    @requirements('GL-ACT-3', 'RUNNER-OFF-1')
    def test_m2_orch_run_on_the_protected_copy_reaches_runner_refused_before_any_start(self):
        import cli
        import subprocess
        import tempfile
        from types import SimpleNamespace
        from codex_agents import runner, runner_check_authority, runner_lifetime
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        project = Path(tmp.name).resolve()
        state = project / 'state'
        (project / '.orch').mkdir()
        config = container_launch.ContainerLaunchConfig('image', 'profile')

        def trap(what):
            return AssertionError(what + ' was started')
        admission = SimpleNamespace(project=project, state=state)
        out, err = io.StringIO(), io.StringIO()
        with contextlib.ExitStack() as stack:
            enter = stack.enter_context
            enter(mock.patch.object(sys, 'argv', ['cli.py', 'orch', 'run', '--project', str(project), '--message', 'go']))
            enter(mock.patch.dict(os.environ, {}, clear=False))
            os.environ.pop(cli.CHILD_SESSION_MARKER, None)
            enter(mock.patch.object(cli, 'PROTECTED_RUNTIME', True))
            enter(mock.patch.object(cli, '_RUNTIME_BINDING_ERROR', None))
            enter(mock.patch.object(cli, 'BUNDLE_ROOT', project))
            enter(mock.patch.object(cli, '_inside_container', return_value=False))
            enter(mock.patch.object(cli, 'runtime_copy_problem', return_value=None))
            enter(mock.patch.object(cli, 'check_current_session', return_value=object()))
            enter(mock.patch.object(runner_check_authority, 'admit_protected_runner', return_value=admission))
            enter(mock.patch('codex_agents.git_admission.admission_authority',
                             lambda state_root, allow_missing=False: contextlib.nullcontext()))
            enter(mock.patch.object(container_launch, 'SETTINGS', config))
            self.assertTrue(container_launch.ACTIVATION_BLOCKERS)
            gate = enter(mock.patch.object(runner, 'runner_refused', wraps=runner.runner_refused))
            starts = (enter(mock.patch.object(runner, 'Runner', side_effect=trap('a runner'))),
                      enter(mock.patch.object(runner.orch_proc, 'ProcGroup', side_effect=trap('a child'))),
                      enter(mock.patch.object(runner_lifetime, 'Lifetime', side_effect=trap('a lifetime'))),
                      enter(mock.patch.object(container_launch, 'launcher_for', side_effect=trap('a launcher'))),
                      enter(mock.patch.object(container_launch, 'ContainerLauncher', side_effect=trap('a container'))),
                      enter(mock.patch.object(subprocess, 'Popen', side_effect=trap('a process'))))
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                rc = cli.main()
        gate.assert_called_once_with()
        self.assertEqual(2, rc)
        self.assertEqual([RUNNER_OFF], (out.getvalue() + err.getvalue()).strip().splitlines())
        for start in starts:
            start.assert_not_called()


class DirectLauncherGateTests(unittest.TestCase):
    """Batch 0.8.108 fix round 2 (C): a ContainerLauncher built directly (not through `launcher_for`, as
    scripts/probe_s26_container.py:934 does) refuses every runner reserve, runner-write and runner start route while
    any activation gate is open (container_launch.py reserve_runner_writer, reserve_runner_successor, the runner-write
    branch of `start`, `start_runner`). The read-only dispatch routes carry no gate of their own: only `launcher_for`
    and SETTINGS keep them off (the probe needs them open to produce gate evidence)."""
    __why_not_scenario__ = 'The launcher is built with a runtime whose engine and a journal that fail on any use.'

    def setUp(self):
        from codex_agents import container_runtime as cr

        def engine(argv, timeout=None):
            raise AssertionError('the engine was used: ' + ' '.join(map(str, argv)))

        class Journal:
            def container_entry(self, bridge_run_id):
                return None  # the refusal's own cleanup asks whether a container intent exists; there is none

            def __getattr__(self, name):
                raise AssertionError('the journal was used: ' + name)
        self.journal = Journal()
        runtime = cr.ContainerRuntime('cocolo-test-project', runner=engine)
        config = container_launch.ContainerLaunchConfig(
            image='python@sha256:' + 'a' * 64, seccomp_profile='/x/seccomp.json')
        self.launcher = container_launch.ContainerLauncher(runtime, self.journal, config)
        self.assertTrue(container_launch.ACTIVATION_BLOCKERS, 'the shipped gates are open')

    # Each route is checked for ITS OWN gate refusal (container_launch.py: reserve_runner_writer ~528, reserve_runner_successor
    # ~553, the runner-write branch of start ~876, start_runner ~1026), by message, so a route that refused for another
    # reason (a missing login, an absent authorization) would not pass.
    @requirements('GL-ACT-1', 'GL-ACT-3')
    def test_c_a_directly_built_launcher_refuses_every_runner_route_while_a_gate_is_open(self):
        launcher = self.launcher
        workspace, kwargs = Path('/nonexistent-workspace'), dict(run_tag='tag', deadline_ns=1)
        reserved = mock.Mock()
        reserved.writer.predecessor_active.return_value = False
        routes = {
            'reserve_runner_writer': (r'runner gates are closed',
                                      lambda: launcher.reserve_runner_writer('session', 'codex')),
            'reserve_runner_successor': (r'successor cannot be reserved',
                                         lambda: launcher.reserve_runner_successor('session', 'codex', mock.Mock())),
            'start_runner (own gate, reservation succeeded)': (
                r'runner-write profile stays closed',
                lambda: launcher.start_runner('run', 'session', provider='codex', command=['codex'],
                                              workspace=workspace, **kwargs)),
            'start_runner (as built)': (
                r'runner gates are closed',
                lambda: launcher.start_runner('run2', 'session2', provider='codex', command=['codex'],
                                              workspace=workspace, **kwargs)),
        }
        for name, (message, route) in routes.items():
            with self.subTest(route=name), contextlib.ExitStack() as stack:
                if 'own gate' in name:
                    stack.enter_context(mock.patch.object(launcher, 'reserve_runner_writer', return_value=reserved))
                    stack.enter_context(mock.patch.dict(launcher._runner_admissions, {'session': reserved}))
                with self.assertRaisesRegex(container_launch.ContainerLaunchRefused, message):
                    route()

    @requirements('GL-ACT-1', 'GL-ACT-3')
    def test_c_a_sealed_runner_write_launch_with_an_authorization_is_refused_by_the_gate(self):
        sealed = container_launch._seal_launch(
            container_launch.PROFILE_RUNNER_WRITE, ['codex'], provider='codex', login=None, stdin_data=None)
        authorization = (self.launcher, 'run', 'session', object(), 'codex', False, mock.Mock())
        with mock.patch.dict(container_launch._RUNNER_AUTHORIZATIONS, {sealed: authorization}):
            with self.assertRaisesRegex(container_launch.ContainerLaunchRefused, 'runner launch is not authorized'):
                self.launcher.start('run', sealed, workspace=Path('/nonexistent-workspace'), run_tag='tag',
                                    deadline_ns=1)


if __name__ == '__main__':
    unittest.main()
