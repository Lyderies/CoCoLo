"""AST launch inventory: every process sink is reviewed, including indirect ones."""
import ast
import functools

SINKS = {'Popen', 'popen', 'ProcGroup', 'run_child', '_bounded_output', 'spawn', 'factory',
         'create_subprocess_exec', 'create_subprocess_shell', 'posix_spawn', 'posix_spawnp', 'execv', 'execve'}
BUILDERS = {
    'adapters/codex.py': ('CodexAdapter.container_command', 'CodexAdapter.container_login_command',
        'CodexAdapter.bridge_launch', 'CodexAdapter.providers_codex_exec_options'),
    'adapters/claude.py': ('ClaudeAdapter.container_command', 'ClaudeAdapter.container_login_command',
        'ClaudeAdapter.gated_command', 'ClaudeAdapter.bridge_launch', 'ClaudeAdapter.billing_probe_arguments',
        'ClaudeAdapter.bridge_claude_billing_probe', 'ClaudeAdapter.providers_observe_claude'),
    'adapters/codex_runner.py': ('CodexTransport.argv_for', 'CodexTransport.start'),
    'adapters/claude_runner.py': ('ClaudeTransport.argv_for', 'ClaudeTransport.start'),
    'adapters/app_server.py': ('ReadOnlyAppServerSession.__init__',),
    'adapters/codex_gate.py': ('open_session',),
    'providers.py': ('read_client_version',),
    'runner.py': ('Runner.codex_unavailable_reason',),
    'adapters/read_only.py': ('ReadOnlyAdapter.health',),
    'login_store.py': ('LoginStore.start',),
    'owner_vm_login.py': ('ProviderSignIn._login', 'ProviderSignIn._observation_popen', 'ProviderSignIn.observe'),
    'billing_probe_worker.py': ('_prepare',),
}

# Reviewed functions that only READ launch text (they decide whether a command would start an agent) and synthesize no
# launch command (a validator may return the checked copy of the argv it was given, never a new one).
# The launch-literal heuristic names them because they hold 'codex'/'exec'/'-p'; each is listed with its reason, is
# pinned under 'detectors' in the inventory, and stops being exempt the moment it contains any process sink.
DETECTORS = {
    'enforce_guard.py:_Analysis.command': 'S53g guard: parses one shell command (words, wrappers, git flags) to find an '
                                         'agent launch it must refuse; it never starts a process or returns an argv.',
    'contained_arguments.py:contained_arguments': 'S26 U17e grammar (D1215): validates a contained provider argv token '
                                                  'by token and refuses owner channels; it never starts a process and '
                                                  'returns only the checked copy of the argv it was given.',
}

# Reviewed container-only provider builders (S26, D1215). Host child_launch refuses container launches, so these
# argv are checked by container_runtime's spec checks (the U17e provider grammar) when ContainerLauncher starts them.
# Each stays exempt from the child_launch rule only while it starts no process itself.
CONTAINED_BUILDERS = {
    'adapters/contained_transport.py:ContainedTransport.argv_for': 'S26 U10: the contained orchestrator argv; started '
        'only by ContainerLauncher.start_runner after container_runtime validates it (provider grammar, runner launch).',
}

# Container-engine attach sinks (D1215/D1216): the process they start must be the engine's attach command, never a
# provider argv. Their first argument must come only from launcher.interactive_attach_arguments(...).
ATTACH_SINKS = {
    'adapters/contained_transport.py:ContainedTransport.start',
}
# Reviewed U16 inventory reconciliation: merge-library direct sinks were removed;
# both bounded and unbounded Git execution now belong to the single pinned route.
REVIEWED_SINK_REASONS = {
    'git_plumbing.py:run_git.execute:run': 'U16: exact-event permit and checked metadata at the sole Git route.',
    'adapters/contained_transport.py:ContainedTransport.start:ProcGroup':
        'U10: attaches only to the already admitted container, never a host provider argv.',
}

PROFILE_SINKS = {
    'adapters/app_server.py:ReadOnlyAppServerSession.__init__',
    'adapters/claude.py:GatedLaunch.spawn',
    'adapters/claude.py:ClaudeAdapter.bridge_run_claude',
    'adapters/claude.py:ClaudeAdapter.bridge__run_claude_billing_probe',
    'adapters/claude.py:ClaudeAdapter.providers_observe_claude',
    'adapters/claude_runner.py:ClaudeTransport.start',
    'adapters/codex.py:CodexAdapter.bridge_run_codex',
    'adapters/codex.py:CodexAdapter.providers_codex_exec_options',
    'adapters/codex_gate.py:open_session',
    'adapters/codex_runner.py:CodexTransport._launch',
    'adapters/read_only.py:ReadOnlyAdapter.health',
    'providers.py:read_client_version',
    'runner.py:Runner.codex_unavailable_reason',
}


def name(node):
    return node.id if isinstance(node, ast.Name) else node.attr if isinstance(node, ast.Attribute) else ''


def inventory(sources):
    sinks, builders, missing, detectors = [], [], [], []
    for path, source in sorted(sources.items()):
        for into, items in zip((sinks, builders, detectors, missing), _file_inventory(path, source)):
            into.extend(items)
    return {'sinks': sorted(sinks), 'builders': sorted(builders), 'detectors': sorted(detectors)}, sorted(missing)


@functools.lru_cache(maxsize=None)
def _file_inventory(path, source):
    """One file's (sinks, builders, detectors, missing). A pure function of the path and the text (the reviewed maps
    above are constants), so the negative controls, which change one file, re-scan only that file."""
    sinks, builders, missing, detectors = [], [], [], []
    tree = ast.parse(source)
    # Container guards and other static Python programs are code too. A new
    # subprocess hidden inside a string must change the reviewed inventory.
    for item in tree.body:
        if isinstance(item, ast.Assign) and isinstance(item.value, ast.Constant):
            value = item.value.value
            if isinstance(value, str) and '\n' in value and 'subprocess.' in value:
                try:
                    ast.parse(value)
                except SyntaxError:
                    continue
                label = next((target.id for target in item.targets if isinstance(target, ast.Name)), 'literal')
                embedded = _file_inventory(path + '#' + label, value)
                for into, items in zip((sinks, builders, detectors, missing), embedded):
                    into.extend(items)
    aliases = set(SINKS)
    # Process factories can be imported/assigned aliases. Pin those calls too,
    # including the actual custody-owned _POPEN beneath the bridge's factory.
    for item in ast.walk(tree):
        if isinstance(item, ast.ImportFrom) and item.module in {'subprocess', 'asyncio', 'os'}:
            aliases.update(n.asname or n.name for n in item.names if n.name in SINKS or n.name in {
                'run', 'call', 'check_output', 'check_call', 'system'})
    for _ in range(2):
        for item in ast.walk(tree):
            if isinstance(item, ast.Assign) and name(item.value) in aliases:
                aliases.update(target.id for target in item.targets if isinstance(target, ast.Name))
    def is_sink(node):
        return isinstance(node, ast.Call) and (name(node.func) in aliases or (
                isinstance(node.func, ast.BoolOp) and any(name(n) in aliases for n in node.func.values))
                or isinstance(node.func, ast.Attribute) and name(node.func.value) in {'subprocess', 'orch_proc'}
                and node.func.attr in {'run', 'call', 'check_call', 'check_output', 'create_subprocess_exec'})

    def attach_argv(argument, function):
        def attach_call(value):
            return isinstance(value, ast.Call) and name(value.func) == 'interactive_attach_arguments'
        if attach_call(argument):
            return True
        if not isinstance(argument, ast.Name) or function is None:
            return False
        sources = [n.value for n in ast.walk(function) if isinstance(n, ast.Assign)
                   and any(isinstance(t, ast.Name) and t.id == argument.id for t in n.targets)]
        sources += [n.value for n in ast.walk(function) if isinstance(n, (ast.AnnAssign, ast.AugAssign))
                    and isinstance(n.target, ast.Name) and n.target.id == argument.id]
        return bool(sources) and all(attach_call(value) for value in sources)

    def visit(node, scope=(), function=None):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            function = node
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            scope = (*scope, node.name)
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            qualified = '.'.join(scope)
            strings = {n.value for n in ast.walk(node) if isinstance(n, ast.Constant) and isinstance(n.value, str)}
            # Catch new adapter builders even before somebody registers their name.
            literal_launch = path != 'child_launch.py' and bool(strings & {'exec', 'app-server', '--print', '-p', '--version'}) and bool(
                strings & {'codex', 'claude', '/usr/local/bin/codex', '/usr/local/bin/claude'})
            listed_detector = (path + ':' + qualified in DETECTORS and qualified not in BUILDERS.get(path, ())
                               and not any(is_sink(n) for n in ast.walk(node)))
            if listed_detector:
                detectors.append(path + ':' + qualified)
            elif (qualified in BUILDERS.get(path, ()) or literal_launch
                  or path + ':' + qualified in CONTAINED_BUILDERS):
                builders.append(path + ':' + qualified)
                contained = path + ':' + qualified in CONTAINED_BUILDERS
                if contained:
                    if any(is_sink(n) for n in ast.walk(node)):
                        missing.append(path + ':' + qualified)
                elif not any(isinstance(n, ast.Call) and name(n.func) == 'child_launch'
                             for n in ast.walk(node)):
                    missing.append(path + ':' + qualified)
        if is_sink(node):
            sinks.append(path + ':' + '.'.join(scope) + ':' + (name(node.func) or 'popen'))
            owner = path + ':' + '.'.join(scope)
            if owner in ATTACH_SINKS and not attach_argv(node.args[0] if node.args else None, function):
                missing.append(owner + ':unattached-process-argv')
            if owner in PROFILE_SINKS:
                argument = node.args[0] if node.args else None
                profiled = isinstance(argument, ast.Attribute) and argument.attr == 'argv'
                via_builder = (owner == 'adapters/codex_runner.py:CodexTransport._launch'
                               and isinstance(argument, ast.Call) and name(argument.func) == 'argv_for')
                if not (profiled or via_builder):
                    missing.append(owner + ':unprofiled-process-argv')
        for child in ast.iter_child_nodes(node):
            visit(child, scope, function)
    visit(tree)
    return tuple(sinks), tuple(builders), tuple(detectors), tuple(missing)
