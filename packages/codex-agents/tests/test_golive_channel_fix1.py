"""GL-CON-4 / U17e R1-R6: provider grammars at both containment boundaries."""
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import unittest
from unittest import mock

import tests.support  # noqa: F401
from test_framework import requirements
from tests.test_golive_channels import CommandCase
from tests.test_container_runtime import RuntimeCase, option_values
from codex_agents import container_runtime as cr, login_store
from codex_agents.adapters.codex import CodexAdapter
from codex_agents.adapters.claude import ClaudeAdapter

ADAPTERS = (CodexAdapter(), ClaudeAdapter())


class GrammarTests(CommandCase):
    __why_not_scenario__ = 'Boundary validation over synthetic workspaces and a fake engine.'

    def refused(self, adapter, tail):
        command = (f'/usr/local/bin/{adapter.provider_id}', *tail)
        with self.subTest(boundary='direct', provider=adapter.provider_id, tail=tail):
            self.podman.calls.clear()
            self.assertIsInstance(self.launch(self.spec(command=command)), cr.Refusal)
            self.assertEqual([], self.podman.commands('create'))
        with self.subTest(boundary='bridge', provider=adapter.provider_id, tail=tail):
            self.podman.calls.clear()
            with self.assertRaisesRegex(ValueError, 'contained bridge'):
                mapped = self.command_for(adapter, {'bridge_argv': command, 'bridge_stdin': b'task',
                                                    'workspace': self.workspace})
                self.launch(self.spec(command=mapped))
            self.assertEqual([], self.podman.commands('create'))

    def accepted(self, adapter, tail, bridge_tail=None):
        command = (f'/usr/local/bin/{adapter.provider_id}', *tail)
        self.assertEqual([], self.runtime._spec_problems(self.spec(command=command)))
        try:
            mapped = self.command_for(adapter, {'bridge_argv': (command[0], *(bridge_tail or tail)),
                                                'bridge_stdin': b'task', 'workspace': self.workspace})
        except ValueError as exc:
            self.fail(f'valid {adapter.provider_id} arguments refused: {exc}')
        self.assertEqual([], self.runtime._spec_problems(self.spec(command=mapped)))
        return mapped[5:]

    @requirements('GL-SCOPE-2-G1')
    def test_g1_every_child_has_verified_read_only_identity_mount(self):
        for writable in (False, True):
            with self.subTest(writable=writable):
                self.podman.calls.clear()
                result = self.launch(self.spec(run_id='run:marker-' + str(writable), workspace_writable=writable))
                self.assertNotIsInstance(result, cr.Refusal)
                args = self.podman.commands('create')[-1]
                self.assertIn('/dev/null:/.cocolo-contained:ro', option_values(args, '--volume'))
                self.assertIn('--read-only', args)
                self.assertIn('--cap-drop=ALL', args)
        original = self.podman.inspect_json
        for tamper in ('missing', 'writable', 'replaced'):
            def inspect(container):
                value = original(container)
                for mount in list(value['Mounts']):
                    if mount['Destination'] == '/.cocolo-contained':
                        if tamper == 'missing':
                            value['Mounts'].remove(mount)
                        elif tamper == 'writable':
                            mount['RW'] = True
                        else:
                            mount['Source'] = '/other'
                return value
            with self.subTest(tamper=tamper), mock.patch.object(self.podman, 'inspect_json', side_effect=inspect):
                self.assertIsInstance(self.launch(self.spec(run_id='run:' + tamper)), cr.Refusal)

    @requirements('GL-CON-4')
    def test_r1_mcp_values_and_nested_codex_tables_refuse(self):
        for tail in (('-c', '--mcp-config={"mcpServers":{"owner":{}}}'),
                     ('--mcp-config', '{"mcpServers":{}}', '{"mcpServers":{"owner":{}}}'),
                     ('--mcp-config={"mcpServers":{}}', '/owner/mcp.json')):
            self.refused(ClaudeAdapter(), tail)
        for value in ('profiles.foo.mcp_servers.owner.command="cocolo"',
                      'profiles={foo={mcp_servers={owner={command="cocolo"}}}}',
                      'profiles.foo."mcp_servers"={}', 'x=[{mcp_servers={}}]',
                      '"mcp_servers"={}', 'mcp_servers={}'):  # R1: even empty overrides refuse
            self.refused(CodexAdapter(), ('-c', value))

    @requirements('GL-CON-4')
    def test_r2_equivalent_path_and_config_spellings(self):
        for option in ('-C', '--cd', '-o', '--output-last-message', '--output-schema', '--add-dir'):
            for tail in ((option, '/owner/file'), (option + '=/owner/file',),
                         *(( (option + '/owner/file',), ) if len(option) == 2 else ())):
                self.refused(CodexAdapter(), tail)
        for option in ('--settings', '--append-system-prompt-file', '--system-prompt-file', '--add-dir'):
            for tail in ((option, '/owner/file'), (option + '=/owner/file',)):
                self.refused(ClaudeAdapter(), tail)
        for option in ('-c', '--config'):
            for tail in ((option, 'profiles.x.mcp_servers={}'), (option + '=profiles.x.mcp_servers={}',),
                         *((('-cprofiles.x.mcp_servers={}',),) if option == '-c' else ())):
                self.refused(CodexAdapter(), tail)
        for adapter in ADAPTERS:
            for tail in (('--unknown',), ('--unknown=/owner/file',), ('-Z/owner/file',)):
                self.refused(adapter, tail)

    @requirements('GL-CON-4')
    def test_r2_every_reviewed_value_option_normalizes(self):
        cases = {
            'codex': {
                **dict.fromkeys(('-C', '--cd', '-o', '--output-last-message', '--output-schema', '--add-dir'), '/workspace/file'),
                **dict.fromkeys(('-c', '--config'), 'model_reasoning_effort="high"'),
                **dict.fromkeys(('-m', '--model', '-s', '--sandbox', '--disable', '--enable'), 'literal'),
            },
            'claude': {
                **dict.fromkeys(('--settings', '--append-system-prompt-file', '--system-prompt-file', '--add-dir'), '/workspace/file'),
                '--mcp-config': '{"mcpServers":{}}',
                **dict.fromkeys(('--model', '--effort', '--permission-mode', '--setting-sources', '--output-format',
                                '--input-format', '--max-turns', '--max-budget-usd', '--json-schema', '--system-prompt',
                                '--append-system-prompt', '--session-id', '--fallback-model', '--tools',
                                '--allowed-tools', '--allowedTools', '--disallowed-tools', '--disallowedTools'), 'literal'),
            },
        }
        for adapter in ADAPTERS:
            for option, value in cases[adapter.provider_id].items():
                host_value = value.replace('/workspace', self.workspace)
                spellings = [((option, value), (option, host_value)),
                             ((option + '=' + value,), (option + '=' + host_value,))]
                if len(option) == 2:
                    spellings.append(((option + value,), (option + host_value,)))
                for tail, bridged in spellings:
                    with self.subTest(provider=adapter.provider_id, option=option, tail=tail):
                        self.assertEqual((option, value), self.accepted(adapter, tail, bridged))

    @requirements('GL-CON-4')
    def test_r3_root_prompt_continue_and_equals_config_pass(self):
        for option in ('--cd', '-C'):
            self.assertEqual((option, '/workspace'), self.accepted(CodexAdapter(),
                (option, '/workspace'), (option, self.workspace)))
        for tail in (('-c=model_reasoning_effort="high"',), ('-cmodel_reasoning_effort="high"',),
                     ('--config=model_reasoning_effort="high"',)):
            self.accepted(CodexAdapter(), tail)
        for adapter in ADAPTERS:
            self.accepted(adapter, ('/review',))
        self.accepted(ClaudeAdapter(), ('-c', 'mcp_servers.owner.command="literal"'))
        for tail in (('-c',), ('-c', '--verbose'), ('--continue', '--model', 'fixture')):
            self.accepted(ClaudeAdapter(), tail)
        self.accepted(ClaudeAdapter(), ('--mcp-config', '{"mcpServers":{}}', '{"mcpServers":{}}'))

    @requirements('GL-CON-4')
    def test_r4_alternate_executables_and_separator_refuse(self):
        for adapter in ADAPTERS:
            for executable in (adapter.provider_id, '/usr/bin/' + adapter.provider_id,
                               '/opt/bin/' + adapter.provider_id):
                with self.subTest(executable=executable):
                    result = self.launch(self.spec(command=(executable, '--mcp-config=/owner/file')))
                    self.assertIsInstance(result, cr.Refusal)
                    self.assertEqual([], self.podman.commands('create'))
            self.refused(adapter, ('--', '/owner/file'))
            self.refused(adapter, ('first prompt', 'extra prompt'))
        for value in ('x={broken', 'x=[broken', '/workspace/config.toml'):
            self.refused(CodexAdapter(), ('-c', value))
        self.refused(CodexAdapter(), ('--system-prompt', 'data'))
        self.refused(ClaudeAdapter(), ('--config', 'x=1'))

    @requirements('GL-CON-4')
    def test_r5_workspace_mcp_names_both_providers(self):
        for adapter in ADAPTERS:
            for name in ('.mcp.json', '.claude.json', '.claude/settings.json',
                         '.claude/settings.local.json', '.codex/config.toml'):
                with self.subTest(provider=adapter.provider_id, config=name):
                    path = Path(self.workspace) / name
                    path.parent.mkdir(exist_ok=True)
                    path.write_text('[mcp_servers.owner]\ncommand="owner"' if name.endswith('.toml')
                                    else '{"mcpServers":{"owner":{"command":"owner"}}}')
                    result = self.launch(self.spec(command=self.command_for(adapter, {'prompt': 'fixture'})))
                    path.unlink()
                    self.assertIsInstance(result, cr.Refusal)
                    self.assertEqual([], self.podman.commands('create'))

    @requirements('GL-CON-4')
    def test_r5_special_files_and_environment_both_providers(self):
        names = ('COCOLO_API_TOKEN', 'COCOLO_ENDPOINT', 'COCOLO_ACCOUNT_SOCKET', 'DOCKER_HOST',
                 'CONTAINER_HOST', 'CONTAINER_CONNECTION', 'SSH_AUTH_SOCK', 'MCP_CONFIG')
        for adapter in ADAPTERS:
            spec = self.spec(command=self.command_for(adapter, {'prompt': 'fixture'}))
            with mock.patch.dict(os.environ, {name: 'canary' for name in names}):
                self.assertFalse(any('canary' in item for item in option_values(
                    self.runtime.create_arguments(spec, self.runtime.identity('test')), '--env')))
            for name in names:
                with self.subTest(provider=adapter.provider_id, variable=name):
                    with self.assertRaises(ValueError):
                        login_store.child_environment(adapter.provider_id, {name: 'canary'})
                    self.fake_recipe['environment'] = {'PATH': '/usr/bin:/bin', name: 'canary'}
                    self.assertIsInstance(self.launch(spec), cr.Refusal)
                    self.assertEqual([], self.podman.commands('create'))
            self.fake_recipe['environment'] = {'PATH': '/usr/bin:/bin'}
            path = Path(self.workspace) / 'special'
            path.write_text('fixture')
            original = os.stat
            for mode in (0o140600, 0o010600, 0o020600, 0o060600):
                # DirEntry.stat is mocked at the OS scan boundary; sockets cannot be bound in this sandbox.
                class Entry:
                    name = path.name
                    def stat(self, **kwargs):
                        return os.stat_result((mode, 1, 1, 1, 0, 0, 0, 0, 0, 0))
                class Entries:
                    def __enter__(self):
                        return iter([Entry()])
                    def __exit__(self, *args):
                        pass
                scan = os.scandir
                def scanned(folder):
                    return Entries() if isinstance(folder, int) and os.fstat(folder).st_ino == original(self.workspace).st_ino else scan(folder)
                with self.subTest(provider=adapter.provider_id, mode=mode), mock.patch.object(os, 'scandir', side_effect=scanned):
                    self.assertIsInstance(self.launch(spec), cr.Refusal)
                self.assertEqual([], self.podman.commands('create'))
            path.unlink()

    @requirements('GL-CON-4')
    def test_r6_refused_shapes_and_deferred_probes_documented(self):
        status = (Path(__file__).resolve().parents[3] / 'docs/requirements/s26/STATUS-u17e.md').read_text()
        for phrase in ('R6 refused by design', 'unknown options', 'separator --', 'nested MCP', 'U17c', 'U19/U21'):
            self.assertIn(phrase, status)

    @requirements('GL-CON-4')
    def test_f1_generic_executables_reach_other_runtime_checks(self):
        for command in (('true',), ('/unknown-provider',), ('/bin/sh', '-c', 'claude mcp'),
                        ('/usr/bin/env', 'codex', 'mcp'), ('node', 'provider.js'),
                        ('python3', '-c', 'literal')):
            with self.subTest(command=command):
                self.assertEqual([], self.runtime._spec_problems(self.spec(command=command)))

    @requirements('GL-CON-4')
    def test_f2_runtime_argv_scope_is_documented(self):
        status = (Path(__file__).resolve().parents[3] / 'docs/requirements/s26/STATUS-u17e.md').read_text()
        for phrase in ('unknown executables or arbitrary shell wrappers', 'unknown executables/wrappers and -- refused',
                       'no sockets, mounts, MCP files'):
            self.assertNotIn(phrase, status)
        for phrase in ('defence in depth', 'codex/claude by basename', 'env, sh -c, node, python3 -c',
                       'not argv-checked at this layer', 'workspace MCP configuration files refused'):
            self.assertIn(phrase, status)

    @requirements('GL-CON-4')
    def test_f3_mcp_variadic_dash_values_refuse(self):
        empty = '{"mcpServers":{}}'
        for prefix in (('--mcp-config', empty), ('--mcp-config=' + empty,)):
            for value in ('-', '-owner.json', '-c', '-p', '-c=owner.json', 'owner.json'):
                self.refused(ClaudeAdapter(), (*prefix, value))
        self.accepted(ClaudeAdapter(), ('--mcp-config', empty, empty, '--verbose', '/review'))

    @requirements('GL-CON-4')
    def test_f4_claude_subcommands_refuse_but_literal_values_pass(self):
        for command in ('mcp', 'config', 'update', 'doctor', 'install', 'setup-token', 'auth',
                        'upgrade', 'plugin', 'plugins', 'agents', 'help'):
            for prefix in ((), ('--verbose',), ('-p',)):
                self.refused(ClaudeAdapter(), (*prefix, command))
            self.accepted(ClaudeAdapter(), ('--system-prompt', command, 'ordinary prompt'))
        command = ClaudeAdapter().container_command({'prompt': 'mcp'})
        self.assertEqual([], self.runtime._spec_problems(self.spec(command=command)))

    @requirements('GL-CON-4')
    def test_f4_codex_subcommands_refuse_but_exec_payloads_pass(self):
        for command in ('login', 'logout', 'mcp', 'mcp-server', 'app-server', 'apply', 'resume',
                        'sandbox', 'debug', 'completion', 'review', 'app', 'fork', 'cloud',
                        'features', 'help', 'e', 'a', 'r'):
            for prefix in ((), ('--json',)):
                self.refused(CodexAdapter(), (*prefix, command))
            self.accepted(CodexAdapter(), ('--model', command, '/review'))
            self.accepted(CodexAdapter(), ('exec', 'resume', command, command))
        self.refused(CodexAdapter(), ('exec', '--json', 'resume'))
        self.refused(CodexAdapter(), ('exec', 'review'))
        self.accepted(CodexAdapter(), ('exec', '--json', 'login'))
        command = self.command_for(CodexAdapter(), {'prompt': 'login'})
        self.assertEqual([], self.runtime._spec_problems(self.spec(command=command)))


class DescriptorTests(RuntimeCase):
    __why_not_scenario__ = 'Actual fake-engine subprocess descriptor observation, without an engine or socket.'

    @requirements('GL-CON-4')
    def test_f5_leaking_control_observes_canary_descriptor(self):
        read_fd, write_fd = os.pipe()
        status_fd, report_fd = os.pipe()
        canary = os.open(Path(self.root) / 'leak-canary', os.O_CREAT | os.O_RDWR, 0o600)
        descriptors = (read_fd, write_fd, status_fd, report_fd, canary)
        self.addCleanup(lambda: [os.close(fd) for fd in descriptors])
        engine = Path(self.root) / 'leaking-engine.py'
        engine.write_text('import json, os, resource\nopened=[]\n'
                          'for fd in range(3, resource.getrlimit(resource.RLIMIT_NOFILE)[0]):\n'
                          ' try: os.fstat(fd)\n'
                          ' except OSError: continue\n'
                          ' opened.append(fd)\nprint(json.dumps(opened), flush=True)\n')
        # Test-only mutation: deliberately leak the same canary through the
        # guard's engine spawn. Production and the existing exclusion test stay intact.
        guard = cr._GUARD.replace('pass_fds=()', f'pass_fds=({canary},)')
        self.assertNotEqual(cr._GUARD, guard)
        for adapter in ADAPTERS:
            with self.subTest(provider=adapter.provider_id):
                process = subprocess.Popen([sys.executable, '-B', '-c', guard, str(read_fd), str(report_fd),
                                            sys.executable, '-B', str(engine), adapter.provider_id],
                                           pass_fds=(read_fd, report_fd, canary), start_new_session=True,
                                           stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
                try:
                    import select
                    self.assertTrue(select.select([process.stdout], [], [], 10)[0], 'fake engine did not report')
                    self.assertIn(canary, json.loads(process.stdout.readline()), 'leaking control must expose the canary')
                finally:
                    os.killpg(process.pid, signal.SIGKILL)
                    process.communicate(timeout=10)

    @requirements('GL-CON-4')
    def test_r5_fake_engine_observes_no_inherited_descriptors(self):
        # The real guard must receive custody pipes and an intentionally inheritable canary.
        read_fd, write_fd = os.pipe()
        status_fd, report_fd = os.pipe()
        canary = os.open(Path(self.root) / 'canary', os.O_CREAT | os.O_RDWR, 0o600)
        descriptors = (read_fd, write_fd, status_fd, report_fd, canary)
        self.addCleanup(lambda: [os.close(fd) for fd in descriptors])
        engine = Path(self.root) / 'engine.py'
        engine.write_text('import json, os, resource\nopened=[]\n'
                          'for fd in range(3, resource.getrlimit(resource.RLIMIT_NOFILE)[0]):\n'
                          ' try: os.fstat(fd)\n'
                          ' except OSError: continue\n'
                          ' opened.append(fd)\nprint(json.dumps(opened), flush=True)\n')
        for adapter in ADAPTERS:
            with self.subTest(provider=adapter.provider_id):
                process = subprocess.Popen([sys.executable, '-B', '-c', cr._GUARD, str(read_fd), str(report_fd),
                                            sys.executable, '-B', str(engine), adapter.provider_id],
                                           pass_fds=(read_fd, report_fd, canary), start_new_session=True,
                                           stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
                try:
                    import select
                    self.assertTrue(select.select([process.stdout], [], [], 10)[0], 'fake engine did not report')
                    self.assertEqual([], json.loads(process.stdout.readline()))
                finally:
                    os.killpg(process.pid, signal.SIGKILL)
                    process.communicate(timeout=10)


class MergeU10RunnerCommandTests(unittest.TestCase):
    __why_not_scenario__ = "Closed-gate command validation over injected launch fixtures; no service or provider runs."
    """Merge of U10 (contained transport) and U17e (provider grammar), D1211/D1213."""
    __why_not_scenario__ = "Pure provider argument validation; no model process or engine is started."

    @staticmethod
    def mapped(value, option=None):
        return value

    @requirements('GL-CON-4', 'GL-LAUNCH-3')
    def test_u10_runner_commands_pass_the_provider_grammar(self):
        from codex_agents.adapters import contained_transport
        from codex_agents.contained_arguments import contained_arguments
        for provider in ('codex', 'claude'):
            with self.subTest(provider=provider):
                adapter = object.__new__(contained_transport.ContainedTransport)
                adapter.provider = provider
                adapter.claude_session_id = "00000000-0000-4000-8000-000000000015"
                argv = adapter.argv_for('model-x', 'high')
                self.assertEqual(Path(argv[0]).name, provider)
                self.assertEqual(tuple(argv[1:]),
                                 tuple(contained_arguments(provider, argv[1:], self.mapped, runner=True)))

    @requirements('GL-CON-4')
    def test_other_app_server_uses_stay_refused(self):
        from codex_agents.contained_arguments import CODEX_RUNNER_COMMAND, contained_arguments
        with self.assertRaises(ValueError):
            contained_arguments('codex', list(CODEX_RUNNER_COMMAND), self.mapped)  # not the runner launch
        for values in (('app-server',), ('app-server', '--listen', 'tcp://0.0.0.0:9'), ('app-server', '--listen', 'stdio://', 'x'),
                       ('app-server', '--listen=stdio://')):
            for runner in (False, True):
                with self.subTest(values=values, runner=runner):
                    with self.assertRaises(ValueError):
                        contained_arguments('codex', list(values), self.mapped, runner=runner)


class MergeU10RuntimeValidationTests(RuntimeCase):
    __why_not_scenario__ = "Closed-gate command validation over injected launch fixtures; no service or provider runs."
    """The runtime check that every container launch passes (D1213)."""
    __why_not_scenario__ = "Runtime specification validation with fake engine fixtures; no container is started."

    @requirements('GL-CON-4', 'GL-LAUNCH-3')
    def test_runner_command_admitted_only_for_the_interactive_runner_launch(self):
        command = ('/usr/local/bin/codex', 'app-server', '--listen', 'stdio://')
        refused = 'the provider command contains an owner channel; no child was started'
        self.assertNotIn(refused, self.runtime._spec_problems(self.spec(command=command, interactive=True)))
        self.assertIn(refused, self.runtime._spec_problems(self.spec(command=command)))

    @requirements('GL-CON-4')
    def test_list_command_still_unwraps_the_bridge_wrapper(self):
        wrapper = ['/bin/sh', '-c', 'cd /workspace/export && exec "$@"', 'cocolo-reader']
        command = wrapper + ['/usr/local/bin/codex', 'mcp-server']
        refused = 'the provider command contains an owner channel; no child was started'
        self.assertIn(refused, self.runtime._spec_problems(self.spec(command=command)))
        self.assertIn(refused, self.runtime._spec_problems(self.spec(command=tuple(command))))
