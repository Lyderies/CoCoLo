"""S-1: the sole provider-child configuration boundary, with no import-time I/O.

Callers retain their task arguments, sandbox, provider credentials and process custody.
No child receives CoCoLo's own credentials or endpoints (A2M1-1).
Existing launch contracts remain stable, including resumed turns.
Diagnostics and interactive owner login cannot execute a model turn.
"""
import json
import os
import posixpath
import pwd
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
# Claude's built-in plugins are on unless settings turn them off; --setting-sources cannot. One list for every child
# that disables them (the bridge and billing probe through claude_settings, the runner through flag settings, P7-1).
# cc-plugin-privacy is the one accepted built-in (CI-4, bridge.CLAUDE_ALLOWED_BUILTIN_PLUGINS) and is not listed.
# S47D-2: cc-plugin-verbs, default-on from Claude Code 2.1.333, is the spinner's words ("Spinner verbs", category
# interface): its manifest scans one hook, `ui.verbs`, and no call; it adds no tool, instruction, command, MCP server
# or network use (read from the 2.1.337 binary's own plugin module). Off like the others, so a child that still lists
# it stops (`init_plugin_not_disabled`); builds before 2.1.333 ignore the unknown name.
CLAUDE_DISABLED_PLUGINS = (
    "cc-plugin-agents-md@builtin",
    "cc-plugin-telemetry@builtin",
    "cc-plugin-plugin-authoring@builtin",
    "cc-plugin-easel@builtin",
    "cc-plugin-verbs@builtin",
)
# S47D-1: the one --setting-sources value of every Claude model child: no user, project or local settings source.
# The client reads "" as the empty list (2.1.332 and 2.1.337: `if(e==="")return[]`), which leaves only the flag
# settings (--settings) and managed policy; the memory loader then reads no user CLAUDE.md and no CLAUDE.md,
# CLAUDE.local.md, .claude/ or AGENTS.md of the working folder or its parents (it loads project files only while the
# project or local source is on). Two sources stay that no --setting-sources value removes (S47D-R3):
# - Auto-memory: the client still reads <config dir>/projects/<working folder>/memory/MEMORY.md into the context (a
#   populated one loaded live under "", fix round 1). CoCoLo's settings of every Claude child carry
#   `autoMemoryEnabled: false` (CLAUDE_AUTO_MEMORY_OFF), so the client neither reads nor writes that folder.
# - Managed policy (the policySettings tier). Its files on this machine refuse a launch before it starts: managed
#   settings (`managed_settings_present`) and the managed CLAUDE.md / .claude/rules (`managed_instructions_present`,
#   S47D-F1). The server-fetched remote managed settings and policy limits (`remote-settings.json`,
#   `policy-limits.json` in the config dir, set by the signed-in account's organisation and signed by the provider)
#   arrive during the run, so no presence check can refuse them; they stay an open channel at that administrator
#   tier. What such a policy changes is stopped only where an init check runs and only when the init frame shows it
#   (S47D-K1): the bridge run and the billing probe check the permission mode, plugins, tools, MCP servers, model and
#   memory; the runner session checks memory only (`init_memory_present`); the fixed in-image container command
#   parses no init frame and checks none (containers are off until the S26 go-live, which requires those checks
#   first: docs/requirements/s26/GO-LIVE-BLOCKERS.md). Anything else it sets (a managed hook, say) is not seen
#   (docs/security-model.md, docs/requirements/s47d/EVIDENCE.md R3).
CLAUDE_NO_SETTING_SOURCES = ''

# P7-1/P7-6: flag settings that turn them off, for the Claude children that load no settings file of CoCoLo's own
# (the runner and the fixed in-image command; the gate renders the same table into its settings file).
CLAUDE_PLUGINS_OFF = {name: False for name in CLAUDE_DISABLED_PLUGINS}
# S47D-R3: auto-memory off for every Claude child (bridge settings file, runner/container inline settings, gate file).
CLAUDE_AUTO_MEMORY_OFF = {'autoMemoryEnabled': False}
# S47D-K3: the client's variables that force on or move an instruction, memory or managed-policy source (read from
# 2.1.332 and 2.1.337). `CLAUDE_CODE_DISABLE_AUTO_MEMORY=0` turns auto-memory ON whatever the settings say, so
# CLAUDE_AUTO_MEMORY_OFF holds only while none of these reaches the child. No Claude model child keeps any of them,
# whatever its path (the gate path passed its caller's environment through). CLAUDE_CONFIG_DIR is not listed: the
# runner selects the account with it (A4R-1) and the gate checks it absent on disk; it moves no source that the
# settings above leave on.
CLAUDE_SOURCE_VARIABLES = (
    'CLAUDE_CODE_MANAGED_SETTINGS_PATH', 'CLAUDE_CODE_REMOTE_SETTINGS_PATH', 'CLAUDE_CODE_MOCK_REMOTE_SETTINGS',
    'CLAUDE_CODE_REMOTE_MEMORY_DIR', 'CLAUDE_COWORK_MEMORY_PATH_OVERRIDE', 'CLAUDE_MEMORY_STORES',
    'CLAUDE_CODE_DISABLE_AUTO_MEMORY', 'CLAUDE_CODE_KEEP_AGENT_MEMORY', 'CLAUDE_CODE_REMOTE', 'CLAUDE_CODE_SIMPLE',
)


def _memory_value_present(value):
    if isinstance(value, dict):
        return any(_memory_value_present(item) for item in value.values())
    if isinstance(value, (list, tuple)):
        return any(_memory_value_present(item) for item in value)
    return value is not None and value is not False and value != '' and value != 0


# S47D-K4: the init-frame fields that report memory. Read from Claude Code 2.1.332 and 2.1.337 themselves (their
# declared init schema and the one function that writes the init frame; tests/fixtures/s47d/claude-init-fields.json):
# `memory_paths` is the only one, `{auto, team}` ("Absolute directory paths for the auto-memory and team-memory
# stores"), written only while the session has a memory folder (live: `{"auto": <folder>}` with auto-memory on, absent
# with it off). No other field of those frames names or carries memory.
CLAUDE_INIT_MEMORY_FIELDS = ('memory_paths',)


def claude_init_reports_memory(frame):
    """S47D-R4/K4: True when a Claude init frame reports a memory source: a non-empty explicit memory field
    (CLAUDE_INIT_MEMORY_FIELDS), or, failing closed for a later build that renames or adds one, any other top-level
    field whose name contains "memory" with a non-empty value (the reviewed builds write none). The bridge run (a
    contained bridge too), the billing probe and the runner session stop on it (`init_memory_present`); the fixed
    in-image container command parses no init frame and is excluded while containers are off (until the S26 go-live,
    docs/requirements/s26/GO-LIVE-BLOCKERS.md)."""
    if not isinstance(frame, dict):
        return False
    if any(_memory_value_present(frame.get(field)) for field in CLAUDE_INIT_MEMORY_FIELDS):
        return True
    return any(isinstance(key, str) and 'memory' in key.lower() and _memory_value_present(value)
               for key, value in frame.items())
CLAUDE_PLUGINS_OFF_SETTINGS = json.dumps({'enabledPlugins': CLAUDE_PLUGINS_OFF, **CLAUDE_AUTO_MEMORY_OFF},
                                         separators=(',', ':'))
# P7-8: the one other settings value a contained Claude child may carry: the bridge's claude_settings file, as
# ReadOnlyAdapter.container_bridge_command maps <workspace>/control/settings.json into the read-only mount.
CONTAINED_BRIDGE_SETTINGS = '/workspace/control/settings.json'
# A2M1-1: the only CoCoLo variables a child keeps. Each is a process-custody marker that grants nothing: the per-run
# tag (process_tree.RUN_TAG_VARIABLE) and the test runner's custody marker and unit number, by which a stop or a
# leak check finds every descendant. Every other COCOLO_* name (the owner token, the core socket, any later one)
# is removed (docs/requirements/a2m1/REQUIREMENTS.md).
CHILD_COCOLO_VARIABLES = frozenset({'COCOLO_RUN_TAG', 'COCOLO_TEST_CUSTODY', 'COCOLO_TEST_UNIT_TOKEN'})
# A2M2-1: every Codex model child that is not the primary carries this marker. A command the owner's rule runs is a
# fresh process whose environment the model cannot change, so the protected runtime copy refuses the primary-host
# commands to a caller that has it. The runner path drives the primary itself; observation runs no turn. It is set
# after the A2M1-1 filter (a caller's copy is removed), only as '1', and grants nothing: the one COCOLO_* name besides
# the custody markers a child carries (docs/requirements/batch0887/REQUIREMENTS.md, seam S2).
CHILD_SESSION_MARKER = 'COCOLO_CHILD_SESSION'
CHILD_SESSION_PATHS = frozenset({'restricted', 'bridge', 'container', 'gate', 'billing'})
# A2M2-1 (fix round r1): the one Codex command the observation path builds (account observation, no turn).
OBSERVATION_ARGS = ['app-server', '--listen', 'stdio://']


class ChildLaunch(NamedTuple):
    argv: list[str]
    environment: dict[str, str]


def without_cocolo_variables(environment):
    """A copy without CoCoLo's own variables (any case), except the listed custody markers."""
    return {key: value for key, value in environment.items()
            if not str(key).upper().startswith('COCOLO_') or key in CHILD_COCOLO_VARIABLES}


def child_launch(provider, argv, environ=None, *, purpose='model', path='restricted', command_prefix=None):
    """Build argv/config/environment once, independently of the launch path.

    Existing paths retain their exact launch contract. The Codex bridge's
    restrictions occupy their original position; the runner adds the S-1
    restrictions without changing its task arguments. Prepared launches can be
    sealed again without reordering options or changing checked environments.
    """
    if provider not in {'codex', 'claude'} or purpose not in {'model', 'diagnostic', 'login'}:
        raise ValueError('unknown provider child profile')
    if path not in {'restricted', 'bridge', 'runner', 'billing', 'container', 'gate', 'observation'}:
        raise ValueError('unknown provider child path')
    arguments, environment = list(argv), dict(environ or {})
    # Once, before any return: an owner token or the core socket must never reach a child (A2M1-1).
    environment = without_cocolo_variables(environment)
    # The billing execution helper accepts already-prepared argv; its callers
    # construct the command. Keep its mocked empty-argv contract as well.
    if (not arguments and path != 'billing') or not all(isinstance(arg, str) and '\0' not in arg for arg in arguments):
        raise ValueError('invalid provider child argv')
    if purpose != 'model':
        # Keep diagnostic argv stable, but never let the exemption run a task.
        tails = (('--version',), ('exec', '--help'), ('auth', 'status', '--json')) if purpose == 'diagnostic' else (
            ('login', '--device-auth'), ('auth', 'login'))
        prefix = list(command_prefix) if command_prefix is not None else arguments[:1]
        if not prefix or arguments[:len(prefix)] != prefix or not any(tuple(arguments[len(prefix):]) == tail for tail in tails):
            raise ValueError('non-model child must be a fixed diagnostic or login command')
        return ChildLaunch(arguments, environment)
    if command_prefix is not None:
        raise ValueError('command prefix is only supported for fixed diagnostics or login')
    if provider == 'claude':
        for key in CLAUDE_SOURCE_VARIABLES:     # S47D-K3: on every Claude model path
            environment.pop(key, None)
    if provider == 'codex' and path == 'observation' and arguments[1:] != OBSERVATION_ARGS:
        # A2M2-1 (fix round r1): the label never buys an unmarked, unrestricted Codex child. Observation is only the
        # fixed stdio listener the read-only session (adapters/app_server.py) drives with the allow-listed reads.
        raise ValueError('the observation path launches only `codex app-server --listen stdio://`')
    if provider == 'codex' and next((a for a in arguments[1:] if a in {'exec', 'app-server'}), None) == 'app-server':
        _check_app_server(path, environment)
    if provider == 'codex' and path in CHILD_SESSION_PATHS:
        environment[CHILD_SESSION_MARKER] = '1'
    if path in {'restricted', 'runner'}:
        # A4R-1: the runner path drops the same variables as the restricted path (agent teams included).
        for key in ('CODEX_EFFORT', 'CLAUDE_CODE_EFFORT_LEVEL', 'CLAUDE_CODE_EXPERIMENTAL_AGENT_TEAMS'):
            environment.pop(key, None)
    # Paths with an existing exact contract keep it; the runner and the fixed
    # in-image container commands lacked the S-1 restrictions and receive them.
    if path not in {'restricted', 'runner', 'container'} and not (provider == 'codex' and path in {'bridge', 'gate'}):
        return ChildLaunch(arguments, environment)
    if provider == 'codex':
        settings = (CODEX_SUBAGENT_TOOLS_SETTING, CODEX_WEB_SEARCH_SETTING)
        # Inspect alternate spellings without rewriting the caller's argv.
        expanded = []
        for part in arguments:
            if part.startswith(('--enable=', '--disable=', '--config=')):
                expanded.extend(part.split('=', 1))
            elif part.startswith('-c') and part != '-c':
                expanded.extend(('-c', part[2:]))
            else:
                expanded.append(part)
        index = 0
        while index < len(expanded):
            part = expanded[index]
            value = expanded[index+1] if index+1 < len(expanded) else None
            if part == '--enable' and value in CODEX_DISABLED_FEATURES:
                raise ValueError('child feature cannot be enabled')
            if part in {'-c', '--config'} and value is not None:
                key = value.split('=', 1)[0].strip()
                if key == 'features' or key.startswith('features.') and key.split('.')[1] in CODEX_DISABLED_FEATURES:
                    if value not in settings and value not in {f'features.{f}=false' for f in CODEX_DISABLED_FEATURES}:
                        raise ValueError('child feature override conflicts with profile')
                if key == 'web_search' and value != CODEX_WEB_SEARCH_SETTING:
                    raise ValueError('child web search cannot be enabled')
            index += 1
        # A scalar false must not overwrite the table that disables native tools.
        for index in range(len(arguments)-1, -1, -1):
            if arguments[index] == 'features.multi_agent_v2=false' and index and arguments[index-1] in {'-c', '--config'}:
                del arguments[index-1:index+1]
            elif arguments[index] in {'-cfeatures.multi_agent_v2=false', '--config=features.multi_agent_v2=false'}:
                del arguments[index]
        # Keep the original command/subcommand prefix and the stdin prompt
        # sentinel intact on both initial and resumed turns.
        command = next((i for i, arg in enumerate(arguments[1:], 1) if arg in {'exec', 'app-server'}), None)
        if command is None:
            raise ValueError('unsupported Codex model child command')
        pairs = set(zip(expanded, expanded[1:]))
        controls = [part for feature in CODEX_DISABLED_FEATURES if ('--disable', feature) not in pairs
                    for part in ('--disable', feature)]
        controls += [part for setting in settings if not any((flag, setting) in pairs for flag in ('-c', '--config'))
                     for part in ('-c', setting)]
        # exec children never load the owner's config or execpolicy rules; the
        # bridge already carries both in its original position; app-server has no such switches, so
        # _check_app_server holds it to an isolated CODEX_HOME instead (A2M2-1).
        if arguments[command] == 'exec' and path != 'bridge':
            controls = [flag for flag in ('--ignore-user-config', '--ignore-rules') if flag not in arguments] + controls
        boundary = arguments.index('--ignore-rules') + 1 if path == 'bridge' else command + 1
        if path == 'runner' and arguments[command+1:command+2] == ['resume']:
            boundary += 1
        arguments[boundary:boundary] = controls
    else:
        if path in {'restricted', 'runner'}:
            # A4R-1: the runner sets the same switches as the restricted path.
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
            controls += ['--setting-sources', CLAUDE_NO_SETTING_SOURCES]
        if '--disallowed-tools' in arguments:
            i = arguments.index('--disallowed-tools') + 1
            arguments[i] = ','.join(sorted(set(arguments[i].split(',')) | set(CLAUDE_DENIED_TOOLS.split(','))))
        else:
            controls += ['--disallowed-tools', ','.join(sorted(CLAUDE_DENIED_TOOLS.split(',')))]
        boundary = arguments.index('--') if '--' in arguments else len(arguments)
        given = [i for i, arg in enumerate(arguments[:boundary]) if arg == '--settings' or arg.startswith('--settings=')]
        if path == 'runner':
            # P7-1: built-in plugins off. Settings of the caller's own (the policy's command) could turn them back
            # on, so only this profile's own value, once, is accepted (a reapplied profile).
            if not given:
                controls += ['--settings', CLAUDE_PLUGINS_OFF_SETTINGS]
            elif len(given) > 1 or arguments[given[0]:given[0]+2] != ['--settings', CLAUDE_PLUGINS_OFF_SETTINGS]:
                raise ValueError('runner child settings cannot be overridden')
        elif path == 'container':
            # P7-6: the fixed in-image command gets the same table. A contained bridge argv carries the bridge's own
            # settings file (claude_settings, built from the same list), mapped to CONTAINED_BRIDGE_SETTINGS. Any
            # other settings could turn plugins back on, so they are refused (P7-8, review 040-batch0887-part-c).
            if not given:
                controls += ['--settings', CLAUDE_PLUGINS_OFF_SETTINGS]
            elif len(given) > 1 or arguments[given[0]] != '--settings' or arguments[given[0]+1:given[0]+2] not in (
                    [CLAUDE_PLUGINS_OFF_SETTINGS], [CONTAINED_BRIDGE_SETTINGS]):
                raise ValueError('container child settings must turn the built-in plugins off')
        arguments[boundary:boundary] = controls
    return ChildLaunch(arguments, environment)


def _check_app_server(path, environment):
    """A2M2-1: `codex app-server` (0.169) has no --ignore-rules / --ignore-user-config, so an app-server child never
    loads the owner's rules or config another way: a model turn runs only on the gate path with an isolated
    CODEX_HOME (set, absolute, not the account's ~/.codex; the gate refuses a rules or config layer there), and
    observation runs no turn (initialize and the rate-limit read only). No other path launches app-server."""
    if path == 'observation':
        return
    if path != 'gate':
        raise ValueError('app-server children run only on the gate or observation path')
    home = environment.get('CODEX_HOME')
    if type(home) is not str or not home.startswith('/') or '\0' in home:
        raise ValueError('an app-server child needs an isolated absolute CODEX_HOME')
    try:
        account_home = getattr(pwd.getpwuid(os.getuid()), 'pw_dir', None)
    except KeyError:
        account_home = None
    accounts = {account_home, environment.get('HOME'), os.environ.get('HOME')}
    if any(type(account) is str and account.startswith('/')
           and posixpath.normpath(home) == posixpath.normpath(posixpath.join(account, '.codex')) for account in accounts):
        raise ValueError("an app-server child must not use the account's own Codex home")
