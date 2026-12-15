"""Replayable runner identity for S3. The project service owns sealed session records.

This bounded file holds only the current cursor and one exact in-flight request.
No provider process is replaced until its authenticated rollover has committed.
"""
import json
from pathlib import Path
import secrets
import time

from .runner_records import atomic_write, read_bounded

STATE_MAX = 65536


class ProductEndpoint:
    def __init__(self, state_root, project_root, host_client, *, since=None, until=None):
        self.state_root, self.project_root, self.host_client = state_root, project_root, host_client
        self.since, self.until = since, until

    def exchange(self, operation, payload, request_id):
        from .client_runtime import runner_exchange_client, orchestration_lifetime_client
        if operation == 'orchestration.rollover':
            return orchestration_lifetime_client(self.state_root, self.project_root, host_client=self.host_client,
                                                request_id=request_id, **payload)
        return runner_exchange_client(self.state_root, self.project_root, operation, payload,
                                      host_client=self.host_client, request_id=request_id)

    def reports(self, snapshot):
        from .client_runtime import orchestration_report_client
        from .collector_paths import CollectorPaths
        from .project_usage_report import usage_report, UsageReportError
        report = orchestration_report_client(self.state_root, self.project_root, snapshot['orchestration_id'],
                                             host_client=self.host_client)
        until = int(time.time() * 1000) if self.until is None else self.until
        since = until - 86400000 if self.since is None else self.since
        try:
            usage = usage_report(CollectorPaths(self.state_root), self.project_root, since, until)
        except (UsageReportError, OSError, ValueError):
            usage = None
        return report, usage


class Lifetime:
    def __init__(self, path, endpoint, anchor=None):
        self.path, self.endpoint = Path(path), endpoint
        self.anchor = anchor            # A4R-6: the record is written without following a link below it
        self.state = None
        self._resume_state = None

    def _save(self):
        if len(json.dumps(self.state).encode()) > STATE_MAX:
            raise ValueError('runner lifetime record exceeds its bound')
        atomic_write(self.path, self.state, durable=True, anchor=self.anchor)

    def _apply(self, pending):
        result = self.endpoint.exchange(pending['operation'], pending['payload'], pending['request_id'])
        self.state['snapshot'] = result['current']['snapshot']
        if result.get('rolled_over'):
            self.state['session_id'] = pending['payload']['next_session_id']
        self.state['pending'] = None
        if pending['operation'] == 'orchestration.checkpoint':
            self._resume_state = pending['payload']['resume_state']
        self._save()
        return result

    def _reconcile(self):
        if self.state is not None and self.state['pending'] is not None:
            return self._apply(self.state['pending'])

    def _call(self, operation, payload):
        if self.state['pending'] is not None:
            raise RuntimeError('reconcile the saved request before issuing another')
        pending = {'operation': operation, 'payload': payload, 'request_id': 'runner-' + secrets.token_hex(16)}
        self.state['pending'] = pending
        self._save()
        return self._apply(pending)

    def _load(self):
        try:        # A4R-5: size checked before reading; a link, FIFO or special file is refused, never read
            data = read_bounded(self.path, STATE_MAX)
        except FileNotFoundError:
            data = None
        except OSError as error:
            raise ValueError('runner lifetime record exceeds its bound or is not a regular file') from error
        if data is not None:
            self.state = json.loads(data)
            if not isinstance(self.state, dict):
                raise ValueError('unsupported runner lifetime version')
            if self.state.get('schema_version') != 1:
                raise ValueError('unsupported runner lifetime version')
        else:
            self.state = {'schema_version': 1, 'snapshot': None, 'pending': None,
                          'session_id': 'runner-session-' + secrets.token_hex(16)}

    def admission_selection(self):
        """Read the sealed selection without replaying a capacity-bearing pending request."""
        if self.state is None:
            self._load()
        pending = self.state['pending']
        # An exact saved checkpoint will become the continuation when start replays it.
        if pending and pending['operation'] == 'orchestration.checkpoint':
            return pending['payload']['resume_state'].get('next', {})
        if self.state['snapshot'] is None:
            return {}
        packet = self.endpoint.exchange('orchestration.packet',
            {'orchestration_handle': self.state['snapshot']['orchestration_handle']},
            'packet-' + secrets.token_hex(16))
        return packet['resume_state'].get('next', {})

    def start(self):
        if self.state is None:
            self._load()
        if self.state['pending']:
            self._apply(self.state['pending'])
        if self.state['snapshot'] is None:
            self._call('orchestration.open', {})
        return self.state['snapshot']

    def _target(self):
        snap = self.state['snapshot']
        return {'orchestration_handle': snap['orchestration_handle'], 'expected_sequence': snap['sequence']}

    def capacity(self):
        if self.state is None:
            self.start()
        self._reconcile()
        sid = self.state['session_id']
        result = self._call('orchestration.rollover', {**self._target(), 'session_id': sid,
                             'next_session_id': sid, 'cause': 'capacity'})
        return result.get('note') is None

    def checkpoint(self, state):
        self._reconcile()
        previous = self._resume_state if self._resume_state is not None else self.packet()['resume_state']
        # Only bounded continuation data goes on the existing 2048-byte S3 record.
        # Full pending owner messages remain in the durable runner intake record.
        resume = json.loads(json.dumps(previous))
        def clip(value, limit):
            return value.encode()[:limit].decode('utf-8', 'ignore') if isinstance(value, str) else value
        for name, limit in (('step', 200), ('activity', 100), ('children', 300)):
            if name in state:
                resume[name] = clip(state[name], limit)
        if 'next' in state:
            resume['next'] = {name: clip(value, 160) for name, value in state['next'].items()
                              if name in {'provider', 'model', 'effort', 'phase', 'reason'}}
        if state.get('decisions'):
            resume['decisions'] = [{'text': clip(row.get('text', ''), 160), 'ts': clip(row.get('ts'), 40)}
                                   if isinstance(row, dict) else clip(row, 160) for row in state['decisions'][-3:]]
        while len(json.dumps(resume, ensure_ascii=False, separators=(',', ':')).encode()) > 2048:
            if 'activity' in resume:
                resume.pop('activity')
            elif resume.get('decisions'):
                resume['decisions'].pop(0)
            else:
                raise ValueError('runner resume state exceeds S3 bound')
        if resume == previous:
            return True
        if not self.capacity():
            return False
        snap = self.state['snapshot']
        self._call('orchestration.checkpoint', {**self._target(), 'goal_tokens_used': snap['goal_tokens_used'],
                   'goal_time_used_seconds': snap['goal_time_used_seconds'], 'resume_state': resume})
        return True

    def handoff(self, selection, state):
        pending = self.state['pending']
        if pending and pending['operation'] == 'orchestration.rollover' and pending['payload'].get('cause') == 'session':
            return self._apply(pending)['rolled_over']
        if not self.checkpoint({**state, 'next': selection}):
            return False
        result = self._call('orchestration.rollover', {**self._target(), 'session_id': self.state['session_id'],
                            'next_session_id': 'runner-session-' + secrets.token_hex(16), 'cause': 'session'})
        return result['rolled_over']

    def packet(self):
        self._reconcile()
        packet = self.endpoint.exchange('orchestration.packet',
                   {'orchestration_handle': self.state['snapshot']['orchestration_handle']},
                   'packet-' + secrets.token_hex(16))
        self._resume_state = packet['resume_state']
        return packet

    def reports(self):
        self._reconcile()
        return self.endpoint.reports(self.state['snapshot'])
