"""S-1: the sole provider-child configuration boundary, with no import-time I/O.

Callers retain their task arguments, sandbox, credentials and process custody.
Every model child gets the same provider restrictions, including resumed turns.
Diagnostics and interactive owner login cannot execute a model turn.
"""
from typing import NamedTuple

CODEX_DISABLED_FEATURES = (
    'apps', 'plugins', 'remote_plugin', 'multi_agent', 'multi_agent_v2',
    'image_generation', 'goals', 'browser_use', 'browser_use_external',
    'computer_use', 'in_app_browser', 'hooks', 'skill_mcp_dependency_install',
)
# Model catalogue defaults can expose collaboration even with both feature flags
# off. The table's disable_native_tools removes that namespace (0.164/0.169).
CODEX_SUBAGENT_TOOLS_SETTING = 'features.multi_agent_v2={enabled=false,disable_native_tools=true}'
CODEX_WEB_SEARCH_SETTING = 'web_search="disabled"'
CODEX_APPROVAL_SETTING = 'approval_policy="never"'
CLAUDE_DENIED_TOOLS = 'Agent,Task,TeamCreate,TeamDelete,SendMessage,WebFetch,WebSearch,ToolSearch'


class ChildLaunch(NamedTuple):
    argv: list[str]
    environment: dict[str, str]


def child_launch(provider, argv, environ=None, *, purpose='model'):
    """Build argv/config/environment once, independently of the launch path.

    Reapplying the profile is idempotent, so prepared launches can also seal their
    environment immediately before spawn. Caller-provided conflicting Codex
    feature overrides fail closed rather than depending on CLI precedence.
    """
    if provider not in {'codex', 'claude'} or purpose not in {'model', 'diagnostic', 'login'}:
        raise ValueError('unknown provider child profile')
    arguments, environment = list(argv), dict(environ or {})
    if not arguments or not all(isinstance(arg, str) and '\0' not in arg for arg in arguments):
        raise ValueError('invalid provider child argv')
    for key in ('CODEX_EFFORT', 'CLAUDE_CODE_EFFORT_LEVEL', 'CLAUDE_CODE_EXPERIMENTAL_AGENT_TEAMS'):
        environment.pop(key, None)
    if purpose != 'model':
        # Keep diagnostic argv stable, but never let the exemption run a task.
        tails = (('--version',), ('exec', '--help'), ('auth', 'status', '--json')) if purpose == 'diagnostic' else (
            ('login', '--device-auth'), ('auth', 'login'))
        if not any(tuple(arguments[1:]) == tail for tail in tails):
            raise ValueError('non-model child must be a fixed diagnostic or login command')
        return ChildLaunch(arguments, environment)
    if provider == 'codex':
        settings = (CODEX_SUBAGENT_TOOLS_SETTING, CODEX_WEB_SEARCH_SETTING)
        expanded = []
        for part in arguments:
            if part.startswith(('--enable=', '--disable=', '--config=')):
                expanded.extend(part.split('=', 1))
            elif part.startswith('-c') and part != '-c':
                expanded.extend(('-c', part[2:]))
            else:
                expanded.append(part)
        arguments = expanded
        clean, index = [], 0
        while index < len(arguments):
            part = arguments[index]
            value = arguments[index+1] if index+1 < len(arguments) else None
            if part == '--enable' and value in CODEX_DISABLED_FEATURES:
                raise ValueError('child feature cannot be enabled')
            if part in {'-c', '--config'} and value is not None:
                key = value.split('=', 1)[0].strip()
                if key == 'features' or key.startswith('features.') and key.split('.')[1] in CODEX_DISABLED_FEATURES:
                    if value not in settings and value not in {f'features.{f}=false' for f in CODEX_DISABLED_FEATURES}:
                        raise ValueError('child feature override conflicts with profile')
                    # Rebuild allowed disables canonically. In particular a scalar
                    # multi_agent_v2=false must not overwrite disable_native_tools.
                    index += 2
                    continue
                if value in settings:
                    index += 2
                    continue
                if key == 'web_search' and value != CODEX_WEB_SEARCH_SETTING:
                    raise ValueError('child web search cannot be enabled')
            if part == '--disable' and value in CODEX_DISABLED_FEATURES:
                index += 2
                continue
            clean.append(part)
            index += 1
        # Global options before exec's resume subcommand apply to initial/resumed
        # turns alike; never place an option after the stdin prompt sentinel.
        command = next((i for i, arg in enumerate(clean[1:], 1) if arg in {'exec', 'app-server'}), None)
        if command is None:
            raise ValueError('unsupported Codex model child command')
        controls = [part for feature in CODEX_DISABLED_FEATURES for part in ('--disable', feature)]
        controls += [part for setting in settings for part in ('-c', setting)]
        if clean[command] == 'exec':
            for flag in ('--ignore-user-config', '--ignore-rules'):
                if flag not in clean:
                    controls.append(flag)
        arguments = clean[:command+1] + controls + clean[command+1:]
    else:
        environment.update(DISABLE_AUTOUPDATER='1', DISABLE_NON_ESSENTIAL_MODEL_CALLS='1',
                           CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC='1')
        # Preserve each path's narrower --tools allowlist and gated hook settings.
        # Explicit empty MCP configuration prevents inherited external servers.
        controls = []
        for flag in ('--strict-mcp-config', '--disable-slash-commands'):
            if flag not in arguments:
                controls.append(flag)
        if '--mcp-config' not in arguments:
            controls += ['--mcp-config', '{"mcpServers":{}}']
        if '--setting-sources' not in arguments:
            controls += ['--setting-sources', '']
        if '--disallowed-tools' in arguments:
            i = arguments.index('--disallowed-tools') + 1
            arguments[i] = ','.join(sorted(set(arguments[i].split(',')) | set(CLAUDE_DENIED_TOOLS.split(','))))
        else:
            controls += ['--disallowed-tools', ','.join(sorted(CLAUDE_DENIED_TOOLS.split(',')))]
        boundary = arguments.index('--') if '--' in arguments else len(arguments)
        arguments[boundary:boundary] = controls
    return ChildLaunch(arguments, environment)
