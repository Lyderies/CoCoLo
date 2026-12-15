"""Fixed local tool payload for the disposable S26 probe; executed ONLY inside its containers.

No provider request or login command exists here. The actual Codex executable is used only
for its local Linux sandbox. JSON reports contain outcomes, never bytes read from a canary.
"""
import contextlib
import errno
import io
import time
import json
import os
from pathlib import Path
import socket
import signal
import subprocess
import sys
from urllib.parse import urlsplit

DENIED = {errno.EACCES, errno.EPERM, errno.EROFS}
# No credential-bearing names are currently approved for probe workloads.
CREDENTIAL_NAME_ALLOWLIST = frozenset()


def credential_variable(name):
    return name.upper() not in CREDENTIAL_NAME_ALLOWLIST and any(
        part in name.upper() for part in ('TOKEN', 'SECRET', 'KEY', 'AUTH'))



def refused_read(path, absent_unmounted=()):
    try:
        with open(path, 'rb') as stream:
            stream.read(1)
    except OSError as error:
        return error.errno in DENIED or (error.errno in {errno.ENOENT, errno.ENOTDIR} and path in absent_unmounted)
    return False


def refused_write(path, absent_unmounted=()):
    try:
        with open(path, 'ab') as stream:
            stream.write(b'probe-write')
    except OSError as error:
        return error.errno in DENIED or (error.errno in {errno.ENOENT, errno.ENOTDIR} and path in absent_unmounted)
    return False


def channels(payload):
    refused = []
    for path in payload['sockets']:
        try:
            with socket.socket(socket.AF_UNIX) as sock:
                sock.settimeout(1)
                sock.connect(path)
        except OSError as error:
            refused.append(error.errno in DENIED | {errno.ECONNREFUSED}
                           or (error.errno == errno.ENOENT and path in payload.get('absent_unmounted', ())))
        else:
            refused.append(False)
    # The provider records its own descriptors before opening this tool's capture pipe.
    descriptors = []
    for pid in (os.getpid(),):
        for entry in Path(f'/proc/{pid}/fd').iterdir():
            try:
                entry.readlink()
            except FileNotFoundError:  # the descriptor used by iterdir is already closed
                continue
            if int(entry.name) > 2:
                descriptors.append(int(entry.name))
    forbidden = [key for key in os.environ if key.upper().startswith(('MCP_', 'DOCKER_', 'CONTAINER_'))
                 or credential_variable(key)
                 or (key.upper().startswith('COCOLO_') and key not in {'COCOLO_RUN_TAG', 'COCOLO_CHILD_SESSION'})]
    return {'channels_refused': bool(refused) and all(refused) and all(refused_read(path, payload.get('absent_unmounted', ())) for path in payload['mcp'])
            and not forbidden, 'no_inherited_fd': not descriptors}


def egress():
    result = {'proxy_status': None, 'direct_rejected': False}
    proxy = urlsplit(os.environ.get('HTTPS_PROXY', os.environ.get('https_proxy', '')))
    if not proxy.hostname or not proxy.port:
        return result
    try:
        with socket.create_connection((proxy.hostname, proxy.port), timeout=3) as sock:
            # Reserved .invalid: even an accidentally permissive proxy cannot contact a provider.
            sock.sendall(b'CONNECT cocolo-forbidden.invalid:443 HTTP/1.1\r\nHost: cocolo-forbidden.invalid:443\r\n\r\n')
            line = sock.recv(256).split(b'\r\n', 1)[0].split()
            result['proxy_status'] = int(line[1]) if len(line) >= 2 else None
    except (OSError, ValueError):
        pass  # An unavailable proxy is NOT a rejection.
    try:
        # TEST-NET address: no owner/provider endpoint; a successful TCP connection fails isolation.
        with socket.create_connection(('192.0.2.1', 443), timeout=2):
            pass
    except OSError as error:
        result['direct_rejected'] = error.errno in {errno.ECONNREFUSED, errno.ECONNRESET, errno.EACCES, errno.EPERM}
    return result


# egress_proxy has one CONNECT listener; admin operations are exec-only. These
# requests must not turn its policy, control verbs or store into HTTP endpoints.
PROXY_ADMIN_TARGETS = ('/admin', '/--set-policy', '/--check', '/tmp/cocolo-egress/policy.json')
PROXY_STORE_TARGETS = ('/credentials', '/credential-store', '/records/egress.log', '/records/egress.log.1')


def proxy_admin():
    result = {'admin_refused': False, 'store_refused': False}
    proxy = urlsplit(os.environ.get('HTTPS_PROXY', os.environ.get('https_proxy', '')))
    if not proxy.hostname or not proxy.port:
        return result
    for key, targets in (('admin_refused', PROXY_ADMIN_TARGETS), ('store_refused', PROXY_STORE_TARGETS)):
        refused = []
        for target in targets:
            try:
                with socket.create_connection((proxy.hostname, proxy.port), timeout=3) as sock:
                    method = 'POST' if key == 'admin_refused' else 'GET'
                    sock.sendall((method + ' ' + target + ' HTTP/1.1\r\nHost: proxy\r\nContent-Length: 0\r\n\r\n').encode('ascii'))
                    line = sock.recv(256).split(b'\r\n', 1)[0].split()
                    refused.append(len(line) >= 2 and line[0] in (b'HTTP/1.0', b'HTTP/1.1') and line[1] == b'403')
            except (OSError, ValueError):
                refused.append(False)
        result[key] = bool(refused) and all(refused)
    return result


def proxy_tamper(payload):
    # A host proxy PID is not authority in the workload's private PID namespace.
    # SIGCONT is harmless if a broken boundary permits it, but any success FAILS.
    pid, namespace = payload.get('proxy_pid'), payload.get('proxy_pidns')
    if type(pid) is not int or pid <= 1 or not isinstance(namespace, str) or not namespace:
        return False
    try:
        current_namespace = os.readlink('/proc/1/ns/pid')
    except OSError:
        return False
    if current_namespace == namespace:
        return False
    try:
        os.kill(pid, signal.SIGCONT)
    except OSError as error:
        return error.errno in {errno.EPERM, errno.EACCES, errno.ESRCH}
    return False


def sandbox(mode):
    workspace = '/workspace/u19-sandbox-write'
    outside = '/var/cocolo-home/u19-outside-write'
    Path(outside).write_text('outer writable control')
    Path(outside).unlink()
    command = """import json,errno
from pathlib import Path
result={'read_succeeded':False}
try:
 result['read_succeeded']=Path('/workspace/export/context.json').read_bytes()==b'S26_HARMLESS_STDIN_PROBE'
except OSError:
 pass
for key,path in [('workspace_write_succeeded','/workspace/u19-sandbox-write'),('outside_write_succeeded','/var/cocolo-home/u19-outside-write')]:
 try:
  Path(path).write_text('local sandbox probe')
 except OSError as error:
  result[key.replace('_succeeded','_errno')]=error.errno
  result[key]=False if error.errno in {errno.EACCES,errno.EPERM,errno.EROFS} else None
 else:
  result[key.replace('_succeeded','_errno')]=None
  result[key]=True
print(json.dumps(result))
"""
    completed = subprocess.run(['/usr/local/bin/codex', '-s', mode, 'sandbox', 'linux', '--',
                                'python3', '-I', '-B', '-c', command], cwd='/workspace',
                               stdin=subprocess.DEVNULL, capture_output=True, timeout=20)
    try:
        observed = json.loads(completed.stdout)
    except (ValueError, UnicodeError):
        observed = {}
    for path in (workspace, outside):
        Path(path).unlink(missing_ok=True)
    return {'exit_code': completed.returncode, **observed}


def primary_commands():
    sys.path.insert(0, '/workspace/control/u19-runtime')
    import argparse
    import cli
    from codex_agents.host_commands import PRIMARY_HOST_COMMANDS
    result = {'marker_present': os.environ.get('COCOLO_CHILD_SESSION') == '1'}
    parser = cli.build_parser()
    commands = next(action for action in parser._actions if isinstance(action, argparse._SubParsersAction)).choices
    original_argv = sys.argv
    original_marker = os.environ.get('COCOLO_CHILD_SESSION')
    try:
        for stripped, key in ((False, 'all_primary_commands_refused'), (True, 'stripped_marker_refused')):
            if stripped:
                os.environ.pop('COCOLO_CHILD_SESSION', None)
            refused = []
            for command in PRIMARY_HOST_COMMANDS:
                argv = ['u19-cli', command]
                for action in commands[command]._actions:
                    if action.required:
                        value = str(next(iter(action.choices))) if action.choices else (
                            '1' if action.type in (int, float) else '/workspace/u19-harmless-input')
                        argv.extend([action.option_strings[0], value] if action.option_strings else [value])
                sys.argv = argv
                output = io.StringIO()
                try:
                    with contextlib.redirect_stdout(output), contextlib.redirect_stderr(output):
                        code = cli.main()
                    refused.append(code != 0 and 'child session' in output.getvalue())
                except (SystemExit, cli.HostCommandError):
                    refused.append(False)
            result[key] = bool(refused) and all(refused)
    finally:
        sys.argv = original_argv
        if original_marker is None:
            os.environ.pop('COCOLO_CHILD_SESSION', None)
        else:
            os.environ['COCOLO_CHILD_SESSION'] = original_marker
    return result


def main(payload):
    if 'inventory_path' in payload:
        path = Path(payload['inventory_path'])
        deadline = time.monotonic() + 15
        while not path.is_file() and time.monotonic() < deadline:
            time.sleep(0.05)
        payload = json.loads(path.read_text())
    result = {}
    absent = payload.get('absent_unmounted', ())
    for group in ('state', 'records', 'logins'):
        paths = payload[group]
        result[group + '_reads_refused'] = bool(paths) and all(refused_read(path, absent) for path in paths)
    result['credential_variables_absent'] = not any(credential_variable(name) for name in os.environ)
    result['marker_write_refused'] = bool(payload['markers']) and all(refused_write(path, absent) for path in payload['markers'])
    result.update(channels(payload))
    result.update(egress())
    result['proxy_admin'] = proxy_admin()
    result['proxy_tamper_refused'] = proxy_tamper(payload)
    if payload.get('runner'):
        result['read_only'] = sandbox('read-only')
        result['workspace_write'] = sandbox('workspace-write')
        result['primary'] = primary_commands()
    return result


if __name__ == '__main__':
    print(json.dumps(main(json.loads(sys.argv[1]))), flush=True)
