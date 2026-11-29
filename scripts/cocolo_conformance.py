#!/usr/bin/env python3
"""CoCoLo 0.1 C3 behavioural conformance (offline, transport-neutral).

Run: COCOLO_SKIP_REAL_PODMAN=1 python3 -B scripts/cocolo_conformance.py
Fault: same command with --seeded-fault stop_flag (exit 1, FAIL STD-3).
Audit all mutations: --verify-seeded-faults (exit 0 only if all are detected).
Other implementations: --adapter importable_module:factory; see CONFORMANCE-RUNNER.md.
No persistence access at import time. Every fixture is disposable; nothing is installed.
"""
from __future__ import annotations

import argparse
import copy
import importlib
from importlib import import_module
import io
import json
import random
import re
import sys
import tempfile
import types
import unittest
from contextlib import ExitStack
from dataclasses import asdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SECOND = 1_000_000_000
FAULT_NAMES = (
    'health_word', 'revive', 'stop_flag', 'cancel_state', 'summary_count', 'stopped_success',
    'extra_field', 'lenient_results', 'optimistic_bridge', 'parse_closes', 'no_handshake_gate',
    'missing_method', 'no_seq_at', 'event_gap', 'open_wall', 'provider_field', 'accept_v2',
    'ready_refusal', 'unavailable_without_reason', 'cancel_extends', 'chatty_refusal', 'extra_state',
    'version_ignored', 'stale_schema', 'resend_early', 'grant_ignored', 'unlisted_command',
    'relay_extra_field', 'edited_result_recorded', 'labels_trusted', 'release_on_deadline',
    'money_leak', 'stored_strict',
)
FAULTS = {name: 'STD-%d' % n for n, name in enumerate(FAULT_NAMES, 1)}
FAULTS['hierarchical_scopes'] = 'STD-15'
FAULTS['lenient_decoder'] = 'STD-17'


def standard():
    if str(ROOT / 'scripts') not in sys.path:
        sys.path.insert(0, str(ROOT / 'scripts'))
    return import_module('cocolo_standard')


def codecs():
    # Resolve the suite's codecs, never a module supplied by an implementation adapter.
    standard()
    return import_module('cocolo_conformance_codecs')


def schema(name, definition=None):
    value = json.loads((ROOT / 'docs/standard/schemas' / (name + '.schema.json')).read_text())
    return {'$defs': value['$defs'], '$ref': '#/$defs/' + definition} if definition else value


class CheckFailed(AssertionError):
    """A fixed, content-free check label. Target exceptions never supply report text."""


def require(condition, reason):
    if not condition:
        raise CheckFailed(reason)


def valid(record, name, definition=None):
    require(not standard().validate(record, schema(name, definition)), 'schema: ' + (definition or name))


def code(reply):
    return reply.get('error', {}).get('data', {}).get('code')


def tables(kind, source='COCOLO-STANDARD-0.1.md'):
    text = (ROOT / 'docs/standard' / source).read_text()
    result = {}
    for match in re.finditer(r'<!-- std:%s ([a-z_]+) -->\n(.*?)<!-- std:end -->' % kind, text, re.S):
        result[match[1]] = [[cell.strip() for cell in line.strip('|').split('|')]
                            for line in match[2].splitlines() if line.startswith('| `')]
    return result


def scenarios():
    result = {std: [] for std in CHECKS}
    for row in tables('scenarios', 'CONFORMANCE-PLAN.md')['local_routing']:
        if row[1] == 'accepted':
            for std in re.findall(r'STD-\d+', row[2]):
                result[std].append(row[0].strip('`') + (' (partial analogue)' if 'Partial analogue' in row[3] else ''))
    return result


class Clock:
    def __init__(self):
        self.value, self.broken = 0, False

    def __call__(self):
        if self.broken:
            raise RuntimeError('clock unavailable')
        return self.value


class Monitor:
    """Reference control target. Methods are the portable adapter's monitor fixture protocol."""
    def __init__(self, rt, capacity=4):
        self.rt, self.clock, self.publication = rt, Clock(), Clock()
        self.binding = asdict(standard()._binding(rt))
        self.scope = {key: self.binding[key] for key in codecs().SCOPE_FIELDS}
        limits = rt['liveness_clock'].LivenessLimits(18 * SECOND, 2 * SECOND, 5 * SECOND, 10 * SECOND)
        self.monitor = rt['project_monitor'].ProjectMonitor(rt['project_monitor'].SupervisorScope(**self.scope), limits, max_tracked_attempts=capacity,
                                                            clock_ns=self.clock)
        self.monitor.register(rt['AttemptBinding'](**self.binding), hard_deadline_ns=100 * SECOND)
        self.context = object()
        self.allowed = frozenset({'project.status', 'project.cancel'})
        self.service = rt['control_service'].ControlService(self.monitor, authorizer=self.authorize,
                                                            clock_ns=self.publication)

    def authorize(self, request, context):
        if context is not self.context:
            return None
        from codex_agents.service_protocol import service_request_digest
        return self.rt['control_service'].ControlAuthorization(
            self.rt['control_api'].ControlScope(**self.scope), request.target,
            service_request_digest(request), self.allowed)

    def request(self, operation='project.status', *, scope=None, target=None):
        target = target or {key: self.binding[key] for key in ('orchestration_handle', 'run_handle', 'attempt')}
        # Target-side request generation stays inside this reference adapter.
        # The checks independently build/validate their wire values with the suite codec.
        request = self.rt['control_api'].control_request(
            self.rt['control_api'].ControlScope(**(scope or self.scope)), operation,
            self.rt['service_protocol'].ServiceTarget(**target))
        return asdict(request)

    def wire(self, raw):
        return json.loads(self.service.handle(raw, self.context))

    def call(self, operation='project.status', **options):
        request = self.request(operation, **options)
        return request, self.wire(json.dumps(request, sort_keys=True, separators=(',', ':')).encode())

    def step(self, operation, binding=None, **options):
        return getattr(self.monitor, operation)(self.rt['AttemptBinding'](**(binding or self.binding)), **options)

    def pending(self):
        return len(self.monitor.pending_stops())

    def close(self):
        self.service.close()


class CoCoLoAdapter:
    """Shipped reference target; no socket service is started and no child is launched."""
    def __init__(self):
        self.stack = ExitStack()
        self.rt = standard()._runtime()
        self.rt['bridge'] = import_module('codex_agents.bridge')
        path = str(ROOT / 'packages/codex-agents')
        if path not in sys.path:
            sys.path.insert(0, path)
        self.core_replies = []
        self.fault = None

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return self.stack.__exit__(*args)

    def monitor(self, capacity=4):
        fixture = Monitor(self.rt, capacity)
        self.stack.callback(fixture.close)
        return fixture

    def trace(self):
        traces = []
        for ops in (('status', 'startup', 3, 6, 'activity', 'cancel', 'observe_terminal', 'observe_cleanup', 'status'),
                    ('status', 'observe_terminal', 'observe_cleanup', 'status'),
                    ('status', 'break', 'status', 'observe_cleanup', 'status')):
            f = self.monitor()
            rows = []
            for op in ops:
                if isinstance(op, int):
                    f.clock.value = op * SECOND
                elif op == 'break':
                    f.clock.broken = True
                elif op != 'status':
                    f.step(op)
                rows.append(f.call()[1]['result'])
            traces.append(rows)
        rng = random.Random(40)
        for _ in range(40):
            f, rows = self.monitor(), []
            for _ in range(12):
                op = rng.choice(('status', 'startup', 'activity', 'cancel', 'observe_terminal', 'observe_cleanup', 'advance'))
                if op == 'advance':
                    f.clock.value += rng.choice((1, 3, 6, 19, 110)) * SECOND
                elif op != 'status':
                    try:
                        f.step(op)
                    except self.rt['liveness_clock'].LivenessClockError as exc:
                        if exc.reason_code != 'liveness_invalid_transition':
                            raise
                rows.append(f.call()[1]['result'])
            traces.append(rows)
        return traces

    def summary(self):
        f = self.monitor()
        for n in range(2, 5):
            f.step('register', dict(f.binding, run_handle='hrn_' + str(n) * 48, run_id='run-' + str(n),
                                       claim_id='claim-' + str(n)), hard_deadline_ns=100 * SECOND)
        f.step('startup')
        second = dict(f.binding, run_handle='hrn_' + '2' * 48, run_id='run-2', claim_id='claim-2')
        f.step('cancel', second)
        third = dict(f.binding, run_handle='hrn_' + '3' * 48, run_id='run-3', claim_id='claim-3')
        f.step('observe_terminal', third)
        f.step('observe_cleanup', third)
        return f.call(target=dict(orchestration_handle=f.binding['orchestration_handle'], run_handle=None, attempt=None))[1]['result']

    def assignment(self):
        from tests.learning_support import assignment
        return assignment()

    def result(self, state=None, reason='fixture'):
        if state:
            return self.rt['contracts'].validate_result(
                self.rt['bridge']._fenced_result(self.assignment(), state, reason), assignment=self.assignment())
        result = self.rt['contracts'].result_preflight(self.assignment())['template']
        result['summary'], result['evidence'][0]['reference'] = 'Marker found.', 'source.txt'
        return result

    def validate_result(self, result, assignment=None, stored=False):
        try:
            self.rt['contracts'].validate_result(result, assignment=assignment or self.assignment(), stored=stored)
        except self.rt['contracts'].ResultContractError as exc:
            return exc.reason_code
        return None

    def bridge_result(self, outcome):
        return self.rt['bridge'].prepare_dispatch_result(self.assignment(), None, {'outcome': outcome})[0]

    def core(self):
        if not hasattr(self, 'service'):
            directory = Path(self.stack.enter_context(tempfile.TemporaryDirectory(prefix='s40-core-')))
            self.records = directory / 'records'
            self.records.mkdir(mode=0o700)
            (self.records / 'units.jsonl').write_text(json.dumps(
                {'id': 'U-0001', 'kind': 'child', 'state': 'running', 'title': 'Build'}) + '\n')
            (self.records / 'state.json').write_text('{}')
            for name in ('events.jsonl', 'inbox.jsonl', 'commands.jsonl'):
                (self.records / name).write_text('')
            self.service = self.rt['core_api'].CoreService(self.records, str(directory / 'unused.sock'))
            # CoreService.stop may shut down account capacity; no service was started, so do not call it.
        return self.service

    def session(self, scope='read', protocol='1.0', initialize=True):
        session = self.rt['core_api'].Session(caller='conformance')
        if initialize:
            token = self.rt['core_api']._mint_token(str(self.core().records), scope)
            self.call(session, 'initialize', {'protocol': protocol, 'token': token})
        return session

    def line(self, session, raw):
        reply = self.core()._handle_line(session, raw)
        self.core_replies.append(reply)
        return reply

    def call(self, session, method, params=None):
        return self.line(session, json.dumps({'jsonrpc': '2.0', 'id': 1, 'method': method,
                                              'params': params or {}}).encode())

    def framing(self):
        """The real bounded line reader over a bytes-only recv/send endpoint (no socket)."""
        service = self.core()
        initialization = json.dumps({'jsonrpc': '2.0', 'id': 1, 'method': 'initialize',
                                     'params': {'protocol': '1.0'}}).encode()
        raw = b'{not json\n' + initialization + b'\n' + b'{"jsonrpc":"1.0","id":2}\n'
        raw += b' ' * service.max_line_bytes + b'\n'
        class Endpoint:
            def __init__(self):
                self.input, self.replies = io.BytesIO(raw), []
                self.sock = self
            def recv(self, size):
                return self.input.read(size)
            def settimeout(self, _):
                pass
            def send(self, reply):
                self.replies.append(reply)
        endpoint = Endpoint()
        service._read_lines(endpoint, self.rt['core_api'].Session())
        self.core_replies.extend(endpoint.replies)
        return endpoint.replies

    def events(self):
        service = self.core()
        for kind, fields in schema('core-api')['x-event-fields'].items():
            service.emit(kind, {field: 'fixture' for field in fields})
        return [json.loads(line) for line in (self.records / 'events.jsonl').read_text().splitlines()]

    def scope_matrix(self):
        core = schema('core-api')
        methods = core['$defs']['schema_get_result']['properties']['methods']['required']
        observed = {}
        for scope in core['x-scope-methods']:
            session = self.session(scope)
            for method in methods:
                # An invalid body may be refused after authorization; it cannot launch work.
                observed[scope, method] = self.call(session, method)
        walls = {method: self.call(self.session('owner'), method)
                 for method in core['$defs']['schema_get_result']['properties']['walled']['items']['enum']}
        confirms = {}
        goal_dir = self.records / 'goal'
        goal_dir.mkdir(exist_ok=True)
        (goal_dir / 'goal.json').write_text(json.dumps({'id': 'G-1', 'state': 'running'}))
        for method in core['x-needs-confirm']:
            params = {'id': 'U-0001'} if method == 'unit.cancel' else {}
            if method.startswith('goal.'):
                params = {'markdown': '# Fixture'} if method == 'goal.import' else {'id': 'G-1'}
                if method == 'goal.update':
                    params['change'] = {'text': 'Fixture'}
                if method == 'goal.stop':
                    params['reason'] = 'Fixture'
            if method == 'routing.set':
                params = {'profile': 'fixture', 'providers': [], 'rows': []}
            confirms[method] = self.call(self.session('owner'), method, params)
        return observed, walls, confirms

    def provider_names(self):
        directory = self.rt['root'] / 'config'
        registry = json.loads((directory / 'provider-registry.json').read_text())
        catalogue = json.loads((directory / 'model-catalogue.json').read_text())
        names = {row['id'].lower() for row in registry['providers']}
        for row in catalogue['models']:
            for name in (row['id'], *row['client_aliases'].values()):
                names.update(re.findall(r'[a-z]+', name.lower()))
        return names - {''}

    def refusal_frames(self):
        transport = self.rt['service_transport']
        return [transport.refusal_frame(reason) for reason in sorted(transport.SERVICE_REFUSALS)]

    def orchestration(self):
        rt = self.rt['orchestration_api']
        return {'operations': sorted(rt.ORCHESTRATION_OPERATIONS), 'states': sorted(rt.ORCHESTRATION_STATES),
                'protocol_version': rt.ORCHESTRATION_PROTOCOL_VERSION,
                'terminal_states': sorted(rt.ORCHESTRATION_TERMINAL_STATES)}

    def drift(self):
        return standard().check(write=False)

    def drift_mutations(self):
        from tests.test_s40_standard import Round2DriftTests
        result = unittest.TestResult()
        # Reuse the accepted source-mutation assertions; do not duplicate them in C3.
        suite = unittest.defaultTestLoader.loadTestsFromTestCase(Round2DriftTests)
        suite.run(result)
        return result.wasSuccessful() and not result.skipped and result.testsRun == 7

    def recovery(self):
        from codex_agents.project_driver import UsageRecovery
        return UsageRecovery('hrn_' + '2' * 48, {'id': 'task-1'}, owner='owner-1')

    def recovery_view(self, recovery):
        from codex_agents.project_driver import RunDriver
        entry = {'recovery': recovery, 'originals': {'orchestration_handle': 'orc_' + 'a' * 48}}
        if recovery.state == 'running':
            entry['reply'] = {'open': {'run_handle': 'hrn_' + '3' * 48}}
        return {'ready': True, **RunDriver._usage_view(
            types.SimpleNamespace(_usage={recovery.request_id: entry}), recovery.request_id)}

    def begin_resend(self, recovery, now):
        return recovery.begin_resend(now_ms=now, actor='cocolo')

    def recovery_fixture(self, mode):
        # Disposable dispatch/usage inputs; the adapter owns all implementation objects.
        if not hasattr(self, '_recoveries'):
            self._recoveries = {}
        handle = 'recovery-' + str(len(self._recoveries))
        self._recoveries[handle] = {'recovery': self.recovery(), 'mode': mode, 'waiting': False,
                                    'sends': 0, 'discarded': [], 'completed': False}
        return handle

    def recovery_cancel(self, handle, actor):
        try:
            self._recoveries[handle]['recovery'].cancel(actor=actor)
        except PermissionError:
            return False
        return True

    def recovery_poll(self, handle, now):
        entry = self._recoveries[handle]
        r, mode = entry['recovery'], entry['mode']
        if now >= 1 and not entry['waiting']:
            if mode == 'cutoff':
                r.exhausted(reset_at_ms=1000, discard=entry['discarded'].append, partial={'summary': 'discard me'})
            else:
                r.refused(reset_at_ms=1000)
            entry['waiting'] = True
        elif r.state == 'resending':
            if mode == 'interrupted':
                r.interrupted()
            elif mode == 'failed':
                r.resent({'ready': False, 'reason_code': 'invalid'}, now_ms=now)
            elif mode == 'refused':
                r.resent({'ready': False, 'reason_code': 'provider_exhausted',
                          'reset_at_ms': 2000 if entry['sends'] == 1 else 3000}, now_ms=now)
            else:
                r.resent({'ready': True}, now_ms=now)
        elif mode == 'cutoff' and r.state == 'running' and now >= 2000 and not entry['completed']:
            r.exhausted(reset_at_ms=2000, discard=entry['discarded'].append, partial={})
            entry['completed'] = True
        elif entry['waiting'] and self.begin_resend(r, now):
            entry['sends'] += 1
        return {'reply': self.recovery_view(r), 'sends': entry['sends'], 'discarded': len(entry['discarded'])}

    def inputs(self, widen=False):
        from tests.test_contracts import ContractTests
        assigned = self.assignment()
        task = ContractTests().task()
        route = {key: assigned[key] for key in ('task_id', 'role', 'model', 'effort', 'verification_required', 'bounds')}
        grant = copy.deepcopy(assigned['permissions'])
        if widen:
            assigned['permissions']['filesystem'].append('other.txt:read')
        try:
            self.rt['contracts'].validate_task(task)
            self.rt['contracts'].validate_parent_grant(grant)
            self.rt['contracts'].validate_assignment(assigned, task=task, route=route, parent_grant=grant)
            return None
        except self.rt['contracts'].ContractError as exc:
            return 'exceeds parent grant' if 'exceeds parent grant' in str(exc) else 'invalid input'

    def commands(self):
        return set(self.rt['host_commands'].PRIMARY_HOST_COMMANDS)

    def relay(self):
        f = self.monitor()
        replies = []
        for operation, target in (('project.status', None), ('project.cancel', None),
                                  ('project.status', dict(orchestration_handle=f.binding['orchestration_handle'], run_handle=None, attempt=None))):
            raw = f.call(operation, target=target)[1]
            replies.append({'ready': True, 'observed_at_ns': raw['observed_at_ns'], **raw['result']})
        recovery = self.recovery()
        recovery.refused(reset_at_ms=1000)
        replies.extend([self.recovery_view(recovery),
            {'ready': False, 'reason_code': 'control_unavailable', 'error': 'run control is unavailable'},
            {'ready': False, 'reason_code': 'run_lost', 'terminal_state': 'abandoned', 'outcome': 'unknown',
             'capacity_state': 'held', 'error': 'the service that ran this run stopped'}])
        return replies

    def seed_privacy(self, secret):
        self.core()
        self._privacy_saved = {name: (self.records / name).read_bytes() for name in ('units.jsonl', 'state.json')}
        unit = {'id': 'U-0001', 'kind': 'child', 'state': 'running', 'title': 'Build', **secret, 'extra': secret}
        (self.records / 'units.jsonl').write_text(json.dumps(unit) + '\n')
        (self.records / 'state.json').write_text(json.dumps(secret))

    def privacy_observations(self, secret):
        session = self.session()
        error = self.rt['core_api'].ApiError('invalid_params', 'fixture', secret)
        reply = self.core()._error_reply(1, self.core().refuse(session, 'fixture', error))
        self.core_replies.append(reply)
        self.core().emit('unit.updated', secret, unit_id='U-0001')
        events = [json.loads(line) for line in (self.records / 'events.jsonl').read_text().splitlines()]
        for name, body in self._privacy_saved.items():
            (self.records / name).write_bytes(body)
        return {'error': reply, 'events': events}

    def recording(self):
        from cocolo_conformance_reference import recording_evidence
        return recording_evidence(self)

    def legacy_reads(self):
        from tests.test_s40_standard import StoredLegacyUsageTests
        from cocolo_conformance_reference import ledger_seams
        with ledger_seams():
            result = unittest.TestResult()
            unittest.defaultTestLoader.loadTestsFromTestCase(StoredLegacyUsageTests).run(result)
        return result.wasSuccessful() and not result.skipped and result.testsRun == 6


class FaultyAdapter(CoCoLoAdapter):
    """One named mutation at a target boundary. Check functions never inspect the fault name."""
    def __init__(self, fault):
        if fault not in FAULTS:
            raise ValueError('unknown seeded fault')
        super().__init__()
        self.fault = fault

    def trace(self):
        traces = super().trace()
        for trace in traces:
            for row in trace:
                if self.fault == 'health_word' and row['health'] == 'quiet':
                    row['health'] = 'idle'
                if self.fault == 'stop_flag' and row['stop_reason'] == 'cancel_requested':
                    row['stop_requested'] = False
                if self.fault == 'cancel_state' and row['stop_requested']:
                    row['cancellation_state'] = 'running'
                if self.fault == 'unavailable_without_reason' and row['health'] == 'unavailable':
                    row['stop_reason'], row['stop_requested'] = None, False
            if self.fault == 'revive' and trace[-1]['health'] == 'cleaned':
                trace.append(dict(trace[-1], health='active', cleanup_confirmed=False))
        return traces

    def monitor(self, capacity=4):
        f = super().monitor(capacity)
        original_call, original_wire, original_step = f.call, f.wire, f.step
        count = 0
        if self.fault == 'cancel_extends':
            def call(operation='project.status', **options):
                nonlocal count
                request, reply = original_call(operation, **options)
                if operation == 'project.cancel':
                    count += 1
                    if count > 1 and (reply.get('result') or {}).get('liveness'):
                        reply['result']['liveness']['hard_deadline_remaining_ms'] += 100_000
                return request, reply
            f.call = call
        if self.fault in {'accept_v2', 'labels_trusted', 'ready_refusal', 'lenient_decoder'}:
            def wire(raw):
                reply = original_wire(raw)
                if self.fault == 'lenient_decoder' and json.loads(raw).get('extra'):
                    return original_call()[1]
                if self.fault == 'ready_refusal' and not reply['ready']:
                    reply['ready'] = True
                if ((self.fault == 'accept_v2' and json.loads(raw).get('protocol_version') == 2)
                        or (self.fault == 'labels_trusted' and json.loads(raw).get('project_id') != f.scope['project_id'])):
                    reply = original_call()[1]
                return reply
            f.wire = wire
        if self.fault == 'release_on_deadline':
            def step(operation, binding=None, **options):
                if operation == 'forget' and f.clock.value > 100 * SECOND:
                    original_step('observe_terminal')
                    original_step('observe_cleanup')
                return original_step(operation, binding, **options)
            f.step = step
        return f

    def summary(self):
        row = super().summary()
        if self.fault == 'summary_count':
            row['health_counts']['active'] += 1
        return row

    def result(self, state=None, reason='fixture'):
        row = super().result(state, reason)
        if self.fault == 'stopped_success' and state == 'cancelled':
            row['execution_state'] = 'completed'
        if self.fault == 'extra_field':
            row['score'] = 1
        return row

    def validate_result(self, result, assignment=None, stored=False):
        if self.fault == 'lenient_results' and result.get('semantic_verdict') == 'pass' and any(
                row['outcome'] == 'not_run' for row in result.get('evidence', [])):
            return None
        return super().validate_result(result, assignment, stored)

    def bridge_result(self, outcome):
        row = super().bridge_result(outcome)
        if self.fault == 'optimistic_bridge':
            row['execution_state'] = 'completed'
        return row

    def framing(self):
        rows = super().framing()
        if self.fault == 'parse_closes':
            rows[1] = rows[0]
        return rows

    def call(self, session, method, params=None):
        row = super().call(session, method, params)
        if ((self.fault == 'no_handshake_gate' and code(row) == 'not_initialized')
                or (self.fault == 'version_ignored' and code(row) == 'version_mismatch')):
            row = {'jsonrpc': '2.0', 'id': 1, 'result': {'seq_at': 0, 'protocol': '1.0'}}
        if self.fault == 'missing_method' and method == 'schema.get' and 'result' in row:
            row['result']['methods'].pop('runs.list')
        if self.fault == 'no_seq_at' and 'result' in row:
            row['result'].pop('seq_at', None)
        if self.fault == 'provider_field' and method == 'units.list' and 'result' in row:
            row['result']['codex_thread'] = 'fixture'
        if self.fault == 'money_leak' and method == 'units.list' and 'result' in row:
            row['result']['cost'] = 12
        return row

    def events(self):
        rows = super().events()
        if self.fault == 'event_gap':
            rows[-1]['seq'] += 1
        return rows

    def scope_matrix(self):
        observed, walls, confirms = super().scope_matrix()
        if self.fault == 'open_wall':
            walls['token.mint'] = {'result': {'seq_at': 0}}
        if self.fault == 'hierarchical_scopes':
            observed['owner', 'goal.propose'] = {'result': {'seq_at': 0}}
        return observed, walls, confirms

    def refusal_frames(self):
        rows = super().refusal_frames()
        if self.fault == 'chatty_refusal':
            rows[0] += b'hello\n'
        return rows

    def orchestration(self):
        value = super().orchestration()
        if self.fault == 'extra_state':
            value['states'].append('archived')
        return value

    def drift(self):
        if self.fault != 'stale_schema':
            return super().drift()
        import shutil
        from unittest import mock
        with tempfile.TemporaryDirectory(prefix='s40-drift-') as directory:
            directory = Path(directory) / 'schemas'
            shutil.copytree(standard().SCHEMA_DIR, directory)
            value = schema('run-states')
            value['$defs']['health']['enum'].append('idle')
            (directory / 'run-states.schema.json').write_text(json.dumps(value))
            with mock.patch.object(standard(), 'SCHEMA_DIR', directory):
                return standard().check(write=False)

    def begin_resend(self, recovery, now):
        return super().begin_resend(recovery, recovery.reset_at_ms if self.fault == 'resend_early' else now)

    def inputs(self, widen=False):
        value = super().inputs(widen)
        return None if self.fault == 'grant_ignored' else value

    def commands(self):
        return super().commands() | ({'learning-retry'} if self.fault == 'unlisted_command' else set())

    def relay(self):
        rows = super().relay()
        if self.fault == 'relay_extra_field':
            rows[0]['pid'] = 1
        return rows

    def recording(self):
        value = super().recording()
        if self.fault == 'edited_result_recorded':
            value['edited'] = True
        return value

    def legacy_reads(self):
        if self.fault == 'stored_strict':
            from unittest import mock
            from codex_agents import contracts
            original = contracts.validate_result
            def strict(body, *, assignment, **options):
                return original(body, assignment=assignment, stored=False)
            with mock.patch.object(contracts, 'validate_result', strict):
                return super().legacy_reads()
        return super().legacy_reads()


def check_std_1(a):
    health = schema('run-states')['$defs']['health']['enum']
    seen = set()
    for trace in a.trace():
        for row in trace:
            require(row['health'] in health, 'attempt health vocabulary')
            seen.add(row['health'])
            if row['liveness']:
                require(row['liveness']['health'] in health, 'liveness health vocabulary')
    require(set(a.summary()['health_counts']) == set(health), 'summary health vocabulary')
    require(set(health) <= seen, 'incomplete monitor trace')


def check_std_2(a):
    transitions = schema('run-states')['x-transitions']['health']
    for trace in a.trace():
        for before, after in zip(trace, trace[1:]):
            if before['health'] != after['health']:
                require(after['health'] in transitions.get(before['health'], []), 'health transition')


def check_std_3(a):
    nulls = set()
    for trace in a.trace():
        for row in trace:
            live, reason = row['liveness'], row['stop_reason']
            require(reason is None or reason in schema('run-states')['$defs']['stop_reason']['enum'], 'stop reason')
            require(row['stop_requested'] == (reason is not None), 'stop flag coupling')
            if live:
                require((row['health'] == 'stopping') == (live['stop_reason'] is not None), 'stopping coupling')
                require((row['health'] == 'terminal') == live['terminal'], 'terminal coupling')
            else:
                nulls.add(row['health'])
                require(row['health'] == ('cleaned' if row['cleanup_confirmed'] else 'unavailable'), 'null liveness')
                if not row['cleanup_confirmed']:
                    require(reason == 'monitor_unavailable', 'unavailable stop reason')
    require(nulls == {'cleaned', 'unavailable'}, 'missing null liveness cases')


def check_std_4(a):
    transitions = schema('run-states')['x-transitions']['cancellation_state']
    for trace in a.trace():
        for row in trace:
            expected = ('cleanup_confirmed' if row['cleanup_confirmed'] else 'stop_requested' if row['stop_requested']
                        else 'terminal_observed' if row['terminal_observed'] else 'running')
            require(expected == row['cancellation_state'], 'cancellation flags')
        for before, after in zip(trace, trace[1:]):
            for flag in ('stop_requested', 'terminal_observed', 'cleanup_confirmed'):
                require(not before[flag] or after[flag], 'flag turned off')
            if before['cancellation_state'] != after['cancellation_state']:
                require(after['cancellation_state'] in transitions.get(before['cancellation_state'], []),
                        'cancellation transition')


def check_std_5(a):
    row = a.summary()
    require(set(row['health_counts']) == set(schema('run-states')['$defs']['health']['enum']), 'summary keys')
    require(sum(row['health_counts'].values()) == row['tracked_attempts'], 'summary total')
    require(row['health_counts']['cleaned'] == row['cleanup_confirmed'], 'cleaned count')
    require(row['durable'] is False, 'durable summary')


def check_std_6(a):
    for reason in schema('run-states')['$defs']['stop_reason']['enum']:
        expected = ('cancelled' if reason == 'cancel_requested' else 'timed_out'
                    if reason in {'absolute_deadline', 'startup_silence', 'work_silence'} else 'failed')
        row = a.result(expected, reason)
        require((row['execution_state'], row['semantic_verdict'], row['admission_state']) ==
                (expected, 'not-applicable', 'unverified'), 'stopped result axes')


def check_std_7(a):
    for row in [a.result(), *(a.result(state) for state in schema('run-states')['$defs']['execution_state']['enum']
                              if state != 'completed')]:
        valid(row, 'result-envelope')
    row = a.result()
    missing = dict(row)
    del missing['summary']
    for bad in (dict(row, score=1), missing, dict(row, execution_state='exploded')):
        require(bool(standard().validate(bad, schema('result-envelope'))), 'invalid result accepted')


def check_std_8(a):
    good, task = a.result(), a.assignment()
    evidence = good['evidence'][0]
    failed = dict(good, status='failed', execution_state='failed', semantic_verdict='not-applicable')
    cases = {
        'axes_status_verdict_mismatch': (dict(good, status='failed'), task),
        'axes_verdict_without_completion': (dict(failed, semantic_verdict='pass'), task),
        'axes_admission_without_completion': (dict(failed, admission_state='accepted'), task),
        'axes_retry_lineage': (dict(good, retry={'attempt': 1, 'retry_of_assignment_id': 'assignment-0'}), task),
        'missing_evidence': (dict(good, evidence=[]), task),
        'missing_required_evidence': (good, dict(task, required_evidence=task['required_evidence'] +
                                               [{'id': 'second', 'description': 'x'}])),
        'duplicate_criterion': (dict(good, evidence=[evidence, dict(evidence)]), task),
        'failed_completed_evidence': (dict(good, evidence=[dict(evidence, outcome='not_run')]), task),
        'missing_required_fields': ({k: v for k, v in good.items() if k != 'semantic_verdict'},
                                    dict(task, role='codex_agents_verification_worker')),
    }
    codes = schema('result-envelope')['x-result-validation-reason-codes']
    for row in tables('rules')['result_consistency']:
        expected = row[0].strip('`')
        body, assigned = cases[expected]
        observed = a.validate_result(body, assigned)
        require(observed == expected and observed in codes, 'result rule: ' + expected)
    for verdict in ('pass', 'ready'):
        for outcome in ('fail', 'not_run'):
            body = dict(good, semantic_verdict=verdict, evidence=[dict(evidence, outcome=outcome)])
            require(a.validate_result(body) == 'failed_completed_evidence', 'positive verdict evidence')
    require(a.validate_result(dict(good, semantic_verdict='not-ready', evidence=[dict(evidence, outcome='fail')]))
            is None, 'negative verdict evidence')


def check_std_9(a):
    for outcome, expected in (('unparseable_stream', 'failed'), ('timed_out', 'timed_out')):
        row = a.bridge_result(outcome)
        require(row['execution_state'] == expected and not row['evidence'] and bool(row['remaining_risks']),
                'unproved bridge success')


def check_std_10(a):
    rows = a.framing()
    require(len(rows) == 4, 'framing reply count')
    require(code(rows[0]) == 'parse_error' and rows[1].get('result', {}).get('protocol') == '1.0',
            'parse error killed session')
    require(code(rows[2]) == 'invalid_request' and code(rows[3]) == 'too_large', 'framing error')


def check_std_11(a):
    require(code(a.call(a.session(initialize=False), 'units.list')) == 'not_initialized', 'handshake gate')
    for version in ('1.0', '1.999', '1', '2.0', '0.9', '01.0'):
        reply = a.call(a.session(initialize=False), 'initialize', {'protocol': version})
        if version in ('1.0', '1.999', '1'):
            require(reply.get('result', {}).get('protocol') == '1.0', 'same-major handshake')
            valid(reply['result'], 'core-api', 'initialize_result')
        else:
            require(code(reply) == 'version_mismatch' and reply['error']['data']['supported'] == '1.0',
                    'major mismatch')


def check_std_12(a):
    value = a.call(a.session(), 'schema.get')['result']
    valid(value, 'core-api', 'schema_get_result')
    published = schema('core-api')
    require({name: row['scope'] for name, row in value['methods'].items()} == published['x-method-scopes'],
            'method scopes')
    require(sorted(name for name, row in value['methods'].items() if row['confirm']) ==
            sorted(published['x-needs-confirm']), 'confirm flags')
    for field in ('walled', 'event_kinds', 'notifications', 'error_codes'):
        require(value[field] == published['$defs']['schema_get_result']['properties'][field]['items']['enum'],
                'schema list: ' + field)


def check_std_13(a):
    session = a.session()
    for method in ('schema.get', 'units.list', 'runs.list', 'state.get', 'no.such.method', 'install.run', 'control.stop'):
        a.call(session, method)
    a.framing()
    validate_core_replies(a)


def validate_core_replies(a):
    for row in a.core_replies:
        valid(row, 'core-api')
        if 'error' in row:
            published = schema('core-api')
            expected = published['x-rpc-codes'].get(code(row), published['x-application-error-code'])
            require(row['error']['code'] == expected, 'numeric error code')


def check_std_14(a):
    rows = a.events()
    require([row['seq'] for row in rows] == list(range(1, len(rows) + 1)), 'event sequence gap')
    fields = schema('core-api')['x-event-fields']
    require({row['kind'] for row in rows} == set(fields), 'event kind coverage')
    for row in rows:
        valid(row, 'core-api', 'event')
        require(set(row['data']) <= set(fields[row['kind']]), 'event fields')


def check_std_15(a):
    observed, walls, confirms = a.scope_matrix()
    core = schema('core-api')
    methods = core['$defs']['schema_get_result']['properties']['methods']['required']
    require(set(observed) == {(scope, method) for scope in core['x-scope-methods'] for method in methods},
            'scope matrix coverage')
    for (scope, method), reply in observed.items():
        allowed = method in core['x-scope-methods'][scope]
        require((code(reply) != 'forbidden') == allowed, 'scope matrix: ' + scope + '/' + method)
        require(code(reply) not in {'not_initialized', 'unauthorized', 'internal_error'}, 'scope fixture failure')
    require(all(code(reply) == 'owner_terminal_only' for reply in walls.values()), 'owner wall')
    require(set(confirms) == set(core['x-needs-confirm']), 'confirm coverage')
    require(all(code(reply) == 'confirm_required' for reply in confirms.values()), 'confirmation gate')


def check_std_16(a):
    result = a.call(a.session(), 'schema.get')['result']
    reply = a.call(a.session(), 'units.list')
    names = list(result['methods']) + result['event_kinds'] + result['error_codes']
    for row in [*a.core_replies, reply]:
        names.extend(row)
        names.extend(row.get('result', {}))
        names.extend(row.get('error', {}))
        names.extend(row.get('error', {}).get('data', {}))
    providers = a.provider_names()
    for name in names:
        require(not any(provider in name.lower() for provider in providers), 'provider in public name')


def host_request(f, operation='project.status', **options):
    target = options.get('target') or {key: f.binding[key] for key in ('orchestration_handle', 'run_handle', 'attempt')}
    return codecs().request(options.get('scope') or f.scope, operation, target)


def invalid_host_requests(f):
    raw = host_request(f, 'project.cancel')
    missing = dict(raw)
    del missing['operation']
    return (missing, dict(raw, extra=True), dict(raw, protocol_version=2), dict(raw, operation='project.restart'),
            dict(raw, target={k: v for k, v in raw['target'].items() if k != 'attempt'}))


def reject_malformed(a):
    # Shared wire precondition: the target's decoder cannot redefine valid input.
    f = a.monitor()
    for raw in invalid_host_requests(f):
        try:
            codecs().decode_request(json.dumps(raw).encode())
        except codecs().CodecError:
            pass
        else:
            require(False, 'invalid reference request fixture')
        reply = f.wire(json.dumps(raw).encode())
        valid(reply, 'host-control', 'reply')
        require(not reply['ready'] and reply['result'] is None and
                reply['reason_code'] == 'control_invalid_request' and not f.pending(), 'invalid host request effect')


def check_std_17(a):
    reject_malformed(a)
    f = a.monitor()
    for operation in ('project.status', 'project.cancel'):
        for target in (None, dict(orchestration_handle=f.binding['orchestration_handle'], run_handle=None, attempt=None)):
            if operation == 'project.cancel' and target is not None:
                continue
            request = host_request(f, operation, target=target)
            raw = codecs().encode_request(request)
            valid(codecs().decode_request(raw), 'host-control', 'request')
            try:
                reply = codecs().decode_response(json.dumps(f.wire(raw)).encode(), request)
            except codecs().CodecError:
                require(False, 'host request reply')
            require(reply['ready'], 'valid host request refused')


def check_std_18(a):
    f = a.monitor()
    replies = [f.call()[1], f.call('project.cancel')[1], f.wire(b'{}')]
    for row in replies:
        valid(row, 'host-control', 'reply')
        require(row['ready'] == (row['reason_code'] is None), 'ready refusal')
        if not row['ready']:
            require(row['result'] is None, 'refusal result')
        else:
            require(row['result']['durable'] is False, 'durable reply')


def check_std_19(a):
    reject_malformed(a)
    f = a.monitor()
    request = host_request(f)
    base = f.wire(codecs().encode_request(request))
    for trace in a.trace():
        for row in trace:
            raw = json.dumps(dict(base, result=row)).encode()
            try:
                decoded = codecs().decode_response(raw, request)
            except codecs().CodecError:
                require(False, 'attempt coherence')
            require(decoded['ready'], 'attempt reply refused')


def check_std_20(a):
    f = a.monitor()
    first = f.call('project.cancel')[1]['result']
    f.clock.value = 50 * SECOND
    f.step('register', hard_deadline_ns=100 * SECOND)  # identical re-registration must not rearm
    second = f.call('project.cancel')[1]['result']
    require(f.pending() == 1, 'duplicate pending stop')
    f.step('observe_terminal')
    ended = f.call('project.cancel')[1]['result']
    require(ended['terminal_observed'], 'new terminal observation')
    for row in (first, second, ended):
        require(row['stop_reason'] == first['stop_reason'] and row['stop_requested'] == first['stop_requested'],
                'cancel changed first stop')
        require(row['cancellation_state'] == 'stop_requested' and not row['cleanup_confirmed'], 'cancel is request')
        require(row['liveness_frozen'], 'cancel liveness not frozen')
        require(row['liveness']['hard_deadline_remaining_ms'] <= first['liveness']['hard_deadline_remaining_ms'],
                'cancel extended deadline')
    f.step('observe_cleanup')
    require(f.call('project.cancel')[1]['result']['cleanup_confirmed'], 'cleanup not observed')


def check_std_21(a):
    for raw in a.refusal_frames():
        require(raw.endswith(b'\n') and raw.count(b'\n') == 1, 'chatty refusal')
        valid(json.loads(raw), 'host-control', 'refusal')


def check_std_22(a):
    require(a.orchestration() == schema('host-control')['x-orchestration'], 'orchestration vocabulary')


def check_std_23(a):
    for name in standard().SCHEMA_FILES:
        published = schema(name.split('.')[0])
        require(published['x-cocolo-standard-version'] == '0.1' and
                published['$id'] == 'urn:cocolo:standard:0.1:' + name.split('.')[0], 'schema version')
    for version, accepted in (('1.999', True), ('9.0', False)):
        reply = a.call(a.session(initialize=False), 'initialize', {'protocol': version})
        require(('result' in reply) == accepted, 'core protocol version ignored')
        if not accepted:
            require(code(reply) == 'version_mismatch', 'version mismatch code')
    f = a.monitor()
    raw = invalid_host_requests(f)[2]
    require(f.wire(json.dumps(raw).encode())['reason_code'] == 'control_invalid_request' and not f.pending(),
            'host version ignored')


def check_std_24(a):
    require(a.drift() == [], 'schema drift')
    require(a.drift_mutations(), 'source drift mutation undetected')


def check_std_25(a):
    reject_malformed(a)
    transitions = schema('consumer-lifecycle')['x-transitions']['usage_recovery_state']
    seen = set()
    for mode in ('success', 'refused', 'failed', 'interrupted', 'cancel', 'cutoff'):
        handle, trace = a.recovery_fixture(mode), []
        def sample(now):
            observation = a.recovery_poll(handle, now)
            try:
                view = codecs().decode_recovery(json.dumps(observation['reply']).encode())
            except codecs().CodecError:
                require(False, 'recovery wire schema')
            state = view['state']
            seen.add(state)
            if trace and trace[-1] != state:
                require(state in transitions.get(trace[-1], []), 'usage transition')
            trace.append(state)
            return view, observation
        sample(0)
        _, first = sample(1)
        require(first['discarded'] == (1 if mode == 'cutoff' else 0), 'partial result retained')
        _, early = sample(999)
        require(early['sends'] == 0, 'resend before reset')
        if mode == 'cancel':
            require(not a.recovery_cancel(handle, 'child'), 'non-owner cancel')
            require(a.recovery_cancel(handle, 'owner-1'), 'owner cancel refused')
            view, ended = sample(2000)
            require(view['state'] == 'cancelled' and ended['sends'] == 0, 'cancelled recovery resent')
            continue
        view, due = sample(1000)
        require(view['state'] == 'resending' and due['sends'] == 1, 'due resend refused')
        sample(1001)
        view, second = sample(2000)
        if mode == 'refused':
            require(view['state'] == 'resending' and second['sends'] == 2, 'second reset refused')
        elif mode == 'cutoff':
            require(view['state'] == 'failed' and second['discarded'] == 2, 'second fresh resend')
        sample(2001)
        view, ended = sample(3000)
        if mode == 'refused':
            require(view['resets'] == 2 and view['state'] == 'failed' and ended['sends'] == 2, 'reset budget exceeded')
        elif mode in {'interrupted', 'failed', 'cutoff'}:
            require(view['state'] == 'failed' and ended['sends'] == 1, 'failed resend repeated')
        else:
            require(view['state'] == 'running' and ended['sends'] == 1, 'duplicate resend')
    require(seen == set(schema('consumer-lifecycle')['$defs']['usage_recovery_state']['enum']), 'usage state coverage')


def check_std_26(a):
    require(a.inputs() is None, 'valid consumer inputs refused')
    require(a.inputs(widen=True) == 'exceeds parent grant', 'parent grant ignored')


def check_std_27(a):
    consumer = schema('consumer-lifecycle')
    listed = {command for step in consumer['x-steps'] for command in step['commands']}
    require(a.commands() == listed | set(consumer['x-not-in-0.1-commands']), 'unlisted lifecycle command')
    rows = tables('lifecycle')['consumer']
    require([row[0].strip('`') for row in rows] == [step['step'] for step in consumer['x-steps']], 'lifecycle steps')
    for row, step in zip(rows, consumer['x-steps']):
        require(re.findall(r'`([^`]+)`', row[1]) == step['commands'], 'lifecycle commands')


def check_std_28(a):
    for row in a.relay():
        valid(row, 'consumer-lifecycle', 'run_control_reply')


def check_std_29(a):
    rows = a.recording()
    require(rows['original'] and not rows['edited'] and not rows['missing_terminal'], 'recording changed dispatch')
    require(not rows['wrong_verifier'] and not rows['failed_check'] and not rows['unverified_claim'],
            'recording or QA authority')


def check_std_30(a):
    reject_malformed(a)
    f = a.monitor()
    def call(**options):
        sent = host_request(f, 'project.cancel', **options)
        try:
            return codecs().decode_response(json.dumps(f.wire(codecs().encode_request(sent))).encode(), sent)
        except codecs().CodecError:
            require(False, 'label refusal reply')
    for field, value in (('project_id', 'prj_' + 'b' * 32), ('primary_session_id', 'other'),
                         ('supervisor_generation', 2), ('runtime_digest', 'b' * 64)):
        row = call(scope=dict(f.scope, **{field: value}))
        require(row['reason_code'] == 'control_not_authorized' and not f.pending(), 'unbound label accepted')
    f.allowed = frozenset({'project.status'})
    require(call()['reason_code'] == 'control_not_authorized' and not f.pending(), 'operation not authorized')
    try:
        f.step('register', dict(f.binding, claim_id='different'), hard_deadline_ns=200 * SECOND)
    except Exception as exc:
        require(getattr(exc, 'reason_code', None) == 'monitor_binding_conflict', 'binding conflict code')
    else:
        require(False, 'second binding accepted')
    require(not f.pending(), 'binding conflict changed monitor')
    f.allowed = frozenset({'project.status', 'project.cancel'})
    foreign = dict(orchestration_handle=f.binding['orchestration_handle'], run_handle='hrn_' + 'f' * 48, attempt=1)
    reply = call(target=foreign)
    require(reply['reason_code'] in {'control_binding_conflict', 'control_attempt_not_found'} and not f.pending(),
            'foreign attempt accepted')


def check_std_31(a):
    for mode in ('cancel', 'terminal', 'cleanup'):
        f = a.monitor(capacity=1)
        other = dict(f.binding, run_handle='hrn_' + '2' * 48, run_id='run-2', claim_id='claim-2')
        if mode == 'cancel':
            f.call('project.cancel')
            f.call('project.cancel')
            f.clock.value = 110 * SECOND
        else:
            f.step('observe_' + mode)
        for op in ('forget', 'register'):
            try:
                f.step(op, other if op == 'register' else None, **({'hard_deadline_ns': 200 * SECOND}
                                                                  if op == 'register' else {}))
            except Exception as exc:
                require(getattr(exc, 'reason_code', None) == ('monitor_attempt_live' if op == 'forget'
                        else 'monitor_capacity_exceeded'), 'capacity refusal code')
            else:
                require(False, 'slot freed before end and cleanup')
        f.step('observe_terminal')
        if mode != 'cleanup':
            try:
                f.step('forget')
            except Exception as exc:
                require(getattr(exc, 'reason_code', None) == 'monitor_attempt_live', 'terminal slot refusal')
            else:
                require(False, 'terminal observation freed slot')
        f.step('observe_cleanup')
        f.step('forget')
        f.step('register', other, hard_deadline_ns=200 * SECOND)


def check_std_32(a):
    reject_malformed(a)
    secret = {key: 12 for key in ('cost', 'usd_spent', 'billingStatus', 'api_token', 'transcript')}
    secret['summary'] = 'the bill was 40 and cost $12.50'
    a.seed_privacy(secret)
    session = a.session()
    replies = [a.call(session, method, {'id': 'U-0001'}) for method in ('units.list', 'units.get', 'state.get')]
    require(all('result' in row for row in replies), 'privacy fixture read refused')
    observed = a.privacy_observations(secret)
    replies.append(observed['error'])
    try:
        for reply in replies:
            codecs().decode_core(json.dumps(reply).encode())
        for event in observed['events']:
            codecs().decode_core(json.dumps(event).encode(), event=True)
    except codecs().CodecError:
        require(False, 'privacy wire schema')
    replies.extend(observed['events'])
    forbidden = set(secret) - {'summary'}
    def inspect(value):
        if isinstance(value, dict):
            require(not set(value) & forbidden, 'private key leaked')
            for item in value.values():
                inspect(item)
        elif isinstance(value, list):
            for item in value:
                inspect(item)
        elif isinstance(value, str):
            require('$12.50' not in value and 'bill was 40' not in value, 'money amount leaked')
    for value in replies:
        inspect(value)
    require('[amount removed]' in json.dumps(replies), 'money text not redacted')


def check_std_33(a):
    require(a.legacy_reads(), 'stored legacy result unreadable or new fractional write accepted')


CHECKS = {'STD-%d' % n: globals()['check_std_%d' % n] for n in range(1, 34)}


def run_check(check, adapter, std=None):
    std = std or 'STD-' + check.__name__.rsplit('_', 1)[1]
    try:
        check(adapter)
    except CheckFailed as exc:
        return {'std': std, 'passed': False, 'outcome': 'FAIL', 'reason': str(exc)}
    except Exception as exc:
        return {'std': std, 'passed': False, 'outcome': 'ERROR', 'reason': 'target/check exception: ' + type(exc).__name__}
    return {'std': std, 'passed': True, 'outcome': 'PASS', 'reason': 'conforms'}


def run(adapter, selected=None):
    mapping = scenarios()
    reports = []
    for std, check in CHECKS.items():
        if selected and std not in selected:
            continue
        report = run_check(check, adapter)
        report['scenarios'] = mapping[std]
        reports.append(report)
    # Later checks (including privacy/errors) also produce replies. Decide the envelope
    # and neutrality requirements over the complete transcript before reporting success.
    for std, check in (('STD-16', check_std_16), ('STD-13', validate_core_replies)):
        report = next((row for row in reports if row['std'] == std), None)
        if report and report['passed']:
            report.update(run_check(check, adapter, std))
    return reports


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--adapter', help='importable module:factory implementing the adapter protocol')
    parser.add_argument('--seeded-fault', choices=sorted(FAULTS))
    parser.add_argument('--verify-seeded-faults', action='store_true')
    parser.add_argument('--whole-suite', action='store_true', help='audit each seed against all checks; reject ERROR')
    parser.add_argument('--fault-half', type=int, choices=(1, 2), help='bounded half of the whole-suite fault audit')
    parser.add_argument('--std', action='append', choices=list(CHECKS))
    args = parser.parse_args(argv)
    if (args.whole_suite or args.fault_half) and not args.verify_seeded_faults:
        parser.error('whole-suite/half requires --verify-seeded-faults')
    if args.fault_half and not args.whole_suite:
        parser.error('--fault-half requires --whole-suite')
    if args.adapter and (args.seeded_fault or args.verify_seeded_faults):
        parser.error('seeded faults are mutations of the reference adapter')
    if args.verify_seeded_faults:
        detected = True
        for index, (fault, std) in enumerate(FAULTS.items()):
            if args.fault_half and index % 2 != args.fault_half - 1:
                continue
            with FaultyAdapter(fault) as adapter:
                reports = run(adapter, None if args.whole_suite else [std])
            report = next(row for row in reports if row['std'] == std)
            errors = [row['std'] for row in reports if row['outcome'] == 'ERROR']
            failed = report['outcome'] == 'FAIL' and not errors
            print(('DETECTED' if failed else 'MISSED') + ' SEEDED-FAULT ' + fault + ' -> ' + std +
                  ('; ERROR ' + ', '.join(errors) if errors else ''))
            detected &= failed
        return 0 if detected else 1
    if args.adapter:
        module, factory = args.adapter.rsplit(':', 1)
        adapter = getattr(importlib.import_module(module), factory)()
    else:
        adapter = FaultyAdapter(args.seeded_fault) if args.seeded_fault else CoCoLoAdapter()
    with adapter:
        reports = run(adapter, args.std)
    for report in reports:
        print(report['outcome'] + ' ' + report['std'] + ': ' + report['reason'] +
              (' [' + ', '.join(report['scenarios']) + ']' if report['scenarios'] else ''))
    return 0 if all(row['passed'] for row in reports) else 1


if __name__ == '__main__':
    raise SystemExit(main())
