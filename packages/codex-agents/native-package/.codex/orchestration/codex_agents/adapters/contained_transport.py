"""U10's switched-off container Adapter. No native provider fallback or reconnect.

Claude uses stream-json. Codex uses the image's long-lived app-server, with one thread
and one turn at a time; CODEX_HOME stays on this container's home tmpfs. Authentication
is never mounted by this route. Provider compatibility/authentication/resume across
replacement require U21 evidence. A rotation uses a fresh sealed session and the Runner continuation packet.
"""
from collections import deque
from contextlib import contextmanager, nullcontext
from datetime import datetime
import json
import os
import signal
import threading
import time
import uuid

from .. import container_runtime as cr, runner_proc
from ..child_launch import runner_session_identity, retire_runner_session
from .runner_transport import Adapter, EVENTS_MAX

EVENT_LINE_BYTES = 64 * 1024
CLAUDE_ANSWER_BYTES = 64 * 1024
CLAUDE_RESULT_BYTES = 1024 * 1024
QUEUE_BYTES = 1024 * 1024
WRITE_SECONDS = 10.0
MIN_USEFUL_WORK_SECONDS = 10.0
SUCCESSOR_STARTUP_COMMANDS = 8


class EventBuffer:
    """Wire bytes and event count bounded together; cancellation wakes a full reader."""
    def __init__(self, *, claude=False):
        self._items = deque()
        self._condition = threading.Condition()
        self.bytes_held = 0
        self._generation = None
        self.claude = claude

    def line_limit(self, raw):
        # Only Claude terminal frames need room for the duplicated, JSON-escaped
        # answer. Other events and Codex retain the original 64 KiB bound.
        if self.claude:
            try:
                value = json.loads(raw)
                if isinstance(value, dict) and value.get('type') == 'result':
                    return CLAUDE_RESULT_BYTES
            except (ValueError, RecursionError):
                pass
        return EVENT_LINE_BYTES

    def set_generation(self, generation):
        with self._condition:
            self._generation = generation

    def offer(self, raw, abandoned):
        raw = raw.encode('utf-8') if isinstance(raw, str) else raw
        if len(raw) > CLAUDE_RESULT_BYTES or len(raw) > self.line_limit(raw):
            raise ValueError('container event line exceeds its byte limit')
        with self._condition:
            generation = self._generation  # stamp arrival, even if backpressure delays enqueue
            while not abandoned.is_set():
                if len(self._items) < EVENTS_MAX and self.bytes_held + len(raw) <= QUEUE_BYTES:
                    self._items.append((raw, generation))
                    self.bytes_held += len(raw)
                    self._condition.notify_all()
                    return True
                self._condition.wait(.05)
        return False

    def get(self, timeout, *, with_generation=False):
        with self._condition:
            if not self._items:
                self._condition.wait(max(0, timeout))
            if not self._items:
                return (None, None) if with_generation else None
            raw, generation = self._items.popleft()
            self.bytes_held -= len(raw)
            self._condition.notify_all()
        try:
            value = json.loads(raw)
        except (ValueError, RecursionError):
            value = None
        value = value if isinstance(value, dict) else None
        return (value, generation) if with_generation else value


def classify_exit(deadline_ms, finished_ms, stop_reason, attach_lost):
    """Engine finish time plus recorded stop, never exit status 137 (also OOM/manual kill)."""
    if stop_reason in ('absolute_deadline', 'container_deadline', 'deadline'):
        return 'container_deadline'
    if stop_reason:
        return stop_reason
    if finished_ms is not None and finished_ms >= deadline_ms:
        return 'container_deadline'
    return 'transport_lost' if attach_lost else 'container_exit'


def _timestamp(value):
    try:
        return datetime.fromisoformat(value.replace('Z', '+00:00')).timestamp() * 1000
    except (AttributeError, ValueError, OverflowError):
        return None


class ContainedTransport(Adapter):
    """A single sealed start; ordinary turns reuse it. A new instance never reattaches.

    The caller must account each polled result before pump(). The runner's existing
    gate is consulted immediately before writing, including every queued dispatch.
    """
    def __init__(self, policy, *, launcher, bridge_run_id, session_id, provider, deadline_ns, networked=True, child_dispatch=None):
        from ..runner import _require_contained_construction
        owner = _require_contained_construction()
        self._owner_mutex = getattr(owner, '_check_mutex', None)
        super().__init__(policy)
        if provider not in ('codex', 'claude'):
            raise ValueError('unknown provider')
        self.child_dispatch = child_dispatch  # host-admitted launch context, never populated from wire data
        self.provider = provider
        self.launcher, self.bridge_run_id, self.session_id = launcher, bridge_run_id, session_id
        self.deadline_ns, self.networked = deadline_ns, networked
        # The runner constructs its adapter before reserving its writer. Build
        # protection at reservation, before capacity or any sealed launch/output.
        self._scrub_result = None
        self.events = EventBuffer(claude=provider == 'claude')
        self._abandon = threading.Event()
        self._lock = threading.RLock()
        self._queued = deque()
        self._queued_bytes = 0
        self._inflight = False
        self._usage_result = None  # one host-owned receipt; never decoded from child JSON
        self._usage_failure = False
        self._recording_result = False
        self._claude_request_id = None
        self._generation = None
        self.claude_session_id = str(uuid.uuid4())
        self._started = None
        self._attempted = False
        self._receipt = None
        self._eof = False
        self._eof_reported = False
        self.end_reason = None
        self._credential_refusal = False
        self.successor_allowed = False
        self.thread_id = None
        self.turn_id = None
        self._turn_request = None
        self._pending_completion = None
        self.stop_error = None
        self._request = 0
        self._reader = None
        self._stop_future = None
        runtime = launcher.runtime
        self.stop_allowance = (launcher.config.grace_seconds + cr.DEFAULT_GONE_TIMEOUT_SECONDS
                               + 4 * runtime.command_timeout + WRITE_SECONDS)
        self.successor_startup_allowance = (cr.DEADLINE_STARTUP_ALLOWANCE_SECONDS
            + SUCCESSOR_STARTUP_COMMANDS * runtime.command_timeout + 2 * WRITE_SECONDS)
        self.successor_allowance = self.successor_startup_allowance + MIN_USEFUL_WORK_SECONDS + self.stop_allowance
        self.rotation_allowance = self.stop_allowance

    @contextmanager
    def _serialized(self):
        # Global order: runner admission/retirement, then transport state. The
        # gate can re-enter the owner mutex while this thread holds both.
        with self._owner_mutex if self._owner_mutex is not None else nullcontext():
            with self._lock:
                yield

    def protect_result(self):
        if self._scrub_result is not None:
            return
        try:
            self._scrub_result = self.launcher.result_scrubber(self.provider, self.bridge_run_id, session_id=self.session_id)
        except Exception:
            entry = self.launcher.journal.container_entry(self.bridge_run_id)
            if entry is not None:
                self.launcher.release_admission(entry['run_handle'])
            # Only unused reservations live in this map; started writers remain
            # owned by runtime custody even when result protection refuses.
            self.launcher.release_runner_writer(self.session_id)
            raise OSError('Login material could not be protected; no child was started.') from None

    def holds_writer_custody(self):
        return self._started is not None and not self.launcher.journal.custody_closed(self._started.token)

    def reserve_writer(self):
        if self._started is None:
            self.launcher.reserve_runner_writer(self.session_id, self.provider)
        elif not self.holds_writer_custody():
            from ..container_launch import ContainerLaunchRefused
            raise ContainerLaunchRefused('cocolo_login_busy',
                'This session has ended; retry with a new session; no capacity was taken.')
        self.protect_result()

    def reserve_successor_writer(self, predecessor):
        if self.launcher is not predecessor.launcher or self.provider != predecessor.provider:
            raise OSError('The successor must retain the same launcher and provider writer.')
        self.launcher.reserve_runner_successor(self.session_id, self.provider, predecessor._started)
        self.protect_result()

    def release_writer(self):
        self.launcher.release_runner_writer(self.session_id)

    def argv_for(self, model, effort):
        if self.provider == 'codex':
            return ['/usr/local/bin/codex', 'app-server', '--listen', 'stdio://']
        return ['/usr/local/bin/claude', '-p', '--input-format', 'stream-json', '--output-format',
                'stream-json', '--verbose', '--session-id', self.claude_session_id,
                '--model', model, '--effort', effort,
                '--append-system-prompt', 'Each user message is a CoCoLo request envelope. Perform its prompt. '
                'Return structured output with cocolo_request_id copied exactly from that envelope and answer '
                'containing your answer. Never reuse a previous request ID.',
                '--json-schema', json.dumps({'type': 'object', 'properties': {
                    'cocolo_request_id': {'type': 'string'}, 'answer': {'type': 'string'}},
                    'required': ['cocolo_request_id', 'answer'], 'additionalProperties': False})]

    def start(self, model, effort, cwd, extra_env=None):
        if self._attempted:
            raise OSError('this container attempt cannot be reused or reattached')
        if extra_env or not self.may_dispatch():
            raise OSError('container start refused by dispatch/environment gate')
        self.reserve_writer()
        if not self.may_dispatch():
            raise OSError('container start refused by dispatch gate')
        self._attempted = True
        self._effort = effort
        self._started = self.launcher.start_runner(self.bridge_run_id, self.session_id, provider=self.provider,
            command=self.argv_for(model, effort), workspace=cwd, run_tag='0' * 32, deadline_ns=self.deadline_ns,
            interactive=True, networked=self.networked)
        try:
            self._receipt = runner_session_identity(self.session_id)
            runtime = self.launcher.runtime_of(self._started)
            info = runtime.inspect_container(self._started.container_id,
                labels={cr.KIND_LABEL: cr.RUNNER_KIND, cr.RUN_LABEL: self._started.token})
            if not isinstance(info, dict):
                raise OSError('container deadline cannot be inspected')
            born = _timestamp(info.get('State', {}).get('StartedAt'))
            timeout = info.get('Config', {}).get('Timeout')
            entry = self.launcher.journal.entry(self._started.token)
            if born is None or type(timeout) is not int or not 0 < timeout <= cr.MAX_TIMEOUT_SECONDS:
                raise OSError('container deadline cannot be established')
            self.deadline_ns = min(self.deadline_ns, time.monotonic_ns()
                + int((entry['deadline_at_ms'] - time.time() * 1000) * 1_000_000))
            self._admission_deadline_ms = entry['deadline_at_ms']
            # Admission-derived engine timeouts include a startup reserve; that small
            # gap is not a fresh container lifetime and must never cause rotation.
            self._container_limited = timeout == cr.MAX_TIMEOUT_SECONDS
            if self._container_limited:
                self.rotation_allowance = self.stop_allowance + self.successor_allowance
            self._deadline_ms = min(entry['deadline_at_ms'], born + timeout * 1000)
            remaining = min((self.deadline_ns - time.monotonic_ns()) / 1e9,
                            (self._deadline_ms - time.time() * 1000) / 1000)
            self._monotonic_end = time.monotonic() + remaining
            if remaining <= self.stop_allowance:
                raise OSError('too little container lifetime remains for a turn and custody closure')
            argv = self.launcher.interactive_attach_arguments(self._started)
            environment = {key: os.environ[key] for key in cr.PODMAN_ENVIRONMENT if key in os.environ}
            self._helper_pending = True
            self.launcher.journal.helpers(self._started.token, 'pending')
            try:
                self.proc = runner_proc.ProcGroup(argv, cwd=str(cwd), env=environment,
                                                 line_limit=(CLAUDE_RESULT_BYTES if self.provider == 'claude'
                                                             else EVENT_LINE_BYTES),
                                                 overflow_line='{"type":"_event_too_large"}\n',
                                                 custody_writer=self._record_helper)
            except runner_proc.ForkNotStarted:
                self._helper_pending = False
                self.launcher.journal.helpers(self._started.token, 'gone')
                raise
            self._reader = threading.Thread(target=self._read, daemon=True)
            self._reader.start()
            if self.provider == 'codex':
                self._rpc('initialize', {'clientInfo': {'name': 'cocolo', 'version': 's26-u10'},
                                        'capabilities': {'experimentalApi': True}})
                self._write({'method': 'initialized'})
                result = self._rpc('thread/start', {'model': model, 'approvalPolicy': 'never',
                    'sandbox': 'workspace-write', 'cwd': '/workspace',
                    'config': {'model_reasoning_effort': effort, 'mcp_servers': {}, 'web_search': 'disabled'}})
                self.thread_id = result['thread']['id']
                if not isinstance(self.thread_id, str) or not self.thread_id:
                    raise OSError('container returned no Codex thread')
        except BaseException:
            try:
                self._finish('transport_lost')
            except BaseException:
                pass  # preserve the original start failure
            finally:
                try:
                    self.close()
                except BaseException:
                    pass  # close retains custody; never replace the original error
            raise

    def _record_helper(self, record):
        if record is None:
            return  # close also requires the reader to finish before declaring helpers gone
        self.launcher.journal.helpers(self._started.token, 'recorded',
            {'version': runner_proc.CUSTODY_VERSION, 'boot': record.get('boot'), 'groups': [record]})

    def _remaining(self):
        return max(0, min(self._monotonic_end - time.monotonic(),
                          (self._deadline_ms - time.time() * 1000) / 1000))

    def successor_has_room(self, *, closing_predecessor=False):
        remaining = min((self.deadline_ns - time.monotonic_ns()) / 1e9,
                        (self._admission_deadline_ms - time.time() * 1000) / 1000)
        reserve = self.successor_allowance + (self.stop_allowance if closing_predecessor else 0)
        return self._container_limited and remaining > reserve

    def _cancel_write(self):
        try:
            return self._abandon.is_set() or not self.may_dispatch() or self._remaining() <= self.stop_allowance
        except Exception:
            return True

    def _write(self, value):
        if self._cancel_write():
            raise OSError('container dispatch cancelled')
        self.proc.write(json.dumps(value, ensure_ascii=False) + '\n', WRITE_SECONDS, cancel=self._cancel_write)

    def _rpc(self, method, params):
        self._request += 1
        identifier = self._request
        self._write({'id': identifier, 'method': method, 'params': params})
        end = time.monotonic() + WRITE_SECONDS
        while time.monotonic() < end and not self._cancel_write():
            value = self.events.get(.05)
            if value is None:
                continue
            if value.get('id') == identifier:
                if 'error' in value or not isinstance(value.get('result'), dict):
                    break
                return value['result']
        raise OSError('container protocol handshake failed or timed out')

    def _read(self):
        # Never even obtain stdout without the reservation's protected reader.
        if self._scrub_result is None:
            raise OSError('Login material could not be protected; no result was read.')
        try:
            for line in self.proc.stdout:
                raw = line.encode('utf-8')
                if len(raw) > CLAUDE_RESULT_BYTES or len(raw) > self.events.line_limit(raw):
                    # A bounded marker preserves ordering without retaining the large line.
                    if not self.events.offer('{"type":"_event_too_large"}', self._abandon):
                        return
                    continue
                for frame in self._scrub_result.feed(json.loads(line)):
                    if not self.events.offer(json.dumps(frame), self._abandon):
                        return
            for frame in self._scrub_result.finish():
                if not self.events.offer(json.dumps(frame), self._abandon):
                    return
        except (ValueError, RecursionError):
            self._credential_refusal = True
            self._finish('launch_failed')
        except OSError:
            self._finish('transport_lost')
        finally:
            self._eof = True

    def _finish(self, reason):
        if self.end_reason is None:
            self.end_reason = reason
            self._abandon.set()
            if self._started is not None:
                stop = 'absolute_deadline' if reason in ('container_rotation', 'container_deadline') else 'monitor_unavailable'
                try:
                    self._stop_future = self.launcher.request_stop(self._started, stop)
                except Exception as error:
                    self.stop_error = error  # preserve the first failure for diagnosis
                    self.successor_allowed = False
                    self.end_reason = 'launch_failed' if self._credential_refusal else 'transport_lost'
                    # close() must still prove both custody domains.

    def _check_end(self):
        if self.end_reason is not None or self._started is None:
            return
        if self._eof or self.proc.poll() is not None:
            runtime = self.launcher.runtime_of(self._started)
            info = runtime.inspect_container(self._started.container_id,
                labels={cr.KIND_LABEL: cr.RUNNER_KIND, cr.RUN_LABEL: self._started.token})
            state = info.get('State', {}) if isinstance(info, dict) else {}
            entry = self.launcher.journal.entry(self._started.token)
            self._finish(classify_exit(self._deadline_ms, _timestamp(state.get('FinishedAt')),
                                      entry.get('stop_reason'), True))
        elif self._remaining() <= self.rotation_allowance:
            self._finish('container_rotation' if self.successor_has_room(closing_predecessor=True)
                         else 'container_deadline')

    def send(self, text):
        size = len(text.encode('utf-8'))
        with self._serialized():
            self._check_end()
            if not self.is_alive():
                raise OSError('container session is not running')
            if self._queued_bytes + size > QUEUE_BYTES or len(self._queued) >= EVENTS_MAX:
                raise ValueError('container input queue is full; retry after draining')
            self._queued.append(text)
            self._queued_bytes += size
            self._busy = True
            self.pump()

    def pump(self):
        with self._serialized():
            if not self.may_dispatch():
                return
            self._check_end()
            if (self.end_reason or self._inflight or self._usage_result is not None
                    or self._recording_result or not self._queued or not self.may_dispatch()):
                return
            text = self._queued[0]
            self._usage_result = None  # the preceding completion has been consumed and recorded
            self._usage_failure = False
            self._generation = object()
            self.events.set_generation(self._generation)
            self._inflight = True
            try:
                if self.provider == 'claude':
                    self._claude_request_id = str(uuid.uuid4())
                    text = json.dumps({'cocolo_request_id': self._claude_request_id, 'prompt': text})
                    self._write({'type': 'user', 'session_id': self.claude_session_id,
                                 'message': {'role': 'user', 'content': text}})
                else:
                    self._request += 1
                    self._turn_request = self._request
                    self.turn_id = None
                    self._write({'id': self._request, 'method': 'turn/start', 'params': {
                        'threadId': self.thread_id, 'effort': self._effort,
                        'input': [{'type': 'text', 'text': text}]}})
            except (OSError, ValueError):
                # A partial prompt is not replayable. Close this attempt before any successor.
                self._queued_bytes -= len(self._queued.popleft().encode('utf-8'))
                self._finish('transport_lost')
                raise
            self._queued_bytes -= len(self._queued.popleft().encode('utf-8'))
            self._inflight = True

    def _child_exchange_event(self, value):
        """An explicit complete assistant answer can carry the child exchange envelope.

        Codex deltas are not accumulated into a second unbounded buffer. Its complete
        agentMessage item and Claude's validated terminal answer use bounded frames.
        The host Runner validates every field, nonce and payload before consumption.
        """
        text = None
        if self.provider == 'claude' and value.get('type') == 'result':
            output = value.get('structured_output')
            text = output.get('answer') if isinstance(output, dict) else None
        elif self.provider == 'codex' and value.get('method') == 'item/completed' and 'id' not in value:
            params = value.get('params')
            if isinstance(params, dict) and params.get('threadId') == self.thread_id:
                item = params.get('item')
                if isinstance(item, dict) and item.get('type') == 'agentMessage':
                    text = item.get('text')
        if isinstance(text, str):
            try:
                from ..runner_exchange import _object
                event = json.loads(text, object_pairs_hook=_object)
            except (ValueError, RecursionError):
                return None
            if isinstance(event, dict) and event.get('type') == 'child_exchange':
                return event
        return None

    def _protocol_refusal(self, detail):
        """Fail the host attempt, never attribute unusable child usage to a request."""
        self._finish('transport_lost')
        self._inflight = False
        self._busy = bool(self._queued)
        self.events.set_generation(None)
        value = {'type': 'result', 'is_error': True, 'error': 'Claude protocol refusal: ' + detail}
        self._usage_result = value
        self._usage_failure = True
        return value

    def poll(self, timeout=.2):
        # Serialize dequeue/receipt publication with dispatch and other pollers.
        with self._serialized():
            return self._poll_locked(timeout)

    def _poll_locked(self, timeout):
        self._check_end()
        if self.end_reason:
            if self._eof_reported:
                return None
            self._eof_reported = True
            return {'type': '_eof', 'reason': self.end_reason,
                    'crash': False if self._credential_refusal else self.end_reason not in (
                        'container_rotation', 'container_deadline', 'transport_lost'),
                    **({'error': 'Login credentials could not be protected.'} if self._credential_refusal else {})}
        value, generation = self.events.get(timeout, with_generation=True)
        if value is None:
            return None
        if value.get('type') == '_event_too_large':
            # A synthetic result cannot stop the provider's active turn. Cancel the
            # whole attempt before releasing it, so pump and late output stay fenced.
            current = self._inflight and generation is self._generation
            self._finish('transport_lost')
            with self._serialized():
                self._inflight = False
                self._busy = bool(self._queued)
                self.turn_id = self._turn_request = self._pending_completion = None
            value = {'type': 'result', 'is_error': True, 'error': 'event too large'}
            self.events.set_generation(None)
            self._usage_result = value if current else None
            self._usage_failure = current
            return value
        if generation is not self._generation:
            return None  # buffered before this host dispatch; cannot complete it
        if self.provider == 'claude' and value.get('type') == 'assistant':
            # Claude assistant blocks carry no host request nonce. In particular,
            # a late A block cannot be assigned to B by its arrival time. Only the
            # validated terminal answer enters text recording/display/exchange.
            message = value.get('message')
            if isinstance(message, dict):
                content = message.get('content')
                value = dict(value, message=dict(message, content=[block for block in
                    (content if isinstance(content, list) else [])
                    if isinstance(block, dict) and block.get('type') != 'text']))
        if value.get('type') == 'child_exchange':
            return value  # closed envelope and nonce are validated by Runner.feed
        if self.provider == 'codex':
            method = value.get('method')
            params = value.get('params', {})
            if not isinstance(params, dict) or 'error' in value or ('id' in value and method):
                self._finish('transport_lost')  # unexpected server request: never grant tool/owner authority
                return self.poll(0)
            if value.get('id') == self._turn_request and self._turn_request is not None:
                result = value.get('result')
                turn = result.get('turn') if isinstance(result, dict) else None
                if not isinstance(turn, dict) or not isinstance(turn.get('id'), str) or not turn['id']:
                    self._finish('transport_lost')
                    return self.poll(0)
                self.turn_id = turn['id']
                self._turn_request = None
                pending, self._pending_completion = self._pending_completion, None
                if pending is None:
                    return None
                value = pending
                method, params = value['method'], value['params']
            if method == 'turn/completed' and params.get('threadId') == self.thread_id:
                turn = params.get('turn')
                if not isinstance(turn, dict) or not isinstance(turn.get('id'), str):
                    self._finish('transport_lost')
                    return self.poll(0)
                if self._turn_request is not None and self._inflight:
                    if self._pending_completion is not None:
                        self._finish('transport_lost')  # one pending event, never an unbounded reorder queue
                        return self.poll(0)
                    self._pending_completion = value
                    return None
                if self.turn_id is None or turn['id'] != self.turn_id or not self._inflight:
                    return None
                self.turn_id = None
                value = {'type': 'result', 'session_id': self.thread_id,
                         'is_error': turn.get('status') != 'completed',
                         'codex_usage': {'known': False, 'reason': 'contained usage not independently observed'}}
            elif method == 'item/completed' and params.get('threadId') == self.thread_id:
                return value  # preserve the complete frame; admitted Runner extracts an additional exchange
            elif method == 'item/agentMessage/delta' and params.get('threadId') == self.thread_id:
                value = {'type': 'assistant', 'session_id': self.thread_id, 'message': {
                    'role': 'assistant', 'content': [{'type': 'text', 'text': params.get('delta', '')}]}}
            else:
                return None
        if value.get('type') == 'result':
            with self._serialized():
                if not self._inflight or self._usage_result is not None:
                    return None  # duplicate, unsolicited or foreign-session terminal frame
                if self.provider == 'claude':
                    # Arrival generation only fences buffered frames. The echoed
                    # nonce binds wire content to a request even after B dispatches.
                    output = value.get('structured_output')
                    session = value.get('session_id')
                    if session is not None and session != self.claude_session_id:
                        return None
                    identifier = output.get('cocolo_request_id') if isinstance(output, dict) else None
                    if isinstance(identifier, str) and identifier != self._claude_request_id:
                        return None  # identified stale result, even if its answer is malformed
                    if (not isinstance(output, dict) or set(output) != {'cocolo_request_id', 'answer'}
                            or not isinstance(identifier, str) or not isinstance(output['answer'], str)):
                        return self._protocol_refusal('expected structured_output with string cocolo_request_id and answer')
                    if session != self.claude_session_id:
                        return self._protocol_refusal('expected session_id for the selected Claude session')
                    try:
                        answer_bytes = len(output['answer'].encode('utf-8'))
                    except UnicodeError:
                        return self._protocol_refusal('answer must be valid UTF-8')
                    if answer_bytes > CLAUDE_ANSWER_BYTES:
                        return self._protocol_refusal('answer exceeds 65536 UTF-8 bytes (64 KiB)')
                self._usage_result = value
                self.events.set_generation(None)
                self._inflight = False
                self._busy = bool(self._queued)
        return value

    @contextmanager
    def completing_usage(self):
        """Keep pump fenced through the Runner's accounting and record writes.

        The lock excludes other threads; the flag also excludes reentrant pump
        callbacks. An exception retains the fence until this adapter is closed.
        """
        with self._serialized():
            self._recording_result = True
            yield
            self._recording_result = False

    def consume_usage_result(self, event):
        """One-shot host receipt for this adapter's current request, not a wire field.

        Replacement, close and first consumption revoke it; dispatch waits for it. The
        runner checks the currently admitted adapter, so a prior session cannot charge
        its successor. JSON copies and child-supplied request/session IDs grant nothing.
        """
        with self._serialized():
            if ((self._abandon.is_set() and not self._usage_failure)
                    or self._usage_result is not event):
                return False
            self._usage_result = None
            self._usage_failure = False
            return True

    def is_alive(self):
        return self.proc is not None and not self._abandon.is_set() and self.proc.poll() is None

    def is_idle(self):
        return self.is_alive() and not self._inflight and not self._queued

    def unsent(self):
        with self._serialized():
            out = list(self._queued)
            self._queued.clear()
            self._queued_bytes = 0
            return out

    def close(self, wait_s=0, sigint_wait_s=1, term_wait_s=1, kill_wait_s=1):
        self._abandon.set()  # before any lock/wait: cancel both a blocked writer and a full reader
        with self._serialized():
            self._usage_result = None
            self._usage_failure = False
            self.events.set_generation(None)
        if self._started is None:
            self.release_writer()
            return not self._attempted
        self.successor_allowed = False
        container_gone = helper_gone = reader_gone = False
        error = None
        try:
            container_gone = self.launcher.stop(self._started, 'run_ended') is True
        except BaseException as caught:
            error = caught
        finally:
            try:
                if self.proc is not None:
                    self.proc.close_stdin()
            except BaseException as caught:
                error = error or caught
            finally:
                try:
                    helper_gone = (self.proc is None and not getattr(self, '_helper_pending', False)) or (self.proc is not None and self.proc.end(
                        ((None, wait_s), (signal.SIGINT, sigint_wait_s),
                         (signal.SIGTERM, term_wait_s), (signal.SIGKILL, kill_wait_s))) is True)
                except BaseException as caught:
                    error = error or caught
                finally:
                    try:
                        if self._reader is not None:
                            self._reader.join(.2)
                        reader_gone = self._reader is None or not self._reader.is_alive()
                    except BaseException as caught:
                        error = error or caught
        if error is not None:
            raise error
        if helper_gone and reader_gone:
            self.launcher.journal.helpers(self._started.token, 'gone')
        container_gone = self.launcher.complete_custody(self._started)
        self.successor_allowed = (container_gone and helper_gone and reader_gone and self._receipt is not None
                                  and self.launcher.journal.custody_closed(self._started.token))
        if self.successor_allowed and self._receipt is not None:
            try:
                retire_runner_session(self.session_id, self._receipt)
            except BaseException:
                self.successor_allowed = False
                raise
        return self.successor_allowed
