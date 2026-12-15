"""Independent request and reply associations for the real service replay."""
import collections
import contextlib
import hashlib
import json
import sys
import threading
from threading import local as ThreadSlot
import weakref
from unittest import mock

FRAME = 'tests.test_account_api.AccountApiTests.test_largest_public_key_reply_fits_the_existing_frame'
FIXTURE_SHA = 'eaf5d9f18533a7752616f3501b5e63ef8e4b7cf68f08725223a904570c4f9631'
FIELDS = ('fingerprint', 'last_replaced_at_ms', 'public_key', 'replacements', 'sequence', 'state')


class Proof:
    def __init__(self):
        self.active = None
        self.requests = {}
        self.frames = 0
        self.errors = []
        self.events = collections.Counter()
        self.lock = threading.Lock()

    def register(self, service, digest, operation):
        with self.lock:
            old = self.requests.get(digest)
            if old and old[:2] != (service, operation):
                self.errors.append('ambiguous service or operation')
            self.requests[digest] = (service, operation, weakref.ref(self.active) if self.active else None)

    def observe(self, service, digest, operation, result):
        from tests.test_reply_shape_live import SYNTHETIC
        fields = tuple(sorted(result))
        if (operation, fields) in SYNTHETIC:
            return
        with self.lock:
            match = self.requests.get(digest)
            if (self.active is None or not match or match[:2] != (service, operation)
                    or not match[2] or match[2]() is not self.active):
                self.errors.append('unmatched service request for ' + str(operation))
                return
            self.events[self.active.id(), service, operation, fields] += 1

    def frame(self, labels, caller, operation, result):
        from tests import test_reply_shape_live as live
        case = self.active
        if (case is None or case.id() != FRAME or operation is not None
                or caller is not getattr(type(case), case._testMethodName).__code__):
            self.errors.append('unexpected frame caller or mapped operation')
            return
        request = case.request('account.owner_public_key', identity='r' * 160)
        digest = live.account_request_digest(request)
        if (labels != dict(request_id=request.request_id, project_id=request.project_id,
                           runtime_digest=request.runtime_digest, request_digest=digest)
                or digest in self.requests or tuple(sorted(result)) != FIELDS
                or not live.reply_fields_match(request.operation, result)):
            self.errors.append('frame request or field mismatch')
            return
        self.frames += 1

    def require_frame(self, ids, expected):
        if self.errors or self.frames != int(expected) or ids.count(FRAME) != int(expected):
            raise ValueError(f'frame count {self.frames}, association errors {len(self.errors)}: {self.errors[:3]}')

    def report(self):
        encoded = json.dumps(sorted(self.events.items()), separators=(',', ':')).encode()
        return dict(frames=self.frames, unexplained=len(self.errors), real=self.events.total(),
                    multiplicities=hashlib.sha256(encoded).hexdigest())

    @contextlib.contextmanager
    def observe_services(self, recorder):
        from tests import test_reply_shape_live as live
        account = live.account_service.AccountService
        history = live.history_service.HistoryService
        handle_account, handle_history = account._handle_request, history.handle
        reply_account, reply_history = account._reply, history._reply
        local = ThreadSlot()
        note = recorder.note

        def handler(service, decode, digest, handle):
            def record(this, raw, *args, **kwargs):
                try:
                    request = decode(raw)
                    identity = digest(request)
                except Exception:
                    # The original handler decides invalid input. A reply without
                    # a valid association still fails the separate check below.
                    pass
                else:
                    self.register(service, identity, request.operation)
                return handle(this, raw, *args, **kwargs)
            return record

        def account_reply(labels, **kw):
            local.event = ('account', labels, sys._getframe(1).f_code)
            try:
                return reply_account(labels, **kw)
            finally:
                local.event = None

        def history_reply(this, identity, **kw):
            local.event = ('history', kw, None)
            try:
                return reply_history(this, identity, **kw)
            finally:
                local.event = None

        def checked(operation, result):
            if type(result) is dict:
                event = getattr(local, 'event', None)
                if event is None:
                    self.errors.append('reply without service')
                else:
                    service, labels, caller = event
                    if self.active is not None and self.active.id() == FRAME and service == 'account':
                        self.frame(labels, caller, operation, result)
                    else:
                        self.observe(service, labels.get('request_digest'), operation, result)
            return note(operation, result)

        with contextlib.ExitStack() as stack:
            stack.enter_context(mock.patch.object(account, '_handle_request', handler(
                'account', live.decode_account_request, live.account_request_digest, handle_account)))
            stack.enter_context(mock.patch.object(history, 'handle', handler(
                'history', live.history_api.decode_history_request, live.history_api.history_request_digest,
                handle_history)))
            stack.enter_context(mock.patch.object(account, '_reply', staticmethod(account_reply)))
            stack.enter_context(mock.patch.object(history, '_reply', history_reply))
            stack.enter_context(mock.patch.object(recorder, 'note', checked))
            yield
