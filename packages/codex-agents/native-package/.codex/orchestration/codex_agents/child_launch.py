"""S-1: the sole provider-child configuration boundary, with an import-time spawn guard.

Callers retain their task arguments, sandbox, provider credentials and process custody.
No child receives CoCoLo's own credentials or endpoints (A2M1-1).
Existing launch contracts remain stable, including resumed turns.
Diagnostics and interactive owner login cannot execute a model turn.
S26 go-live U9 (GL-SCOPE-1, GL-LAUNCH-2): while any CoCoLo runner session is recorded, no provider child starts on
this computer (see `native_refusal` and the import-installed process-wide guard below).
"""
import hashlib
import heapq
import json
import os
import posixpath
import pwd
import re
import shutil
import fcntl
from contextlib import contextmanager
import stat
import sys
from threading import RLock, get_ident, local as _thread_local
import time

from .contracts import ContractError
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
# S47E-4: no Codex model child loads a project instruction file. Codex reads AGENTS.override.md (else AGENTS.md, else
# the configured fallback names) of the working folder, and of every folder from the project root (found by a `.git`
# marker) down to it, into the child's context as "AGENTS.md instructions"; `--ignore-user-config` and
# `--ignore-rules` do not stop that (live probe, codex-cli 0.169.0 and 0.174.0: the export's AGENTS.override.md
# reached the child, and a parent AGENTS.md did with a `.git` marker above the export). A zero project-doc budget
# makes both builds load none of them (docs/requirements/s47e/EVIDENCE.md). A project .codex/ folder (config.toml,
# profiles, instruction files, prompts, rules) was not loaded with or without it. The user-level
# $CODEX_HOME/AGENTS.md is checked separately before launch: S47E-R2 refuses personal instructions.
CODEX_PROJECT_DOCS_SETTING = 'project_doc_max_bytes=0'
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
#   memory; the runner session checks memory only (`init_memory_present`). An owned bridge reader also checks
#   the in-image container command against its host plan. For prompt-only direct dispatch, the host checks its init
#   frame for memory, permission mode, plugins, tools and MCP servers; missing or malformed init also fails.
#   Container stopping is attempted and tracked on failure; unconfirmed cleanup awaits OS death proof.
#   Containers stay OFF until the S26 go-live
#   (docs/requirements/g4f5/STATUS.md). Anything else it sets (a managed hook, say) is not seen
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
    contained bridge too), the billing probe and the runner session stop on it (`init_memory_present`). The fixed
    in-image container command is checked by the owned bridge reader or the runner's host dispatch monitor
    (docs/requirements/g4f5/STATUS.md); containers stay OFF until S26."""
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
# Read-only root bind, outside every writable mount; no host data is exposed.
CHILD_CONTAINMENT_FILE = '/.cocolo-contained'
BILLING_DIAGNOSIS_LIMIT = 10
BILLING_LABEL_LIMIT = 120
SESSION_DIAGNOSIS_BYTES = 4096
CHILD_SESSION_PATHS = frozenset({'restricted', 'bridge', 'container', 'gate', 'billing'})
# A2M2-1 (fix round r1): the one Codex command the observation path builds (account observation, no turn).
OBSERVATION_ARGS = ['app-server', '--listen', 'stdio://']


CODEX_PERSONAL_INSTRUCTIONS_REASON = 'codex_personal_instructions_present'


class CodexPersonalInstructionsRefused(ContractError):
    """A terminal pre-launch refusal, never a child crash or a retryable provider error."""

    def __init__(self, path, *, home=False):
        self.reason_code = CODEX_PERSONAL_INSTRUCTIONS_REASON
        self.message = (f'Your personal Codex instructions file {path} has content; '
                        'CoCoLo helpers must not read it. Empty it or move it, then try again.')
        if home:
            self.message = (f'Your Codex home {path} must be an existing real directory owned by you; '
                            'CoCoLo helpers cannot safely check personal instructions there. Choose a valid home, then try again.')
        super().__init__(self.reason_code, reason=self.message,
                         next_step='Empty it or move it, then try again.')


def check_codex_personal_instructions(environment=None):
    """S47E-R2: inspect metadata only, never instruction bytes or credentials.

    None denotes the inherited environment of an argv-only caller. An explicit mapping is the child's entire
    environment: no parent CODEX_HOME leaks into it. Match Codex's HOME, then password-database fallback.
    This is a pre-launch check, not a filesystem lock against later owner edits.
    """
    environment = os.environ if environment is None else environment
    home = environment.get('CODEX_HOME')
    if not home or not home.strip():
        home = os.path.join(environment.get('HOME') or pwd.getpwuid(os.getuid()).pw_dir, '.codex')
    if not os.path.isabs(home):
        raise CodexPersonalInstructionsRefused(os.path.join(home, 'AGENTS.md'))
    try:
        info = os.lstat(home)
    except (OSError, ValueError):
        raise CodexPersonalInstructionsRefused(home, home=True) from None
    if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid():
        raise CodexPersonalInstructionsRefused(home, home=True)
    for name in ('AGENTS.md', 'AGENTS.override.md'):
        path = os.path.join(home, name)
        try:
            info = os.lstat(path)
        except FileNotFoundError:
            continue
        except (OSError, ValueError):
            raise CodexPersonalInstructionsRefused(path) from None
        if (not stat.S_ISREG(info.st_mode) or info.st_size != 0 or not info.st_mode & 0o444
                or not os.access(path, os.R_OK)):
            raise CodexPersonalInstructionsRefused(path)


class ChildLaunch(NamedTuple):
    argv: list[str]
    environment: dict[str, str]


def without_cocolo_variables(environment):
    """A copy without CoCoLo's own variables (any case), except the listed custody markers."""
    return {key: value for key, value in environment.items()
            if not str(key).upper().startswith('COCOLO_') or key in CHILD_COCOLO_VARIABLES}


def child_launch(provider, argv, environ=None, *, purpose='model', path='restricted', command_prefix=None, container_home=None):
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
    if provider == 'codex':
        if path == 'container':
            if container_home is None:
                raise CodexPersonalInstructionsRefused('<unnamed container login home>', home=True)
            check_codex_personal_instructions({'CODEX_HOME': str(container_home)})
        else:
            check_codex_personal_instructions(environ)
    if command_prefix is not None:
        raise ValueError('command prefix is only supported for fixed diagnostics or login')
    if provider == 'claude':
        for key in CLAUDE_SOURCE_VARIABLES:     # S47D-K3: on every Claude model path
            environment.pop(key, None)
    if provider == 'codex' and path == 'observation' and arguments[1:] not in (OBSERVATION_ARGS, [OBSERVATION_ARGS[0], '-c', CODEX_PROJECT_DOCS_SETTING, *OBSERVATION_ARGS[1:]]):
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
    # Observation and billing return early below, but still exclude every project filename.
    if provider == 'codex' and path in {'observation', 'billing'} and arguments:
        expanded = []
        for part in arguments:
            if part.startswith('--config='):
                expanded.extend(('--config', part.split('=', 1)[1]))
            elif part.startswith('-c') and part != '-c':
                expanded.extend(('-c', part[2:]))
            else:
                expanded.append(part)
        for flag, value in zip(expanded, expanded[1:]):
            if flag in {'-c', '--config'} and value.split('=', 1)[0].strip() == 'project_doc_max_bytes':
                if value != CODEX_PROJECT_DOCS_SETTING:
                    raise ValueError('child project instructions cannot be enabled')
        if not any(flag in {'-c', '--config'} and value == CODEX_PROJECT_DOCS_SETTING
                   for flag, value in zip(expanded, expanded[1:])):
            arguments[2:2] = ['-c', CODEX_PROJECT_DOCS_SETTING]
    # Paths with an existing exact contract keep it; the runner and the fixed
    # in-image container commands lacked the S-1 restrictions and receive them.
    if path not in {'restricted', 'runner', 'container'} and not (provider == 'codex' and path in {'bridge', 'gate'}):
        return ChildLaunch(arguments, environment)
    if provider == 'codex':
        settings = (CODEX_SUBAGENT_TOOLS_SETTING, CODEX_WEB_SEARCH_SETTING, CODEX_PROJECT_DOCS_SETTING)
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
                if key == 'project_doc_max_bytes' and value != CODEX_PROJECT_DOCS_SETTING:
                    raise ValueError('child project instructions cannot be enabled')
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


# S26 go-live U9 (GL-SCOPE-1, GL-LAUNCH-2; docs/requirements/s26/GO-LIVE-REQUIREMENTS.md). Owner decision 1048 A: a
# runner's children run only inside S26 containers, and D1060: every model child path is contained while a runner
# session exists. A runner session is recorded HERE, in the owner's state (never a project folder), by the sealed
# runner-write start (`container_launch.ContainerLauncher.start_runner`) before its first container is created, and is
# ended only by its owner once custody allows (U10/U11). While any record exists, every host spawn of a provider client
# is refused with one plain reason (`native_refusal`): each reviewed host sink asks first (the S1 profile sinks, pinned
# by tests.test_golive_profiles), and a process-wide audit hook denies unlisted executables from import onward. The
# refusal is terminal and is never a failed start. With no record (the shipped state: the runner is off) nothing changes.
RUNNER_SESSIONS_FOLDER = 'runner-sessions'
NATIVE_REFUSAL_REASON = 'runner_session_contained_only'
# GL-SCOPE-1's model child paths (child_launch's paths, less the contained one). The guard's own label is 'spawn'.
MODEL_CHILD_PATHS = ('runner', 'restricted', 'bridge', 'gate', 'observation', 'billing')
NATIVE_SPAWN_PATH = 'spawn'
PROVIDER_CLIENTS = frozenset({'codex', 'claude'})
_SESSION_NAME = re.compile(r'[A-Za-z0-9][A-Za-z0-9_-]{0,63}')
_SPAWN_EVENTS = frozenset({'subprocess.Popen', 'os.exec', 'os.posix_spawn', 'os.spawn', 'os.system'})
# Resolved once at the first required spawn check; no user-managed installation roots or git shims.
NATIVE_TOOL_PATHS = ('/bin/ps', '/usr/bin/ps', '/usr/bin/getconf')
_NATIVE_TOOLS = {}
_PROVIDER_IDENTITIES = []
_PINS_LOCK = RLock()
_PINS_READY = None
_SESSION_LOCK = RLock()
_SESSION_LOCK_LOCAL = _thread_local()
_GUARD = _thread_local()
_GIT_PERMIT = _thread_local()
_GUARD_INSTALLED = []


def runner_sessions_root():
    """Where runner sessions are recorded: `<owner default state>/runner-sessions`. None when the owner's state folder
    is not usable: absence of a session then cannot be established."""
    from .host_paths import HostPathError, default_state_root
    try:
        return default_state_root() / RUNNER_SESSIONS_FOLDER
    except (HostPathError, OSError):
        return None


def _diagnostic_label(value):
    label = ''.join(c if c.isprintable() else '?' for c in str(value))
    return label[:BILLING_LABEL_LIMIT] if len(label) > BILLING_LABEL_LIMIT else label


def _session_diagnosis(root, name):
    """Record bytes are diagnostic only: neither validity nor pid proves absence."""
    path = root / name
    label = _diagnostic_label(path)
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC)
        with os.fdopen(fd, 'rb') as stream:
            info = os.fstat(stream.fileno())
            if not stat.S_ISREG(info.st_mode) or info.st_size > SESSION_DIAGNOSIS_BYTES:
                raise ValueError('not a bounded record')
            value = json.loads(stream.read(SESSION_DIAGNOSIS_BYTES + 1))
        project = value['project']
        session = value['session']
        if type(project) is not str or not project or not _SESSION_NAME.fullmatch(session):
            raise ValueError('invalid identity')
        return (f'session {session}, project {_diagnostic_label(project)}, record {label}; '
                f'use orch release-custody {_diagnostic_label(name)!r} --project <that project directory>')
    except (OSError, ValueError, TypeError, KeyError, RecursionError):
        return (f'an unrecognised/unreadable record: {label}; project unknown; '
                'use orch release-custody <record filename> --project <a registered project directory> '
                '(checks custody across all projects)')


def runner_session_active():
    """Any entry blocks. Bounded diagnostics never truncate the actual absence check."""
    try:
        root = runner_sessions_root()
        if root is None:
            return 'cannot rule out a session: the owner state root is unresolved'
        _safe_session_parent(root)
    except (OSError, ValueError):
        return 'cannot rule out a session: the owner state root is unsafe or unreadable'
    try:
        info = os.lstat(root)
    except FileNotFoundError:
        return None
    except OSError:
        return f'its records could not be read: {_diagnostic_label(root)}'
    if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.geteuid() or info.st_mode & 0o077:
        return (f'its records folder is not private: {_diagnostic_label(root)}; supported repair: '
                f'restore a real directory owned by uid {os.geteuid()} with permissions 0700 (chmod 0700); '
                'have the owner or administrator correct ownership; preserve every record')
    total = 0
    def names():
        nonlocal total
        with os.scandir(root) as entries:
            for entry in entries:
                total += 1
                yield entry.name
    try:
        selected = heapq.nsmallest(BILLING_DIAGNOSIS_LIMIT, names())
    except OSError:
        return f'its records could not be read: {_diagnostic_label(root)}'
    if not total:
        return None
    diagnosis = '; '.join(_session_diagnosis(root, name) for name in selected)
    if total > BILLING_DIAGNOSIS_LIMIT:
        diagnosis += f'; {total - BILLING_DIAGNOSIS_LIMIT} more blocking records'
    return diagnosis


def _marker_present(path):
    """True when a containment marker is present OR its absence cannot be confirmed (U17g acceptance, D1234): only a
    FileNotFoundError from lstat counts as absent; any other lookup error is treated as containment evidence."""
    if os.path.exists(path):
        return True
    try:
        os.lstat(path)
    except FileNotFoundError:
        return False
    except OSError:
        return True
    return True


def billing_refusal():
    """OD-4: any CoCoLo containment evidence refuses without needing host inventory."""
    marker = os.environ.get(CHILD_SESSION_MARKER)
    identity = True
    if marker == '1':
        active = 'a CoCoLo child session (COCOLO_CHILD_SESSION=1)'
    elif marker is not None:
        active = 'ambiguous COCOLO_CHILD_SESSION: the launcher sets this marker only to 1'
    elif _marker_present(CHILD_CONTAINMENT_FILE):
        active = 'a CoCoLo child session (read-only launcher marker, or its absence cannot be confirmed)'
    elif os.uname().nodename == 'cocolo-contained' and _marker_present('/run/.containerenv'):
        active = 'ambiguous CoCoLo child identity: contained hostname and engine marker'
    else:
        identity = False
        active = runner_session_active()
    if active is None:
        return None
    guidance = ('If the child identity is ambiguous, retry from a host shell outside the child session. '
                if identity else '')
    return ('Billing checks are unavailable while any CoCoLo runner session exists '
            'or its absence cannot be verified. The billing probe was not started on host or container. '
            f'Diagnosis: {active}. End the session; for stuck custody, use the owner command '
            '`orch release-custody` for the named project after stopping its workload. ' + guidance +
            'Billing checks return once no runner session remains and the session records are readable. '
            'This is not a failed start.')


def native_refusal(provider, path):
    """GL-SCOPE-1: None when a `provider` child on `path` may start on this computer (no runner session); else the
    plain refusal. Its own reason, never a failed start: the child was not started, and may run after the session."""
    # Installed adapters own provider validation. A builtin-only list here would break their native routes even
    # with no session; while a session exists they must receive the same contained-only refusal.
    if type(provider) is not str or not provider or path not in MODEL_CHILD_PATHS + (NATIVE_SPAWN_PATH,):
        raise ValueError('unknown provider child path')
    if path == 'billing':
        message = billing_refusal()
        return None if message is None else f'{message} Provider: {provider}.'
    active = runner_session_active()
    if active is None:
        return None
    install_native_spawn_guard()
    child = 'this child' if path == NATIVE_SPAWN_PATH else f'this {path} child'
    premise = (f'CoCoLo {active}' if active.startswith('cannot rule out')
               else f'A CoCoLo runner session is running ({active})')
    return (f'{premise}, so {provider} model children run only inside '
            f"CoCoLo's containers; {child} was not started on this computer. This is not a failed start: it can run "
            'once the runner session has ended.')


def refuse_native(provider, path):
    """Raise providers.NativeLaunchRefused while a runner session exists (see native_refusal)."""
    message = native_refusal(provider, path)
    if message is not None:
        from .providers import NativeLaunchRefused
        raise NativeLaunchRefused(message, provider=provider, path=path)


def _session_record(session_id):
    if type(session_id) is not str or not _SESSION_NAME.fullmatch(session_id):
        raise ValueError('invalid runner session name')
    root = runner_sessions_root()
    return root, None if root is None else root / (session_id + '.json')


def _safe_session_parent(root):
    if not root.is_absolute() or os.path.realpath(root.parent) != str(root.parent):
        raise ValueError('the owner state root is not resolved')
    info = os.lstat(root.parent)
    if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.geteuid() or info.st_mode & 0o077:
        raise ValueError('the owner state root is not private')


@contextmanager
def runner_session_lock():
    """Serialize registration, ownership checks and retirement across threads and processes."""
    with _SESSION_LOCK:
        if getattr(_SESSION_LOCK_LOCAL, 'held', False):
            yield
            return
        root = runner_sessions_root()
        if root is None:
            raise ValueError('the owner state root is unresolved')
        _safe_session_parent(root)
        # The private parent is stable and exists even before the sessions folder does.
        fd = os.open(root.parent, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX)
            _SESSION_LOCK_LOCAL.held = True
            yield
        finally:
            _SESSION_LOCK_LOCAL.held = False
            os.close(fd)


def runner_session_identity(session_id):
    """Called under runner_session_lock; identity of this attempt's private record."""
    _root, record = _session_record(session_id)
    info = os.lstat(record)
    if not stat.S_ISREG(info.st_mode) or info.st_uid != os.geteuid() or info.st_mode & 0o077:
        raise ValueError('the runner session record is not private')
    return (info.st_dev, info.st_ino, info.st_mtime_ns, info.st_size)


def register_runner_session(session_id, project_id):
    with runner_session_lock():
        return _register_runner_session(session_id, project_id)


def _register_runner_session(session_id, project_id):
    """Record a runner session before its first container is created (owner-only, never replaced). True when it was
    recorded now (an ownership receipt), False when it already was. From here on no provider child starts on this computer."""
    install_native_spawn_guard()
    root, record = _session_record(session_id)
    if type(project_id) is not str or not project_id or '\0' in project_id or len(project_id) > 256:
        raise ValueError('invalid runner session project')
    if root is None:
        raise ValueError("the owner's state folder is not usable, so no runner session can be recorded")
    _safe_session_parent(root)
    try:
        os.mkdir(root, 0o700)
    except FileExistsError:
        pass
    info = os.lstat(root)
    if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.geteuid() or info.st_mode & 0o077:
        raise ValueError('the runner session records folder is not private')
    body = json.dumps({'session': session_id, 'project': project_id, 'pid': os.getpid(),
                       'recorded_ns': time.time_ns()}, sort_keys=True).encode()
    try:
        fd = os.open(record, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600)
    except FileExistsError:
        return False
    created = None
    try:
        info = os.lstat(record)
        created = (info.st_dev, info.st_ino)
        os.write(fd, body)  # a partial record still counts as a session (fail closed)
        os.fsync(fd)
        info = os.fstat(fd)
        receipt = (info.st_dev, info.st_ino, info.st_mtime_ns, info.st_size)
    except BaseException:
        # Still under the registration lock; retire only the inode we created.
        # Capture ownership before write/fsync/fstat can fail; never retry the failed fstat.
        # mtime/size may have changed during a partial write, so compare the created inode.
        try:
            info = os.lstat(record)
            if created == (info.st_dev, info.st_ino):
                os.unlink(record)
        except OSError:
            pass  # Preserve the original error; uncertain records remain fail-closed.
        raise
    finally:
        os.close(fd)
    return receipt


def end_runner_session(session_id):
    with runner_session_lock():
        _end_runner_session(session_id)


def _end_runner_session(session_id):
    """Remove a runner session's record (idempotent). Only its owner calls this, once custody allows (U10/U11)."""
    root, record = _session_record(session_id)
    if record is None:
        return
    try:
        os.unlink(record)
    except FileNotFoundError:
        pass


def retire_runner_session(session_id, receipt):
    """Unwind this registration, never a replacement, under the cross-process lock."""
    with runner_session_lock():
        try:
            if runner_session_identity(session_id) == receipt:
                _end_runner_session(session_id)
        except FileNotFoundError:
            pass


def _file_identity(path):
    with open(path, 'rb') as source:
        info = os.fstat(source.fileno())
        if not stat.S_ISREG(info.st_mode):
            raise ValueError('not a regular executable')
        digest = hashlib.file_digest(source, 'sha256').digest()
    return info.st_dev, info.st_ino, info.st_size, digest


def _root_owned_tool(path):
    real = os.path.realpath(path, strict=True)
    current = real
    while True:
        info = os.stat(current)
        if info.st_uid != 0 or info.st_mode & 0o022:
            raise ValueError('system tool or ancestor is writable by a non-root user')
        parent = os.path.dirname(current)
        if parent == current:
            break
        current = parent
    return real, _file_identity(real)


def _provider_identity(identity):
    return any(identity[:2] == client[:2] or identity[2:] == client[2:]
               for client in _PROVIDER_IDENTITIES)


def _allowed_native_tool(event, args):
    """Exact installation pins only; copied provider bytes and inode aliases are excluded."""
    if event == 'os.system':
        return False
    program = os.fsdecode(args[1] if event == 'os.spawn' else args[0])
    if not os.path.isabs(program):
        return False
    # os.environ cannot reveal os.putenv/native setenv changes. Never inherit.
    environment = args[-1]
    if environment is None:
        return False
    # All supported native audit events put the explicit environment last.
    # Deny loader controls even for root-owned binaries.
    for key in environment:
        name = os.fsdecode(key)
        if name.startswith(('LD_', 'DYLD_', '_RLD', 'LDR_')) or name in {
                'LIBPATH', 'SHLIB_PATH', 'GLIBC_TUNABLES'}:
            return False
    if not _ensure_native_tool_pins():
        return False
    resolved = os.path.realpath(program, strict=True)
    if program != resolved or program not in _NATIVE_TOOLS:
        return False
    real, identity = _root_owned_tool(resolved)
    return identity == _NATIVE_TOOLS[real] and not _provider_identity(identity)


@contextmanager
def _git_spawn_permit(arguments, environment, cwd=None, *, _route=None, private=None, _binding=None):
    """Issue one exact subprocess event, only at the fixed route boundary."""
    from . import git_plumbing as git
    from .hardened_git import _call_problem
    if _route is not git._ROUTE_KEY:
        raise ValueError('host git permit is issued only by run_git')
    argv = tuple(arguments)
    independent = argv[1:1 + len(git.GIT_OPTIONS)] == git.GIT_OPTIONS
    offset = 1 if independent else 3
    prefix = offset + len(git.GIT_OPTIONS)
    selectors = independent or (len(argv) > 2 and (
        (argv[1].startswith('--git-dir=/') and argv[2].startswith('--work-tree=/'))
        or argv[1:3] == ('--git-dir=.git', '--work-tree=.')
        or (_binding is not None and argv[1:3] == ('--git-dir=' + _binding.selector, '--work-tree=.'))))
    if (len(argv) <= prefix + 2 or not selectors
            or argv[offset:prefix] != git.GIT_OPTIONS or argv[prefix] != '-c'
            or not argv[prefix + 1].startswith('core.hooksPath=/')
            or (independent and argv[prefix + 2] not in {'version', 'merge-file'})
            or _call_problem(argv[prefix + 2:], private) is not None):
        raise ValueError('host git permit requires fixed selectors or a repository-independent command')
    if not _ensure_native_tool_pins():
        raise ValueError('host git identity initialization failed')
    git._pinned_executable(argv[0])
    if getattr(_GIT_PERMIT, 'event', None) is not None:
        raise ValueError('host git permit cannot be nested')
    _GIT_PERMIT.event = (os.getpid(), get_ident(), argv[0], argv, os.fspath(cwd), dict(environment))
    _GIT_PERMIT.used = False
    try:
        yield
    finally:
        _GIT_PERMIT.event = None
        _GIT_PERMIT.used = True


def _consume_git_permit(event, args):
    """Match all audit fields, process and thread; checks survive session teardown."""
    permit = getattr(_GIT_PERMIT, 'event', None)
    if permit is None or _GIT_PERMIT.used or event != 'subprocess.Popen':
        return False
    try:
        program, argv, cwd, environment = args
        actual = (os.getpid(), get_ident(), os.fsdecode(program), tuple(argv),
                  os.fspath(cwd), dict(environment))
        if actual != permit:
            return False
        from .git_plumbing import _pinned_executable
        _pinned_executable(actual[2])
    except (OSError, TypeError, ValueError):
        return False
    _GIT_PERMIT.used = True
    return True


def _native_spawn_guard(event, args):
    """Deny every unsealed executable except fixed non-provider tools during a session."""
    if event not in _SPAWN_EVENTS or getattr(_GUARD, 'busy', False):
        return
    _GUARD.busy = True
    try:
        pending = getattr(_GIT_PERMIT, 'event', None) is not None
        try:
            permitted = _consume_git_permit(event, args)
        except Exception:
            permitted = False
        if permitted:
            return
        message = native_refusal('provider', NATIVE_SPAWN_PATH)
        if pending:
            from .providers import NativeLaunchRefused
            raise NativeLaunchRefused('host git event does not match its one-shot permit',
                                      provider='provider', path=NATIVE_SPAWN_PATH)
        if message is None:
            return
        try:
            allowed = _allowed_native_tool(event, args)
        except Exception:
            allowed = False
        if not allowed:
            from .providers import NativeLaunchRefused
            raise NativeLaunchRefused(message, provider='provider', path=NATIVE_SPAWN_PATH)
    finally:
        _GUARD.busy = False


def _ensure_native_tool_pins():
    """A1: compute one complete snapshot on demand; cache failures and never expose partial pins."""
    global _PINS_READY
    with _PINS_LOCK:
        if _PINS_READY is not None:
            return _PINS_READY
        # Also refuse a reentrant check while initialization is still in progress.
        _PINS_READY = False
        clients, native_tools = [], {}
        try:
            for name in PROVIDER_CLIENTS:
                client = shutil.which(name)
                if client is not None:
                    clients.append(_file_identity(client))
            for paths, pins in ((NATIVE_TOOL_PATHS, native_tools),):
                for path in paths:
                    try:
                        real, identity = _root_owned_tool(path)
                    except (FileNotFoundError, ValueError):
                        # Missing or unsafe candidates grant no pin, without poisoning safe alternatives.
                        continue
                    if not any(identity[:2] == client[:2] or identity[2:] == client[2:] for client in clients):
                        pins[real] = identity
        except (OSError, ValueError):
            return False
        _PROVIDER_IDENTITIES[:] = clients
        _NATIVE_TOOLS.update(native_tools)
        _PINS_READY = True
        return True


def install_native_spawn_guard():
    """Install at import in every process, without file I/O or executable discovery."""
    with _PINS_LOCK:
        if not _GUARD_INSTALLED:
            sys.addaudithook(_native_spawn_guard)
            _GUARD_INSTALLED.append(True)


install_native_spawn_guard()
