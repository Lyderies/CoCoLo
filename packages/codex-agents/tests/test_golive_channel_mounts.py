"""GL-CON-4: pre-create path/socket refusals with fake engines."""
import os
from pathlib import Path
from unittest import mock

import tests.support  # noqa: F401
from test_framework import requirements
from tests.test_container_runtime import RuntimeCase
from codex_agents import container_runtime as cr
from codex_agents.adapters.claude import ClaudeAdapter
from codex_agents.adapters.codex import CodexAdapter


class SecondChannelMountTests(RuntimeCase):
    __why_not_scenario__ = 'Real validation over synthetic files and an injected engine.'

    @requirements('GL-CON-4')
    def test_unmapped_bridge_paths_are_refused(self):
        for adapter in (CodexAdapter(), ClaudeAdapter()):
            for tail in (('--settings', '/owner/settings.json'), ('--mcp-config=/owner/mcp.json',),
                         ('--settings', self.workspace + '/../outside.json'), ('--settings', 'relative.json'),
                         ('-c', 'mcp_servers.owner.url="http://localhost:9000"'),
                         ('--config=mcp_servers.owner.command="cocolo"',),
                         ('-cmcp_servers.owner.command="cocolo"',),
                         ('--mcp-config', '{"mcpServers":{"owner":{"command":"cocolo"}}}')):
                if adapter.provider_id == 'claude' and tail[0] == '-c':
                    tail = ('-c', '--mcp-config', '{"mcpServers":{"owner":{}}}')
                with self.subTest(provider=adapter.provider_id, tail=tail):
                    request = {'bridge_argv': ('/host/client', *tail), 'bridge_stdin': b'task',
                               'workspace': self.workspace}
                    with self.assertRaisesRegex(ValueError, 'contained bridge'):
                        command = adapter.container_command(request)
                        self.launch(self.spec(command=command))
                    self.assertEqual([], self.podman.commands('create'))
        link = Path(self.workspace) / 'escape'
        link.symlink_to(Path(self.root) / 'outside')
        with self.assertRaisesRegex(ValueError, 'contained bridge'):
            ClaudeAdapter().container_command({'bridge_argv': ('claude', '--settings', str(link / 'settings.json')),
                'bridge_stdin': b'task', 'workspace': self.workspace})

    @requirements('GL-CON-4')
    def test_mapped_bridge_paths_and_literal_prompt_are_preserved(self):
        request = {'bridge_argv': ('codex', '-C', self.workspace + '/export', '-o',
                                  self.workspace + '/control/last-message.json',
                                  '-c', 'developer_instructions="read /etc/example as text"'),
                   'bridge_stdin': b'task', 'workspace': self.workspace}
        command = CodexAdapter().container_command(request)
        self.assertIn('/workspace/export', command)
        self.assertIn('/tmp/cocolo-last-message.json', command)
        self.assertIn('developer_instructions="read /etc/example as text"', command)

    @requirements('GL-CON-4')
    def test_socket_and_special_file_mounts_are_refused_before_create(self):
        path = Path(self.workspace) / 'engine.sock'
        path.write_text('placeholder')
        real_scandir = os.scandir
        for mode in (0o140600, 0o010600):
            class Entry:
                name = path.name
                def is_dir(self, **kwargs):
                    return False
                def is_symlink(self):
                    return False
                def stat(self, **kwargs):
                    return os.stat_result((mode, 1, 1, 1, 0, 0, 0, 0, 0, 0))
            class Entries:
                def __enter__(self):
                    return iter([Entry()])
                def __exit__(self, *args):
                    pass
            def scan(folder):
                return Entries() if isinstance(folder, int) and os.fstat(folder).st_ino == Path(self.workspace).stat().st_ino else real_scandir(folder)
            with self.subTest(mode=mode), mock.patch.object(os, 'scandir', side_effect=scan):
                result = self.launch()
            self.assertIsInstance(result, cr.Refusal)
            self.assertIn('socket or special file', result.message)
            self.assertEqual([], self.podman.commands('create'))
            self.assertEqual([], self.recorded)

    @requirements('GL-CON-4')
    def test_workspace_mcp_configuration_is_refused_before_create(self):
        config = Path(self.workspace) / '.mcp.json'
        config.write_text('{"mcpServers":{"owner":{"url":"http://localhost:1234"}}}')
        result = self.launch()
        self.assertIsInstance(result, cr.Refusal)
        self.assertIn('MCP configuration', result.message)
        self.assertEqual([], self.podman.commands('create'))

    @requirements('GL-CON-4')
    def test_direct_provider_owner_channel_options_refuse_before_create(self):
        for provider in ('codex', 'claude'):
            for tail in (('--mcp-config', '/workspace/config.json'),
                         ('--settings', '/run/podman/podman.sock'),
                         ('-c', 'mcp_servers.owner.command="cocolo"'),
                         ('--config=mcp_servers.owner.command="cocolo"',),
                         ('-cmcp_servers.owner.command="cocolo"',)):
                if provider == 'claude' and tail[0] == '-c':
                    tail = ('-c', '--mcp-config', '{"mcpServers":{"owner":{}}}')
                with self.subTest(provider=provider, tail=tail):
                    result = self.launch(self.spec(command=(f'/usr/local/bin/{provider}', *tail)))
                    self.assertIsInstance(result, cr.Refusal)
                    self.assertIn('owner channel', result.message)
                    self.assertEqual([], self.podman.commands('create'))

    @requirements('GL-CON-4')
    def test_real_adapter_commands_pass_owner_channel_check(self):
        for adapter in (CodexAdapter(), ClaudeAdapter()):
            with self.subTest(provider=adapter.provider_id):
                command = adapter.container_command({'prompt': 'read the project'})
                self.assertEqual([], self.runtime._spec_problems(self.spec(command=command)))
                request = {'bridge_argv': command, 'bridge_stdin': b'task', 'workspace': self.workspace}
                try:
                    bridged = adapter.container_command(request)
                except ValueError as exc:
                    self.fail(f'reviewed adapter command refused: {exc}')
                self.assertEqual([], self.runtime._spec_problems(self.spec(command=bridged)))

    @requirements('GL-CON-4')
    def test_option_values_are_never_reinterpreted_as_options(self):
        for adapter in (CodexAdapter(), ClaudeAdapter()):
            for value in ('--settings', '--mcp-config', '-cmcp_servers.owner.command="cocolo"',
                          'mcp_servers.owner.command="cocolo"'):
                with self.subTest(provider=adapter.provider_id, value=value):
                    option = '--model' if adapter.provider_id == 'codex' else '--system-prompt'
                    command = (f'/usr/local/bin/{adapter.provider_id}', option, value)
                    self.assertEqual([], self.runtime._spec_problems(self.spec(command=command)))
                    try:
                        mapped = adapter.container_command({'bridge_argv': command, 'bridge_stdin': b'task',
                                                            'workspace': self.workspace})
                    except ValueError as exc:
                        self.fail(f'literal option value refused: {exc}')
                    self.assertEqual(command, mapped[4:])

    @requirements('GL-CON-4')
    def test_settings_and_config_paths_refuse_outside_workspace_or_traversal(self):
        for option in ('--settings', '--config', '-c'):
            for path in ('/owner/settings.json', '/workspace/../settings.json',
                         '/workspace/export/../settings.json', 'relative.json', '/workspace-other/settings.json'):
                for tail in ((option, path), (option + '=' + path,) if option != '-c' else ('-c' + path,)):
                    with self.subTest(tail=tail):
                        result = self.launch(self.spec(command=('/usr/local/bin/codex', *tail)))
                        self.assertIsInstance(result, cr.Refusal)
                        self.assertIn('owner channel', result.message)
                        self.assertEqual([], self.podman.commands('create'))
        for option in ('--settings', '--config', '-c', '--mcp-config'):
            with self.subTest(missing=option):
                result = self.launch(self.spec(command=('/usr/local/bin/codex', option)))
                self.assertIsInstance(result, cr.Refusal)
                self.assertEqual([], self.podman.commands('create'))

    @requirements('GL-CON-4')
    def test_nonempty_mcp_declarations_refuse_all_option_spellings(self):
        for value in ('mcp_servers={owner={command="cocolo"}}',
                      'mcp_servers.owner.command="cocolo"', '"mcp_servers".owner.url="http://localhost"'):
            for tail in (('-c', value), ('--config', value), ('--config=' + value,), ('-c' + value,)):
                with self.subTest(tail=tail):
                    result = self.launch(self.spec(command=('/usr/local/bin/codex', *tail)))
                    self.assertIsInstance(result, cr.Refusal)
                    self.assertEqual([], self.podman.commands('create'))
        for value in ('{"mcpServers":{"owner":{"command":"cocolo"}}}', '/workspace/mcp.json',
                      '{"mcpServers":{},"extra":true}', '{broken'):
            for tail in (('--mcp-config', value), ('--mcp-config=' + value,)):
                with self.subTest(tail=tail):
                    result = self.launch(self.spec(command=('/usr/local/bin/claude', *tail)))
                    self.assertIsInstance(result, cr.Refusal)
                    self.assertEqual([], self.podman.commands('create'))

    @requirements('GL-CON-4')
    def test_empty_mcp_and_mapped_config_values_pass(self):
        for adapter in (CodexAdapter(), ClaudeAdapter()):
            for tail in (('-c', 'mcp_servers={}'), ('--config=mcp_servers = { }',),
                         ('-cmcp_servers={}',), ('--mcp-config', '{"mcpServers":{}}'),
                         ('--mcp-config={"mcpServers":{}}',)):
                with self.subTest(provider=adapter.provider_id, tail=tail):
                    command = (f'/usr/local/bin/{adapter.provider_id}', *tail)
                    accepted = adapter.provider_id == 'claude' and tail[0].startswith('--mcp-config')
                    literal = adapter.provider_id == 'claude' and tail[0] == '-c'
                    request = {'bridge_argv': command, 'bridge_stdin': b'task', 'workspace': self.workspace}
                    if not (accepted or literal):
                        self.assertTrue(self.runtime._spec_problems(self.spec(command=command)))
                        with self.assertRaisesRegex(ValueError, 'contained bridge'):
                            adapter.container_command(request)
                        continue
                    self.assertEqual([], self.runtime._spec_problems(self.spec(command=command)))
                    mapped = adapter.container_command(request)
                    expected = command if literal else (command[0], '--mcp-config', '{"mcpServers":{}}')
                    self.assertEqual(expected, mapped[4:])
            for option in ('--settings', '--config', '-c'):
                with self.subTest(provider=adapter.provider_id, option=option):
                    request = {'bridge_argv': ('client', option, self.workspace + '/control/settings.json'),
                               'bridge_stdin': b'task', 'workspace': self.workspace}
                    if adapter.provider_id == 'claude' and option in {'--settings', '-c'}:
                        mapped = adapter.container_command(request)
                        expected = ('/workspace/control/settings.json' if option == '--settings'
                                    else self.workspace + '/control/settings.json')
                        self.assertEqual(expected, mapped[-1])
                        self.assertEqual([], self.runtime._spec_problems(self.spec(command=mapped)))
                    else:
                        with self.assertRaisesRegex(ValueError, 'contained bridge'):
                            adapter.container_command(request)
