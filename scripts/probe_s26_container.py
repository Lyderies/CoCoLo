#!/usr/bin/env python3
"""Primary-only S26 engine probe: no sign-in, provider calls, owner project or persistent state.

Run with real podman after building/reviewing child-image-recipe.json:
  python3 -B scripts/probe_s26_container.py --machine cocolo --workspace-base /shared/scratch
Use an existing VM-shared scratch directory, never the owner's project. On Linux omit --machine.
The shipped SETTINGS stays None. A fake executable in each container's /tmp receives the installed
adapter's actual command options and stdin. This proves container custody/transport, not provider auth.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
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
from codex_agents.login_store import os_owner_home  # noqa: E402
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


def probe_adapter(base):
    class Probe(base):
        def container_command(self, request):
            command = super().container_command(request)
            # The replacement executable runs inside the hardened image. All provider options
            # and stdin still come from the installed adapter; no real client can sign in.
            executable = command.index('/usr/local/bin/' + self.provider_id)
            # Preserve the installed shell/cd wrapper; replace only its provider executable.
            return (*command[:executable], 'python3', '-I', '-c', BOOTSTRAP, FAKE, *command[executable:])
    return Probe()


def intent(launcher, journal):
    token = launcher.intent(run_handle='hrn_' + secrets.token_hex(24), attempt=1, host_client='s26-probe',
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


def run(args, root):
    project = 'prj_' + secrets.token_hex(16)
    state, workspace = root / 'state', root / 'workspace'
    state.mkdir(mode=0o700)
    workspace.mkdir(mode=0o700)
    (state / 'projects').mkdir(mode=0o700)
    (state / 'projects' / project).mkdir(mode=0o700)
    journal = LaunchJournal(state / 'projects' / project / 'launches')
    runtime = cr.ContainerRuntime(project, machine=args.machine, workspace_base=str(root), state_root=state)
    config = container_launch.ContainerLaunchConfig(args.image, str(cr.BUNDLED_SECCOMP_PATH),
        grace_seconds=0, name_prefix='cocolo-s26-', login_names=(('codex', 'probe'), ('claude', 'probe')))
    launcher = container_launch.ContainerLauncher(runtime, journal, config)
    manager = launcher.networks_for(runtime)
    tokens = []
    executions = []
    failures = []
    try:
        for base in (CodexAdapter, ClaudeAdapter):
            adapter = probe_adapter(base)
            token, bridge = intent(launcher, journal)
            tokens.append(token)  # cleanup owns even a launch interrupted before returning an id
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
            network = manager.network_name(token)
            if sorted(info['NetworkSettings']['Networks']) != [network]:
                raise RuntimeError('container did not join its per-run network')
            if base is CodexAdapter and runtime.wait_container(started.name, 30) != 0:
                raise RuntimeError('fake client did not finish')
            until = time.monotonic() + 10
            while True:
                logs = runtime.container_logs(started.name, 2, limit=4096)
                if isinstance(logs, cr.Refusal) or logs[0] or time.monotonic() >= until:
                    break
                time.sleep(0.1)
            if isinstance(logs, cr.Refusal):
                raise RuntimeError(logs.message)
            observed = json.loads(logs[0])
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
                # Deliberately orphan our own real container only, simulating the journal disappearing.
                live_info = runtime.inspect_container(started.name)
                if not isinstance(live_info, dict) or live_info['State']['Status'] != 'running':
                    raise RuntimeError('orphan was not still running before HM-1')
                journal.remove(token)
                check = health_containers.ContainerCheck(state, runner=runtime.runner,
                    host_files=runtime.host_files, machine=args.machine)
                findings = check._sweep(config)
                if not any(row.reason_code == 'orphan_removed' for row in findings):
                    raise RuntimeError('HM-1 did not remove the real orphan')
                if not runtime.gone(started.name, cgroup_path=started.cgroup_path).gone:
                    raise RuntimeError('orphan death was not proven by the OS')
                print('claude: orphan removed by HM-1; gone-from-OS', flush=True)
        return 0
    finally:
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

        for token in tokens:
            identity = runtime.identity(token)
            cleanup('container ' + identity.name, lambda identity=identity: stop_container(identity))
            cleanup('network ' + manager.network_name(token), lambda token=token: release_network(token))
        cleanup('proxy/egress', stop_proxy)
        for registry, ticket in executions:
            cleanup('owned attach', lambda registry=registry, ticket=ticket: reap(registry, ticket))
        cleanup('launcher', launcher.close)
        cleanup('journal', journal.release)
        if failures:
            raise CleanupIncomplete('cleanup incomplete: ' + ', '.join(failures))
        print('cleanup: all probe containers and networks removed', flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--machine', help='Existing CoCoLo machine (required on macOS; never default)')
    parser.add_argument('--workspace-base', required=True, type=Path,
                        help='Existing scratch directory shared into that VM, outside owner projects')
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
    base = args.workspace_base.resolve(strict=True)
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
    # Review r1: the private root holds the journal, login markers and egress records; it is deleted only once
    # every owned effect is proven absent, and kept (its path reported) whenever cleanup was not proven.
    try:
        code = run(args, temporary)
    except CleanupIncomplete as error:
        print('S26 probe refused: ' + str(error).splitlines()[0], file=sys.stderr)
        print(f'S26 probe kept its recovery state at {temporary}; remove it only after its containers, networks '
              'and proxy are gone', file=sys.stderr)
        return 1
    except (OSError, ValueError, RuntimeError) as error:
        shutil.rmtree(temporary)
        print('S26 probe refused: ' + str(error).splitlines()[0], file=sys.stderr)
        return 1
    except BaseException:
        print(f'S26 probe interrupted; recovery state kept at {temporary}', file=sys.stderr)
        raise
    shutil.rmtree(temporary)
    return code


if __name__ == '__main__':
    raise SystemExit(main())
