"""Closed history/result-read owner with no enabled native endpoint.

This runs on the persistence owner's thread, outside local control/timer processes.
The default authorization adapter denies without opening a store. A real adapter
must independently authenticate and authorize the entire operation, including
session/generation/claim and receipt semantics; a role string or this dataclass is
not proof. Disposable process fixtures may supply explicitly fake server context.
"""

from __future__ import annotations

import base64
import os
import threading
import time
from dataclasses import dataclass
from typing import Callable

from .service_record import ServiceRecordAuthority
from .history_api import (
    HISTORY_OPERATIONS, HISTORY_PROTOCOL_VERSION, LARGE_REPLY_OPERATIONS, MAX_HISTORY_REPLY_BYTES,
    HistoryRequest, decode_history_request, decode_history_response, history_request_digest,
)
import re
from .history_contracts import AttemptBinding, HistoryEntry, HistoryError, _DIGEST, _PROJECT, matches, valid_integer
from .project_learning_live import ProjectLearning
from .host_result_contracts import (HostResultContext, OperationalCheckContext, OperationalQAContext,
                                    WorkerResultContext, decode_host_result_reference)
from .host_open_contracts import HostOpenContext, decode_host_open_submission
from .open_scope_contracts import OpenScopeContext, decode_open_scope_request, open_inputs_digest
from .learning_contracts import canonical_json, parse_bounded_json
from .project_history import ProjectHistory
from .result_contracts import ResultLeaseBinding
from .orchestration_api import ORCHESTRATION_OPERATIONS
from .orchestration_service import OrchestrationService
from .result_read_api import RESULT_READ_OPERATION, ResultReadRequest
from .result_read_service import ResultReadAuthorization, ResultReadService
from .service_transport import MAX_FRAME_BYTES


_CODE = re.compile(r"[a-z0-9_]{1,64}")


def _dispatch_failure_valid(value):
    """D-CAP-1: (reason, cause, detail, ms since), approved codes only (dispatch_api.CAUSE_DETAILS)."""
    from .dispatch_api import cause_detail
    return (type(value) is tuple and len(value) == 4 and value[0] in {'run_dispatch_failed', 'dispatch_unavailable'}
            and cause_detail(value[1]) is not None and (value[2] is None or cause_detail(value[2]) is not None)
            and valid_integer(value[3], maximum=1 << 40))


@dataclass(frozen=True)
class HistoryAuthorization:
    """Server adapter output, never decoded from a request or accepted as proof."""

    project_id: str
    runtime_digest: str
    request_digest: str
    source: str
    allowed_operations: frozenset[str]
    host_result_context: HostResultContext | None = None
    host_open_context: HostOpenContext | None = None
    worker_result_context: WorkerResultContext | None = None
    operational_qa_context: OperationalQAContext | None = None
    operational_check_context: OperationalCheckContext | None = None
    open_scope_context: OpenScopeContext | None = None
    # O0c M1, M3: (run slots this host can no longer free, run slots it has), for the capacity report.
    run_slots: tuple | None = None
    # LRS-7: (state, elapsed ms, failed phase, failure code) of the host's start-up checks, for the same report.
    warm_up: tuple | None = None
    # Decision 309: diagnostic count, supplied by the live owner, not stored history.
    preparation_cleanup_pending: int | None = None
    # Of those, the ones whose folder this service never learned (so it cannot retry them).
    preparation_cleanup_unlocated: int | None = None
    # D-CAP-1: (reason, cause, detail, ms since) of the last dispatch the host ended without a result, or its client
    # reported refused, for the same report.
    dispatch_failure: tuple | None = None
    # UNF-2b: whether the service accepted learning-restart-service's stop (its journal was still as proven).
    restart_stop: bool | None = None

    learning_grant_digest: str | None = None

    def __post_init__(self) -> None:
        if (
            not matches(self.project_id, _PROJECT) or not matches(self.runtime_digest, _DIGEST)
            or not matches(self.request_digest, _DIGEST) or type(self.source) is not str
            or self.source not in {"host", "hook", "app_server"}
            or type(self.allowed_operations) is not frozenset or not self.allowed_operations
            or any(type(operation) is not str for operation in self.allowed_operations)
            or not self.allowed_operations <= HISTORY_OPERATIONS
            or (self.learning_grant_digest is not None and not matches(self.learning_grant_digest, _DIGEST))
            or (self.host_result_context is not None and type(self.host_result_context) is not HostResultContext)
            or (self.host_open_context is not None and type(self.host_open_context) is not HostOpenContext)
            or (self.worker_result_context is not None and type(self.worker_result_context) is not WorkerResultContext)
            or (self.operational_qa_context is not None and type(self.operational_qa_context) is not OperationalQAContext)
            or (self.operational_check_context is not None and type(self.operational_check_context) is not OperationalCheckContext)
            or (self.open_scope_context is not None and type(self.open_scope_context) is not OpenScopeContext)
            or (self.run_slots is not None and (type(self.run_slots) is not tuple or len(self.run_slots) != 2
                                                or any(type(n) is not int or n < 0 for n in self.run_slots)))
            or (self.preparation_cleanup_pending is not None
                and not valid_integer(self.preparation_cleanup_pending, maximum=64))
            or (self.preparation_cleanup_unlocated is not None
                and not valid_integer(self.preparation_cleanup_unlocated, maximum=64))
            or (self.dispatch_failure is not None and not _dispatch_failure_valid(self.dispatch_failure))
            or (self.warm_up is not None and (type(self.warm_up) is not tuple or len(self.warm_up) != 4
                                              or self.warm_up[0] not in {'warming', 'ready', 'failing'}
                                              or type(self.warm_up[1]) is not int or self.warm_up[1] < 0
                                              or self.warm_up[2] not in {None, 'listing', 'sweep'}
                                              or (self.warm_up[3] is not None and not matches(self.warm_up[3], _CODE))))
        ):
            raise HistoryError("history_not_authorized")


def _metadata(entry: HistoryEntry) -> dict:
    return {name: getattr(entry, name) for name in (
        "record_id", "source", "source_sequence", "observed_at_ms", "ingested_at_ms", "content_digest", "late",
    )}


class HistoryService:
    """One connection-owning handler; intake, native authority and timers are separate.

    Neither the trusted factory nor authorizer can be selected in JSON. Default
    denial is deliberately not a usable native-enrollment implementation. A real
    front end must finish its bounded auth/business checks before writer work.
    Metadata and result reads share exactly one connection, with independent
    authorization adapters; live control/timers never belong on this owner loop.
    """

    def __init__(
        self, project_id: str, runtime_digest: str, open_history: Callable[[], ProjectHistory], *,
        authorizer: Callable[[HistoryRequest, object], HistoryAuthorization | None] | None = None,
        result_authorizer: Callable[[ResultReadRequest, object], ResultReadAuthorization | None] | None = None,
        orchestration_authorizer: Callable | None = None,
        clock_ms: Callable[[], int] | None = None,
        close_history: bool = True,
    ) -> None:
        if (
            not matches(project_id, _PROJECT) or not matches(runtime_digest, _DIGEST)
            or not callable(open_history) or (authorizer is not None and not callable(authorizer))
            or (result_authorizer is not None and not callable(result_authorizer))
            or (orchestration_authorizer is not None and not callable(orchestration_authorizer))
            or (clock_ms is not None and not callable(clock_ms))
            or type(close_history) is not bool
        ):
            raise HistoryError("history_invalid_input")
        self._project, self._runtime, self._open = project_id, runtime_digest, open_history
        self._close_history = close_history
        self._authorizer, self._clock = authorizer, clock_ms or (lambda: time.time_ns() // 1_000_000)
        self._pid = os.getpid()
        self._thread = threading.current_thread()
        self._store: ProjectHistory | None = None
        self._closed = False
        self._learning = ProjectLearning(clock_ms=self._clock)
        self._reader = ResultReadService(project_id, runtime_digest, self._history,
                                         authorizer=result_authorizer, close_history=False)
        self._orchestrations = OrchestrationService(project_id, runtime_digest, self._history,
                                                   authorizer=orchestration_authorizer, close_history=False)

    def _history(self) -> ProjectHistory:
        """Lend the same connection after each handler's own authorization.

        No normal client receives this callable or the connection. Both handlers
        run on the persistence owner's thread; live control remains elsewhere.
        """
        if self._closed or self._pid != os.getpid() or self._thread is not threading.current_thread():
            raise HistoryError("history_wrong_owner")
        # A borrowed factory is consulted every time: the original writer's
        # closure and ownership checks must remain authoritative.
        if self._store is None or not self._close_history:
            store = self._open()
            if not isinstance(store, ProjectHistory):
                raise HistoryError("history_service_unavailable")
            store._require_owner()
            if self._closed or self._pid != os.getpid() or self._thread is not threading.current_thread():
                if self._close_history:
                    store.close()
                raise HistoryError('history_wrong_owner')
            if store.project_id != self._project or (self._store is not None and store is not self._store):
                if self._close_history:
                    store.close()
                raise HistoryError("history_service_unavailable")
            self._store = store
        self._store._require_owner()
        return self._store

    @staticmethod
    def _wire_operation(raw: bytes) -> str | None:
        # This bounded peek selects a codec only. Each handler still validates
        # its entire closed frame and independently authorizes the operation.
        if type(raw) is not bytes or len(raw) + 1 > MAX_FRAME_BYTES:
            return None
        try:
            value = parse_bounded_json(raw, max_bytes=MAX_FRAME_BYTES - 1)
            operation = value.get("operation") if type(value) is dict else None
            return operation if type(operation) is str else None
        except Exception:
            return None

    def _reply(self, identity: str | None, *, request_digest: str | None = None,
               project_id: str | None = None, runtime_digest: str | None = None,
               result: dict | None = None, reason: str | None = None) -> bytes:
        return canonical_json({
            # Denials echo only validated caller labels; malformed requests get
            # null labels. No configured project/runtime is disclosed pre-auth.
            "protocol_version": HISTORY_PROTOCOL_VERSION, "project_id": project_id,
            "runtime_digest": runtime_digest, "request_id": identity,
            "request_digest": request_digest,
            "ready": reason is None, "result": result, "reason_code": reason,
        })

    def handle(self, raw: bytes, transport_context: object = None) -> bytes:
        identity = None
        digest = None
        project = runtime = None
        try:
            if self._closed or self._pid != os.getpid() or self._thread is not threading.current_thread():
                raise HistoryError("history_wrong_owner")
            operation = self._wire_operation(raw)
            if operation == RESULT_READ_OPERATION:
                return self._reader.handle(raw, transport_context)
            if operation in ORCHESTRATION_OPERATIONS:
                return self._orchestrations.handle(raw, transport_context)
            request = decode_history_request(raw)
            identity = request.request_id
            digest = history_request_digest(request)
            project, runtime = request.project_id, request.runtime_digest
            opened = (decode_host_open_submission(request.payload, project, runtime)
                      if request.operation == 'history.record_host_open' else None)
            if (
                request.project_id != self._project or request.runtime_digest != self._runtime
                or self._authorizer is None
            ):
                raise HistoryError("history_not_authorized")
            authorization = self._authorizer(request, transport_context)
            if type(authorization) is not HistoryAuthorization:
                raise HistoryError("history_not_authorized")
            authorization.__post_init__()
            if (
                authorization.project_id != self._project or authorization.runtime_digest != self._runtime
                or authorization.request_digest != digest or history_request_digest(request) != digest
                or request.operation not in authorization.allowed_operations
                or (authorization.source != "host" and request.operation != "history.record_event")
            ):
                raise HistoryError("history_not_authorized")
            if request.operation == 'history.open_scope':
                if authorization.open_scope_context is None:
                    raise HistoryError('history_not_authorized')
                original_context, captured = authorization.open_scope_context.snapshot()
                expected_open_context = OpenScopeContext.from_snapshot(captured)
                scope, handle, inputs_digest = decode_open_scope_request(request.payload, project, runtime)
                if (scope != expected_open_context.scope or handle != expected_open_context.orchestration_handle
                        or inputs_digest != open_inputs_digest(captured['assignment'], captured['task'], captured['route'], captured['parent_grant'])):
                    raise HistoryError('history_not_authorized')
                self._history()

                def authorize_open_scope():
                    self._history()
                    fresh = decode_history_request(raw)
                    current = self._authorizer(fresh, transport_context)
                    if type(current) is not HistoryAuthorization:
                        raise HistoryError('history_not_authorized')
                    current.__post_init__()
                    if (current.project_id != self._project or current.runtime_digest != self._runtime
                            or current.source != 'host' or current.request_digest != digest
                            or history_request_digest(fresh) != digest or 'history.open_scope' not in current.allowed_operations
                            or current.open_scope_context is None
                            or current.open_scope_context.snapshot()[0] != original_context):
                        raise HistoryError('history_not_authorized')
                    self._history()._require_owner()

                result = self._store.original_open_scope(expected_open_context, before_reply=authorize_open_scope)
            elif request.operation in {'history.commit_qa', 'history.qa_details'}:
                if authorization.operational_qa_context is None:
                    raise HistoryError('history_not_authorized')
                original_context, captured = authorization.operational_qa_context.snapshot()
                if any(captured[name]['binding'] != request.payload[name + '_binding'] for name in ('worker', 'verifier')):
                    raise HistoryError('history_not_authorized')
                commit_qa_context = OperationalQAContext.from_snapshot(captured)
                qa_worker_digest = request.payload['host_outcome_digest']
                qa_verifier_digest = request.payload['verifier_host_outcome_digest']
                qa_receipt = request.payload['check_receipt']
                self._history()

                def authorize_qa_commit():
                    self._history()
                    fresh = decode_history_request(raw)
                    current = self._authorizer(fresh, transport_context)
                    if type(current) is not HistoryAuthorization:
                        raise HistoryError('history_not_authorized')
                    current.__post_init__()
                    if (current.project_id != self._project or current.runtime_digest != self._runtime
                            or current.source != 'host' or current.request_digest != digest
                            or history_request_digest(fresh) != digest or fresh.operation not in current.allowed_operations
                            or current.operational_qa_context is None
                            or current.operational_qa_context.snapshot()[0] != original_context):
                        raise HistoryError('history_not_authorized')
                    self._history()._require_owner()

                if request.operation == 'history.commit_qa':
                    result = self._store.commit_operational_qa(commit_qa_context, qa_worker_digest, qa_verifier_digest,
                                                              qa_receipt, before_commit=authorize_qa_commit)
                else:
                    result = self._store.operational_qa_details(commit_qa_context, qa_worker_digest, qa_verifier_digest,
                                                               qa_receipt, before_reply=authorize_qa_commit)
            elif request.operation == 'history.issue_qa_checks':
                if authorization.operational_check_context is None:
                    raise HistoryError('history_not_authorized')
                original_context, captured = authorization.operational_check_context.snapshot()
                if any(captured['qa_context'][name]['binding'] != request.payload[name + '_binding']
                       for name in ('worker', 'verifier')):
                    raise HistoryError('history_not_authorized')
                check_qa_context = OperationalQAContext.from_snapshot(captured['qa_context'])
                check_worker_digest = request.payload['host_outcome_digest']
                check_verifier_digest = request.payload['verifier_host_outcome_digest']
                self._history()

                def authorize_checks():
                    self._history()
                    fresh = decode_history_request(raw)
                    current = self._authorizer(fresh, transport_context)
                    if type(current) is not HistoryAuthorization:
                        raise HistoryError('history_not_authorized')
                    current.__post_init__()
                    if (current.project_id != self._project or current.runtime_digest != self._runtime
                            or current.source != 'host' or current.request_digest != digest
                            or history_request_digest(fresh) != digest
                            or 'history.issue_qa_checks' not in current.allowed_operations
                            or current.operational_check_context is None
                            or current.operational_check_context.snapshot()[0] != original_context):
                        raise HistoryError('history_not_authorized')
                    self._history()._require_owner()

                result = self._store.issue_operational_check_receipt(check_qa_context, check_worker_digest,
                    check_verifier_digest, captured['report'], request_id=request.request_id, before_commit=authorize_checks)
            elif request.operation == 'history.qa_scope':
                if authorization.operational_qa_context is None:
                    raise HistoryError('history_not_authorized')
                original_context, captured = authorization.operational_qa_context.snapshot()
                if any(captured[name]['binding'] != request.payload[name + '_binding'] for name in ('worker', 'verifier')):
                    raise HistoryError('history_not_authorized')
                expected_qa_context = OperationalQAContext.from_snapshot(captured)
                worker_digest = request.payload['host_outcome_digest']
                verifier_digest = request.payload['verifier_host_outcome_digest']
                self._history()

                def authorize_qa():
                    self._history()
                    fresh = decode_history_request(raw)
                    current = self._authorizer(fresh, transport_context)
                    if type(current) is not HistoryAuthorization:
                        raise HistoryError('history_not_authorized')
                    current.__post_init__()
                    if (current.project_id != self._project or current.runtime_digest != self._runtime
                            or current.source != 'host' or current.request_digest != digest
                            or history_request_digest(fresh) != digest or 'history.qa_scope' not in current.allowed_operations
                            or current.operational_qa_context is None
                            or current.operational_qa_context.snapshot()[0] != original_context):
                        raise HistoryError('history_not_authorized')
                    self._history()._require_owner()

                result = self._store.operational_qa_scope(expected_qa_context, worker_digest, verifier_digest,
                                                        before_reply=authorize_qa)
            elif request.operation == 'history.worker_reference':
                if authorization.worker_result_context is None:
                    raise HistoryError('history_not_authorized')
                original_context, captured = authorization.worker_result_context.snapshot()
                if captured['binding'] != request.payload['binding']:
                    raise HistoryError('history_not_authorized')
                expected_binding = AttemptBinding(**captured['binding'])
                expected_context = WorkerResultContext(expected_binding, captured['task'])
                outcome_digest = request.payload['host_outcome_digest']
                self._history()

                def authorize_worker():
                    self._history()
                    fresh = decode_history_request(raw)
                    current = self._authorizer(fresh, transport_context)
                    if type(current) is not HistoryAuthorization:
                        raise HistoryError('history_not_authorized')
                    current.__post_init__()
                    if (current.project_id != self._project or current.runtime_digest != self._runtime
                            or current.source != 'host' or current.request_digest != digest
                            or history_request_digest(fresh) != digest
                            or 'history.worker_reference' not in current.allowed_operations
                            or current.worker_result_context is None
                            or current.worker_result_context.snapshot()[0] != original_context):
                        raise HistoryError('history_not_authorized')
                    self._history()._require_owner()

                result = self._store.verification_worker_reference(expected_context, outcome_digest,
                    before_reply=authorize_worker)
            elif request.operation == 'history.record_host_open':
                if authorization.host_open_context is None:
                    raise HistoryError('history_not_authorized')
                original_context, captured = authorization.host_open_context.snapshot()
                open_request, proof = opened
                expected_data = captured.pop('binding')
                if expected_data != proof['provenance']['binding']:
                    raise HistoryError('history_not_authorized')
                expected = ResultLeaseBinding(**expected_data)
                self._history()

                def authorize_open():
                    self._history()
                    fresh = decode_history_request(raw)
                    current = self._authorizer(fresh, transport_context)
                    if type(current) is not HistoryAuthorization:
                        raise HistoryError('history_not_authorized')
                    current.__post_init__()
                    if (current.project_id != self._project or current.runtime_digest != self._runtime
                            or current.source != 'host' or current.request_digest != digest
                            or history_request_digest(fresh) != digest
                            or 'history.record_host_open' not in current.allowed_operations
                            or current.host_open_context is None
                            or current.host_open_context.snapshot()[0] != original_context):
                        raise HistoryError('history_not_authorized')
                    self._history()._require_owner()

                entry = self._store.record_host_open(expected, open_request, proof, **captured, before_commit=authorize_open)
                result = {'record': parse_bounded_json(entry.content), 'metadata': _metadata(entry)}
            elif request.operation == 'history.learning_routing':
                from .project_learning_live import project_routing
                result = project_routing(self._history(), request.payload)
            elif request.operation == 'history.learning_evaluation':
                from pathlib import Path
                from .evaluation import project_evaluation
                from .project_learning_owner import AuthorizedLearningGrant
                from .learning_adapters import load_client_capabilities
                from .routing import load_policy
                config = Path(__file__).resolve().parent.parent / 'config'
                result = project_evaluation(
                    self._history(), request.payload['action'], request.payload['arguments'],
                    clients=load_client_capabilities(config / 'learning-clients.json'),
                    policy=load_policy(config / 'routing-policy.json'), now_ms=self._clock(),
                    authority=AuthorizedLearningGrant(authorization.learning_grant_digest))
            elif request.operation in {'history.learning_feedback', 'history.learning_review_case'}:
                from .project_learning_owner import OwnerRecordRefused, record_feedback, review_case
                self._history()
                review = request.operation == 'history.learning_review_case'
                try:
                    if review:
                        result = {'refused': None, 'detail': None,
                                  **review_case(self._store, now_ms=self._clock(), **request.payload)}
                    else:
                        # The adapter authorised this request only after the account
                        # owner confirmed the owner's signature over this exact record.
                        stored = record_feedback(
                            self._store, request.payload['record'],
                            base64.b64decode(request.payload['signature_b64'], validate=True), now_ms=self._clock())
                        result = {'stored': stored['stored'], 'refused': None, 'detail': None}
                except OwnerRecordRefused as refusal:
                    result = {'stored': False, 'refused': refusal.owner_reason,
                              'detail': None if refusal.detail is None else refusal.detail[:200],
                              **({'record': None} if review else {})}
            elif request.operation == 'service.stop_for_update':
                result = {'stopping': True}
            elif request.operation == 'service.stop_for_restart':
                result = {'stopping': authorization.restart_stop is True}
            elif request.operation == 'history.takeover_report':
                from .project_takeover import takeover_report
                result = takeover_report(self._history(), run_handle=request.payload.get('run_handle'))
            elif request.operation == 'history.holds_report':
                from .project_holds_report import holds_report
                self._history()
                result = holds_report(self._store, runtime_digest=self._runtime)
            elif request.operation == 'history.capacity_diagnostics':
                from .project_capacity_diagnostics import capacity_diagnostics
                result = capacity_diagnostics(self._history())
            elif request.operation == 'history.run_usage':
                from .project_usage_report import service_run_usage
                self._history()
                self._store._require_owner(read_only=True)
                result = service_run_usage(self._store, int(self._clock()))
            elif request.operation == 'history.orchestration_counts':
                from .project_orchestration_report import orchestration_counts
                self._history()
                result = orchestration_counts(self._store)
            elif request.operation == 'history.capacity_report':
                from .project_capacity_report import capacity_report
                self._history()
                result = capacity_report(self._store)
                if authorization.run_slots is not None:
                    stuck, limit = authorization.run_slots
                    result['run_slots'] = {'stuck': stuck, 'limit': limit}
                    if authorization.preparation_cleanup_pending is not None:
                        result['run_slots']['cleanup_pending'] = authorization.preparation_cleanup_pending
                    if authorization.preparation_cleanup_unlocated is not None:
                        result['run_slots']['cleanup_unlocated'] = authorization.preparation_cleanup_unlocated
                    if authorization.warm_up is not None:
                        state, since_ms, phase, code = authorization.warm_up
                        result['run_slots']['warm_up'] = {'state': state, 'since_ms': since_ms,
                                                          'failed_phase': phase, 'last_failure_code': code}
                    if authorization.dispatch_failure is not None:
                        reason, cause, detail, age_ms = authorization.dispatch_failure
                        result['run_slots']['last_dispatch_failure'] = {'reason_code': reason, 'cause': cause,
                                                                        'detail': detail, 'age_ms': age_ms}
                    # D-CAP-1 round 2 (DCAP1-10): who holds the result capacity, so a busy refusal explains itself.
                    from .project_capacity_report import result_holders
                    result['run_slots']['result_holders'] = result_holders(self._store)
            elif request.operation == 'history.orchestration_report':
                from .project_orchestration_report import orchestration_report
                self._history()
                result = orchestration_report(self._store, request.payload['orchestration_id'],
                                             runtime_digest=self._runtime)
            elif request.operation == 'history.routing_evidence':
                if authorization.host_result_context is None:
                    raise HistoryError('history_not_authorized')
                from .project_routing_evidence import trusted_reconnaissance
                self._history()
                result = {'trusted': trusted_reconnaissance(
                    self._store, authorization.host_result_context, request.payload['host_outcome_digest'],
                    task_id=request.payload['task_id'], family=request.payload['family'])}
            elif request.operation == 'history.result_reference':
                # D1: the attempt's stored context (its host class and open inputs) authorized this; the reference
                # is read from the store, so the record works after the service that ran it has gone.
                if authorization.host_result_context is None:
                    raise HistoryError('history_not_authorized')
                binding = authorization.host_result_context.binding
                if (binding.run_handle, binding.attempt) != (request.payload['run_handle'], request.payload['attempt']):
                    raise HistoryError('history_not_authorized')
                self._history()
                result = self._store.committed_result_reference(binding)
            elif request.operation == 'history.stored_route':
                # RS-B-B4t-2.1: the route stored with this host class's attempt (its stored context authorized it).
                if authorization.host_result_context is None:
                    raise HistoryError('history_not_authorized')
                context = authorization.host_result_context
                if (context.binding.run_handle, context.binding.attempt) != (request.payload['run_handle'],
                                                                             request.payload['attempt']):
                    raise HistoryError('history_not_authorized')
                result = {'route': context.snapshot()[1]['route']}
            elif request.operation == 'history.worker_input':
                # A recorded worker's exact originals, for the account open of its
                # verifier: checked against the worker's consumed grant first.
                if authorization.host_result_context is None:
                    raise HistoryError('history_not_authorized')
                from .project_worker_result import current_input_reference
                worker_context = authorization.host_result_context
                _, worker_snapshot = worker_context.snapshot()
                self._history()
                reference = current_input_reference(self._store, worker_context, request.payload['host_outcome_digest'])[0]
                result = {'worker': worker_snapshot, 'reference': {
                    'terminal_record_id': reference['terminal_record_id'], 'result_digest': reference['result_digest']}}
            elif request.operation == "history.admit_host_result":
                if authorization.host_result_context is None:
                    raise HistoryError("history_not_authorized")
                original_context, captured = authorization.host_result_context.snapshot()
                reference = decode_host_result_reference(request.payload)
                if captured.pop("binding") != reference.binding.as_data():
                    raise HistoryError("history_not_authorized")
                self._history()

                def reauthorize():
                    # Recheck the independent current authority after body I/O.
                    # Immutable copies of the original inputs enter the writer;
                    # mutable adapter data cannot change what gets admitted.
                    self._history()._require_owner()
                    current = self._authorizer(request, transport_context)
                    if type(current) is not HistoryAuthorization:
                        raise HistoryError("history_not_authorized")
                    current.__post_init__()
                    if (current.project_id != self._project or current.runtime_digest != self._runtime
                            or current.request_digest != digest or history_request_digest(request) != digest
                            or current.source != "host" or request.operation not in current.allowed_operations
                            or current.host_result_context is None
                            or current.host_result_context.snapshot()[0] != original_context):
                        raise HistoryError("history_not_authorized")
                    self._history()._require_owner()

                # B2: the primary's admission runs the same final predicate, with this writer's own runtime.
                result = self._store.admit_host_result(
                    reference, **captured, before_commit=reauthorize,
                    final_check=ServiceRecordAuthority(runtime_digest=self._runtime))
            else:
                self._history()
                result = self._execute(request, authorization)
            reply = self._reply(identity, request_digest=digest, project_id=project, runtime_digest=runtime, result=result)
            if request.operation == "history.pending_terminals":
                # The owner caps the bare list; the wire envelope must fit too.
                while len(reply) + 1 > MAX_HISTORY_REPLY_BYTES and result["deliveries"]:
                    result["deliveries"].pop()
                    result["next_after_sequence"] = (
                        result["deliveries"][-1]["delivery_sequence"] if result["deliveries"] else None
                    )
                    reply = self._reply(identity, request_digest=digest, project_id=project, runtime_digest=runtime, result=result)
            limit = MAX_FRAME_BYTES if request.operation in LARGE_REPLY_OPERATIONS else MAX_HISTORY_REPLY_BYTES
            if len(reply) + 1 > limit:
                raise HistoryError("history_service_unavailable")
            decode_history_response(reply, request)
            # Serialization and authorization may reenter trusted lifecycle code.
            # Consult the original owner again before releasing any cached reply.
            if request.operation not in ('service.stop_for_update', 'service.stop_for_restart'):
                self._history()._require_owner()
            elif self._closed or self._pid != os.getpid() or self._thread is not threading.current_thread():
                raise HistoryError('history_wrong_owner')
            if request.operation == 'history.open_scope':
                authorize_open_scope()
                from .project_open_scope import current_open_scope
                if current_open_scope(self._store, expected_open_context) != result:
                    raise HistoryError('history_conflict')
            if request.operation == 'history.worker_reference':
                authorize_worker()
                from .project_worker_result import current_worker_reference
                current, _ = current_worker_reference(self._store, expected_context, outcome_digest)
                if current != result:
                    raise HistoryError('history_conflict')
            if request.operation == 'history.qa_scope':
                authorize_qa()
                from .project_operational_qa import current_qa_scope
                if current_qa_scope(self._store, expected_qa_context, worker_digest, verifier_digest) != result:
                    raise HistoryError('history_conflict')
            if request.operation == 'history.issue_qa_checks':
                authorize_checks()
                from .project_qa_checks import read_check_receipt
                receipt = read_check_receipt(self._store, result['check_receipt'])
                if (receipt['request_id'] != request.request_id or receipt['report_digest'] != result['check_report_digest']
                        or receipt['expires_at_ms'] != result['expires_at_ms']
                        or result['checks_passed'] != all(item['passed'] for name in ('deterministic_checks', 'security_checks')
                                                        for item in receipt['report'][name])):
                    raise HistoryError('history_conflict')
                if not result['known']:
                    from .project_operational_qa import current_qa_scope
                    current_qa_scope(self._store, check_qa_context, check_worker_digest, check_verifier_digest)
            if request.operation in {'history.commit_qa', 'history.qa_details'}:
                authorize_qa_commit()
                details = self._store.operational_qa_details(commit_qa_context, qa_worker_digest, qa_verifier_digest,
                                                            qa_receipt, before_reply=authorize_qa_commit)
                if request.operation == 'history.qa_details':
                    if details != result:
                        raise HistoryError('history_conflict')
                else:
                    if {**details['summary'], 'known': result['known']} != result:
                        raise HistoryError('history_conflict')
                    if not result['known']:
                        from .project_operational_qa import current_qa_scope
                        current_qa_scope(self._store, commit_qa_context, qa_worker_digest, qa_verifier_digest)
            return reply
        except HistoryError as exc:
            reason = exc.reason_code
        except Exception:
            # A fault after commit still leaves its durable identity. An error
            # reply never proves the operation did not commit, and leaks no input.
            reason = "history_service_unavailable"
        return self._reply(identity, request_digest=digest, project_id=project, runtime_digest=runtime, reason=reason)

    def _execute(self, request: HistoryRequest, authorization: HistoryAuthorization) -> dict:
        operation, payload, store = request.operation, request.payload, self._store
        if operation == 'history.learning_cycle':
            return self._learning.cycle(store, request.request_id, payload['max_age_ms'])
        if operation == 'history.learning_report':
            return self._learning.report_chunk(request.request_id, payload['offset'])
        if operation in {"history.record_event", "history.record_intent", "history.record_outcome", "history.bind_verifier"}:
            return _metadata(store.append_record(canonical_json(payload["record"]), source=authorization.source,
                                                 ingested_at_ms=self._clock()))
        if operation == "history.commit_terminal":
            delivery = store.commit_terminal(canonical_json(payload["record"]), AttemptBinding(**payload["binding"]),
                                             ingested_at_ms=self._clock())
            return self._delivery_result(delivery)
        if operation == "history.acknowledge_terminal":
            store.acknowledge_terminal(payload["claim_id"], payload["record_content_digest"], payload["receipt_digest"],
                                       runtime_digest=request.runtime_digest)
            return {"recorded": True}
        if operation == "history.pending_terminals":
            deliveries = store.pending_terminals(after_sequence=payload["after_sequence"], limit=payload["limit"])
            return {"deliveries": [self._delivery_result(delivery) for delivery in deliveries],
                    "next_after_sequence": deliveries[-1].delivery_sequence if deliveries else None}
        entry = store.record(payload["record_id"])
        return {"record": parse_bounded_json(entry.content), "metadata": _metadata(entry)}

    def _delivery_result(self, delivery) -> dict:
        # Dispatch-result records contain only closed trusted metadata, including
        # validator reasons and fences; never a rejected model body. Return the
        # persisted bytes' value rather than an untrusted supplied summary.
        data = delivery.as_data()
        data["dispatch_result"] = parse_bounded_json(self._store.record(delivery.record_id).content)
        return data

    def close(self) -> None:
        if self._pid != os.getpid() or self._thread is not threading.current_thread():
            raise HistoryError("history_wrong_owner")
        if self._closed:
            return
        self._closed = True
        self._learning.close()
        try:
            self._reader.close()
            self._orchestrations.close()
        finally:
            if self._store is not None and self._close_history:
                self._store.close()
