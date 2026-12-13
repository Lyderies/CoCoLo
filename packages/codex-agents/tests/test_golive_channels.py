"""GL-CON-4: descriptor, environment and owner-field channel exclusion."""
import ast
import os
import types
from pathlib import Path
from unittest import mock

import tests.support  # noqa: F401
from test_framework import requirements
from tests.test_container_runtime import RuntimeCase, option_values
from codex_agents import container_runtime as cr, login_store
from codex_agents.adapters.claude import ClaudeAdapter
from codex_agents.adapters.codex import CodexAdapter
from codex_agents.child_launch import CodexPersonalInstructionsRefused


class CommandCase(RuntimeCase):
    def setUp(self):
        super().setUp()
        self.codex_login = Path(self.root) / 'codex-login'
        self.codex_login.mkdir(mode=0o700)

    def command_for(self, adapter, request):
        if adapter.provider_id != 'codex':
            return adapter.container_command(request)
        import hashlib
        case = hashlib.sha256(repr(request).replace(self.root, '<root>').encode()).hexdigest()[:20]
        prefix = f'COMMAND_CASE {self._testMethodName} {case}'
        try:
            value = adapter.container_command(request, container_home=self.codex_login)
        except CodexPersonalInstructionsRefused as exc:
            print(prefix, 'missing' if 'unnamed container login home' in exc.message else 'other', flush=True)
            raise
        except ValueError as exc:
            print(prefix, 'bridge' if 'contained bridge' in str(exc) else 'unexpected', flush=True)
            raise
        print(prefix, 'mapped', flush=True)
        return value


class SecondChannelTests(CommandCase):
    __why_not_scenario__ = 'Real validation and guard spawn evaluated with injected factories only.'

    @requirements('GL-CON-4')
    def test_codex_command_requires_a_named_clean_login_home(self):
        adapter = CodexAdapter()
        request = {'bridge_argv': ('/usr/local/bin/codex', 'exec', '--json', '-'),
                   'bridge_stdin': b'task', 'workspace': self.workspace}
        with self.assertRaises(CodexPersonalInstructionsRefused) as missing:
            adapter.container_command(request)
        self.assertIn('unnamed container login home', missing.exception.message)
        home = Path(self.root) / 'command-login'
        home.mkdir(mode=0o700)
        mapped = adapter.container_command(request, container_home=home)
        self.assertEqual([], self.runtime._spec_problems(self.spec(command=mapped)))
        marker = home / 'AGENTS.md'
        marker.write_text('Synthetic refusal control')
        with self.assertRaises(CodexPersonalInstructionsRefused) as blocked:
            adapter.container_command(request, container_home=home)
        self.assertIn(str(marker), blocked.exception.message)
        self.assertEqual([], self.podman.commands('create'))

    @requirements('GL-CON-4')
    def test_no_descriptor_beyond_stdio_is_inherited(self):
        tree = ast.parse(cr._GUARD)
        call = next(node for node in ast.walk(tree) if isinstance(node, ast.Call)
                    and isinstance(node.func, ast.Attribute) and node.func.attr == 'Popen')
        captured = {}
        def spawn(*args, **kwargs):
            captured.update(kwargs)
        eval(compile(ast.Expression(call), '<guard-spawn>', 'eval'),
             {'subprocess': types.SimpleNamespace(Popen=spawn), 'sys': types.SimpleNamespace(argv=['g', '3', '4', 'podman'])})
        self.assertIs(captured.get('close_fds'), True, 'engine spawn must explicitly close every non-stdio fd')
        self.assertEqual((), captured.get('pass_fds', ()))
        args = self.runtime.create_arguments(self.spec(), self.runtime.identity('test'))
        self.assertFalse(any(arg.startswith('--preserve-fd') for arg in args))

    @requirements('GL-CON-4')
    def test_cocolo_credential_and_endpoint_variables_absent_in_container_env(self):
        names = ('COCOLO_API_TOKEN', 'COCOLO_ENDPOINT', 'COCOLO_ACCOUNT_SOCKET', 'DOCKER_HOST',
                 'CONTAINER_HOST', 'CONTAINER_CONNECTION', 'SSH_AUTH_SOCK', 'MCP_CONFIG')
        with mock.patch.dict(os.environ, {name: 'owner-canary' for name in names}):
            args = self.runtime.create_arguments(self.spec(), self.runtime.identity('test'))
            self.assertFalse(any('owner-canary' in value for value in option_values(args, '--env')))
            for name in names:
                with self.subTest(extra=name), self.assertRaises(ValueError):
                    login_store.child_environment('codex', {name: 'owner-canary'})
        for name in names:
            with self.subTest(image=name):
                self.fake_recipe['environment'] = {'PATH': '/usr/bin:/bin', name: 'owner-canary'}
                result = self.launch()
                self.assertIsInstance(result, cr.Refusal)
                self.assertIn('owner channel', result.message)
                self.assertNotIn('owner-canary', result.message)
                self.assertEqual([], self.podman.commands('create'))

    @requirements('GL-CON-4')
    def test_forged_owner_fields_are_refused_before_create(self):
        for adapter in (CodexAdapter(), ClaudeAdapter()):
            for name in ('owner', 'owner_action', 'approved', 'credentials', 'endpoint', 'pass_fds', 'mcp_servers'):
                request = {'bridge_argv': ('client', '-'), 'bridge_stdin': b'task',
                           'workspace': self.workspace, name: 'forged'}
                with self.subTest(provider=adapter.provider_id, field=name):
                    with self.assertRaisesRegex(ValueError, 'contained bridge'):
                        command = self.command_for(adapter, request)
                        self.launch(self.spec(command=command))
                    self.assertEqual([], self.podman.commands('create'))

    @requirements('GL-CON-4')
    def test_descriptor_override_refuses_before_container_admission(self):
        from codex_agents.owned_execution import OwnedExecutionRegistry, ExecutionCustodyError
        for options in ({'pass_fds': (17,)}, {'close_fds': False}):
            supervisor = types.SimpleNamespace(container_launch=object(),
                enter=mock.Mock(side_effect=AssertionError('descriptor request reached admission')))
            with self.subTest(options=options), self.assertRaises(ExecutionCustodyError):
                OwnedExecutionRegistry.spawn(supervisor, object(), ['client'], start_new_session=True, **options)
            supervisor.enter.assert_not_called()

    @requirements('GL-CON-4')
    def test_channel_mount_module_has_distinct_registered_name(self):
        import json
        from pathlib import Path
        root = Path(__file__).resolve().parents[3]
        module = 'codex:tests.test_golive_channel_mounts'
        self.assertTrue((root / 'packages/codex-agents/tests/test_golive_channel_mounts.py').is_file())
        for filename in ('test-layers.json', 'test-stages.json', 'test-timings.json'):
            with self.subTest(registry=filename):
                self.assertIn(module, json.loads((root / 'scripts' / filename).read_text()))
        checks = json.loads((root / 'scripts/test-requirements.json').read_text())['GL-CON-4']['checks']
        self.assertTrue(any(check.startswith(module + '.') for check in checks))
        self.assertFalse(any(check.startswith('codex:tests.test_golive_mounts.') for check in checks))
