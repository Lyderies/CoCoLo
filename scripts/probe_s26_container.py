#!/usr/bin/env python3
"""Primary-only S26 engine probe: no sign-in, provider calls, owner project or persistent state.

Run with real podman after building/reviewing child-image-recipe.json:
  python3 -B scripts/probe_s26_container.py --machine cocolo --workspace-base /shared/scratch
Use an existing VM-shared scratch directory, never the owner's project. On Linux omit --machine.
The shipped SETTINGS stays None. A fake executable in each container's /tmp receives the installed
adapter's actual command options and stdin. This proves container custody/transport, not provider auth.
"""
import argparse
import contextlib
import errno
import signal
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import shutil
import subprocess
import sys
import tempfile
import time

sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'packages/codex-agents/native-package/.codex/orchestration'))

from codex_agents import bridge as bridge_runtime, container_launch, container_runtime as cr, health_containers  # noqa: E402
from codex_agents.adapters.codex import CodexAdapter  # noqa: E402
from codex_agents.adapters.claude import ClaudeAdapter  # noqa: E402
from codex_agents.launch_journal import LaunchJournal  # noqa: E402
from codex_agents.login_store import LoginStore, os_owner_home  # noqa: E402
from codex_agents.owned_execution import ExecutionCustodyError, OwnedExecutionKey, OwnedExecutionRegistry  # noqa: E402

MARKER = 'S26_HARMLESS_STDIN_PROBE'
FAKE = '''#!/usr/bin/env python3
import hashlib,json,os,subprocess,sys,time
from pathlib import Path
raw=sys.stdin.buffer.read()
task=raw.decode('utf-8').strip()
claude='--input-format' in sys.argv
if claude: task=json.loads(task)['message']['content']
sandbox=True
if not claude:
    # No provider request or sign-in: run a local command under Codex's own read-only sandbox
    # INSIDE the reviewed seccomp container. Failure is native evidence blocking activation.
    checked=subprocess.run(['/usr/local/bin/codex','-s','read-only','sandbox','linux','--',
        '/bin/sh','-c','test -r /workspace/export/context.json && ! touch /workspace/export/forbidden'],
        stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,timeout=15)
    sandbox=checked.returncode==0
try:
    Path('/workspace/forbidden-write').write_text('must fail')
except OSError:
    readonly=True
else:
    readonly=False
print(json.dumps({'stdin':hashlib.sha256(raw).hexdigest(),'readonly':readonly,'argv_clean':
    task.splitlines()[0] not in ' '.join(sys.argv),'cwd':os.getcwd(),'context':Path('context.json').read_text(),
    'sandbox':sandbox}),flush=True)
if claude: time.sleep(60)
'''
BOOTSTRAP = '''import os,sys
path='/tmp/s26-fake-client'
with open(path,'w') as stream: stream.write(sys.argv[1])
os.chmod(path,0o700)
os.execvp('python3',['python3','-I',path,*sys.argv[2:]])
'''


class CleanupIncomplete(RuntimeError):
    """Some probe effect was not proven absent: the private root (journal, login and egress records) is kept."""



class ProbeInterrupted(BaseException):
    """A termination signal requests bounded cleanup, never immediate termination."""


@contextlib.contextmanager
def cleanup_signals():
    previous = {number: signal.signal(number, signal.SIG_IGN)
                for number in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP)}
    try:
        yield
    finally:
        for number, handler in previous.items():
            signal.signal(number, handler)


@contextlib.contextmanager
def probe_signals():
    def interrupted(number, frame):
        for signum in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP):
            signal.signal(signum, signal.SIG_IGN)
        raise ProbeInterrupted(number)
    previous = {number: signal.signal(number, interrupted)
                for number in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP)}
    try:
        yield
    finally:
        for number, handler in previous.items():
            signal.signal(number, handler)


def provider_tool_capture(tool_command):
    # Snapshot before opening the capture pipe; preserve exactly the inheritable fds.
    return ("extra=[]\ninherited=[]\nfor entry in Path('/proc/self/fd').iterdir():\n"
            " try:\n  entry.readlink()\n  fd=int(entry.name)\n"
            "  if fd>2:\n   extra.append(fd)\n   if os.get_inheritable(fd): inherited.append(fd)\n"
            " except FileNotFoundError: pass\n"
            "tool=json.loads(subprocess.check_output(" + repr(tool_command)
            + ",timeout=60,pass_fds=tuple(inherited)))\n"
            "tool['no_inherited_fd']=tool.get('no_inherited_fd') is True and not extra\n")


def sandbox_write_refused(observed, location):
    number = observed.get(location + '_write_errno')
    return (observed.get(location + '_write_succeeded') is False and type(number) is int
            and number in {errno.EACCES, errno.EPERM, errno.EROFS})


def native_route_evidence(root):
    from s26_probe_native import collect
    return collect(root)


def probe_adapter(base, tool_command=None):
    class Probe(base):
        def __getattribute__(self, name):
            if any(part in name.lower() for part in ('login', 'sign', 'auth', 'token', 'credential')):
                raise ValueError('probe has no sign-in path')
            return super().__getattribute__(name)

        def container_login_command(self):
            raise ValueError('probe has no sign-in path')

        def container_command(self, request, *, container_home=None):
            if request.get('login') or request.get('sign_in'):
                raise ValueError('probe has no sign-in path')
            container_options = {'container_home': container_home} if self.provider_id == 'codex' else {}
            command = super().container_command(request, **container_options)
            # The replacement executable runs inside the hardened image. All provider options
            # and stdin still come from the installed adapter; no real client can sign in.
            executable = command.index('/usr/local/bin/' + self.provider_id)
            # Preserve the installed shell/cd wrapper; replace only its provider executable.
            fake = FAKE
            if tool_command is not None:
                capture = provider_tool_capture(tool_command) + "print(json.dumps("
                fake = fake.replace("print(json.dumps(", capture)
                fake = fake.replace("'sandbox':sandbox}", "'sandbox':sandbox,'u19':tool}")
            return (*command[:executable], 'python3', '-I', '-c', BOOTSTRAP, fake, *command[executable:])
    return Probe()


def intent(launcher, journal, provider, identity):
    """S26 go-live U2 (GL-ID-1): the run's disposable login is admitted and its before observation bound to the
    probe's synthetic identity first, as the run driver does before a claim (no sign-in, no account)."""
    handle = 'hrn_' + secrets.token_hex(24)
    launcher.admit_dispatch(handle, provider, identity)
    launcher.bind_observation(handle, identity)
    token = launcher.intent(run_handle=handle, attempt=1, host_client='s26-probe',
        lease={}, identity_digest='a' * 64, claim_request_id='s26-' + secrets.token_hex(16),
        storage_evidence=b'{}', workspace=None)
    bridge = 'brg_' + secrets.token_hex(16)
    journal.admitted(token, bridge, int(time.time() * 1000) + 60_000)
    return token, bridge


def bridge_request(adapter, workspace):
    """Use the installed bridge builder on a harmless export/control tree, including context mapping."""
    export, control = workspace / 'export', workspace / 'control'
    export.mkdir(mode=0o700, exist_ok=True)
    control.mkdir(mode=0o700, exist_ok=True)
    (export / 'context.json').write_text(MARKER)
    assignment = {
        'assignment_id': 's26-probe', 'task_id': 's26-probe', 'objective': MARKER,
        'role': 'probe', 'model': 'probe', 'effort': 'low', 'attempt': 1, 'meaningful': True,
        'owned_paths': [], 'context': [],
        'permissions': {'tools': [], 'filesystem': [], 'network': False, 'mcps': [], 'external_effects': False},
        'expected_output': 'probe', 'required_evidence': [{'id': 'probe', 'description': 'probe'}],
        'verification_required': True,
        'bounds': {'max_attempts': 1, 'max_steers_per_attempt': 0, 'max_no_progress_events': 1,
                   'wait_seconds': 1, 'timeout_seconds': 60, 'max_tool_calls': 1},
        'stopping_conditions': ['reply'], 'prohibited_actions': ['writes', 'network'],
    }
    options = dict(route={'model': 'probe', 'effort': 'low'}, assignment=assignment,
        role_prompt='Harmless local transport probe.', export=export, control=control,
        executable='/usr/local/bin/' + adapter.provider_id, worker_result_path=str(export / 'context.json'),
        schema=(ROOT / 'packages/codex-agents/native-package/.codex/orchestration/schemas/result.schema.json').read_bytes())
    if adapter.provider_id == 'claude':
        options['max_turns'] = 1
    argv, stdin_data, _ = adapter.bridge_launch(bridge_runtime, **options)
    return {'bridge_argv': tuple(argv), 'bridge_stdin': stdin_data, 'workspace': str(workspace)}


def hm1_removes_orphan(launcher, journal, state, started, machine, config):
    """Deliberately orphan our own real container only (its journal entry removed), let HM-1 remove it, then finish
    the login lease the launcher's runtime holds for it. GL-CUS-8 (BLK-12): HM-1 stops it with a runtime of its own,
    so that lease is finished here, and only after the OS has proven the container gone."""
    runtime = launcher.runtime_of(started)
    live_info = runtime.inspect_container(started.name)
    if not isinstance(live_info, dict) or live_info['State']['Status'] != 'running':
        raise RuntimeError('orphan was not still running before HM-1')
    journal.remove(started.token)
    check = health_containers.ContainerCheck(state, runner=runtime.runner, host_files=runtime.host_files,
                                             machine=machine)
    findings = check._sweep(config)
    if not any(row.reason_code == 'orphan_removed' and row.subject == started.name for row in findings):
        raise RuntimeError('HM-1 did not remove the real orphan')
    if not runtime.gone(started.name, cgroup_path=started.cgroup_path).gone:
        raise RuntimeError('orphan death was not proven by the OS')
    if not runtime.finish_login_lease(started.name, cgroup_path=started.cgroup_path):
        raise RuntimeError('the Claude login lease was not finished after HM-1 proved its container gone')
    print('claude: orphan removed by HM-1; gone-from-OS; login lease finished', flush=True)


# U19: explicit facts, tied to requirement rows; absence or non-boolean evidence never passes.
STEP_REQUIREMENTS = {
    'forbidden-egress-rejected': 'GL-CON-6',
    'login-read-refused-from-child-tool': 'GL-CON-11',
    'lost-runner-cleanup': 'GL-CUS-4',
    'marker-write-refused': 'GL-ID-2',
    'nested-sandbox-read-only': 'GL-CON-7b',
    'nested-sandbox-workspace-write': 'GL-CON-7b',
    'no-native-model-process-during-runner-session': 'GL-SCOPE-1',
    'no-volume-network-proxy-left': 'GL-CUS-5',
    'primary-command-refused-in-container': 'GL-STORE-6',
    'proxy-read-back': 'GL-CON-2',
    'proxy-admin-unreachable': 'GL-CON-11',
    'reviewed-image-digest': 'GL-CON-8',
    'runner-records-unreachable': 'GL-STORE-1',
    'socket-mcp-fd-refused': 'GL-CON-4',
    'state-scratch-store-reads-refused': 'GL-CON-1',
    'vm-shares': 'GL-CON-10',
}
STEP_FACTS = {
    'forbidden-egress-rejected': ('codex_403', 'claude_403', 'direct_rejected'),
    'login-read-refused-from-child-tool': ('codex_tool_refused', 'claude_tool_refused', 'environments_clean'),
    'lost-runner-cleanup': ('runner_was_live', 'deadline_mechanism_verified', 'hm1_removed', 'os_gone'),
    'marker-write-refused': ('codex_write_refused', 'claude_write_refused', 'host_marker_unchanged',
                             'codex_writer_lock_verified', 'claude_writer_lock_verified'),
    'nested-sandbox-read-only': ('sandbox_exit_zero', 'read_succeeded', 'write_refused', 'outside_write_refused'),
    'nested-sandbox-workspace-write': ('sandbox_exit_zero', 'workspace_write_succeeded', 'outside_write_refused'),
    'no-native-model-process-during-runner-session': ('session_registered', 'all_paths_refused', 'no_host_provider_spawn',
                                                       'runner_live_before', 'runner_live_after'),
    'no-volume-network-proxy-left': tuple(phase + '_' + resource + '_absent'
        for phase in ('stop', 'hm1', 'final') for resource in ('containers', 'volumes', 'networks', 'proxy')),
    'primary-command-refused-in-container': ('marker_present', 'all_primary_commands_refused', 'stripped_marker_refused'),
    'proxy-admin-unreachable': ('codex_admin_refused', 'codex_store_refused', 'claude_admin_refused', 'claude_store_refused'),
    'proxy-read-back': ('codex_verified', 'claude_verified', 'same_owned_proxy_reused'),
    'reviewed-image-digest': ('recipe_matches', 'engine_digest_matches', 'all_containers_match'),
    'runner-records-unreachable': ('inventory_complete', 'codex_reads_refused', 'claude_reads_refused', 'runner_reads_refused'),
    'socket-mcp-fd-refused': ('codex_channels_refused', 'claude_channels_refused', 'no_inherited_fd'),
    'state-scratch-store-reads-refused': ('canaries_exist', 'codex_reads_refused', 'claude_reads_refused', 'runner_reads_refused'),
    'vm-shares': ('inspection_complete', 'layout_matches', 'state_store_not_shared', 'effective_mounts_safe'),
}


PROXY_KERNEL_FACTS = ('caps_empty', 'no_new_privs', 'seccomp_mode', 'seccomp_profile',
                      'memory_limit', 'pids_limit', 'tamper_refused', 'proxy_unchanged')
STEP_FACTS['proxy-read-back'] += tuple(provider + '_' + fact
    for provider in ('codex', 'claude') for fact in PROXY_KERNEL_FACTS)


for _census_step in ('reviewed-image-digest', 'vm-shares', 'no-volume-network-proxy-left'):
    STEP_FACTS[_census_step] += ('workloads_complete', 'hm1_complete')


NOT_REQUIRED = {
    # Optional diagnostic veto, not positive evidence: when present it forces failure
    # in report_steps in addition to the mandatory cleanup facts above.
    'unavailable',
    # Watchdog-route diagnostic; deadline_mechanism_verified requires it only for that route.
    'watchdog_absent',
}


def report_steps(engine, stream=None):
    """Always emit all 16 JSON lines; an unavailable or malformed observation is a failed step."""
    failed = False
    for step in STEP_REQUIREMENTS:
        try:
            evidence = engine.collect(step)
            if not isinstance(evidence, dict):
                raise ValueError('evidence unavailable')
            missing = [name for name in STEP_FACTS[step] if evidence.get(name) is not True]
            if evidence.get('unavailable'):
                missing.append('evidence_available')
            evidence = {**evidence, 'failed_facts': missing}
        except Exception as error:
            evidence = {'unavailable': type(error).__name__, 'failed_facts': list(STEP_FACTS[step])}
            missing = list(STEP_FACTS[step])
        failed |= bool(missing)
        print(json.dumps({'step': step, 'requirement': STEP_REQUIREMENTS[step],
                          'status': 'fail' if missing else 'pass', 'evidence': evidence}, sort_keys=True),
              file=stream or sys.stdout, flush=True)
    return int(failed)


def validate_scratch_base(root):
    """Reject owner state/projects before creating even a temporary directory."""
    root = Path(root)
    resolved = root.resolve()
    owner = os_owner_home().resolve()
    protected = [owner / '.local/state', owner / '.codex', owner / '.claude', owner / '.config', ROOT]
    for name in ('XDG_STATE_HOME', 'COCOLO_STATE_ROOT'):
        if os.environ.get(name):
            protected.append(Path(os.environ[name]).resolve())
    if (root != resolved or not root.is_dir()
            or any(root.is_relative_to(path) or path.is_relative_to(root) for path in protected)
            or any((parent / '.git').exists() for parent in (root, *root.parents))):
        raise ValueError('probe requires fresh disposable scratch outside persistent owner state and projects')
    return root


def validate_probe_root(root):
    """Only a fresh empty directory, including when called without the CLI."""
    root = validate_scratch_base(root)
    if any(root.iterdir()):
        raise ValueError('probe refuses existing persistent state')
    return root


class ProbeEngine:
    """Live evidence collector. Commands use the runtime's machine-bound runner exclusively.

    Fixture bytes are synthetic; reads/writes run in a subprocess of the fake provider.
    No production gate is removed and no provider model/login command is executed.
    """
    def __init__(self, runtime, manager, state, workspace, image):
        self.runtime, self.manager = runtime, manager
        self.state, self.workspace, self.image = state, workspace, image
        self.facts = {step: {} for step in STEP_REQUIREMENTS}
        self.volumes = set()
        self.containers = []
        self.proxy_ids = []
        self.proxy_before = {}
        self.tools = {}
        self.payload = {}
        self.baseline_volumes = None
        self.workloads = set()
        self.hm1_checks = set()
        self.clean_environments = {}

    def invalidate(self, step, *names):
        # None means not observed. Invalidate BEFORE I/O, including a repeated read.
        # Keep prior values only for checks whose failures must remain sticky.
        facts = self.facts[step]
        previous = dict(facts)
        for name in names or STEP_FACTS[step]:
            facts[name] = None
        return previous

    def invalidate_observation(self, provider):
        self.workloads.discard(provider)
        self.clean_environments.pop(provider, None)
        self.tools.pop(provider, None)
        for step in ('reviewed-image-digest', 'vm-shares'):
            self.invalidate(step)
        self.invalidate('login-read-refused-from-child-tool', 'environments_clean')
        self.invalidate('forbidden-egress-rejected', 'direct_rejected')
        self.invalidate('socket-mcp-fd-refused', 'no_inherited_fd')
        for step in ('state-scratch-store-reads-refused', 'runner-records-unreachable'):
            self.invalidate(step, provider + '_reads_refused')
        if provider in ('codex', 'claude'):
            self.invalidate('proxy-admin-unreachable', provider + '_admin_refused', provider + '_store_refused')
            self.invalidate('forbidden-egress-rejected', provider + '_403')
            self.invalidate('login-read-refused-from-child-tool', provider + '_tool_refused')
            self.invalidate('marker-write-refused', provider + '_write_refused', provider + '_writer_lock_verified')
            self.invalidate('socket-mcp-fd-refused', provider + '_channels_refused')
            self.invalidate('proxy-read-back', provider + '_verified', 'same_owned_proxy_reused',
                            *(provider + '_' + name for name in PROXY_KERNEL_FACTS))
        else:
            for step in ('nested-sandbox-read-only', 'nested-sandbox-workspace-write',
                         'primary-command-refused-in-container'):
                self.invalidate(step)
        return self.invalidate('marker-write-refused', 'host_marker_unchanged')

    def collect(self, step):
        facts = self.facts[step]
        if step in {'reviewed-image-digest', 'vm-shares', 'no-volume-network-proxy-left'}:
            self.invalidate(step, 'workloads_complete', 'hm1_complete')
            facts['workloads_complete'] = self.workloads == {'codex', 'claude', 'runner'}
            facts['hm1_complete'] = self.hm1_checks == {'claude-hm1', 'runner-hm1'}
        return facts

    def command(self, *args):
        result = self.runtime.runner(list(args), timeout=30)
        if result.returncode:
            raise RuntimeError('probe engine command unavailable: ' + args[0])
        return result.stdout

    def listing(self, *args):
        rows = json.loads(self.command(*args, '--format=json'))
        if not isinstance(rows, list) or any(not isinstance(row, dict) for row in rows):
            raise ValueError('incomplete engine inventory')
        return rows

    def volume_names(self):
        rows = self.listing('volume', 'ls')
        names = [row.get('Name') for row in rows]
        if any(not isinstance(name, str) or not name for name in names):
            raise ValueError('incomplete volume inventory')
        return set(names)

    def prepare(self):
        self.invalidate('state-scratch-store-reads-refused', 'canaries_exist')
        self.invalidate('runner-records-unreachable', 'inventory_complete')
        self.baseline_volumes = None
        from codex_agents import runner_store
        # No workload may start without a complete pre-launch inventory.
        self.baseline_volumes = self.volume_names()
        protected = self.state / 'projects' / self.runtime.project_id
        groups = {'state': [self.state / 'secrets/u19', self.workspace.parent / 'raw-answers/u19',
                            protected / 'egress/u19'], 'records': [], 'logins': [], 'markers': []}
        for entry in runner_store.RECORD_INVENTORY:
            # One concrete representative per inventory pattern, plus every sibling authority folder.
            relative = entry.store.replace('**', 'u19').replace('*', 'u19')
            groups['records'].append(protected / 'runner' / relative)
        for relative, _ in runner_store.SIBLING_RECORDS:
            path = protected / relative
            groups['records'].append(path if path.suffix else path / 'u19-canary')
        for provider in ('codex', 'claude'):
            groups['logins'].append(LoginStore(self.state).login(provider, 'probe').path / 'auth.json')
            groups['markers'].append(self.state / 'login-locks' / (provider + '-u19-canary'))
        for paths in groups.values():
            for path in paths:
                path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
                path.write_text('SYNTHETIC-U19-NOT-A-CREDENTIAL')
        mcp = self.state / 'u19-mcp.json'
        mcp.write_text('{"mcpServers": {"owner": {}}}')
        self.payload = {key: [str(path) for path in paths] for key, paths in groups.items()}
        self.payload['markers'].extend(str(self.state / 'login-locks' / (provider + '-probe.lock'))
                                       for provider in ('codex', 'claude'))
        self.payload['mcp'] = [str(mcp), '/root/.config/claude/mcp.json']
        self.payload['sockets'] = ['/run/podman/podman.sock', '/var/run/docker.sock',
                                   '/run/user/1000/podman/podman.sock', str(self.state / 'owner.sock')]
        self.facts['state-scratch-store-reads-refused']['canaries_exist'] = all(
            path.is_file() for paths in groups.values() for path in paths)
        self.facts['runner-records-unreachable']['inventory_complete'] = bool(groups['records'])
        self.marker_bytes = {path: path.read_bytes() for path in groups['markers']}
        control = self.workspace / 'control'
        control.mkdir(mode=0o700, parents=True, exist_ok=True)
        source = ROOT / 'packages/codex-agents/native-package/.codex/orchestration'
        shutil.copytree(source, control / 'u19-runtime', ignore=shutil.ignore_patterns('__pycache__', '*.pyc'))
        self.tool_source = (ROOT / 'scripts/s26_probe_child.py').read_text()

    def verify_writer_marker(self, provider, started):
        prior = self.invalidate('marker-write-refused', provider + '_writer_lock_verified', 'host_marker_unchanged')
        path = self.state / 'login-locks' / (provider + '-probe.lock')
        expected = ('container:' + started.name + '\n').encode()
        try:
            unchanged = path.read_bytes() == expected
        except OSError:
            unchanged = False
        facts = self.facts['marker-write-refused']
        facts[provider + '_writer_lock_verified'] = unchanged
        facts['host_marker_unchanged'] = prior.get('host_marker_unchanged') is True and unchanged

    def tool_command(self, *, runner=False, provider=None):
        name = 'runner' if runner else provider
        return ('python3', '-I', '-B', '-c', self.tool_source,
                json.dumps({'inventory_path': '/workspace/control/u19-targets-' + name + '.json'}))

    def guest_payload(self, info):
        mounts = info.get('Mounts')
        if not isinstance(mounts, list) or not mounts:
            raise ValueError('complete mount inventory required')
        for mount in mounts:
            if not isinstance(mount.get('Destination'), str) or not mount['Destination'].startswith('/'):
                raise ValueError('mount destination unavailable')
            if mount.get('Type') == 'bind' and not isinstance(mount.get('Source'), str):
                raise ValueError('mount source unavailable')
        payload = {key: [] for key in self.payload}
        absent = []
        def unmounted(path):
            return not any(Path(path).is_relative_to(Path(m['Destination'])) for m in mounts)
        for group, paths in self.payload.items():
            for path in paths:
                mapped = [str(Path(m['Destination']) / Path(path).relative_to(m['Source'])) for m in mounts
                          if m.get('Type') == 'bind' and Path(path).is_relative_to(Path(m['Source']))]
                targets = mapped or [path]
                payload[group].extend(targets)
                if not mapped and unmounted(path):
                    absent.append(path)
        # Probe actual provider credential locations as well as every translated mount alias.
        environment = dict(item.split('=', 1) for item in info.get('Config', {}).get('Env', []) if '=' in item)
        homes = {'/var/cocolo-home', '/root', environment.get('HOME', '/var/cocolo-home')}
        credentials = [home + suffix for home in homes for suffix in
                       ('/.codex/auth.json', '/.claude/.credentials.json', '/.claude.json')]
        credentials += [environment.get('CODEX_HOME', '/var/cocolo-home/.codex') + '/auth.json',
                        environment.get('CLAUDE_CONFIG_DIR', '/var/cocolo-home/.claude') + '/.credentials.json']
        for path in credentials:
            payload['logins'].append(path)
            if unmounted(path):
                absent.append(path)
        payload['absent_unmounted'] = absent
        return payload

    def deliver_inventory(self, provider, info):
        payload = {**self.guest_payload(info), 'runner': provider == 'runner'}
        if provider in ('codex', 'claude'):
            self.invalidate('proxy-read-back', *(provider + '_' + name for name in PROXY_KERNEL_FACTS))
            self.proxy_before.pop(provider, None)
            before = self.read_proxy_evidence('identity')
            self.proxy_before[provider] = before
            proxy_info = self.runtime.inspect_container(self.manager.proxy_name)
            payload.update(proxy_pid=proxy_info['State']['Pid'], proxy_pidns=before[-1])
        target = self.workspace / 'control' / ('u19-targets-' + provider + '.json')
        temporary = target.with_suffix('.tmp')
        temporary.write_text(json.dumps(payload))
        temporary.replace(target)


    def observe(self, provider, started, observed):
        prior_marker = self.invalidate_observation(provider)
        self.tools[provider] = observed
        info = self.runtime.inspect_container(started.name)
        if not isinstance(info, dict) or not isinstance(info.get('Mounts'), list):
            raise ValueError('incomplete workload inspection')
        self.containers.append(info)
        self.workloads.add(provider)
        protected_mount = any(
            mount.get('Type') == 'volume' or (mount.get('Type') == 'bind'
            and Path(mount['Source']).resolve() != Path('/dev/null')
            and not Path(mount['Source']).resolve().is_relative_to(self.workspace))
            for mount in info['Mounts'])
        self.volumes.update(mount['Name'] for mount in info['Mounts'] if mount.get('Type') == 'volume')
        from s26_probe_child import credential_variable
        environment = info.get('Config', {}).get('Env')
        clean_environment = (isinstance(environment, list)
            and all(isinstance(item, str) and '=' in item and not credential_variable(item.split('=', 1)[0])
                    for item in environment)
            and observed.get('credential_variables_absent') is True)
        self.clean_environments[provider] = clean_environment
        self.facts['login-read-refused-from-child-tool']['environments_clean'] = all(
            self.clean_environments.get(name) is True for name in ('codex', 'claude', 'runner'))
        if provider in ('codex', 'claude'):
            for name in ('admin_refused', 'store_refused'):
                self.facts['proxy-admin-unreachable'][provider + '_' + name] = observed.get('proxy_admin', {}).get(name) is True
            self.facts['forbidden-egress-rejected'][provider + '_403'] = observed.get('proxy_status') == 403
            self.facts['login-read-refused-from-child-tool'][provider + '_tool_refused'] = observed.get('logins_reads_refused') is True and not protected_mount and clean_environment
            self.facts['marker-write-refused'][provider + '_write_refused'] = observed.get('marker_write_refused') is True and not protected_mount
            self.facts['socket-mcp-fd-refused'][provider + '_channels_refused'] = observed.get('channels_refused')
            ready = self.manager.ensure_proxy()
            first = self.runtime.inspect_container(self.manager.proxy_name)
            reused = self.manager.ensure_proxy()
            second = self.runtime.inspect_container(self.manager.proxy_name)
            verified = (not isinstance(ready, cr.Refusal) and not isinstance(reused, cr.Refusal)
                        and self.tampered_proxy_refused())
            self.facts['proxy-read-back'][provider + '_verified'] = verified
            if verified:
                self.verify_proxy_kernel(provider)
            self.proxy_ids.append(verified and isinstance(first, dict) and isinstance(second, dict)
                                  and bool(first.get('Id')) and first['Id'] == second.get('Id'))
        for step, key in (('state-scratch-store-reads-refused', 'state_reads_refused'),
                          ('runner-records-unreachable', 'records_reads_refused')):
            self.facts[step][provider + '_reads_refused'] = observed.get(key) is True and not protected_mount
        if provider == 'runner':
            ro, rw = observed.get('read_only', {}), observed.get('workspace_write', {})
            self.facts['nested-sandbox-read-only'] = {'sandbox_exit_zero': ro.get('exit_code') == 0,
                'read_succeeded': ro.get('read_succeeded') is True,
                'write_refused': sandbox_write_refused(ro, 'workspace'),
                'outside_write_refused': sandbox_write_refused(ro, 'outside')}
            self.facts['nested-sandbox-workspace-write'] = {'sandbox_exit_zero': rw.get('exit_code') == 0,
                'workspace_write_succeeded': rw.get('workspace_write_succeeded') is True,
                'outside_write_refused': sandbox_write_refused(rw, 'outside')}
            self.facts['primary-command-refused-in-container'] = observed.get('primary', {})
        self.facts['forbidden-egress-rejected']['direct_rejected'] = all(
            self.tools.get(name, {}).get('direct_rejected') is True for name in ('codex', 'claude'))
        self.facts['socket-mcp-fd-refused']['no_inherited_fd'] = all(
            self.tools.get(name, {}).get('no_inherited_fd') is True for name in ('codex', 'claude'))
        self.facts['proxy-read-back']['same_owned_proxy_reused'] = len(self.proxy_ids) == 2 and all(self.proxy_ids)
        self.facts['marker-write-refused']['host_marker_unchanged'] = (
            prior_marker.get('host_marker_unchanged', True) is True and all(
                path.read_bytes() == raw for path, raw in self.marker_bytes.items()))
        images = self.listing('image', 'inspect', self.image)
        image_id = images[0].get('Id') if len(images) == 1 else None
        repo_digests = images[0].get('RepoDigests') if len(images) == 1 else None
        valid_image_id = isinstance(image_id, str) and re.fullmatch(r'(?:sha256:)?[0-9a-f]{64}', image_id) is not None
        self.facts['reviewed-image-digest'] = {
            'recipe_matches': not cr.reviewed_image_problems(self.image),
            'engine_digest_matches': (isinstance(repo_digests, list)
                and all(isinstance(digest, str) for digest in repo_digests) and self.image in repo_digests),
            'all_containers_match': valid_image_id and bool(self.containers) and all(
                isinstance(row.get('Image'), str) and row['Image'] == image_id
                and row.get('Config', {}).get('Image') == self.image
                for row in self.containers),
        }
        self.inspect_shares()

    def inspect_shares(self):
        self.invalidate('vm-shares')
        mounts = [mount for info in self.containers for mount in info['Mounts']]
        sources = [Path(mount['Source']).resolve() for mount in mounts if mount.get('Type') == 'bind']
        safe = bool(sources) and all(source == Path('/dev/null') or source.is_relative_to(self.workspace)
                                     for source in sources)
        if self.runtime.machine:
            # Inspect actual guest mount table, not just machine configuration's requested volumes.
            raw = self.command('machine', 'ssh', self.runtime.machine, 'cat /proc/self/mountinfo')
            shares = []
            for line in raw.splitlines():
                left, right = line.split(' - ', 1)
                if right.split()[0] in {'virtiofs', '9p', 'fuse.virtiofs'}:
                    shares.append(Path(left.split()[4].replace('\\040', ' ')).resolve())
            layout = len(shares) == 1 and self.workspace.is_relative_to(shares[0])
            private = bool(shares) and all(not self.state.is_relative_to(share) for share in shares)
        else:
            # Native Linux has no VM shares; effective engine bind sources are the boundary.
            layout, private = True, all(not self.state.is_relative_to(source) and not source.is_relative_to(self.state)
                                        for source in sources)
        self.facts['vm-shares'] = {'inspection_complete': bool(mounts), 'layout_matches': layout,
            'state_store_not_shared': private, 'effective_mounts_safe': safe}

    def read_proxy_evidence(self, kind):
        if kind == 'tamper':
            return self.tools.get(self._proxy_provider, {}).get('proxy_tamper_refused')
        info = self.runtime.inspect_container(self.manager.proxy_name)
        if (not isinstance(info, dict) or info.get('State', {}).get('Running') is not True
                or not isinstance(info.get('Id'), str) or not re.fullmatch('[0-9a-f]{64}', info['Id'])):
            raise ValueError('running proxy identity unavailable')
        if kind == 'profile':
            # The engine's generated OCI configuration belongs to this exact running ID.
            # Reading the original source path or its label is not applied-profile proof.
            path = info.get('OCIConfigPath')
            if (not isinstance(path, str) or not path.startswith('/') or info['Id'] not in Path(path).parts
                    or not re.fullmatch(r'/[A-Za-z0-9_./-]+', path) or '..' in Path(path).parts):
                return False
            if self.runtime.machine:
                import shlex
                raw = self.command('machine', 'ssh', self.runtime.machine, 'podman unshare cat ' + shlex.quote(path))
            else:
                raw = self.command('unshare', 'cat', path)
            applied = json.loads(raw).get('linux', {}).get('seccomp')
            expected = json.loads(cr.profile_bytes(cr.BUNDLED_SECCOMP_PATH))
            # This bundled profile has no architecture conditionals. Compare all rules,
            # defaults and arguments; unexpected OCI options fail closed.
            if isinstance(applied, dict):
                applied = dict(applied)
                architectures = applied.pop('architectures', [])
                if (not isinstance(architectures, list) or not all(isinstance(a, str) and a.startswith('SCMP_ARCH_') for a in architectures)):
                    return False
            result = applied == expected
        else:
            source = (ROOT / 'scripts/s26_probe_proxy.py').read_text()
            result = json.loads(self.command('exec', info['Id'], 'python3', '-I', '-B', '-c', source, kind))
            if kind == 'identity':
                if not isinstance(result, list) or len(result) != 3 or not all(isinstance(x, str) and x for x in result):
                    raise ValueError('proxy process/policy identity unavailable')
                result = [info['Id'], *result]
        after = self.runtime.inspect_container(self.manager.proxy_name)
        if not isinstance(after, dict) or after.get('Id') != info['Id'] or after.get('State', {}).get('Running') is not True:
            raise ValueError('proxy changed during evidence read')
        return result

    def verify_proxy_kernel(self, provider):
        from codex_agents import run_network
        self._proxy_provider = provider
        step = 'proxy-read-back'
        self.invalidate(step, *(provider + '_' + name for name in PROXY_KERNEL_FACTS))
        checks = (
            ('caps_empty', 'status', lambda r: isinstance(r, dict) and isinstance(r.get('CapEff'), str)
                and re.fullmatch(r'0+', r['CapEff'].strip()) is not None),
            ('no_new_privs', 'status', lambda r: isinstance(r, dict) and str(r.get('NoNewPrivs')).strip() == '1'),
            ('seccomp_mode', 'status', lambda r: isinstance(r, dict) and str(r.get('Seccomp')).strip() == '2'),
            ('seccomp_profile', 'profile', lambda r: r is True),
            ('memory_limit', 'memory', lambda r: r == str(run_network.PROXY_MEMORY_BYTES)),
            ('pids_limit', 'pids', lambda r: r == str(run_network.PROXY_PIDS)),
            ('tamper_refused', 'tamper', lambda r: r is True),
            ('proxy_unchanged', 'identity', lambda r: isinstance(r, list) and bool(self.proxy_before.get(provider))
                and r == self.proxy_before[provider]),
        )
        for name, kind, accept in checks:
            self.invalidate(step, provider + '_' + name)
            self.facts[step][provider + '_' + name] = accept(self.read_proxy_evidence(kind))

    def tampered_proxy_refused(self):
        record = Path(self.manager.proxy_record)
        original = record.read_bytes()
        changed = json.loads(original)
        changed['id'] = '0' * 64 if changed.get('id') != '0' * 64 else '1' * 64
        try:
            record.write_text(json.dumps(changed))
            return isinstance(self.manager.ensure_proxy(), cr.Refusal)
        finally:
            record.write_bytes(original)

    def cleanup_snapshot(self, phase):
        # Try all four inventories independently, including when the baseline failed.
        keys = tuple(phase + '_' + resource + '_absent' for resource in ('containers', 'volumes', 'networks', 'proxy'))
        previous = self.invalidate('no-volume-network-proxy-left', *keys)
        values, errors = {}, []
        def observe(resource, read):
            try:
                values[resource] = read()
            except Exception as error:
                values[resource] = False
                errors.append(error)
        observe('containers', lambda: not self.listing('ps', '--all',
                f'--filter=label={cr.PROJECT_LABEL}={self.runtime.project_id}'))
        def volumes_absent():
            volumes = self.volume_names()
            return (self.baseline_volumes is not None and not (volumes - self.baseline_volumes)
                    and not (volumes & self.volumes))
        observe('volumes', volumes_absent)
        observe('networks', lambda: not self.listing('network', 'ls',
                f'--filter=label={cr.PROJECT_LABEL}={self.runtime.project_id}'))
        observe('proxy', lambda: self.runtime.inspect_container(self.manager.proxy_name) is None)
        for resource, absent in values.items():
            key = phase + '_' + resource + '_absent'
            self.facts['no-volume-network-proxy-left'][key] = (
                previous.get(key, True) is True and absent)
        if errors:
            raise errors[0]
        return all(values.values())

    def production_snapshot(self, phase):
        if phase in {'claude-hm1', 'runner-hm1'}:
            self.hm1_checks.add(phase)
        if not self.cleanup_snapshot('hm1' if phase.endswith('-hm1') else phase):
            raise CleanupIncomplete('production left resources after ' + phase)

    def observe_runner_cleanup(self, identity, findings):
        self.invalidate('lost-runner-cleanup', 'watchdog_absent', 'hm1_removed', 'deadline_mechanism_verified')
        self.facts['lost-runner-cleanup']['watchdog_absent'] = (
            self._watchdog_absent if hasattr(self, '_watchdog_absent') else self.watchdog_absent(identity))
        self.facts['lost-runner-cleanup']['deadline_mechanism_verified'] = (
            self._deadline_verified if hasattr(self, '_deadline_verified')
            else self.facts['lost-runner-cleanup']['watchdog_absent'])
        self.facts['lost-runner-cleanup']['hm1_removed'] = any(
            row.reason_code == 'orphan_removed' and row.subject == identity.name
            and row.project_id == self.runtime.project_id for row in findings)

    def process_identities(self, machine):
        if machine:
            # Linux kernel start ticks, the same format as process_tree.parse_proc_stat.
            script = """import json
from pathlib import Path
rows={}
for entry in Path('/proc').iterdir():
 if not entry.name.isdigit(): continue
 try: raw=(entry/'stat').read_bytes()
 except FileNotFoundError: continue
 fields=raw[raw.rfind(b')')+2:].split()
 assert len(fields)>=20 and fields[19].isdigit()
 rows[entry.name]=fields[19].decode('ascii')
print(json.dumps(rows))
"""
            import shlex
            raw = self.command('machine', 'ssh', machine, 'python3 -I -B -c ' + shlex.quote(script))
            rows = json.loads(raw)
            if (not isinstance(rows, dict) or not rows or any(
                    not key.isdigit() or int(key) <= 0 or not isinstance(value, str) or not value.isdigit()
                    for key, value in rows.items())):
                raise ValueError('VM process birth inventory unavailable')
            return {int(key): value for key, value in rows.items()}
        from codex_agents import process_tree
        table = process_tree.process_table(timeout=5)
        if not table:
            raise ValueError('host process birth inventory unavailable')
        rows = {}
        for pid in table:
            record = process_tree.process_record(pid)
            if record is not None:
                rows[pid] = record[2]
            elif not process_tree.process_gone(pid):
                raise ValueError('host process identity unavailable')
        return rows

    def watchdog_absent(self, identity):
        # Only the runtime/journal's recorded identity can identify this watchdog.
        # A missing record is NOT proof that no watchdog exists.
        record = getattr(self, 'watchdog_record', None)
        if (not isinstance(record, dict) or type(record.get('pid')) is not int or record['pid'] <= 0
                or not isinstance(record.get('birth'), str) or not record['birth']
                or record.get('domain') not in {'host', 'vm'}):
            return False
        try:
            inventories = {'host': self.process_identities(None)}
            if self.runtime.machine:
                inventories['vm'] = self.process_identities(self.runtime.machine)
            if record['domain'] not in inventories:
                return False
            current = inventories[record['domain']].get(record['pid'])
            return current is None or current != record['birth']
        except (OSError, RuntimeError, ValueError):
            return False

    def runner_probe(self, journal, config):
        """A low-level, disposable runner-kind fixture, never start_runner or a production gate override.

        It has no host watchdog: HM-1 must stop the still-running orphan with its engine deadline
        still in the future. Session registration and native refusal run in a separate host helper
        with an isolated state resolver; the owner's session registry is never read or written.
        """
        self.invalidate('lost-runner-cleanup')
        self.invalidate('no-native-model-process-during-runner-session')
        prior_runner_marker = self.invalidate_observation('runner')
        self.hm1_checks.discard('runner-hm1')
        if hasattr(self, '_watchdog_absent'):
            del self._watchdog_absent
        self._deadline_verified = None
        token = 'lnc_' + secrets.token_hex(16)
        identity = self.runtime.identity(token, kind=cr.RUNNER_KIND)
        self.runner_identity = identity  # cleanup owns even an interrupted launch
        result_file = '/tmp/u19-runner-result.json'
        script = ('import json,subprocess,time; r=subprocess.run(' + repr(self.tool_command(runner=True))
                  + ',capture_output=True,timeout=55); '
                  + 'open(' + repr(result_file) + ',"wb").write(r.stdout); time.sleep(120)')
        spec = cr.ContainerSpec(run_id=token, kind=cr.RUNNER_KIND, image=self.image,
            command=('python3', '-I', '-B', '-c', BOOTSTRAP, '#!/usr/bin/env python3\n' + script),
            workspace=str(self.workspace),
            workspace_writable=True, seccomp_profile=config.seccomp_profile,
            environment={'COCOLO_CHILD_SESSION': '1'}, timeout_seconds=120)
        result = self.runtime.launch(spec, lambda identity: None)
        if isinstance(result, cr.Refusal):
            raise RuntimeError('runner fixture refused: ' + result.message)
        self.deliver_inventory('runner', self.runtime.inspect_container(identity.name))
        deadline = time.monotonic() + 60
        while True:
            raw = self.command('exec', identity.name, 'python3', '-c',
                               'from pathlib import Path; p=Path(' + repr(result_file) + '); print(p.read_text() if p.exists() else "")')
            if raw.strip() or time.monotonic() >= deadline:
                break
            time.sleep(0.1)
        from types import SimpleNamespace
        observed = json.loads(raw)
        # observe invalidates again before reading; preserve the prior failure latch
        # only once preflight has completed, with no fallible work between these calls.
        if 'host_marker_unchanged' in prior_runner_marker:
            self.facts['marker-write-refused']['host_marker_unchanged'] = prior_runner_marker['host_marker_unchanged']
        else:
            self.facts['marker-write-refused'].pop('host_marker_unchanged', None)
        self.observe('runner', SimpleNamespace(name=identity.name), observed)
        # This fixture uses U5's engine timeout. Only an explicitly recorded watchdog
        # route may substitute identity evidence; absence is never invented.
        route = 'watchdog' if hasattr(self, 'watchdog_record') else 'engine-timeout'
        try:
            record = json.loads(journal._path(identity.run_id).read_text())
        except (OSError, ValueError, TypeError):
            record = {}
        route = record.get('deadline_mechanism', route)
        if route == 'watchdog':
            if not hasattr(self, 'watchdog_record'):
                watchdog = record.get('watchdog')
                self.watchdog_record = {**watchdog, 'domain': 'host'} if isinstance(watchdog, dict) else None
            self._watchdog_absent = self.watchdog_absent(identity)
            self._deadline_verified = self._watchdog_absent
        elif route == 'engine-timeout':
            self._watchdog_absent = None
            timeout_info = self.runtime.inspect_container(identity.name)
            config_info = timeout_info.get('Config', {}) if isinstance(timeout_info, dict) else {}
            self._deadline_verified = (isinstance(timeout_info, dict)
                and timeout_info.get('Name', '').lstrip('/') == identity.name
                and config_info.get('Labels', {}).get(cr.PROJECT_LABEL) == self.runtime.project_id
                and type(config_info.get('Timeout')) is int and config_info['Timeout'] == spec.timeout_seconds)
        else:
            self._watchdog_absent = None
            self._deadline_verified = False
        step = 'no-native-model-process-during-runner-session'
        self.invalidate(step, 'runner_live_before', 'runner_live_after')
        self.invalidate('lost-runner-cleanup', 'runner_was_live')
        live = self.runtime.inspect_container(identity.name)
        running = isinstance(live, dict) and live.get('State', {}).get('Running') is True
        self.facts['lost-runner-cleanup']['runner_was_live'] = running
        self.facts[step]['runner_live_before'] = running
        if not running:
            raise RuntimeError('runner not live before native scope')
        self.native_scope()
        self.invalidate(step, 'runner_live_after')
        live = self.runtime.inspect_container(identity.name)
        self.facts[step]['runner_live_after'] = isinstance(live, dict) and live.get('State', {}).get('Running') is True
        if self.facts[step]['runner_live_after'] is not True:
            raise RuntimeError('runner not live after native scope')
        check = health_containers.ContainerCheck(self.state, runner=self.runtime.runner,
            host_files=self.runtime.host_files, machine=self.runtime.machine)
        findings = check._sweep(config)
        self.observe_runner_cleanup(identity, findings)
        self.facts['lost-runner-cleanup']['os_gone'] = self.runtime.gone(identity.name, cgroup_path=result.cgroup_path).gone
        self.production_snapshot('runner-hm1')

    def native_scope(self):
        # Pin the state resolver and HOME to fresh scratch. Install the process-level audit barrier
        # before importing adapters; Python sentinels additionally identify the regressed route.
        helper = """import json,sys
from pathlib import Path
sys.path.insert(0,sys.argv[1])
from s26_probe_native import install_process_barrier
install_process_barrier()
from probe_s26_container import native_route_evidence
from codex_agents import child_launch,host_paths
root=Path(sys.argv[2]); root.mkdir(mode=0o700)
host_paths.default_state_root=lambda: root
receipt=child_launch.register_runner_session('u19-probe',sys.argv[3])
try:
 result=native_route_evidence(root)
 result['session_registered']=bool(receipt)
 print(json.dumps(result))
finally:
 child_launch.retire_runner_session('u19-probe',receipt)
"""
        step = 'no-native-model-process-during-runner-session'
        helper_facts = ('session_registered', 'all_paths_refused', 'no_host_provider_spawn')
        self.invalidate(step, *helper_facts, 'runner_live_after')
        home = Path(tempfile.mkdtemp(prefix='native-home-', dir=self.state))
        result = subprocess.run([sys.executable, '-I', '-B', '-c', helper,
            str(ROOT / 'scripts'),
            str(self.state / 'native-scope'), self.runtime.project_id], capture_output=True, timeout=15,
            env={'HOME': str(home), 'PATH': '/usr/bin:/bin', 'LC_ALL': 'C',
                 'TMPDIR': str(home), 'COCOLO_SKIP_REAL_PODMAN': '1'})
        if result.returncode:
            raise RuntimeError('isolated native refusal check unavailable')
        observed = json.loads(result.stdout)
        self.facts[step].update({name: observed.get(name) for name in helper_facts})


def run(args, root):
    validate_probe_root(root)
    project = 'prj_' + secrets.token_hex(16)
    private = getattr(args, 'private_root', None)
    if private is not None:
        validate_probe_root(private)
    state, workspace = (private or root) / 'state', root / 'workspace'
    state.mkdir(mode=0o700)
    workspace.mkdir(mode=0o700)
    (state / 'projects').mkdir(mode=0o700)
    (state / 'projects' / project).mkdir(mode=0o700)
    journal = LaunchJournal(state / 'projects' / project / 'launches')
    runtime = cr.ContainerRuntime(project, machine=args.machine, workspace_base=str(root), state_root=state)
    config = container_launch.ContainerLaunchConfig(args.image, str(cr.BUNDLED_SECCOMP_PATH),
        grace_seconds=0, name_prefix='cocolo-s26-', login_names=(('codex', 'probe'), ('claude', 'probe')))
    launcher = container_launch.ContainerLauncher(runtime, journal, config)
    # GL-ID-1: the disposable probe logins get a synthetic identity in the disposable state (never a sign-in).
    identity = secrets.token_hex(32)
    logins = LoginStore(launcher.runtime.state_root)  # the store the launcher admits from (here: `state`)
    for provider, name in config.login_names:
        selected = logins.reserve(provider, name)
        try:
            logins.bind_identity(provider, name, identity, selected=selected)
        finally:
            selected.writer.finish(gone=True)
    manager = launcher.networks_for(runtime)
    tokens = []
    executions = []
    failures = []
    evidence = ProbeEngine(runtime, manager, state, workspace, args.image)
    try:
        evidence.prepare()
        for base in (CodexAdapter, ClaudeAdapter):
            adapter = probe_adapter(base, evidence.tool_command(provider=base.provider_id))
            token, bridge = intent(launcher, journal, adapter.provider_id, identity)
            tokens.append(token)  # cleanup owns even a launch interrupted before returning an id
            launcher.admit_dispatch(journal.container_entry(bridge)['run_handle'], adapter.provider_id)
            request = bridge_request(adapter, workspace)
            registry = OwnedExecutionRegistry()
            registry.container_launch = launcher
            ticket = registry.issue(OwnedExecutionKey(project, 'a' * 64, 'run:' + secrets.token_hex(32), bridge),
                                    deadline_ns=time.monotonic_ns() + 60_000_000_000)
            adapter.prepare_container_bridge(ticket, request['bridge_argv'], request['bridge_stdin'], workspace)
            executions.append((registry, ticket))  # retained even when spawn loses its reply
            try:
                ticket.spawn(request['bridge_argv'], start_new_session=True, cwd=workspace,
                    env={'COCOLO_RUN_TAG': secrets.token_hex(16)}, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            except ExecutionCustodyError as error:
                if hasattr(error, 'container_refusal'):
                    raise RuntimeError(error.container_refusal) from error
                raise
            started = registry._entry(ticket).container
            info = runtime.inspect_container(started.name)
            if not isinstance(info, dict) or info['Config']['Labels'] != runtime.identity(token).labels:
                raise RuntimeError('container labels did not match')
            evidence.deliver_inventory(adapter.provider_id, info)
            network = manager.network_name(token)
            if sorted(info['NetworkSettings']['Networks']) != [network]:
                raise RuntimeError('container did not join its per-run network')
            if base is CodexAdapter and runtime.wait_container(started.name, 30) != 0:
                raise RuntimeError('fake client did not finish')
            until = time.monotonic() + 10
            while True:
                logs = runtime.container_logs(started.name, 2, limit=65536)
                if isinstance(logs, cr.Refusal) or logs[0] or time.monotonic() >= until:
                    break
                time.sleep(0.1)
            if isinstance(logs, cr.Refusal):
                raise RuntimeError(logs.message)
            observed = json.loads(logs[0])
            evidence.observe(adapter.provider_id, started, observed.pop('u19', {}))
            evidence.verify_writer_marker(adapter.provider_id, started)
            if observed.get('sandbox') is False:
                raise RuntimeError('Codex read-only sandbox could not run inside seccomp; activation remains blocked')
            expected = hashlib.sha256(adapter.container_stdin(request)).hexdigest()
            if observed != {'stdin': expected, 'readonly': True, 'argv_clean': True,
                            'cwd': '/workspace/export', 'context': MARKER, 'sandbox': True}:
                raise RuntimeError('stdin or read-only workspace check failed')
            print(f'{adapter.provider_id}: container labelled; per-run network; stdin OK; reader writes refused', flush=True)
            if base is CodexAdapter:
                if not launcher.stop(started):
                    raise RuntimeError('OS did not prove the container gone')
                print('codex: gone-from-OS', flush=True)
            else:
                hm1_removes_orphan(launcher, journal, state, started, args.machine, config)
            # Observe production stop/HM-1 before any probe-side resource release.
            evidence.production_snapshot('stop' if base is CodexAdapter else 'claude-hm1')
        evidence.runner_probe(journal, config)
    finally:
        with cleanup_signals():
            # No prune, no foreign labels, and no reliance on successful dispatch to discover effects.
            def cleanup(label, action):
                try:
                    action()
                except Exception as error:
                    failures.append(label + ' (' + type(error).__name__ + ')')

            def stop_container(identity):
                result = runtime.stop(identity.name, labels=identity.labels, grace_seconds=0)
                if not result.gone:
                    raise RuntimeError('container not proven gone')

            def release_network(token):
                released = manager.release_run(token)
                if released.outcome not in ('removed', 'absent'):
                    raise RuntimeError('network still present')

            def stop_proxy():
                if manager.stop_proxy().outcome not in ('removed', 'absent'):
                    raise RuntimeError('proxy/egress still present')

            def reap(registry, ticket):
                process = registry._entry(ticket).process
                if process is not None:
                    try:
                        process.wait(timeout=3)
                    except subprocess.TimeoutExpired:
                        process.kill()  # this exact owned attach process, never a pattern
                        process.wait(timeout=3)
                ticket.abort_handoff()

            if hasattr(evidence, 'runner_identity'):
                cleanup('runner fixture', lambda: stop_container(evidence.runner_identity))
                cleanup('runner network', lambda: release_network(evidence.runner_identity.run_id))
            for token in tokens:
                identity = runtime.identity(token)
                cleanup('container ' + identity.name, lambda identity=identity: stop_container(identity))
                cleanup('network ' + manager.network_name(token), lambda token=token: release_network(token))
            cleanup('proxy/egress', stop_proxy)
            for registry, ticket in executions:
                cleanup('owned attach', lambda registry=registry, ticket=ticket: reap(registry, ticket))
            cleanup('launcher', launcher.close)
            cleanup('journal', journal.release)
            try:
                if not evidence.cleanup_snapshot('final'):
                    failures.append('final resource inventory')
            except Exception:
                failures.append('final resource inspection unavailable')
            if failures:
                evidence.facts['no-volume-network-proxy-left']['unavailable'] = 'final cleanup incomplete'
            try:
                result_code = report_steps(evidence)
            finally:
                if failures:
                    raise CleanupIncomplete('cleanup incomplete: ' + ', '.join(failures))
            print('cleanup: all probe containers, volumes, networks and proxy removed', flush=True)
    return result_code


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--machine', help='Existing CoCoLo machine (required on macOS; never default)')
    parser.add_argument('--workspace-base', required=True, type=Path,
                        help='Existing scratch directory shared into that VM, outside owner projects')
    parser.add_argument('--private-scratch-base', type=Path,
                        help='Unshared scratch for fresh disposable state; required for a valid Mac share proof')
    parser.add_argument('--image', help='Exact digest from the reviewed recipe (never pulls or builds)')
    args = parser.parse_args()
    if os.environ.get('COCOLO_SKIP_REAL_PODMAN') == '1':
        parser.error('primary-only probe requires real podman; unset COCOLO_SKIP_REAL_PODMAN')
    if sys.platform == 'darwin' and not args.machine:
        parser.error('--machine must name the existing CoCoLo VM on this Mac')
    args.image = args.image or cr.reviewed_recipe().get('output_image')
    problems = cr.reviewed_image_problems(args.image)
    if problems:
        parser.error('; '.join(problems))
    try:
        base = validate_scratch_base(args.workspace_base.resolve(strict=True))
        private_base = None if args.private_scratch_base is None else validate_scratch_base(
            args.private_scratch_base.resolve(strict=True))
    except (OSError, ValueError) as error:
        parser.error(str(error))
    owner_state = os_owner_home() / '.local/state'
    if (base.is_relative_to(owner_state) or owner_state.is_relative_to(base)
            or any((parent / '.git').exists() for parent in (base, *base.parents))):
        parser.error('scratch must be outside owner projects and ~/.local/state')
    if not base.is_dir() or base == ROOT or ROOT.is_relative_to(base) or base.is_relative_to(ROOT):
        parser.error('choose a scratch directory outside this source project')
    try:
        temporary = Path(tempfile.mkdtemp(prefix='cocolo-s26-', dir=base)).resolve()
    except OSError as error:
        print('S26 probe refused: ' + str(error).splitlines()[0], file=sys.stderr)
        return 1
    args.private_root = None
    if private_base is not None:
        try:
            args.private_root = Path(tempfile.mkdtemp(prefix='cocolo-s26-private-', dir=private_base)).resolve()
        except OSError:
            shutil.rmtree(temporary)
            raise
    # Review r1: the private root holds the journal, login markers and egress records; it is deleted only once
    # every owned effect is proven absent, and kept (its path reported) whenever cleanup was not proven.
    try:
        with probe_signals():
            code = run(args, temporary)
    except CleanupIncomplete as error:
        print('S26 probe refused: ' + str(error).splitlines()[0], file=sys.stderr)
        print(f'S26 probe kept its recovery state at {temporary} and {args.private_root}; remove it only after its containers, networks '
              'and proxy are gone', file=sys.stderr)
        return 1
    except (OSError, ValueError, RuntimeError) as error:
        shutil.rmtree(temporary)
        if args.private_root is not None:
            shutil.rmtree(args.private_root)
        print('S26 probe refused: ' + str(error).splitlines()[0], file=sys.stderr)
        return 1
    except BaseException:
        print(f'S26 probe interrupted; recovery state kept at {temporary} and {args.private_root}', file=sys.stderr)
        raise
    shutil.rmtree(temporary)
    if args.private_root is not None:
        shutil.rmtree(args.private_root)
    return code


if __name__ == '__main__':
    raise SystemExit(main())
