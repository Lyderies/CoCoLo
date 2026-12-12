"""Reviewed, fail-closed app-server stdio subset. No codex exec write path.

Unknown protocol surfaces are fatal, including notifications. Model text is
bounded but inert. Effect permission comes only from the attempt gate, never
from server-provided labels, execpolicy amendments or session-wide approvals.
"""
from __future__ import annotations
from ..child_launch import child_launch, refuse_native
from copy import deepcopy
import math
import os
from pathlib import Path
import selectors
import signal
import stat
import subprocess
import time

from ..gate_server import MAX_FRAME_BYTES, MAX_LIFETIME_BYTES, canonical, decode, identifier

MAX_ITEMS = 1024
MAX_MESSAGES = 16384
MAX_CHANGES = 128
INERT_ITEMS = frozenset({'agentMessage', 'reasoning', 'plan'})


def shape(value, required, optional=None):
    optional = optional or {}
    if not isinstance(value, dict) or not required.keys() <= value.keys() or value.keys() - required.keys() - optional.keys():
        raise ValueError('unknown or missing app-server fields')
    for key, check in {**required, **optional}.items():
        if key in value and not check(value[key]):
            raise ValueError('invalid app-server field: ' + key)
    return value


def text(value):
    return isinstance(value, str) and '\0' not in value


def nullable(check):
    return lambda value: value is None or check(value)


def string_list(value):
    return isinstance(value, list) and len(value) <= 128 and all(text(v) for v in value)


def count(value):
    return type(value) is int and 0 <= value <= 2**63 - 1


def change(value):
    shape(value, {'path': text, 'kind': lambda v: isinstance(v, dict), 'diff': text})
    shape(value['kind'], {'type': lambda v: v in {'add', 'update', 'delete'}}, {'move_path': nullable(text)})
    return True


def changes(value):
    return isinstance(value, list) and 0 < len(value) <= MAX_CHANGES and all(change(v) for v in value)


def command_actions(value):
    if not isinstance(value, list) or len(value) > 128:
        return False
    for entry in value:
        shape(entry, {'type': lambda v: v in {'read', 'listFiles', 'search', 'unknown'}},
              {'command': text, 'name': text, 'path': nullable(text), 'query': nullable(text)})
    return True


def item(value, *, completed=False):
    shape(value, {'id': identifier, 'type': text}, {
        'command': text, 'cwd': text, 'changes': changes, 'status': text, 'text': text,
        'phase': nullable(text), 'summary': string_list, 'content': string_list, 'processId': nullable(text), 'commandActions': command_actions,
        'aggregatedOutput': nullable(text), 'exitCode': nullable(lambda v: type(v) is int),
        'durationMs': nullable(count),
    })
    kind = value['type']
    if kind == 'commandExecution':
        if not {'command', 'cwd'} <= value.keys() or value.keys() & {'changes', 'text', 'phase'}:
            raise ValueError('invalid command item')
        if 'status' in value and value['status'] not in {'inProgress', 'completed', 'failed', 'declined'}:
            raise ValueError('invalid command status')
    elif kind == 'fileChange':
        if 'changes' not in value or value.keys() - {'id', 'type', 'changes', 'status'}:
            raise ValueError('invalid file item')
        if 'status' in value and value['status'] not in {'inProgress', 'completed', 'failed', 'declined'}:
            raise ValueError('invalid file status')
    elif kind == 'agentMessage':
        if 'text' not in value or value.keys() - {'id', 'type', 'text', 'phase'}:
            raise ValueError('invalid agent message')
    elif kind == 'reasoning':
        shape(value, {'id': identifier, 'type': lambda v: v == 'reasoning', 'summary': string_list, 'content': string_list})
    elif kind == 'plan':
        shape(value, {'id': identifier, 'type': lambda v: v == 'plan', 'text': text})
    else:
        raise ValueError('unreviewed app-server item type')
    if completed and kind in {'commandExecution', 'fileChange'} and value.get('status') not in {'completed', 'failed', 'declined'}:
        raise ValueError('invalid completed item')
    return value


def thread_status(value):
    shape(value, {'type': lambda v: v in {'idle', 'notLoaded', 'systemError', 'active'}},
          {'activeFlags': lambda v: isinstance(v, list) and len(v) <= 8 and all(x in {'waitingOnApproval', 'waitingOnUserInput'} for x in v)})
    return True


def git_info(value):
    if value is None:
        return True
    shape(value, {}, {'sha': nullable(text), 'branch': nullable(text), 'originUrl': nullable(text)})
    return True


def request_for_item(value):
    if value['type'] == 'commandExecution':
        return {'tool_name': 'shell', 'tool_input': {'command': value['command']}, 'cwd': value['cwd']}
    if value['type'] != 'fileChange':
        raise ValueError('non-effect item')
    lines = ['*** Begin Patch']
    for entry in value['changes']:
        path = entry['path']
        if any(c in path for c in '\r\n\0'):
            raise ValueError('invalid change path')
        kind = entry['kind']['type']
        header = {'add': 'Add', 'update': 'Update', 'delete': 'Delete'}[kind]
        lines.append(f'*** {header} File: {path}')
        move = entry['kind'].get('move_path')
        if move is not None:
            if kind != 'update' or any(c in move for c in '\r\n\0'):
                raise ValueError('invalid move path')
            lines.append('*** Move to: ' + move)
        if kind == 'add':
            lines.extend('+' + line for line in entry['diff'].split('\n'))
        elif kind == 'update':
            lines.append('@@')
            lines.extend('+' + line for line in entry['diff'].split('\n'))
        if kind == 'delete':
            lines.extend('-' + line for line in entry['diff'].split('\n'))
    lines.append('*** End Patch')
    # Include the actual diff bytes in custody even though policy checks only paths.
    return {'tool_name': 'apply_patch', 'tool_input': {'input': '\n'.join(lines)}, 'cwd': '/workspace'}


class CodexGateTransport:
    def __init__(self, gate, process, *, thread_id=None, turn_id=None, approval_timeout=600,
                 lifetime_seconds=900, read_chunk=None):
        if (gate.provider != 'codex' or process is None or not hasattr(process, 'stdin')
                or not hasattr(process, 'stdout') or not callable(getattr(process, 'kill', None))
                or type(approval_timeout) not in (int, float) or not math.isfinite(approval_timeout)
                or not 0 < approval_timeout <= 600 or type(lifetime_seconds) not in (int, float)
                or not math.isfinite(lifetime_seconds) or not 0 < lifetime_seconds <= 3600):
            raise ValueError('owned app-server stdio and bounded deadlines required')
        self.gate, self.process = gate, process
        self.thread_id, self.turn_id = thread_id, turn_id
        self.approval_timeout = approval_timeout
        self._deadline = time.monotonic() + lifetime_seconds
        self._read_chunk = read_chunk or read_stdio
        self._buffer, self._bytes, self._sent_bytes, self._messages = b'', 0, 0, 0
        self._items, self._request_ids = {}, set()
        self._next_id, self._expected, self._response = 0, None, None
        self.closed, self.completed = False, False

    def _write(self, value):
        self._validate_outgoing(value)
        raw = canonical(value) + b'\n'
        self._sent_bytes += len(raw)
        if self._sent_bytes > MAX_LIFETIME_BYTES:
            raise ValueError('app-server outgoing lifetime cap')
        def write():
            # Production stdin is nonblocking; EAGAIN/error closes the attempt.
            count_written = self.process.stdin.write(raw)
            if count_written != len(raw):
                raise ValueError('short app-server write')
            self.process.stdin.flush()
        self.gate._bounded(write, min(3, self._remaining()))

    def _remaining(self):
        remaining = self._deadline - time.monotonic()
        if self.closed or remaining <= 0:
            raise TimeoutError('app-server lifetime expired')
        return remaining

    def close(self):
        if self.closed:
            return
        self.closed = True
        self.gate.close()
        process = self.process
        # BytesIO is only used by transcript stubs, retaining the closed wire for assertions.
        if hasattr(process.stdin, 'getvalue'):
            process.wire = process.stdin.getvalue()
        for stream in (process.stdin, process.stdout):
            try:
                stream.close()
            except (OSError, ValueError):
                pass
        try:
            process.terminate()
        except ProcessLookupError:
            pass
        try:
            process.wait(timeout=1)
        except subprocess.TimeoutExpired:
            pass
        finally:
            # The leader may have exited while descendants still own this group.
            try:
                process.kill()
            except ProcessLookupError:
                pass
            process.wait(timeout=1)

    def feed(self, raw, *, eof=False):
        try:
            self._remaining()
            if not isinstance(raw, bytes):
                raise ValueError('app-server bytes required')
            self._bytes += len(raw)
            if self._bytes > MAX_LIFETIME_BYTES:
                raise ValueError('app-server lifetime byte cap')
            self._buffer += raw
            processed = 0
            while b'\n' in self._buffer:
                line, self._buffer = self._buffer.split(b'\n', 1)
                self.handle(decode(line))
                processed += 1
            if len(self._buffer) > MAX_FRAME_BYTES or eof:
                raise ValueError('app-server oversized frame or disconnected')
            return processed
        except Exception:
            self.close()
            raise

    def handle(self, message):
        try:
            self._remaining()
            # Apply the same JSON complexity validation to direct in-memory calls.
            message = decode(canonical(message))
            self._messages += 1
            if self._messages > MAX_MESSAGES:
                raise ValueError('app-server lifetime message cap')
            if not isinstance(message, dict):
                raise ValueError('app-server object required')
            if 'method' not in message:
                return self._reply(message)
            shape(message, {'method': text, 'params': lambda v: isinstance(v, dict)}, {'id': lambda v: type(v) is int and v >= 0})
            method, params = message['method'], message['params']
            if 'id' in message:
                rid = message['id']
                if rid in self._request_ids or len(self._request_ids) >= MAX_ITEMS:
                    raise ValueError('duplicate app-server request or cap')
                self._request_ids.add(rid)
                return self._approval(rid, method, params)
            if method in {'item/started', 'item/completed'}:
                return self._item(method, params)
            if method in {'turn/started', 'turn/completed'}:
                shape(params, {'threadId': identifier, 'turn': lambda v: isinstance(v, dict)})
                shape(params['turn'], {'id': identifier, 'status': lambda v: v in {'inProgress', 'completed', 'failed', 'interrupted'}},
                      {'items': lambda v: isinstance(v, list) and not v, 'error': lambda v: v is None})
                if params['threadId'] != self.thread_id or params['turn']['id'] != self.turn_id:
                    raise ValueError('foreign turn')
                if method == 'turn/completed':
                    if any(not entry['completed'] for entry in self._items.values()):
                        raise ValueError('unfinished item at terminal turn')
                    self.completed = True
                return
            if method in {'item/agentMessage/delta', 'item/reasoning/summaryTextDelta', 'item/reasoning/textDelta', 'item/reasoning/summaryPartAdded'}:
                fields = {'threadId': identifier, 'turnId': identifier, 'itemId': identifier}
                if method != 'item/reasoning/summaryPartAdded':
                    fields['delta'] = text
                if method.startswith('item/reasoning/'):
                    fields['contentIndex' if method == 'item/reasoning/textDelta' else 'summaryIndex'] = count
                shape(params, fields)
                self._binding(params)
                expected = 'agentMessage' if method == 'item/agentMessage/delta' else 'reasoning'
                prior = self._items.get(params['itemId'], {})
                if prior.get('item', {}).get('type') != expected or prior.get('completed'):
                    raise ValueError('unbound message delta')
                return
            raise ValueError('unreviewed app-server notification')
        except Exception:
            self.close()
            raise

    def _binding(self, params):
        if params.get('threadId') != self.thread_id or params.get('turnId') != self.turn_id:
            raise ValueError('foreign app-server effect')

    def _item(self, method, params):
        shape(params, {'threadId': identifier, 'turnId': identifier, 'item': lambda v: isinstance(v, dict)})
        self._binding(params)
        current = item(params['item'], completed=method == 'item/completed')
        iid = current['id']
        if method == 'item/started':
            if iid in self._items or len(self._items) >= MAX_ITEMS:
                raise ValueError('duplicate item or item cap')
            request = None if current['type'] in INERT_ITEMS else request_for_item(current)
            self._items[iid] = {'item': deepcopy(current), 'request': request, 'approved': False,
                                'answered': False, 'completed': False}
            return
        prior = self._items.get(iid)
        if prior is None or prior['completed'] or current['type'] != prior['item']['type']:
            raise ValueError('unbound completed item')
        if current['type'] in INERT_ITEMS:
            prior['completed'] = True
            return
        request = request_for_item(current)
        if request != prior['request'] or (current['type'] == 'fileChange' and current['changes'] != prior['item']['changes']):
            raise ValueError('effect changed after approval')
        status = current.get('status')
        if not prior['approved']:
            if prior['answered']:
                if status == 'completed':
                    raise ValueError('declined effect completed')
            else:
                if current['type'] != 'commandExecution':
                    raise ValueError('effect completed without allow')
                self.gate.observe_read(iid, request)
        prior['completed'] = True

    def _approval(self, rid, method, params):
        if method == 'mcpServer/elicitation/request':
            shape(params, {'threadId': identifier, 'turnId': identifier, 'serverName': text, 'message': text,
                           '_meta': lambda v: v == {'codex_approval_kind': 'mcp_tool_call'},
                           'requestedSchema': lambda v: v == {}})
            self._binding(params)
            request = {'tool_name': 'mcp__' + params['serverName'], 'tool_input': {}, 'cwd': '/workspace'}
            ticket = self.gate.authorize('mcp:' + str(rid), request, timeout=self.approval_timeout)
            if self.gate.closed or not isinstance(ticket, dict) or ticket.get('outcome') != 'refuse':
                raise ValueError('MCP refusal record unavailable')
            self._write({'id': rid, 'result': {'action': 'decline', 'content': {}}})
            return
        if method not in {'item/commandExecution/requestApproval', 'item/fileChange/requestApproval'}:
            self._write({'id': rid, 'error': {'code': -32601, 'message': 'Unsupported gate request'}})
            raise ValueError('unreviewed app-server request')
        optional = {'reason': nullable(text), 'availableDecisions': string_list,
                    'proposedExecpolicyAmendment': lambda v: v is None,
                    'additionalPermissions': lambda v: v is None,
                    'networkApprovalContext': lambda v: v is None}
        if method == 'item/commandExecution/requestApproval':
            required = {'threadId': identifier, 'turnId': identifier, 'itemId': identifier, 'command': text, 'cwd': text}
            optional['commandActions'] = command_actions
        else:
            required = {'threadId': identifier, 'turnId': identifier, 'itemId': identifier}
            optional['grantRoot'] = lambda v: v is None
        shape(params, required, optional)
        self._binding(params)
        prior = self._items.get(params['itemId'])
        expected_type = 'commandExecution' if method == 'item/commandExecution/requestApproval' else 'fileChange'
        if prior is None or prior['answered'] or prior['completed'] or prior['item']['type'] != expected_type:
            raise ValueError('approval has no matching pending item')
        if expected_type == 'commandExecution' and any(params[k] != prior['item'][k] for k in ('command', 'cwd')):
            raise ValueError('approval command differs')
        ticket = self.gate.authorize(params['itemId'], prior['request'], timeout=self.approval_timeout)
        if self.gate.closed or not isinstance(ticket, dict) or ticket.get('outcome') not in {'allow', 'refuse'}:
            raise ValueError('gate failed or timed out')
        allow = False
        if ticket['outcome'] == 'allow':
            allow = self.gate.consume(self.gate.effect(params['itemId'], prior['request']), ticket, now_ms=self.gate.now_ms())
            if not allow:
                raise ValueError('missing bound gate record')
        prior['approved'], prior['answered'] = allow, True
        self._write({'id': rid, 'result': {'decision': 'accept' if allow else 'decline'}})

    def _reply(self, message):
        shape(message, {'id': lambda v: type(v) is int and v > 0},
              {'result': lambda v: isinstance(v, dict), 'error': lambda v: isinstance(v, dict)})
        if (self._expected is None or message['id'] != self._expected[0]
                or self._response is not None or ('result' in message) == ('error' in message)):
            raise ValueError('unexpected app-server response')
        if 'error' in message:
            shape(message['error'], {'code': lambda v: type(v) is int, 'message': text})
            raise ValueError('app-server refused startup')
        result, method = message['result'], self._expected[1]
        # Deliberately closed reviewed startup subset. New fields require review.
        if method == 'initialize':
            shape(result, {'userAgent': text}, {'codexHome': text, 'platformFamily': text, 'platformOs': text})
        elif method == 'thread/start':
            shape(result, {'thread': lambda v: isinstance(v, dict)}, {
                'model': identifier, 'modelProvider': text, 'cwd': lambda v: v == self.gate.policy.workspace,
                'approvalPolicy': lambda v: v == 'untrusted', 'reasoningEffort': nullable(text),
                'serviceTier': nullable(text), 'approvalsReviewer': lambda v: v == 'user'})
            shape(result['thread'], {'id': identifier}, {
                'preview': text, 'ephemeral': lambda v: type(v) is bool, 'modelProvider': text,
                'createdAt': count, 'updatedAt': count, 'status': thread_status, 'path': nullable(text),
                'cwd': lambda v: v == self.gate.policy.workspace, 'cliVersion': text,
                'source': lambda v: v in ('appServer', 'cli', 'vscode', 'exec', 'unknown'),
                'gitInfo': git_info, 'turns': lambda v: isinstance(v, list) and not v,
                'agentNickname': nullable(text), 'agentRole': nullable(text)})
        elif method == 'turn/start':
            shape(result, {'turn': lambda v: isinstance(v, dict)})
            shape(result['turn'], {'id': identifier, 'status': lambda v: v == 'inProgress'},
                  {'items': lambda v: isinstance(v, list) and not v, 'error': lambda v: v is None})
        else:
            raise ValueError('unreviewed response schema')
        self._response = result

    def _validate_outgoing(self, value):
        if not isinstance(value, dict):
            raise ValueError('invalid outgoing app-server object')
        if value == {'method': 'initialized'}:
            return
        if 'method' in value:
            shape(value, {'id': lambda v: type(v) is int and 1 <= v <= 3,
                          'method': lambda v: v in {'initialize', 'thread/start', 'turn/start'},
                          'params': lambda v: isinstance(v, dict)})
            method, params = value['method'], value['params']
            if method == 'initialize':
                if params != {'clientInfo': {'name': 'cocolo', 'version': 's18-interim'},
                              'capabilities': {'experimentalApi': True}}:
                    raise ValueError('unreviewed initialize parameters')
            elif method == 'thread/start':
                shape(params, {'model': identifier, 'approvalPolicy': lambda v: v == 'untrusted',
                               'sandbox': lambda v: v == 'workspace-write',
                               'cwd': lambda v: v == self.gate.policy.workspace,
                               'config': lambda v: isinstance(v, dict)})
                shape(params['config'], {'model_reasoning_effort': lambda v: v in {'low', 'medium', 'high', 'xhigh', 'max', 'ultra'},
                      'sandbox_workspace_write.network_access': lambda v: v is False,
                      'web_search': lambda v: v == 'disabled', 'mcp_servers': lambda v: v == {}})
            else:
                shape(params, {'threadId': lambda v: v == self.thread_id,
                               'effort': lambda v: v in {'low', 'medium', 'high', 'xhigh', 'max', 'ultra'},
                               'input': lambda v: isinstance(v, list) and len(v) == 1})
                shape(params['input'][0], {'type': lambda v: v == 'text', 'text': text})
            return
        shape(value, {'id': lambda v: type(v) is int and v >= 0},
              {'result': lambda v: isinstance(v, dict), 'error': lambda v: isinstance(v, dict)})
        if ('result' in value) == ('error' in value):
            raise ValueError('invalid outgoing response')
        if 'error' in value:
            if value['error'] != {'code': -32601, 'message': 'Unsupported gate request'}:
                raise ValueError('unreviewed error response')
        elif value['result'] not in ({'decision': 'accept'}, {'decision': 'decline'},
                                     {'action': 'decline', 'content': {}}):
            raise ValueError('unreviewed approval response')

    def rpc(self, method, params):
        if method not in {'initialize', 'thread/start', 'turn/start'} or self._next_id >= 3:
            self.close()
            raise ValueError('unreviewed RPC method or lifetime cap')
        self._next_id += 1
        self._expected, self._response = (self._next_id, method), None
        try:
            self._write({'id': self._next_id, 'method': method, 'params': params})
            deadline = min(self._deadline, time.monotonic() + 10)
            while self._response is None:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise TimeoutError('app-server startup timeout')
                raw = self._read_chunk(self.process, remaining)
                self.feed(raw, eof=not raw)
            return self._response
        except Exception:
            self.close()
            raise
        finally:
            self._expected, self._response = None, None

    def run(self):
        try:
            while not self.completed:
                raw = self._read_chunk(self.process, self._remaining())
                self.feed(raw, eof=not raw)
        finally:
            self.close()


def read_stdio(process, timeout):
    with selectors.DefaultSelector() as selector:
        selector.register(process.stdout, selectors.EVENT_READ)
        if not selector.select(timeout):
            raise TimeoutError('app-server silent')
        return os.read(process.stdout.fileno(), 65536)


class OwnedProcess:
    """Only created at launch; TERM/KILL target this owned process group."""
    def __init__(self, process):
        self._process = process
        self.stdin, self.stdout = process.stdin, process.stdout
    def terminate(self):
        os.killpg(self._process.pid, signal.SIGTERM)
    def kill(self):
        os.killpg(self._process.pid, signal.SIGKILL)
    def wait(self, timeout):
        return self._process.wait(timeout=timeout)


def check_codex_home_config(home):
    """The only accepted local configuration is absent or exactly empty bytes."""
    path = Path(home) / 'config.toml'
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except FileNotFoundError:
        return
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or os.read(fd, 1) != b'':
            raise ValueError('unexpected CODEX_HOME config.toml')
    finally:
        os.close(fd)


# Every file or folder a Codex client of the reviewed range reads as configuration, besides config.toml.
CODEX_LAYER_NAMES = ('config.toml', 'managed_config.toml', 'requirements.toml', 'rules', 'hooks.json',
                     'config.json', 'config.yaml', 'config.yml')
MAX_CODEX_HOME_ENTRIES = 4096


def check_codex_config_layers(environ, cwd, *, system=False):
    """S18-R3-N5: every configuration layer is absent or exact; an unknown layer refuses.

    Layers: system/managed (bridge check, real launches), project `.codex` in the working directory and
    each ancestor, the account's `~/.codex` when it is not CODEX_HOME, and CODEX_HOME itself (exact-empty
    config.toml, no managed/requirements/rules/hooks/legacy files, no profile or other TOML file)."""
    home = environ['CODEX_HOME']
    if system:
        from .. import bridge
        if bridge.codex_managed_configuration_present():
            raise ValueError('Codex system or managed configuration applies')
    workspace = Path(cwd)
    for folder in {workspace, Path(os.path.realpath(cwd))}:
        if any(os.path.lexists(parent / '.codex') for parent in (folder, *folder.parents)):
            raise ValueError('a project Codex configuration layer is reachable')
    user = environ.get('HOME')
    if isinstance(user, str) and user.startswith('/') and os.path.realpath(Path(user) / '.codex') != os.path.realpath(home):
        if any(os.path.lexists(Path(user) / '.codex' / name) for name in CODEX_LAYER_NAMES):
            raise ValueError('a user Codex configuration layer is reachable')
    try:
        with os.scandir(home) as entries:
            for count, entry in enumerate(entries, 1):
                name = entry.name.lower()
                if (count > MAX_CODEX_HOME_ENTRIES or (name in CODEX_LAYER_NAMES and name != 'config.toml')
                        or (name.endswith('.toml') and name != 'config.toml')):
                    raise ValueError('unknown or unexpected CODEX_HOME configuration layer')
    except FileNotFoundError:
        pass
    except OSError as exc:
        raise ValueError('CODEX_HOME cannot be inspected') from exc
    check_codex_home_config(home)


def open_session(gate, *, executable, cwd, environ, model, effort, prompt, popen=None, read_chunk=None):
    if (gate.provider != 'codex' or gate.closed or not isinstance(executable, str) or not executable.startswith('/')
            or cwd != gate.policy.workspace or not isinstance(environ, dict)
            or not identifier(model) or effort not in {'low', 'medium', 'high', 'xhigh', 'max', 'ultra'}
            or not text(prompt) or not prompt or len(prompt.encode()) > 65536):
        raise ValueError('invalid app-server launch')
    if environ.keys() - {'CODEX_HOME', 'HOME', 'PATH', 'LANG', 'LC_ALL', 'TMPDIR', 'SSL_CERT_FILE'}:
        raise ValueError('unreviewed app-server environment')
    if not isinstance(environ.get('CODEX_HOME'), str) or not environ['CODEX_HOME'].startswith('/'):
        raise ValueError('isolated CoCoLo CODEX_HOME required')
    injected = popen is not None
    process = None
    environ = dict(environ)  # one snapshot: the checked values are the launched values
    try:
        refuse_native('codex', 'gate')  # GL-SCOPE-1: inside the try, so the refused gate is closed (terminal)
        check_codex_config_layers(environ, cwd, system=not injected)
        if not injected:
            from .. import providers
            providers._require_no_api_keys(environ)
            resolved, _ = providers.resolve_client('codex', untrusted=[Path(cwd)])
            if executable != resolved:
                raise ValueError('app-server executable differs from trusted adapter client')
        check_codex_config_layers(environ, cwd, system=not injected)  # again, immediately before the spawn
        launch = child_launch('codex', [executable, 'app-server', '--listen', 'stdio://'], environ, path='gate')
        process = (popen or subprocess.Popen)(launch.argv, cwd=cwd,
                    env=launch.environment, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                    start_new_session=True, bufsize=0, close_fds=True)
        if not injected:
            process = OwnedProcess(process)
            os.set_blocking(process.stdin.fileno(), False)
        session = CodexGateTransport(gate, process, read_chunk=read_chunk)
    except Exception:
        gate.close()
        if process is not None:
            try:
                process.kill()
            except ProcessLookupError:
                pass
            finally:
                process.wait(timeout=1)
                for stream in (process.stdin, process.stdout):
                    stream.close()
        raise
    try:
        session.rpc('initialize', {'clientInfo': {'name': 'cocolo', 'version': 's18-interim'},
                                   'capabilities': {'experimentalApi': True}})
        session._write({'method': 'initialized'})
        result = session.rpc('thread/start', {'model': model, 'approvalPolicy': 'untrusted',
                  'sandbox': 'workspace-write', 'cwd': cwd,
                  'config': {'model_reasoning_effort': effort, 'sandbox_workspace_write.network_access': False,
                             'web_search': 'disabled', 'mcp_servers': {}}})
        session.thread_id = result['thread']['id']
        result = session.rpc('turn/start', {'threadId': session.thread_id, 'effort': effort,
                                           'input': [{'type': 'text', 'text': prompt}]})
        session.turn_id = result['turn']['id']
        return session
    except Exception:
        session.close()
        raise
