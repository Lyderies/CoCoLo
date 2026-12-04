"""S-1 argv contracts; no provider calls or real-CLI evidence claimed."""
import importlib
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest import mock

from tests.support import ORCHESTRATION_ROOT
from tests.learning_support import assignment
from tests.s1_launch_structure import inventory
from test_framework import requirements
from codex_agents import bridge
from codex_agents.adapters.codex import CodexAdapter
from codex_agents.adapters.claude import ClaudeAdapter
from codex_agents.adapters.codex_runner import CodexTransport
from codex_agents.adapters.claude_runner import ClaudeTransport

ROOT = ORCHESTRATION_ROOT.parents[4]
PACKAGE = ORCHESTRATION_ROOT / 'codex_agents'
DOCS = ROOT / 'docs/requirements/0885-s1'
DENIED = {'apps', 'plugins', 'remote_plugin', 'multi_agent', 'multi_agent_v2',
          'image_generation', 'goals', 'browser_use', 'browser_use_external',
          'computer_use', 'in_app_browser', 'hooks', 'skill_mcp_dependency_install'}
COLLAB = 'features.multi_agent_v2={enabled=false,disable_native_tools=true}'
AGENTS = {'Agent', 'Task', 'TeamCreate', 'TeamDelete', 'SendMessage'}
NETWORK = {'WebFetch', 'WebSearch', 'ToolSearch'}
# Fixed non-model commands: version/help/status diagnostics and owner login.
NON_MODEL_TAILS = {('--version',), ('exec', '--help'), ('auth', 'status', '--json'),
                   ('login', '--device-auth'), ('auth', 'login')}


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
        if argv[1:] != ['app-server', '--listen', 'stdio://']:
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
    tools = option_values(argv, '--tools')
    denied = set(','.join(option_values(argv, '--disallowed-tools', '--disallowedTools')).split(',')) - {''}
    if len(tools) > 1:
        missing.append('ambiguous tool allowlist')
    allowed = set(tools[0].split(',')) - {''} if len(tools) == 1 else None
    for label, group in (('agent', AGENTS), ('network', NETWORK), ('skill', {'Skill'})):
        reachable = (allowed & group) if allowed is not None else (group - denied)
        if label == 'skill' and '--disable-slash-commands' in argv:
            reachable = set()
        if reachable - denied:
            missing.append(f'{label} tools reachable: ' + ','.join(sorted(reachable - denied)))
    if '--strict-mcp-config' not in argv:
        missing.append('inherited MCP servers not refused')
    sources = option_values(argv, '--setting-sources')
    if len(sources) != 1 or not set(sources[0].split(',')) - {''} <= {'project'}:
        missing.append('user/local settings (plugins) not excluded')
    if '--dangerously-skip-permissions' in argv or 'bypassPermissions' in argv:
        missing.append('permission bypass')
    return missing


def launches(root):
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
        rows.append((provider, 'container', adapter.container_command({'prompt': 'fixture'}), True))
        rows.append((provider, 'container-login', adapter.container_login_command(), False))
    rows.append(('codex', 'runner-resume', CodexTransport({}).argv_for('fixture', 'high',
                 '00000000-0000-4000-8000-000000000001'), True))
    (root / 'control').mkdir(exist_ok=True)
    rows.append(('claude', 'billing-worker', ClaudeAdapter().billing_probe_arguments(bridge, root, '/fake/claude'), True))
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


class ChildLaunchTests(unittest.TestCase):
    __why_not_scenario__ = 'Pure built-argv contracts and mocked process boundaries, with no services or provider calls.'

    def test_existing_launch_contract_preserves_arguments_and_environment(self):
        profile = importlib.import_module('codex_agents.child_launch').child_launch
        environment = {'HOME': '/fixture', 'CODEX_EFFORT': 'high',
                       'CLAUDE_CODE_EXPERIMENTAL_AGENT_TEAMS': '0'}
        for provider, arguments, path in (
                ('claude', ['claude', '-p', '--settings', '/settings'], 'bridge'),
                ('claude', ['claude', '-p', '--', 'probe'], 'billing'),
                ('codex', ['codex', 'app-server', '--listen', 'stdio://'], 'observation')):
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
            env = {'HOME': '/fixture', 'CODEX_EFFORT': 'ultra', 'CLAUDE_CODE_EFFORT_LEVEL': 'ultra'}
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

    @requirements('S1-4', 'S1-1')
    def test_phase_b_contracts_every_path(self):
        with tempfile.TemporaryDirectory() as directory:
            rows = launches(Path(directory))
        self.assertGreaterEqual(len(rows), 19)
        self.assertEqual(len(rows), len({(provider, path) for provider, path, _, _ in rows}))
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
                                ('container', list(CodexAdapter().container_command({'prompt': 'fixture'})))):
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


class StructureTests(unittest.TestCase):
    __why_not_scenario__ = 'AST inventory and negative source controls do not execute package code.'

    def sources(self):
        return {str(p.relative_to(PACKAGE)): p.read_text() for p in PACKAGE.rglob('*.py')}

    @requirements('S1-1', 'S1-2')
    def test_package_launch_inventory(self):
        actual, missing = inventory(self.sources())
        expected = json.loads((Path(__file__).parent/'fixtures/s1-launch-inventory.json').read_text())
        self.assertEqual(expected, actual, 'Review every new process sink/provider builder; no implicit exemption.')
        self.assertEqual([], missing, 'Every provider builder must use child_launch.')

    @requirements('S1-2')
    def test_listed_detectors_are_exempt_only_while_they_cannot_launch(self):
        from tests.s1_launch_structure import DETECTORS
        sources = self.sources()
        base, missing = inventory(sources)
        self.assertEqual(sorted(DETECTORS), base['detectors'])
        self.assertEqual([], missing)
        for key, reason in DETECTORS.items():
            self.assertTrue(reason.strip(), key)
            path, qualified = key.split(':')
            method = qualified.rsplit('.', 1)[-1]
            header = '    def %s(self, ' % method
            self.assertEqual(1, sources[path].count(header), key)
            head, rest = sources[path].split(header, 1)
            line_end = rest.index('\n') + 1  # the first body line of the detector
            for sink in ('subprocess.run(["codex", "exec", "-"])\n', 'subprocess.Popen(words)\n'):
                with self.subTest(detector=key, sink=sink):
                    changed = head + header + rest[:line_end] + '        ' + sink + rest[line_end:]
                    launched, unprofiled = inventory({**sources, path: changed})
                    self.assertNotIn(key, launched['detectors'])
                    self.assertIn(key, launched['builders'])
                    self.assertIn(key, unprofiled)

    @requirements('S1-2')
    def test_new_launch_and_bypass_controls(self):
        sources = self.sources()
        base, _ = inventory(sources)
        for source in ('def drift():\n return subprocess.Popen([binary, "exec", "-"])\n',
                       'def drift():\n return subprocess.run(["codex", "exec", "-"])\n',
                       'from subprocess import Popen as start\ndef drift():\n return start([binary, "exec"])\n',
                       'start = subprocess.Popen\ndef drift():\n return start([binary, "exec"])\n',
                       'payload = ' + repr('import subprocess\nsubprocess.Popen([binary, "exec"])') + '\n',
                       'def drift():\n return ["claude", "--print"]\n'):
            changed, missing = inventory({**sources, 'new_path.py': source})
            self.assertTrue(changed != base or missing)
        path = 'adapters/codex_runner.py'
        changed = sources[path].replace('child_launch(', 'bypassed_profile(')
        self.assertNotEqual(sources[path], changed, 'Negative control needs a real profile call.')
        _, missing = inventory({**sources, path: changed})
        self.assertIn(path + ':CodexTransport.argv_for', missing)
        # A decorative profile call must not excuse passing the old raw argv.
        path = 'adapters/app_server.py'
        changed = sources[path].replace('popen(launch.argv,', 'popen(raw_argv,')
        self.assertNotEqual(sources[path], changed)
        _, missing = inventory({**sources, path: changed})
        self.assertIn(path + ':ReadOnlyAppServerSession.__init__:unprofiled-process-argv', missing)
