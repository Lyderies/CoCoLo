"""GL-CON-4: provider-specific, fail-closed option grammars for contained launches.

The reviewed subset follows adapters/{codex,claude}.py and child_launch.py.
Unreviewed CLI extensions require an explicit grammar update, never passthrough.
"""
import tomllib

from .child_launch import CLAUDE_PLUGINS_OFF_SETTINGS

# name -> (arity, kind). '*' consumes one or more values, up to the next option.
CODEX_OPTIONS = {
    **dict.fromkeys(('--json', '--ephemeral', '--ignore-user-config', '--ignore-rules',
                     '--skip-git-repo-check', '--last', '--help', '--version'), (0, 'flag')),
    **dict.fromkeys(('-C', '--cd', '-o', '--output-last-message', '--output-schema', '--add-dir'), (1, 'path')),
    **dict.fromkeys(('-c', '--config'), (1, 'config')),
    **dict.fromkeys(('-m', '--model', '-s', '--sandbox', '--disable', '--enable'), (1, 'literal')),
}
CLAUDE_OPTIONS = {
    **dict.fromkeys(('-c', '--continue', '-p', '--print', '--verbose', '--strict-mcp-config',
                     '--disable-slash-commands', '--no-session-persistence', '--include-partial-messages',
                     '--help', '--version'), (0, 'flag')),
    **dict.fromkeys(('--settings', '--append-system-prompt-file', '--system-prompt-file'), (1, 'path')),
    '--add-dir': ('*', 'path'),
    '--mcp-config': ('*', 'mcp'),
    **dict.fromkeys(('--model', '--effort', '--permission-mode', '--setting-sources', '--output-format',
                     '--input-format', '--max-turns', '--max-budget-usd', '--json-schema', '--system-prompt',
                     '--append-system-prompt', '--session-id', '--fallback-model'), (1, 'literal')),
    **dict.fromkeys(('--tools', '--allowed-tools', '--allowedTools', '--disallowed-tools', '--disallowedTools'),
                    ('*', 'literal')),
}

# The workload adapters use Codex exec[/resume] and Claude's print flow.
# Other command selectors must not be mistaken for prompt data at that level.
CODEX_RUNNER_COMMAND = ('app-server', '--listen', 'stdio://')

ROOT_SUBCOMMANDS = {
    'codex': frozenset(('exec', 'e', 'review', 'login', 'logout', 'mcp', 'mcp-server',
                        'app', 'app-server', 'apply', 'a', 'resume', 'r', 'sandbox',
                        'debug', 'completion', 'fork', 'cloud', 'features', 'help')),
    'claude': frozenset(('mcp', 'config', 'update', 'doctor', 'install', 'setup-token',
                         'auth', 'upgrade', 'plugin', 'plugins', 'agents', 'help')),
}


def _has_mcp(value):
    if isinstance(value, dict):
        return 'mcp_servers' in value or any(_has_mcp(child) for child in value.values())
    return isinstance(value, list) and any(_has_mcp(child) for child in value)


def _config(value):
    key, assignment, _ = value.partition('=')
    if not assignment:
        raise ValueError('contained provider config must be a TOML assignment')
    try:
        keys = tomllib.loads(key + ' = {}')
    except (tomllib.TOMLDecodeError, RecursionError):
        raise ValueError('contained provider config key is invalid') from None
    try:
        parsed = tomllib.loads(value)
    except tomllib.TOMLDecodeError:
        # Codex accepts bare scalar strings; malformed structured values are not
        # allowed to hide keys behind the provider's string fallback.
        if value.partition('=')[2].lstrip().startswith(('{', '[')):
            raise ValueError('contained provider structured config is invalid') from None
        parsed = None
    except RecursionError:
        raise ValueError('contained provider config is too deeply nested') from None
    try:
        if _has_mcp(keys) or _has_mcp(parsed):
            raise ValueError('contained provider MCP configuration is refused')
    except RecursionError:
        raise ValueError('contained provider config is too deeply nested') from None
    return value


def contained_arguments(provider, values, map_path, *, runner=False):
    """Classify each token once; normalize attached values before validation.

    Positional prompt data is literal. The ambiguous '--' boundary and unknown
    switches are refused. Codex's exec/resume prefixes are recognized separately.
    """
    grammar = {'codex': CODEX_OPTIONS, 'claude': CLAUDE_OPTIONS}.get(provider)
    if grammar is None:
        raise ValueError('unknown contained provider')
    if runner and provider == 'codex' and tuple(values) == CODEX_RUNNER_COMMAND:
        # Only U10's interactive contained orchestrator launch (ContainerSpec.interactive, passed by the runtime as
        # runner=True) may use the product's own long-lived app-server over stdio, and only in this exact form
        # (merge of U10 and U17e, D1211/D1213). Every other launch, and any other app-server use, stays refused.
        return CODEX_RUNNER_COMMAND
    result, index, positionals = [], 0, 0
    subcommands = ROOT_SUBCOMMANDS[provider]
    if provider == 'codex' and values and values[0] == 'exec':
        result.append('exec')
        index = 1
        subcommands = frozenset(('resume', 'review', 'help'))
        if len(values) > 1 and values[1] == 'resume':
            # Resume session id and prompt are both literal data.
            result.append('resume')
            index = 2
            positionals = -1
            subcommands = frozenset()
    while index < len(values):
        argument = values[index]
        index += 1
        if argument == '--':
            raise ValueError('contained provider separator -- is not supported')
        if not argument.startswith('-') or argument == '-':
            if positionals == 0 and argument in subcommands:
                raise ValueError('contained provider subcommand is not supported')
            positionals += 1
            if positionals > 1:
                raise ValueError('contained provider has extra positional data')
            result.append(argument)
            continue
        option, separator, value = argument.partition('=')
        attached = bool(separator)
        if option not in grammar and not argument.startswith('--') and argument[:2] in grammar:
            option, value = argument[:2], argument[2:]
            if value.startswith('='):
                value = value[1:]
            attached = True
        if option not in grammar:
            raise ValueError('unknown contained provider option')
        arity, kind = grammar[option]
        if arity == 0:
            if attached:
                raise ValueError('contained provider flag cannot take a value')
            result.append(option)
            continue
        if not attached:
            if index == len(values):
                raise ValueError('contained provider option value is missing')
            value = values[index]
            index += 1
        items = [value]
        if arity == '*':
            # MCP variadics conservatively consume lone '-' and short-option
            # spellings too. Only a long option ends this authority-bearing list.
            boundary = '--' if kind == 'mcp' else '-'
            while index < len(values) and not values[index].startswith(boundary):
                items.append(values[index])
                index += 1
        result.append(option)
        for value in items:
            if kind == 'mcp':
                if value != '{"mcpServers":{}}':
                    raise ValueError('contained provider MCP configuration is refused')
            elif kind == 'config':
                value = _config(value)
            elif kind == 'path' and not (option == '--settings' and value == CLAUDE_PLUGINS_OFF_SETTINGS):
                value = map_path(value, option)
            result.append(value)
    return tuple(result)
