"""S-1 argv contracts; no provider calls or real-CLI evidence claimed."""
import importlib
import os
from contextlib import contextmanager
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest import mock

from tests.support import ORCHESTRATION_ROOT
from tests.learning_support import assignment
from test_framework import requirements
from codex_agents import bridge
from codex_agents.adapters.codex import CodexAdapter
from codex_agents.adapters.claude import ClaudeAdapter
from codex_agents.adapters.codex_runner import CodexTransport
from codex_agents.adapters.claude_runner import ClaudeTransport

ROOT = ORCHESTRATION_ROOT.parents[4]
PACKAGE = ORCHESTRATION_ROOT / 'codex_agents'
DOCS = ROOT / 'docs/requirements/0885-s1'
# S47D-2 (docs/requirements/s47d/assertions.md A3): cc-plugin-verbs (Claude Code 2.1.333+) is switched off too.
CLAUDE_DISABLED_PLUGINS = ('cc-plugin-agents-md@builtin', 'cc-plugin-telemetry@builtin',
                           'cc-plugin-plugin-authoring@builtin', 'cc-plugin-easel@builtin', 'cc-plugin-verbs@builtin')
DENIED = {'apps', 'plugins', 'remote_plugin', 'multi_agent', 'multi_agent_v2',
          'image_generation', 'goals', 'browser_use', 'browser_use_external',
          'computer_use', 'in_app_browser', 'hooks', 'skill_mcp_dependency_install'}
COLLAB = 'features.multi_agent_v2={enabled=false,disable_native_tools=true}'
AGENTS = {'Agent', 'Task', 'TeamCreate', 'TeamDelete', 'SendMessage'}
NETWORK = {'WebFetch', 'WebSearch', 'ToolSearch'}
# Fixed non-model commands: version/help/status diagnostics and owner login.
NON_MODEL_TAILS = {('--version',), ('exec', '--help'), ('auth', 'status', '--json'),
                   ('login', '--device-auth'), ('auth', 'login')}


@contextmanager
def isolated_owner_state(home):
    """Give the real session guard private, empty state in a disposable account home."""
    from codex_agents import host_paths
    home = Path(home).resolve()
    state = home
    for name in ('.local', 'state', 'codex-agents'):
        state = state / name
        state.mkdir(mode=0o700, exist_ok=True)
    with mock.patch.object(host_paths, 'account_home', return_value=home), \
            mock.patch.dict(os.environ, {'XDG_STATE_HOME': ''}):
        yield


def disabled(argv):
    return {argv[i+1] for i, part in enumerate(argv[:-1]) if part == '--disable'}


def option_values(argv, *flags):
    """Values of an option wherever it appears (order-independent)."""
    return [argv[i+1] for i, part in enumerate(argv[:-1]) if part in flags]


def phase_b_violations(provider, path, argv, model_child):
    """S-1 property for one built launch, independent of option order.

    Model children: plugins off, multi-agent/collaboration off, no agent tools,
    no network tools or inherited MCP/plugin sources. Non-model children: a fixed
    command that cannot run a model turn. Returns the missing guarantees.
    """
    argv, missing = list(argv), []
    if path == 'observation':
        # Codex account observation runs app-server but may only read rate limits.
        from codex_agents import providers
        if argv[1:] != ['app-server', '-c', 'project_doc_max_bytes=0', '--listen', 'stdio://']:
            missing.append('observation argv is not the fixed app-server command')
        if set(providers.APP_SERVER_METHODS) != {'initialize', 'account/rateLimits/read'} or \
                set(providers.APP_SERVER_NOTIFICATIONS) != {'initialized'}:
            missing.append('observation protocol allows more than the rate-limit read')
        return missing
    if not model_child:
        if tuple(argv[1:]) not in NON_MODEL_TAILS:
            missing.append('non-model command is not a fixed diagnostic/login')
        return missing
    if provider == 'codex':
        if '--enable' in argv or any(part.startswith('--enable=') for part in argv):
            missing.append('a feature is enabled')
        if not DENIED <= disabled(argv):
            missing.append('features not disabled: ' + ','.join(sorted(DENIED - disabled(argv))))
        configs = option_values(argv, '-c', '--config')
        if COLLAB not in configs:
            missing.append('native collaboration tools not disabled')
        if 'web_search="disabled"' not in configs:
            missing.append('web search not disabled')
        # Codex exec children must not load the owner's config or execpolicy rules
        # (an inherited allow rule could run a command outside the sandbox).
        # app-server (the gate) does not offer these switches (CODEX-0.169-HELP.md).
        if len(argv) > 1 and argv[1] == 'exec':
            for flag in ('--ignore-user-config', '--ignore-rules'):
                if flag not in argv:
                    missing.append('Codex child does not ignore user config and rules: ' + flag)
        for value in configs:
            key = value.split('=', 1)[0].strip()
            if key == 'web_search' and value != 'web_search="disabled"' or \
                    (key == 'features' or key.startswith('features.')) and value != COLLAB \
                    and value != key + '=false':
                missing.append('conflicting override: ' + value)
        return missing
    # P7-8 (review 040-batch0887-part-c): Claude options are read where Claude reads them, at real option slots before
    # '--'; a value of another option, a token after '--' or an unknown option never counts (or is refused).
    options, problems = claude_options(argv)
    missing.extend(problems)
    tools = options.get('--tools', [])
    denied = set(','.join(options.get('--disallowed-tools', []) + options.get('--disallowedTools', [])).split(',')) - {''}
    if len(tools) > 1:
        missing.append('ambiguous tool allowlist')
    allowed = set(tools[0].split(',')) - {''} if len(tools) == 1 else None
    for label, group in (('agent', AGENTS), ('network', NETWORK), ('skill', {'Skill'})):
        reachable = (allowed & group) if allowed is not None else (group - denied)
        if label == 'skill' and '--disable-slash-commands' in options:
            reachable = set()
        if reachable - denied:
            missing.append(f'{label} tools reachable: ' + ','.join(sorted(reachable - denied)))
    if '--strict-mcp-config' not in options:
        missing.append('inherited MCP servers not refused')
    sources = options.get('--setting-sources', [])
    # S47D-1 (docs/requirements/s47d/assertions.md A4): no setting source at all; `project` (allowed before) loads
    # the working folder's CLAUDE.md as instructions.
    if sources != ['']:
        missing.append('user/project/local settings (plugins, instructions) not excluded')
    if '--dangerously-skip-permissions' in argv or 'bypassPermissions' in argv:
        missing.append('permission bypass')
    # P7-7: settings sources cannot turn Claude's built-in plugins off; only settings can (enabledPlugins false).
    plugins = claude_plugin_settings(argv)
    if plugins is None or any(plugins.get(name) is not False for name in CLAUDE_DISABLED_PLUGINS):
        missing.append('built-in plugins not turned off by settings')
    return missing


# Claude options that take a value, and flags, as the Claude launch paths use them (P7-8). Anything else is unknown.
CLAUDE_VALUE_OPTIONS = frozenset({
    '--model', '--effort', '--tools', '--permission-mode', '--setting-sources', '--settings', '--output-format',
    '--input-format', '--max-turns', '--json-schema', '--append-system-prompt-file', '--append-system-prompt',
    '--system-prompt', '--mcp-config', '--disallowed-tools', '--disallowedTools', '--allowed-tools', '--allowedTools',
    '--autocompact', '--max-budget-usd', '--session-id', '--fallback-model', '--agents', '--plugin-dir',
    '--permission-prompt-tool', '--add-dir', '--resume'})
CLAUDE_FLAGS = frozenset({'-p', '--print', '--verbose', '--strict-mcp-config', '--disable-slash-commands',
                          '--no-session-persistence', '--include-partial-messages', '--dangerously-skip-permissions'})


def claude_options(argv):
    """P7-8: ({option: [values]} for the real option slots of a Claude argv, problems). Reading stops at '--';
    a value option takes the next token (whatever it looks like) or its '=' part; flags map to [None]."""
    options, problems, index = {}, [], 1
    while index < len(argv):
        part = argv[index]
        if part == '--':
            break
        if not part.startswith('-') or part == '-':
            problems.append('positional argument before --: ' + part[:40])
            index += 1
            continue
        name, has_value, value = part.partition('=')
        if name in CLAUDE_FLAGS and not has_value:
            options.setdefault(name, []).append(None)
        elif name in CLAUDE_VALUE_OPTIONS:
            if not has_value:
                if index + 1 >= len(argv):
                    problems.append('option without a value: ' + name)
                    break
                index += 1
                value = argv[index]
            options.setdefault(name, []).append(value)
        else:
            problems.append('unknown Claude option: ' + part[:40])
        index += 1
    return options, problems


def claude_plugin_settings(argv):
    """P7-7/P7-8: the enabledPlugins table of a Claude launch's one --settings option (inline JSON or a settings file
    still on disk), read at its real option slot before '--'; None when there is no single readable one."""
    import json
    options, problems = claude_options(argv)
    values = options.get('--settings', [])
    if problems or len(values) != 1:
        return None
    try:
        text = values[0] if values[0].lstrip().startswith('{') else Path(values[0]).read_text()
        table = json.loads(text).get('enabledPlugins')
    except (OSError, ValueError, AttributeError):
        return None
    return table if isinstance(table, dict) else None


def launches(root):
    # S47E-R2-4: the observation builder must inspect a temporary account home, never the owner's.
    from codex_agents import providers
    root = Path(root).resolve()
    (root / '.codex').mkdir(exist_ok=True)
    with isolated_owner_state(root), mock.patch.object(providers, '_home', return_value=str(root)):
        return _launches(root)


def _launches(root):
    """Exercise public builders, not copies of their argv construction."""
    rows = []
    for provider, adapter, transport in (('codex', CodexAdapter(), CodexTransport({})),
                                         ('claude', ClaudeAdapter(), ClaudeTransport({}))):
        args = dict(route={'model': 'fixture', 'effort': 'high'}, assignment=assignment(),
                    role_prompt='verified role', export=root, control=root, schema=b'{"type":"object"}',
                    executable='/fake/' + provider)
        if provider == 'claude':
            args['max_turns'] = 1
        rows.append((provider, 'bridge/worker/client-check', adapter.bridge_launch(bridge, **args)[0], True))
        rows.append((provider, 'runner', transport.argv_for('fixture', 'high'), True))
        container_options = {'container_home': root / '.codex'} if provider == 'codex' else {}
        rows.append((provider, 'container', adapter.container_command({'prompt': 'fixture'}, **container_options), True))
        rows.append((provider, 'container-login', adapter.container_login_command(), False))
    rows.append(('codex', 'runner-resume', CodexTransport({}).argv_for('fixture', 'high',
                 '00000000-0000-4000-8000-000000000001'), True))
    (root / 'control').mkdir(exist_ok=True)
    rows.append(('claude', 'billing-worker', ClaudeAdapter().billing_probe_arguments(bridge, root, '/fake/claude'), True))
    # P7-6/P7-7: the gate's settings file is the one the product renders, so the property can read its plugin table.
    from codex_agents import hook_config
    (root/'settings').write_bytes(hook_config.render_gate_hooks('/trusted/python', '/trusted/gate_hook.py',
                                                               '/private/gate.sock', 'run-1', 'attempt-1', '/private/token'))
    with mock.patch.object(ClaudeAdapter, '_gate_settings_sources', return_value=''):
        rows.append(('claude', 'gate', ClaudeAdapter().gated_command('fixture', settings=str(root/'settings'),
                     cwd=str(root), environ={'HOME': str(root)}), True))
    from codex_agents import providers
    for provider in ('codex', 'claude'):
        with mock.patch.object(providers, '_bounded_output', return_value=b'') as output:
            providers.read_client_version(provider, '/fake/' + provider, environ={}, tmpdir=root)
            rows.append((provider, 'version/preparation', output.call_args.args[0], False))
        with mock.patch.object(providers, 'resolve_client', return_value=('/fake/'+provider, '0'*64)), \
                mock.patch.object(providers, '_bounded_output',
                                  side_effect=providers.ObservationError('unit', 'client_unavailable')) as output:
            (CodexAdapter() if provider == 'codex' else ClaudeAdapter()).health(deadline_ms=1000)
            rows.append((provider, 'health', output.call_args.args[0], False))
    with mock.patch.object(providers, '_bounded_output', return_value=b'') as output:
        providers.codex_exec_options('/fake/codex', environ={}, tmpdir=root)
        rows.append(('codex', 'exec-help/preparation', output.call_args.args[0], False))
    with mock.patch.object(providers, 'resolve_client', return_value=('/fake/claude', '0'*64)), \
            mock.patch.object(providers, '_bounded_output', return_value=b'{}') as output, \
            mock.patch.object(ClaudeAdapter, 'providers_parse_claude_auth_status', return_value={}):
        providers.observe_claude(digest_key=b'k'*32, observed_at_ms=1, tmpdir=root, environ={})
        rows.append(('claude', 'auth-observation', output.call_args_list[0].args[0], False))
    # Capture at the process boundary, before any protocol traffic.
    from codex_agents.adapters import app_server, codex_gate
    for path in ('observation', 'gate'):
        captured = []
        def stop(argv, **kwargs):
            captured.append(argv)
            raise OSError('unit boundary')
        try:
            if path == 'observation':
                with mock.patch.object(providers, 'resolve_client', return_value=('/fake/codex', '0'*64)):
                    app_server.ReadOnlyAppServerSession(providers, root, environ={}, tmpdir=root,
                                                       popen=stop, timeout=1, untrusted=())
            else:
                gate = SimpleNamespace(provider='codex', closed=False, policy=SimpleNamespace(workspace=str(root)),
                                       close=lambda: None)
                with mock.patch.object(codex_gate, 'check_codex_config_layers'):
                    codex_gate.open_session(gate, executable='/fake/codex', cwd=str(root),
                        environ={'CODEX_HOME': str(root)}, model='fixture', effort='high', prompt='fixture', popen=stop)
        except (OSError, providers.ObservationError):
            pass
        rows.append(('codex', path, captured[0], True))
    from codex_agents.child_launch import child_launch
    rows.append(('codex', 'billing-profile-on-runner-argv', child_launch('codex', CodexTransport({}).argv_for('fixture', 'high'),
                 {'CODEX_HOME': str(root / '.codex')}, path='billing').argv, True))
    probe_root = root/'probe'
    (probe_root/'control').mkdir(parents=True)
    with mock.patch.object(bridge, 'private_workspace', return_value=probe_root), \
            mock.patch.object(bridge, 'remove_private_directory'), \
            mock.patch.object(bridge, 'managed_configuration_present', return_value=False), \
            mock.patch.object(bridge, 'resolve_client', return_value=('/fake/claude', '0'*64)), \
            mock.patch('codex_agents.claude_host.check_backend'), \
            mock.patch.object(bridge, '_run_claude_billing_probe', return_value=([], None)) as probe:
        ClaudeAdapter().bridge_claude_billing_probe(bridge, {}, project_root=root, untrusted=())
        rows.append(('claude', 'billing-direct', probe.call_args.args[0], True))
    return rows


# A2M1-1: CoCoLo's own credentials and endpoints never reach a provider child. Synthetic values only.
SYNTHETIC_TOKEN = 'a2m1-synthetic-owner-token-0123456789abcdef'
CREDENTIALS = {'COCOLO_TOKEN': SYNTHETIC_TOKEN, 'COCOLO_CORE_SOCKET': '/fixture/a2m1/core.sock',
               'COCOLO_FUTURE_ENDPOINT': 'unix:///fixture/a2m1/next.sock', 'cocolo_token': SYNTHETIC_TOKEN}
# The only CoCoLo variables a child keeps (docs/requirements/a2m1/REQUIREMENTS.md): process-custody markers.
MARKERS = {'COCOLO_RUN_TAG': '0' * 32, 'COCOLO_TEST_CUSTODY': 'a2m1-custody', 'COCOLO_TEST_UNIT_TOKEN': '7'}
PATHS = ('restricted', 'bridge', 'runner', 'billing', 'container', 'gate', 'observation')
# A2M2-1: the non-primary Codex model children carry this marker (constant '1', set after the credential filter); it
# grants nothing, it only makes the protected copy refuse the primary-host commands (docs/requirements/batch0887).
CHILD_SESSION, CHILD_SESSION_PATHS = 'COCOLO_CHILD_SESSION', ('restricted', 'bridge', 'container', 'gate', 'billing')
# A2M2-1 (b): a Codex app-server model child runs only on the gate path with an isolated CODEX_HOME (as every gate
# caller passes); the sweep's gate row gets one so the environment check is reached.
GATE_CODEX_HOME = {'CODEX_HOME': '/fixture/isolated-codex-home'}


def cocolo_leaks(environment, child_session=False):
    """CoCoLo variables in a child environment other than the listed custody markers (and, on a child A2M2-1 marks,
    the child-session marker with the exact value '1'), or the token's value anywhere."""
    allowed = set(MARKERS) | ({CHILD_SESSION} if child_session and environment.get(CHILD_SESSION) == '1' else set())
    names = {key for key in environment if key.upper().startswith('COCOLO_')} - allowed
    return sorted(names | {'value:' + key for key, value in environment.items() if SYNTHETIC_TOKEN in str(value)})


def profile_rows(provider, purpose, path):
    if purpose == 'diagnostic':
        return [provider, '--version']
    if purpose == 'login':
        return ['codex', 'login', '--device-auth'] if provider == 'codex' else ['claude', 'auth', 'login']
    if provider == 'claude':
        return ['claude', '-p', '--', 'fixture']
    if path in {'gate', 'observation'}:
        return ['codex', 'app-server', '--listen', 'stdio://']
    return ['codex', 'exec', '--ignore-user-config', '--ignore-rules', '-'] if path == 'bridge' else ['codex', 'exec', '-']


def credential_sweep(profile):
    with tempfile.TemporaryDirectory() as home:
        return _credential_sweep(profile, home)


def _credential_sweep(profile, home):
    """Every provider x purpose x path profile, fed the synthetic credentials: (row, leaks, kept-markers, caller-intact)."""
    rows = []
    for provider in ('codex', 'claude'):
        for purpose in ('model', 'diagnostic', 'login'):
            for path in PATHS:
                caller = {'HOME': '/fixture', 'PATH': '/usr/bin:/bin', **CREDENTIALS, **MARKERS,
                          'CODEX_HOME': home}
                before = dict(caller)
                launch = profile(provider, profile_rows(provider, purpose, path), caller, purpose=purpose, path=path, container_home=home)
                kept = {key: launch.environment.get(key) for key in MARKERS} == MARKERS and \
                    launch.environment.get('HOME') == '/fixture'
                marked = provider == 'codex' and purpose == 'model' and path in CHILD_SESSION_PATHS
                rows.append(((provider, purpose, path), cocolo_leaks(launch.environment, marked)
                             + ['argv:' + part for part in launch.argv if SYNTHETIC_TOKEN in part], kept, caller == before))
    return rows


def production_child_environments():
    """The process-bound environment of every builder that passes on its caller's environment (not the minimal client
    environment): the Codex and Claude runners, the runner's Codex version diagnostic and the checked Claude gate."""
    with tempfile.TemporaryDirectory() as directory, isolated_owner_state(directory):
        directory = str(Path(directory).resolve())
        with mock.patch.dict(os.environ, {'HOME': directory, 'CODEX_HOME': directory}):
            return _production_child_environments(directory)


def _production_child_environments(directory):
    import hashlib
    import os
    from codex_agents import runner as runner_module
    from codex_agents.adapters import claude as claude_module, claude_runner
    rows = []
    with mock.patch.dict(os.environ, {**CREDENTIALS, **MARKERS}):
        transport = CodexTransport({})
        transport.start('fixture', 'high', '/fixture')
        rows.append(('codex', 'runner', transport._env))
        with mock.patch.object(claude_runner.orch_proc, 'ProcGroup') as group, \
                mock.patch.object(claude_runner.threading, 'Thread'):
            ClaudeTransport({}).start('fixture', 'high', '/fixture')
            rows.append(('claude', 'runner', group.call_args.kwargs['env']))
        runner = runner_module.Runner.__new__(runner_module.Runner)
        runner.policy, runner.codex_unavailable, runner._codex_version = (
            {'codex_version_min': '0.1.0', 'codex_command': ['/fake/codex']}, None, None)
        runner.project = '/fixture'
        with mock.patch.object(runner_module.orch_codex_usage, 'valid_threshold', return_value=True), \
                mock.patch.object(runner_module.orch_codex_usage, 'valid_weights', return_value=True), \
                mock.patch.object(runner_module.orch_proc, 'run', side_effect=OSError('unit boundary')) as run:
            runner.codex_unavailable_reason()
            rows.append(('codex', 'runner-version', run.call_args.kwargs['env']))
    captured = []
    argv = ('/fake/claude', '-p')
    caller = {'HOME': directory, **CREDENTIALS, **MARKERS}
    gated = claude_module.GatedLaunch(ClaudeAdapter(), 'fixture', directory, argv, directory, caller,
                                      hashlib.sha256(b'gate').hexdigest())
    with mock.patch('codex_agents.hook_config.read_gate_settings', return_value=b'gate'), \
            mock.patch.object(ClaudeAdapter, 'gated_command', return_value=argv):
        gated.spawn(popen=lambda argv, **options: captured.append(options['env']))
    rows.append(('claude', 'gate', captured[0]))
    return rows


class ChildLaunchTests(unittest.TestCase):
    def setUp(self):
        self.home = str(Path(self.enterContext(tempfile.TemporaryDirectory())).resolve())
        self.enterContext(isolated_owner_state(self.home))
        Path(self.home, '.codex').mkdir()
        self.enterContext(mock.patch.dict(os.environ, {'HOME': self.home, 'CODEX_HOME': self.home}))
        from codex_agents import child_launch
        self.enterContext(mock.patch.object(child_launch.pwd, 'getpwuid',
            return_value=SimpleNamespace(pw_dir=self.home, pw_name='fixture')))

    __why_not_scenario__ = 'Pure built-argv contracts and mocked process boundaries, with no services or provider calls.'

    def test_existing_launch_contract_preserves_arguments_and_environment(self):
        profile = importlib.import_module('codex_agents.child_launch').child_launch
        environment = {'HOME': '/fixture', 'CODEX_HOME': self.home, 'CODEX_EFFORT': 'high',
                       'CLAUDE_CODE_EXPERIMENTAL_AGENT_TEAMS': '0'}
        for provider, arguments, path in (
                ('claude', ['claude', '-p', '--settings', '/settings'], 'bridge'),
                ('claude', ['claude', '-p', '--', 'probe'], 'billing'),
                ('codex', ['codex', 'app-server', '-c', 'project_doc_max_bytes=0', '--listen', 'stdio://'], 'observation')):
            with self.subTest(provider=provider, path=path):
                launch = profile(provider, arguments, environment, path=path)
                self.assertEqual(arguments, launch.argv)
                self.assertEqual(environment, launch.environment)
                self.assertEqual(launch, profile(provider, launch.argv, launch.environment, path=path))

    def test_version_diagnostic_accepts_a_fixed_command_prefix_without_child_flags(self):
        profile = importlib.import_module('codex_agents.child_launch').child_launch
        prefix = ['python', '-I', '-B', '/fixture/fake_codex.py']
        environment = {'CODEX_EFFORT': 'high'}
        launch = profile('codex', [*prefix, '--version'], environment,
                         purpose='diagnostic', command_prefix=prefix)
        self.assertEqual([*prefix, '--version'], launch.argv)
        self.assertEqual(environment, launch.environment)
        with self.assertRaises(ValueError):
            profile('codex', [*prefix, 'exec', '-'], purpose='diagnostic', command_prefix=prefix)

    @requirements('S1-1')
    def test_single_profile_and_environment(self):
        profile = importlib.import_module('codex_agents.child_launch').child_launch
        for provider in ('codex', 'claude'):
            env = {'HOME': '/fixture', 'CODEX_HOME': self.home, 'CODEX_EFFORT': 'ultra', 'CLAUDE_CODE_EFFORT_LEVEL': 'ultra'}
            built = profile(provider, [provider, 'exec', '-'] if provider == 'codex' else [provider, '-p'], env)
            self.assertEqual('/fixture', built.environment['HOME'])
            self.assertNotIn('CODEX_EFFORT', built.environment)
            self.assertNotIn('CLAUDE_CODE_EFFORT_LEVEL', built.environment)
            self.assertEqual('ultra', env['CODEX_EFFORT'])
            again = profile(provider, built.argv, built.environment)
            self.assertEqual(built, again)

    @requirements('S1-3')
    def test_runner_process_argv(self):
        from codex_agents.adapters import codex_runner
        transport = CodexTransport({})
        with mock.patch.object(codex_runner.orch_proc, 'ProcGroup') as process, \
                mock.patch.object(codex_runner.threading, 'Thread'), \
                mock.patch.object(codex_runner.threading, 'Timer'):
            transport.start('fixture', 'high', '/fixture')
            for thread in (None, '00000000-0000-4000-8000-000000000001'):
                transport.thread_id = thread
                transport._launch('fixture')
                argv = process.call_args.args[0]
                self.assertTrue(DENIED <= disabled(argv), sorted(DENIED - disabled(argv)))
                self.assertIn(COLLAB, argv)
                self.assertEqual('-', argv[-1])

    @requirements('S1-1')
    def test_conflicting_feature_forms_fail_closed(self):
        profile = importlib.import_module('codex_agents.child_launch').child_launch
        for override in (['--enable', 'plugins'], ['--enable=plugins'],
                         ['-c', 'features.multi_agent=true'], ['--config=features.plugins=true'],
                         ['-cfeatures.multi_agent_v2.disable_native_tools=false']):
            with self.subTest(override=override), self.assertRaises(ValueError):
                profile('codex', ['codex', 'exec', *override, '-'])
        # A later scalar false must not replace the collaboration-denial table.
        built = profile('codex', ['codex', 'exec', '-c', 'features.multi_agent_v2=false', '-'])
        self.assertNotIn('features.multi_agent_v2=false', built.argv)
        self.assertIn(COLLAB, built.argv)

    @requirements('S1-4', 'S1-1', 'P7-6', 'P7-7')
    def test_phase_b_contracts_every_path(self):
        with tempfile.TemporaryDirectory() as directory:
            rows = launches(Path(directory))
            self.assertGreaterEqual(len(rows), 19)
            self.assertEqual(len(rows), len({(provider, path) for provider, path, _, _ in rows}))
            # P7-7: every Claude model path is in the sweep (settings files are read while they exist).
            self.assertEqual({'bridge/worker/client-check', 'runner', 'container', 'gate', 'billing-worker',
                              'billing-direct'},
                             {path for provider, path, _, model in rows if provider == 'claude' and model})
            for provider, path, argv, model_child in rows:
                # Phase B shape: provider, name, entry_point, script, expected, pending.
                for name in ('NO-EXTRA-NETWORK', 'NO-AGENT-TOOLS'):
                    case = dict(provider=provider, name=name, entry_point=path,
                                script={'action': 'inspect-argv'}, expected={'allowed': True},
                                pending='Real-CLI recording runs later; configuration contract only.')
                    with self.subTest(case=case):
                        self.assertEqual([], phase_b_violations(provider, path, argv, model_child))

    def test_phase_b_property_rejects_unrestricted_launches(self):
        # Negative controls: the pre-S-1 runner/container vectors and weakened variants fail.
        codex = ['codex', 'exec', '--json', '-m', 'fixture', '-']
        claude = ['claude', '-p', '--model', 'fixture', '--permission-mode', 'auto']
        restricted = CodexTransport({}).argv_for('fixture', 'high')
        index = restricted.index('plugins')
        weakened = restricted[:index-1] + restricted[index+1:]
        for provider, argv in (('codex', codex), ('claude', claude),
                               ('codex', [*restricted[:2], '--enable', 'multi_agent', *restricted[2:]]),
                               ('codex', [part for part in restricted if part != COLLAB]),
                               ('codex', weakened),
                               ('claude', [*claude, '--tools', 'Read,Agent', '--strict-mcp-config',
                                           '--setting-sources', '']),
                               ('claude', [*claude, '--disallowed-tools', 'Agent', '--strict-mcp-config',
                                           '--setting-sources', 'user,project'])):
            with self.subTest(argv=argv):
                self.assertNotEqual([], phase_b_violations(provider, 'runner', argv, True))
        # Launches lacking either ignore flag are rejected on every Codex exec path.
        for flag in ('--ignore-user-config', '--ignore-rules'):
            for path, built in (('runner', CodexTransport({}).argv_for('fixture', 'high')),
                                ('container', list(CodexAdapter().container_command({'prompt': 'fixture'}, container_home=self.home)))):
                self.assertEqual([], phase_b_violations('codex', path, built, True), (path, flag))
                self.assertNotEqual([], phase_b_violations('codex', path, [p for p in built if p != flag], True))
        self.assertNotEqual([], phase_b_violations('codex', 'version', ['codex', 'exec', '-'], False))
        self.assertNotEqual([], phase_b_violations('codex', 'observation',
                                                   ['codex', 'app-server', '--listen', 'stdio://', '-c', 'x'], True))

    @requirements('S1-5')
    def test_deny_by_default_note(self):
        note = (DOCS/'DENY-BY-DEFAULT.md').read_text()
        for text in ('0.169.0', 'CODEX_HOME', '--strict-config', '--disable', 'features={}',
                     'default', 'not implemented', 'exec --help', 'features list --help'):
            self.assertIn(text, note)


class CredentialEnvironmentTests(unittest.TestCase):
    __why_not_scenario__ = 'Synthetic credentials through the profile and mocked process boundaries; no process starts.'

    @requirements('A2M1-1')
    def test_A2M1_1_no_profile_passes_a_cocolo_credential_or_endpoint(self):
        profile = importlib.import_module('codex_agents.child_launch').child_launch
        rows = credential_sweep(profile)
        self.assertEqual(2 * 3 * len(PATHS), len(rows))
        for row, leaks, kept, intact in rows:
            with self.subTest(profile=row):
                self.assertEqual([], leaks)
                self.assertTrue(kept, 'custody markers and ordinary variables pass unchanged')
                self.assertTrue(intact, "the caller's own environment is not changed")

    @requirements('A2M1-1')
    def test_A2M1_1_production_builders_bind_no_cocolo_credential(self):
        rows = production_child_environments()
        self.assertEqual({('codex', 'runner'), ('claude', 'runner'), ('codex', 'runner-version'), ('claude', 'gate')},
                         {(provider, path) for provider, path, _ in rows})
        for provider, path, environment in rows:
            with self.subTest(provider=provider, path=path):
                self.assertEqual([], cocolo_leaks(environment))
                self.assertEqual(MARKERS, {key: environment.get(key) for key in MARKERS})

    @requirements('A2M1-1')
    def test_A2M1_1_the_marker_list_names_the_process_custody_markers(self):
        from codex_agents import child_launch, process_tree
        self.assertEqual(set(MARKERS), set(child_launch.CHILD_COCOLO_VARIABLES))
        self.assertIn(process_tree.RUN_TAG_VARIABLE, child_launch.CHILD_COCOLO_VARIABLES)

    @requirements('A2M1-1')
    def test_A2M1_1_negative_control_a_reintroduced_variable_is_caught(self):
        module = importlib.import_module('codex_agents.child_launch')

        def reintroduced(name, value):
            def profile(*args, **kwargs):
                launch = module.child_launch(*args, **kwargs)
                return launch._replace(environment={**launch.environment, name: value})
            return profile

        def unfiltered(provider, argv, environ=None, **kwargs):
            return module.ChildLaunch(list(argv), dict(environ or {}))  # the pre-fix behaviour: a plain copy

        for profile in (reintroduced('COCOLO_TOKEN', SYNTHETIC_TOKEN), reintroduced('COCOLO_CORE_SOCKET', '/x.sock'),
                        reintroduced('OTHER', SYNTHETIC_TOKEN), unfiltered):
            rows = credential_sweep(profile)
            with self.subTest(profile=profile):
                self.assertTrue(all(leaks for _, leaks, _, _ in rows), [row for row, leaks, _, _ in rows if not leaks])
        # The A2M2-1 child-session exemption is exact: another value is caught on every row, and the marker on a child
        # A2M2-1 does not mark (Claude, diagnostics, login, runner, observation) is caught there.
        rows = credential_sweep(reintroduced(CHILD_SESSION, '2'))
        self.assertTrue(all(leaks for _, leaks, _, _ in rows), [row for row, leaks, _, _ in rows if not leaks])
        rows = credential_sweep(reintroduced(CHILD_SESSION, '1'))
        unmarked = [(row, leaks) for row, leaks, _, _ in rows
                    if not (row[0] == 'codex' and row[1] == 'model' and row[2] in CHILD_SESSION_PATHS)]
        self.assertEqual(2 * 3 * len(PATHS) - len(CHILD_SESSION_PATHS), len(unmarked))
        self.assertTrue(all(leaks == [CHILD_SESSION] for _, leaks in unmarked), unmarked)
        # A disabled filter is caught on every production row. The runner rows have two barriers since A4-R (the
        # A4R-1 allowlist, then this filter), so the control disables both there (batch 0.8.87 seam, assertions.md).
        from codex_agents.adapters import runner_transport
        plain = mock.patch.object(module, 'without_cocolo_variables', side_effect=lambda environment: dict(environment))
        with plain:
            one_barrier = production_child_environments()
        with plain, mock.patch.object(runner_transport, 'child_environment',
                                      side_effect=lambda provider, environ, extra=None, scrubbed=():
                                      {**dict(environ), **dict(extra or {})}):
            rows = production_child_environments()
        self.assertTrue(rows and all(cocolo_leaks(environment) for _, _, environment in rows))
        # Defence in depth: with only this filter disabled the A4R-1 allowlist still holds the runner rows; the
        # builders without it leak.
        self.assertEqual({('codex', 'runner'): False, ('claude', 'runner'): False, ('codex', 'runner-version'): True,
                          ('claude', 'gate'): True},
                         {(provider, path): bool(cocolo_leaks(environment)) for provider, path, environment in one_barrier})


class RunnerPluginTests(unittest.TestCase):
    """P-7 (docs/requirements/p7/REQUIREMENTS.md): the S32 runner's Claude child. Built argv and settings only."""

    @staticmethod
    def default_argv(**policy):
        from codex_agents.runner_policy import DEFAULT_POLICY
        return ClaudeTransport({**DEFAULT_POLICY, **policy}).argv_for('claude-sonnet-5-5', 'medium')

    def plugin_settings(self, argv):
        import json
        values = option_values(argv, '--settings')
        self.assertEqual(1, len(values), argv)
        self.assertFalse([part for part in argv if part.startswith('--settings=')])
        return json.loads(values[0])['enabledPlugins']

    @requirements('P7-1')
    def test_P7_1_claude_runner_turns_every_disabled_builtin_plugin_off(self):
        from codex_agents import child_launch as module
        from codex_agents.adapters import claude_runner
        # One list: the bridge, the billing probe and the runner disable the same built-ins.
        self.assertIs(module.CLAUDE_DISABLED_PLUGINS, bridge.CLAUDE_DISABLED_PLUGINS)
        expected = {name: False for name in bridge.CLAUDE_DISABLED_PLUGINS}
        self.assertEqual(expected, self.plugin_settings(self.default_argv()))
        # The process the runner actually starts carries it too.
        with tempfile.TemporaryDirectory() as home, isolated_owner_state(home), \
                mock.patch.object(claude_runner.orch_proc, 'ProcGroup') as group, \
                mock.patch.object(claude_runner.threading, 'Thread'):
            ClaudeTransport({}).start('fixture', 'high', '/fixture')
        self.assertEqual(expected, self.plugin_settings(group.call_args.args[0]))
        # The settings sit before any prompt separator and the profile is idempotent.
        argv = self.default_argv()
        self.assertEqual(argv, module.child_launch('claude', argv, path='runner').argv)

    @requirements('P7-1')
    def test_P7_1_a_runner_command_with_its_own_settings_is_refused(self):
        for command in (['claude', '--settings', '{"enabledPlugins":{}}'], ['claude', '--settings=/tmp/x.json'],
                        ['claude', '--settings', '/fixture/settings.json']):
            with self.subTest(command=command), self.assertRaises(ValueError):
                self.default_argv(command=command)

    @requirements('P7-2')
    def test_P7_2_only_the_accepted_privacy_builtin_is_left_on(self):
        settings = self.plugin_settings(self.default_argv())
        self.assertNotIn('cc-plugin-privacy@builtin', settings)
        self.assertEqual({'cc-plugin-privacy'}, set(bridge.CLAUDE_ALLOWED_BUILTIN_PLUGINS))
        self.assertTrue(all(value is False for value in settings.values()))

    @requirements('P7-3', 'P7-4')
    def test_P7_3_4_permission_mode_and_tools_stay_as_decided(self):
        from codex_agents import runner as runner_module
        argv = self.default_argv()
        self.assertEqual(['auto'], option_values(argv, '--permission-mode'))
        self.assertNotIn('--dangerously-skip-permissions', argv)
        for mode in ('bypassPermissions', 'dontAsk', None):
            self.assertIn('permission_mode is not allowed', runner_module.validate_policy({'permission_mode': mode}))
        self.assertEqual([], option_values(argv, '--tools'))
        denied = set(','.join(option_values(argv, '--disallowed-tools')).split(','))
        self.assertTrue(AGENTS | NETWORK <= denied, sorted(AGENTS | NETWORK - denied))
        self.assertIn('--disable-slash-commands', argv)
        self.assertFalse({'Bash', 'Write', 'Edit'} & denied)
        self.assertEqual([], phase_b_violations('claude', 'runner', argv, True))

    @requirements('P7-6')
    def test_P7_6_container_and_gate_turn_the_same_builtin_plugins_off(self):
        import json
        from codex_agents import child_launch as module, hook_config
        expected = {name: False for name in module.CLAUDE_DISABLED_PLUGINS}
        self.assertEqual(expected, self.plugin_settings(list(ClaudeAdapter().container_command({'prompt': 'fixture'}))))
        rendered = json.loads(hook_config.render_gate_hooks('/trusted/python', '/trusted/gate_hook.py',
                                                            '/private/gate.sock', 'run-1', 'attempt-1', '/private/token'))
        self.assertEqual(expected, rendered['enabledPlugins'])
        # The gate accepts only exactly its rendering: a gate file without the plugin table is refused.
        without = dict(rendered)
        del without['enabledPlugins']
        with self.assertRaises(hook_config.HookConfigError):
            hook_config.check_gate_settings((json.dumps(without, sort_keys=True) + '\n').encode())

    @requirements('P7-7')
    def test_P7_7_the_s1_property_refuses_a_claude_child_with_builtin_plugins_on(self):
        import json
        argv = self.default_argv()
        self.assertEqual([], phase_b_violations('claude', 'runner', argv, True))
        index = argv.index('--settings') + 1
        one_on = json.loads(argv[index])
        one_on['enabledPlugins']['cc-plugin-telemetry@builtin'] = True
        one_missing = json.loads(argv[index])
        del one_missing['enabledPlugins']['cc-plugin-easel@builtin']
        with tempfile.TemporaryDirectory() as directory:
            hooks_only = Path(directory) / 'settings.json'
            hooks_only.write_text('{"hooks":{}}')
            for label, built in (
                    ('no settings', argv[:index-1] + argv[index+1:]),
                    ('a plugin left on', [*argv[:index], json.dumps(one_on), *argv[index+1:]]),
                    ('a plugin missing', [*argv[:index], json.dumps(one_missing), *argv[index+1:]]),
                    ('a settings file without the table', [*argv[:index], str(hooks_only), *argv[index+1:]]),
                    ('an unreadable settings file', [*argv[:index], str(Path(directory) / 'gone.json'), *argv[index+1:]]),
                    ('two settings', [*argv, '--settings', argv[index]]),
                    # P7-8 decoys: an all-off table that Claude would never read as the settings option.
                    ('only after --', [*argv[:index-1], *argv[index+1:], '--', '--settings', argv[index]]),
                    ('only after -- (= form)', [*argv[:index-1], *argv[index+1:], '--', '--settings=' + argv[index]]),
                    ('the value of another option', [*argv[:index-1], *argv[index+1:],
                                                     '--append-system-prompt', '--settings=' + argv[index]]),
                    ('a value slot taken as the option', [*argv[:index-1], *argv[index+1:],
                                                          '--append-system-prompt', '--settings', argv[index]]),
                    ('behind an unknown option', [*argv[:index-1], '--not-a-claude-option', *argv[index-1:]]),
                    ('a later = duplicate', [*argv, '--settings=' + json.dumps(one_on)]),
                    ('a dangling option at the end', [*argv[:index-1], *argv[index+1:], '--settings'])):
                with self.subTest(label):
                    self.assertIn('built-in plugins not turned off by settings',
                                  phase_b_violations('claude', 'runner', built, True))
        # The property's list is the product's list.
        from codex_agents import child_launch as module
        self.assertEqual(CLAUDE_DISABLED_PLUGINS, module.CLAUDE_DISABLED_PLUGINS)

    @requirements('P7-8')
    def test_P7_8_options_are_read_at_real_slots_before_the_separator(self):
        argv = self.default_argv()
        options, problems = claude_options(argv)
        self.assertEqual([], problems)
        self.assertEqual(1, len(options['--settings']))
        self.assertEqual(['auto'], options['--permission-mode'])
        self.assertEqual([''], options['--setting-sources'])
        decoy = [*argv, '--', '--tools', 'Agent', '--settings', '{}']
        self.assertEqual(options, claude_options(decoy)[0])
        # The flag present only as another option's value does not count.
        hidden = [argv[0], '--append-system-prompt', '--strict-mcp-config',
                  *(part for part in argv[1:] if part != '--strict-mcp-config')]
        self.assertIn('inherited MCP servers not refused', phase_b_violations('claude', 'runner', hidden, True))
        self.assertNotEqual([], phase_b_violations('claude', 'runner', [*argv, '--unknown'], True))

    @requirements('P7-8')
    def test_P7_8_container_settings_other_than_plugins_off_are_refused(self):
        from codex_agents.child_launch import (CLAUDE_PLUGINS_OFF_SETTINGS, CONTAINED_BRIDGE_SETTINGS,
                                               child_launch)
        fixed = ['/usr/local/bin/claude', '--print', '--output-format', 'stream-json']
        for settings in (['--settings', CLAUDE_PLUGINS_OFF_SETTINGS], ['--settings', CONTAINED_BRIDGE_SETTINGS]):
            built = child_launch('claude', [*fixed, *settings], path='container').argv
            self.assertEqual(1, built.count('--settings'), built)
        for settings in (['--settings', '{"enabledPlugins":{}}'], ['--settings', '/workspace/other.json'],
                         ['--settings=' + CLAUDE_PLUGINS_OFF_SETTINGS],
                         ['--settings', CLAUDE_PLUGINS_OFF_SETTINGS, '--settings', CONTAINED_BRIDGE_SETTINGS]):
            with self.subTest(settings=settings), self.assertRaises(ValueError):
                child_launch('claude', [*fixed, *settings], path='container')
        # The contained bridge's own settings file is the one the read-only mount maps.
        request = {'prompt': 'x', 'workspace': '/w', 'bridge_argv': ('/host/claude', '--settings', '/w/control/settings.json'),
                   'bridge_stdin': b'x'}
        command = ClaudeAdapter().container_command(request)
        self.assertIn(CONTAINED_BRIDGE_SETTINGS, command)
        self.assertEqual(list(command), child_launch('claude', list(command), path='container').argv[:len(command)])


class FreshMachineSessionAbsenceTests(unittest.TestCase):
    """D1709: an owner state root that does not exist yet (fresh machine) establishes absence of a session; every
    other unsafe or unreadable state stays refused."""
    __why_not_scenario__ = 'Unit: the session answer read against disposable account homes.'

    def setUp(self):
        from codex_agents import child_launch, host_paths
        self.child_launch = child_launch
        self.home = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.home.chmod(0o700)
        self.enterContext(mock.patch.object(host_paths, 'account_home', return_value=self.home))
        self.enterContext(mock.patch.dict(os.environ, {'XDG_STATE_HOME': ''}))
        self.state = self.home / '.local' / 'state' / 'codex-agents'

    def _make(self, mode=0o700):
        for part in (self.home / '.local', self.home / '.local' / 'state', self.state):
            part.mkdir(mode=mode, exist_ok=True)
            part.chmod(mode)

    @requirements('GL-LAUNCH-2')
    def test_a_absent_state_root_under_a_private_home_has_no_session(self):
        self.assertIsNone(self.child_launch.runner_session_active())

    @requirements('GL-LAUNCH-2')
    def test_a_absent_state_root_with_existing_private_ancestors_has_no_session(self):
        (self.home / '.local').mkdir(mode=0o700)
        self.assertIsNone(self.child_launch.runner_session_active())

    @requirements('GL-LAUNCH-2')
    def test_b_private_state_root_without_a_sessions_folder_has_no_session(self):
        self._make()
        self.assertIsNone(self.child_launch.runner_session_active())

    @requirements('GL-LAUNCH-2')
    def test_c_a_group_or_world_accessible_state_root_is_refused(self):
        self._make()
        self.state.chmod(0o755)
        self.assertIn('cannot rule out a session', self.child_launch.runner_session_active())

    @requirements('GL-LAUNCH-2')
    def test_d_a_symlinked_state_root_is_refused(self):
        self._make()
        target = self.home / 'elsewhere'
        target.mkdir(mode=0o700)
        self.state.rmdir()
        self.state.symlink_to(target)
        self.assertIn('cannot rule out a session', self.child_launch.runner_session_active())

    @requirements('GL-LAUNCH-2')
    def test_e_a_state_root_that_is_a_file_is_refused(self):
        self._make()
        self.state.rmdir()
        self.state.write_text('x')
        self.assertIn('cannot rule out a session', self.child_launch.runner_session_active())

    @requirements('GL-LAUNCH-2')
    def test_f_a_group_writable_ancestor_is_refused(self):
        self._make()
        (self.home / '.local').chmod(0o775)
        self.assertIn('cannot rule out a session', self.child_launch.runner_session_active())
        (self.home / '.local').chmod(0o700)
        self.state.rmdir()
        (self.home / '.local').chmod(0o775)
        self.assertIn('cannot rule out a session', self.child_launch.runner_session_active())
