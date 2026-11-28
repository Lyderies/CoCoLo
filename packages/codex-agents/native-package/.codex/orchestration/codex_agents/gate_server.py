"""Attempt-local pre-effect authority. No service, file or process starts on import.

Journal acknowledgements precede publication. All authority is private in this
process and disappears on failure; a JSON allow alone is never an authority.
Callbacks have one bounded daemon worker per active server. A timed-out worker
closes the server permanently, so a hung callback cannot accumulate more work.
"""
from __future__ import annotations
from copy import deepcopy
import hashlib
import json
import math
import os
from pathlib import Path
import queue
import re
import stat
import threading
import time

from . import gate_policy as gp

MAX_FRAME_BYTES = 128 * 1024
MAX_LIFETIME_BYTES = 8 * 1024 * 1024
MAX_EFFECTS = 4096
MAX_LIFETIME_SECONDS = 3600
DECISION_TTL_MS = 1000
BINDING_FIELDS = frozenset({'run_id', 'attempt_id', 'effect_id', 'request_digest'})


def identifier(value):
    return isinstance(value, str) and re.fullmatch(r'[A-Za-z0-9_.:/-]{1,128}', value) is not None


def canonical(value):
    try:
        raw = json.dumps(value, sort_keys=True, separators=(',', ':'), ensure_ascii=True, allow_nan=False).encode()
    except (ValueError, TypeError, RecursionError) as exc:
        raise ValueError('invalid gate JSON') from exc
    if len(raw) > MAX_FRAME_BYTES:
        raise ValueError('gate frame limit')
    return raw


def decode(raw):
    if not isinstance(raw, bytes) or not raw or len(raw) > MAX_FRAME_BYTES:
        raise ValueError('gate frame limit')
    def unique(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                raise ValueError('duplicate gate field')
            result[key] = value
        return result
    def invalid(value):
        raise ValueError('non-finite gate number')
    try:
        value = json.loads(raw.decode('utf-8', 'strict'), object_pairs_hook=unique, parse_constant=invalid)
        # Bound nesting and node counts even for valid JSON.
        pending, count = [(value, 0)], 0
        while pending:
            node, depth = pending.pop()
            count += 1
            if count > 8192 or depth > 24:
                raise ValueError('gate JSON complexity limit')
            if isinstance(node, float) and not math.isfinite(node):
                raise ValueError('non-finite gate number')
            if isinstance(node, dict):
                pending.extend((child, depth + 1) for child in node.values())
            elif isinstance(node, list):
                pending.extend((child, depth + 1) for child in node)
        return value
    except (UnicodeError, RecursionError) as exc:
        raise ValueError('invalid gate JSON') from exc


class DecisionJournal:
    """Exclusive, private per-attempt JSONL journal; no overwrite or reopen."""
    def __init__(self, path, *, max_records=MAX_EFFECTS, max_bytes=MAX_LIFETIME_BYTES):
        if type(max_records) is not int or not 0 < max_records <= MAX_EFFECTS:
            raise ValueError('journal record cap')
        if type(max_bytes) is not int or not 0 < max_bytes <= MAX_LIFETIME_BYTES:
            raise ValueError('journal byte cap')
        path = Path(path)
        if not path.is_absolute():
            raise ValueError('journal must be absolute')
        path = path.parent.resolve(strict=True) / path.name
        parent = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            info = os.fstat(parent)
            if info.st_uid != os.getuid() or stat.S_IMODE(info.st_mode) & 0o077:
                raise ValueError('journal parent must be owner-private')
            self._fd = os.open(path.name, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600, dir_fd=parent)
            try:
                os.fsync(parent)
            except Exception:
                os.close(self._fd)
                raise
        finally:
            os.close(parent)
        self._records, self._bytes = 0, 0
        self._max_records, self._max_bytes = max_records, max_bytes
        self._closed = False

    def append(self, row):
        raw = canonical(row) + b'\n'
        if self._closed or self._records >= self._max_records or self._bytes + len(raw) > self._max_bytes:
            raise ValueError('journal lifetime cap or closed')
        try:
            view = memoryview(raw)
            while view:
                count = os.write(self._fd, view)
                if count <= 0:
                    raise OSError('short journal write')
                view = view[count:]
            os.fsync(self._fd)
            self._records += 1
            self._bytes += len(raw)
            return True
        except Exception:
            self.close()
            raise

    def close(self):
        if not self._closed:
            self._closed = True
            os.close(self._fd)

    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.close()


class GateServer:
    def __init__(self, *, provider, run_id, attempt_id, policy, journal, owner=None, choices=None,
                 now_ms=None, max_effects=MAX_EFFECTS, lifetime_seconds=900):
        if (provider not in {'claude', 'codex'} or not identifier(run_id) or not identifier(attempt_id)
                or not isinstance(policy, gp.GatePolicy) or not callable(getattr(journal, 'append', None))
                or type(max_effects) is not int or not 0 < max_effects <= MAX_EFFECTS
                or type(lifetime_seconds) not in (int, float) or not math.isfinite(lifetime_seconds)
                or not 0 < lifetime_seconds <= MAX_LIFETIME_SECONDS):
            raise ValueError('invalid gate binding or cap')
        self.choices = gp.InterimChoices() if choices is None else choices
        if type(self.choices) is not gp.InterimChoices:
            raise ValueError('invalid interim choices')
        self.provider, self.run_id, self.attempt_id = provider, run_id, attempt_id
        self.policy, self.journal, self.owner = policy, journal, owner
        self.now_ms = now_ms or (lambda: time.time_ns() // 1_000_000)
        self._deadline = time.monotonic() + lifetime_seconds
        self._max_effects = max_effects
        self._seen, self._tickets, self._consumed = set(), {}, set()
        self._bytes = 0
        self._lock = threading.Lock()
        self.closed = False
        self._bound_adapters = []

    def close(self):
        self.closed = True
        self._tickets.clear()
        for adapter in tuple(self._bound_adapters):
            adapter.release_gate(self)

    def _alive(self):
        if time.monotonic() >= self._deadline:
            self.close()
        return not self.closed

    def effect(self, effect_id, request):
        return {'run_id': self.run_id, 'attempt_id': self.attempt_id, 'effect_id': effect_id,
                'request_digest': hashlib.sha256(canonical(request)).hexdigest()}

    def _ticket(self, effect, outcome):
        return {**effect, 'outcome': outcome, 'expires_at_ms': self.now_ms() + DECISION_TTL_MS}

    def _bounded(self, call, timeout, *, refusal_record=False):
        deadline = time.monotonic() + timeout
        if not refusal_record:
            deadline = min(deadline, self._deadline)
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            self.close()
            raise TimeoutError('gate deadline')
        results = queue.Queue(maxsize=1)
        def work():
            try:
                results.put((True, call()))
            except BaseException as exc:
                results.put((False, exc))
        threading.Thread(target=work, daemon=True, name='cocolo-gate-callback').start()
        try:
            okay, result = results.get(timeout=remaining)
        except queue.Empty as exc:
            self.close()
            raise TimeoutError('gate callback deadline') from exc
        if time.monotonic() >= deadline:
            self.close()
            raise TimeoutError('late gate callback')
        if not okay:
            if isinstance(result, Exception):
                raise result
            raise ValueError('gate callback aborted') from result
        return result

    def _record(self, row, timeout):
        raw = canonical(row)
        if self._bytes + len(raw) > MAX_LIFETIME_BYTES:
            raise ValueError('gate lifetime byte cap')
        if self._bounded(lambda: self.journal.append(deepcopy(row)), timeout,
                         refusal_record=self.closed and row.get('outcome') == 'refuse') is not True:
            raise ValueError('missing durable gate record')
        self._bytes += len(raw)

    def authorize(self, effect_id, request, *, timeout=600):
        # A concurrent/reentrant request cannot borrow another request's worker.
        if not self._lock.acquire(blocking=False):
            self.close()
            return self._ticket(self.effect('invalid', {}), 'refuse')
        try:
            effect = self.effect(effect_id, request)
            refused = self._ticket(effect, 'refuse')
            if (not self._alive() or not identifier(effect_id) or effect_id in self._seen
                    or len(self._seen) >= self._max_effects):
                if len(self._seen) >= self._max_effects:
                    self.close()
                return refused
            if (type(timeout) not in (int, float) or not math.isfinite(timeout) or not 0 < timeout <= 600):
                self.close()
                return refused
            self._seen.add(effect_id)
            valid = (isinstance(request, dict) and request.keys() == {'tool_name', 'tool_input', 'cwd'}
                     and isinstance(request['tool_name'], str) and isinstance(request['tool_input'], dict)
                     and isinstance(request['cwd'], str))
            decision = gp.decide_for_adapter(self.policy, request if valid else None,
                                             provider=self.provider, choices=self.choices)
            if decision.outcome == 'allow' and not decision.record:
                return self._ticket(effect, 'read')
            decided_by = 'gate'
            if decision.outcome == 'escalate':
                decided_by = 'owner'
                question = {**effect, 'request': deepcopy(request), 'reason': decision.reason,
                            'policy_digest': self.policy.digest}
                try:
                    # Choice 10 is fixed to 600; caller/lifetime may only shorten it.
                    wait = min(600, self.policy.owner_wait_seconds, timeout)
                    answer = None if self.owner is None else self._bounded(lambda: self.owner(question, timeout=wait), wait)
                    decision = gp.Decision('allow' if answer is True else 'refuse',
                                           'owner_allow' if answer is True else 'owner_refused', decision.reason, True)
                    decided_by = 'owner'
                except TimeoutError:
                    decision = gp.Decision('refuse', 'owner_timeout', 'Owner approval timed out.', True)
                except Exception:
                    decision = gp.Decision('refuse', 'owner_failed', 'Owner approval unavailable.', True)
            if self.closed and decision.outcome != 'refuse':
                return refused
            ticket = self._ticket(effect, decision.outcome)
            row = {**ticket, 'provider': self.provider, 'kind': 'effect', 'rule': decision.rule,
                   'reason': decision.reason, 'decided_by': decided_by, 'policy_digest': self.policy.digest,
                   'decided_at_ms': self.now_ms()}
            # Still record an owner timeout/refusal if the attempt has just closed.
            self._record(row, min(timeout, 3))
            if not self._alive():
                return refused
            if ticket['outcome'] == 'allow':
                self._tickets[effect_id] = (deepcopy(ticket), time.monotonic() + DECISION_TTL_MS / 1000)
            return ticket
        except Exception:
            self.close()
            return self._ticket({'run_id': self.run_id, 'attempt_id': self.attempt_id,
                                 'effect_id': effect_id if identifier(effect_id) else 'invalid',
                                 'request_digest': '0' * 64}, 'refuse')
        finally:
            self._lock.release()

    def verify(self, effect, decision, *, now_ms):
        return (self._alive() and type(now_ms) is int and isinstance(effect, dict)
                and effect.keys() == BINDING_FIELDS and isinstance(decision, dict)
                and decision.keys() == BINDING_FIELDS | {'outcome', 'expires_at_ms'}
                and decision.get('outcome') == 'allow' and type(decision.get('expires_at_ms')) is int
                and decision['expires_at_ms'] - DECISION_TTL_MS <= now_ms < decision['expires_at_ms']
                and self.now_ms() < decision['expires_at_ms']
                and effect.get('run_id') == self.run_id and effect.get('attempt_id') == self.attempt_id
                and all(effect.get(k) == decision.get(k) for k in BINDING_FIELDS)
                and identifier(effect.get('effect_id')) and effect['effect_id'] not in self._consumed
                and self._tickets.get(effect['effect_id'], (None, 0))[0] == decision
                and time.monotonic() < self._tickets.get(effect['effect_id'], (None, 0))[1])

    def consume(self, effect, decision, *, now_ms):
        if not self._lock.acquire(blocking=False):
            return False
        try:
            if not self.verify(effect, decision, now_ms=now_ms):
                return False
            if self._tickets.pop(effect['effect_id'], (None, 0))[0] != decision:
                return False
            self._consumed.add(effect['effect_id'])
            return True
        finally:
            self._lock.release()

    def observe_read(self, effect_id, request):
        if (not self._alive() or effect_id in self._seen or len(self._seen) >= self._max_effects
                or not gp.is_read_command(request['tool_input']['command'], cwd=request['cwd'], workspace=self.policy.workspace)
                or gp.decide(self.policy, request).outcome != 'allow'):
            self.close()
            raise ValueError('unapproved command is not a proven read')
        self._seen.add(effect_id)
        row = {**self.effect(effect_id, request), 'provider': self.provider, 'kind': 'read',
               'outcome': 'observed', 'policy_digest': self.policy.digest, 'decided_at_ms': self.now_ms()}
        try:
            self._record(row, 3)
        except Exception:
            self.close()
            raise


class GateSocketServer:
    """Private authenticated Unix hook service, activated only by explicit listen().

    The child only sends requests; it cannot supply policies or decision records.
    One connection/worker at a time; no request queues retained between effects.
    Container mounts and lifecycle wiring remain S26/S28 activation prerequisites.
    """
    def __init__(self, gate, socket_path, token_file):
        import secrets
        from .gate_hook import private_parent
        if gate.provider != 'claude' or gate.closed:
            raise ValueError('Claude gate required')
        self.gate = gate
        self.path, self.token_file = private_parent(socket_path), private_parent(token_file)
        if self.path.parent != self.token_file.parent or self.path == self.token_file or len(os.fsencode(self.path)) > 100:
            raise ValueError('private short gate paths required')
        self._token = secrets.token_hex(32)
        fd = os.open(self.token_file, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
        try:
            if os.write(fd, self._token.encode()) != 64:
                raise OSError('short gate token write')
            os.fsync(fd)
            self._token_inode = (os.fstat(fd).st_dev, os.fstat(fd).st_ino)
        finally:
            os.close(fd)
        self._listener, self._socket_inode, self._connections, self._received = None, None, 0, 0

    def handle_request(self, raw):
        import hmac
        from .adapters.claude_gate import ClaudeGateTransport, answer
        try:
            self._connections += 1
            self._received += len(raw)
            if self._received > MAX_LIFETIME_BYTES:
                raise ValueError('gate service lifetime byte cap')
            if self._connections > MAX_EFFECTS or not self.gate._alive():
                raise ValueError('gate connection lifetime cap')
            data = decode(raw)
            if (not isinstance(data, dict) or data.keys() != {'run_id', 'attempt_id', 'token', 'hook'}
                    or data['run_id'] != self.gate.run_id or data['attempt_id'] != self.gate.attempt_id
                    or not isinstance(data['token'], str) or not hmac.compare_digest(data['token'], self._token)):
                raise ValueError('gate authentication or binding failed')
            return canonical(ClaudeGateTransport(self.gate).handle(data['hook']))
        except Exception:
            self.gate.close()
            return canonical(answer(False))

    def listen(self):
        import socket
        if self._listener is not None or not self.gate._alive():
            raise ValueError('gate already listening or closed')
        listener = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        try:
            # The parent is private before bind; no other user can reach the socket
            # during the bind/chmod interval. Never unlink an existing endpoint.
            listener.bind(str(self.path))
            os.chmod(self.path, 0o600)
            info = self.path.lstat()
            self._socket_inode = (info.st_dev, info.st_ino)
            listener.listen(1)
            self._listener = listener
            return self
        except Exception:
            listener.close()
            self.gate.close()
            raise

    def serve_once(self, *, timeout=1):
        if type(timeout) not in (int, float) or not math.isfinite(timeout) or not 0 < timeout <= 600:
            raise ValueError('bounded gate accept timeout required')
        if self._listener is None or not self.gate._alive():
            raise ValueError('gate is not listening')
        self._listener.settimeout(min(timeout, self.gate._deadline - time.monotonic()))
        connection, _ = self._listener.accept()
        try:
            deadline = min(self.gate._deadline, time.monotonic() + 600)
            raw = b''
            while b'\n' not in raw:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise TimeoutError('hook disconnected or silent')
                connection.settimeout(remaining)
                chunk = connection.recv(min(65536, MAX_FRAME_BYTES + 1 - len(raw)))
                if not chunk:
                    raise ValueError('hook disconnected')
                raw += chunk
                if len(raw) > MAX_FRAME_BYTES:
                    raise ValueError('hook request cap')
            line, tail = raw.split(b'\n', 1)
            if tail:
                raise ValueError('extra hook frame')
            response = self.handle_request(line)
            connection.sendall(response + b'\n')
        except Exception:
            self.gate.close()
            raise
        finally:
            connection.close()

    def close(self):
        self.gate.close()
        if self._listener is not None:
            self._listener.close()
            self._listener = None
        for path, identity in ((self.path, self._socket_inode), (self.token_file, self._token_inode)):
            try:
                info = path.lstat()
                if identity == (info.st_dev, info.st_ino):
                    path.unlink()
            except FileNotFoundError:
                pass

    def __enter__(self):
        return self.listen()

    def __exit__(self, *args):
        self.close()
