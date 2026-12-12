"""GL-STORE-5/8: ephemeral host-bound child requests; never an owner command channel.

The host opens one exchange per admitted turn. Rotation/restart invalidates the nonce;
no child request is restored from disk. Only the runner thread consumes this mailbox.
Notes/questions/proposals/hints remain untrusted data, never owner approvals.
"""
from .immutable_import import parse_json
from collections import deque
import json
import secrets

from .adapters.runner_transport import EVENT_BYTES_MAX, EVENT_LINE_MAX


def _object(pairs):
    out = {}
    for key, value in pairs:
        if key in out:
            raise ValueError('exchange schema: duplicate field')
        out[key] = value
    return out


class Exchange:
    MAX_PENDING = 128

    def __init__(self, project, session, child, current):
        if any(not isinstance(v, str) or not v or len(v.encode()) > 160 for v in (project, session, child)):
            raise ValueError('invalid host exchange identity')
        self.project, self.session, self.child = project, session, child
        self.request = secrets.token_hex(16)
        self._current = current
        self._seq = 0
        self._pending = deque()
        self.bytes_pending = 0

    def close(self):
        self._pending.clear()
        self.bytes_pending = 0
        self._current = lambda: False

    def _live(self):
        if not self._current():
            raise ValueError('stale child exchange')

    def accept(self, raw):
        self._live()
        if not isinstance(raw, bytes) or len(raw) > EVENT_LINE_MAX:
            raise ValueError('exchange input exceeds byte limit')
        try:
            row = parse_json(raw, object_pairs_hook=_object)
        except (ValueError, RecursionError):
            raise ValueError('exchange schema: malformed JSON') from None
        if not isinstance(row, dict) or set(row) != {'project', 'session', 'request', 'seq', 'kind', 'payload'}:
            raise ValueError('exchange schema: closed fields required')
        if (row['project'], row['session'], row['request']) != (self.project, self.session, self.request):
            raise ValueError('stale request or wrong exchange scope')
        seq, kind, payload = row['seq'], row['kind'], row['payload']
        if type(seq) is not int or not 0 < seq <= 9223372036854775807:
            raise ValueError('exchange schema: invalid sequence')
        if seq <= self._seq:
            raise ValueError('replayed child request')
        if not isinstance(kind, str) or kind not in ('note', 'question', 'goal_proposal', 'phase_hint', 'dispatch'):
            raise ValueError('exchange schema: no owner actions')
        fields = {'text', 'sandbox'} if kind == 'dispatch' else {'text'}
        if not isinstance(payload, dict) or set(payload) != fields or not isinstance(payload['text'], str) or not payload['text']:
            raise ValueError('exchange schema: closed payload required')
        if kind == 'dispatch' and payload['sandbox'] != 'read-only':
            raise ValueError('OD-2 permits read-only dispatch requests only')
        # Count the complete host-provenance envelope too, not only the child body.
        row['child'] = self.child
        encoded = json.dumps(row, ensure_ascii=False).encode()
        if len(self._pending) >= self.MAX_PENDING or self.bytes_pending + len(encoded) > EVENT_BYTES_MAX:
            raise ValueError('child exchange quota exhausted; drain pending requests')
        self._pending.append(encoded)
        self.bytes_pending += len(encoded)
        self._seq = seq

    def peek(self, kind=None):
        self._live()
        for encoded in self._pending:
            row = json.loads(encoded)
            if kind is None or row['kind'] == kind:
                return row
        return None

    def take(self, kind=None):
        self._live()
        for index, encoded in enumerate(self._pending):
            row = json.loads(encoded)
            if kind is None or row['kind'] == kind:
                del self._pending[index]
                self.bytes_pending -= len(encoded)
                return row
        return None
