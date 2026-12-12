#!/usr/bin/env python3
"""The CoCoLo standard 0.1 schemas (S40, M6 C2): built from the code's own vocabularies, never by hand.

    python3 -B scripts/cocolo_standard.py --check   exit 1 when docs/standard/schemas differs from the code
    python3 -B scripts/cocolo_standard.py --write   rewrite docs/standard/schemas from the code

Every enumerated code in a published schema is read from a constant in the shipped runtime (or, for the
cancellation states, the run-state and usage-recovery transitions, computed by running the shipped runtime's own
code). The result envelope is the shipped `schemas/result.schema.json`, copied, plus the standard's version field.

Drift (round 2, decision 737): `--check` also fails when
- a string-code constant in a public runtime module is neither published nor excluded by name
  (`PUBLISHED_CONSTANTS`, `EXCLUDED_CONSTANTS`; `inventory_drift`);
- a closed object's hand-written field schemas differ from the runtime's own field inventory or from the keys
  the runtime really produces (`build` returns these as drift lines);
- a consumer-lifecycle command is not a shipped primary host command, or a shipped one is not classified.

`validate(instance, schema)` is a small stdlib JSON Schema (2020-12) subset validator for these schemas; it
refuses any keyword it does not implement, so a schema can never pass by using a keyword nobody checks.
Nothing here does I/O at import time.
"""
from __future__ import annotations

import argparse
import dataclasses
import hashlib
import importlib
import json
import random
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ORCHESTRATION = ROOT / 'packages/codex-agents/native-package/.codex/orchestration'
SCHEMA_DIR = ROOT / 'docs/standard/schemas'
SPEC = ROOT / 'docs/standard/COCOLO-STANDARD-0.1.md'
STANDARD_VERSION = '0.1'
VERSION_FIELD = 'x-cocolo-standard-version'
DRAFT = 'https://json-schema.org/draft/2020-12/schema'
SCHEMA_FILES = ('run-states.schema.json', 'result-envelope.schema.json', 'core-api.schema.json',
                'host-control.schema.json', 'consumer-lifecycle.schema.json')
# The exploration that derives the run-state transitions from the shipped monitor (fixed seed: reproducible).
EXPLORE_SEED, EXPLORE_WALKS, EXPLORE_STEPS = 40, 3000, 12
RECOVERY_STEPS = 30
_SECOND = 1_000_000_000


RUNTIME_MODULES = ('contracts', 'control_api', 'control_service', 'core_api', 'liveness_clock', 'orchestration_api',
                   'project_monitor', 'service_protocol', 'service_transport', 'host_commands', 'project_driver',
                   'client_runtime', 'history_contracts')
# The public modules whose string-code constants are inventoried (every one published or excluded by name).
INVENTORIED_MODULES = ('contracts', 'control_api', 'control_service', 'core_api', 'liveness_clock',
                       'orchestration_api', 'project_monitor', 'service_protocol', 'service_transport')


def _runtime(root=None, package='codex_agents'):
    """The shipped runtime's modules. `root`/`package` load another copy (the source-mutation tests)."""
    root = Path(root) if root is not None else ORCHESTRATION
    if str(root) not in sys.path:
        sys.path.insert(0, str(root))
    rt = {name: importlib.import_module(package + '.' + name) for name in RUNTIME_MODULES}
    rt['AttemptBinding'] = rt['history_contracts'].AttemptBinding
    rt['root'] = root
    return rt


def _binding(rt):
    return rt['AttemptBinding']('prj_' + 'a' * 32, 'session-1', 'a' * 64, 'supervisor-1', 1, 'orc_' + 'a' * 48,
                                'hrn_' + '1' * 48, 'run-1', 1, 'claim-1', '1' * 64)


def cancellation_states(rt=None):
    """The cancellation_state codes, computed by the shipped control service for every flag combination."""
    rt = rt or _runtime()
    status_type = rt['project_monitor'].AttemptStatus
    found = set()
    for stopped in (False, True):
        for terminal in (False, True):
            for cleaned in (False, True):
                status = status_type(_binding(rt), None, 'cancel_requested' if stopped else None, terminal, cleaned)
                found.add(rt['control_service']._attempt(status)['cancellation_state'])
    return sorted(found)


class _Clock:
    def __init__(self):
        self.value, self.broken = 0, False

    def __call__(self):
        if self.broken:
            raise RuntimeError('clock unavailable')
        return self.value


def explore_transitions(rt=None, *, seed=EXPLORE_SEED, walks=EXPLORE_WALKS, steps=EXPLORE_STEPS):
    """Run the shipped liveness clock and project monitor through seeded random operation sequences and return
    every observed (from, to) change of `health` and of `cancellation_state` for one attempt."""
    rt = rt or _runtime()
    clock_module, monitor_module = rt['liveness_clock'], rt['project_monitor']
    limits = clock_module.LivenessLimits(18 * _SECOND, 2 * _SECOND, 5 * _SECOND, 10 * _SECOND)
    steps_ns = [n * _SECOND // 2 for n in (1, 2, 3, 5, 6, 11, 19, 70)]
    rng = random.Random(seed)
    health, cancellation = set(), set()
    for _ in range(walks):  # the clock alone, including ordered receipt batches
        clock = _Clock()
        timer = clock_module.LivenessClock(limits, hard_deadline_ns=60 * _SECOND, clock_ns=clock)
        previous, sampled = timer.poll().health, clock.value
        for _ in range(steps):
            operation = rng.choice(['poll', 'startup', 'activity', 'cancel', 'finish', 'advance', 'advance',
                                    'receive_startup', 'receive_activity'])
            if operation == 'advance':
                clock.value += rng.choice(steps_ns)
                continue
            try:
                if operation.startswith('receive_'):
                    at = sampled + int(rng.random() * (clock.value - sampled))
                    current = timer.received(((operation[len('receive_'):], at),)).health
                else:
                    current = getattr(timer, operation)().health
            except clock_module.LivenessClockError:
                break
            sampled = clock.value
            if current != previous:
                health.add((previous, current))
            previous = current
    scope = monitor_module.SupervisorScope('prj_' + 'a' * 32, 'session-1', 'a' * 64, 'supervisor-1', 1)
    for _ in range(walks):  # the monitor: terminal, cleanup and a failing clock
        clock = _Clock()
        monitor = monitor_module.ProjectMonitor(scope, limits, max_tracked_attempts=1, clock_ns=clock)
        binding = _binding(rt)
        view = rt['control_service']._attempt(monitor.register(binding, hard_deadline_ns=60 * _SECOND))
        for _ in range(steps):
            operation = rng.choice(['status', 'startup', 'activity', 'cancel', 'observe_terminal', 'observe_cleanup',
                                    'advance', 'advance', 'break'])
            if operation == 'advance':
                clock.value += rng.choice(steps_ns)
                continue
            if operation == 'break':
                clock.broken = clock.broken or rng.random() < 0.3
                continue
            try:
                current = rt['control_service']._attempt(getattr(monitor, operation)(binding))
            except Exception:
                continue
            if current['health'] != view['health']:
                health.add((view['health'], current['health']))
            if current['cancellation_state'] != view['cancellation_state']:
                cancellation.add((view['cancellation_state'], current['cancellation_state']))
            view = current
    return {'health': _table(health), 'cancellation_state': _table(cancellation)}


def _table(pairs):
    table = {}
    for source, target in sorted(pairs):
        table.setdefault(source, []).append(target)
    return table


def explore_usage_recovery(rt=None, *, seed=EXPLORE_SEED, walks=EXPLORE_WALKS, steps=RECOVERY_STEPS):
    """Run the shipped S38 UsageRecovery through seeded operation sequences; return every observed state change."""
    rt = rt or _runtime()
    recovery_type = rt['project_driver'].UsageRecovery
    rng = random.Random(seed)
    pairs = set()
    replies = ({'ready': True}, {'ready': False, 'reason_code': 'provider_exhausted', 'reset_at_ms': 9000},
               {'ready': False, 'reason_code': 'provider_exhausted'}, {'ready': False, 'reason_code': 'other'})
    for _ in range(walks):
        recovery, now = recovery_type('request-1', {'id': 'task-1'}, owner='owner-1'), 0
        for _ in range(steps):
            operation = rng.choice(['refused', 'exhausted', 'cancel', 'begin', 'not_sent', 'interrupted', 'resent',
                                    'advance'])
            before = recovery.state
            reset = rng.choice([None, now + 1000])
            try:
                if operation == 'advance':
                    now += rng.choice([500, 1000, 5000])
                elif operation == 'refused':
                    recovery.refused(reset_at_ms=reset)
                elif operation == 'exhausted':
                    recovery.exhausted(reset_at_ms=reset, discard=lambda partial: None, partial=None)
                elif operation == 'cancel':
                    recovery.cancel(actor='owner-1')
                elif operation == 'begin':
                    recovery.begin_resend(now_ms=now, actor='cocolo', cleanup_confirmed=rng.random() < 0.8)
                elif operation == 'not_sent':
                    recovery.not_sent()
                elif operation == 'interrupted':
                    recovery.interrupted()
                else:
                    if recovery.state == 'resending':
                        recovery.resent(dict(rng.choice(replies)), now_ms=now)
            except (ValueError, PermissionError):
                continue
            if recovery.state != before:
                pairs.add((before, recovery.state))
    return _table(pairs)


def _usage_recovery_reason_codes(rt):
    """The reason codes the host's usage-recovery view gives, by running RunDriver._usage_view in every state."""
    import types
    codes = set()
    for state in rt['project_driver'].UsageRecovery.STATES:
        recovery = rt['project_driver'].UsageRecovery('request-1', {'id': 'task-1'}, owner='owner-1')
        recovery.state = state
        fake = types.SimpleNamespace(_usage={'h': {'recovery': recovery, 'originals': {'orchestration_handle': 'o'}}})
        code = rt['project_driver'].RunDriver._usage_view(fake, 'h')['reason_code']
        if code is not None:
            codes.add(code)
    return sorted(codes)


def vocabularies(rt=None):
    """Every enumerated code the standard publishes, read from the shipped runtime."""
    rt = rt or _runtime()
    c, ctl, core = rt['contracts'], rt['control_api'], rt['core_api']
    orch, proto, transport = rt['orchestration_api'], rt['service_protocol'], rt['service_transport']
    if set(ctl.STOP_REASONS) != set(rt['liveness_clock'].LIVENESS_STOP_REASONS):
        raise SystemExit('the control and liveness stop reasons differ')
    return {
        'health': sorted(ctl.HEALTH_STATES),
        'stop_reason': sorted(ctl.STOP_REASONS),
        'cancellation_state': cancellation_states(rt),
        'execution_state': sorted(c.EXECUTION_STATES),
        'semantic_verdict': sorted(c.SEMANTIC_VERDICTS),
        'admission_state': sorted(c.ADMISSION_STATES),
        'result_status': sorted(c.RESULT_STATUSES),
        'evidence_type': sorted(c.EVIDENCE_TYPES),
        'evidence_outcome': sorted(c.EVIDENCE_OUTCOMES),
        'orchestration_state': sorted(orch.ORCHESTRATION_STATES),
        'orchestration_terminal_state': sorted(orch.ORCHESTRATION_TERMINAL_STATES),
        'orchestration_operation': sorted(orch.ORCHESTRATION_OPERATIONS),
        'control_operation': sorted(proto.OPERATIONS),
        'control_reason_code': sorted(ctl.CONTROL_REASON_CODES),
        'service_protocol_reason_code': sorted(proto.REASON_CODES),
        'service_refusal': sorted(transport.SERVICE_REFUSALS),
        'core_method': sorted(core.ALL_METHODS),
        'core_walled_method': sorted(core.WALLED),
        'core_scope': list(core.SCOPES),
        'core_feature': list(core.FEATURES),
        'core_event_kind': list(core.EVENT_KINDS),
        'core_notification': list(core.NOTIFICATIONS),
        'core_error_code': list(core.ERROR_CODES),
        'result_validation_reason_code': sorted(c.RESULT_VALIDATION_REASON_CODES),
        'result_diagnostic_only_reason_code': sorted(c.RESULT_DIAGNOSTIC_REASON_CODES - c.RESULT_VALIDATION_REASON_CODES),
        'usage_recovery_state': sorted(rt['project_driver'].UsageRecovery.STATES),
        'usage_recovery_reason_code': _usage_recovery_reason_codes(rt),
        'consumer_command': sorted(rt['host_commands'].PRIMARY_HOST_COMMANDS),
    }


def _header(name, title, description):
    return {'$schema': DRAFT, '$id': 'urn:cocolo:standard:' + STANDARD_VERSION + ':' + name,
            VERSION_FIELD: STANDARD_VERSION, 'title': title, 'description': description}


def _enum(values):
    return {'type': 'string', 'enum': list(values)}


def _nullable(schema):
    return {'anyOf': [schema, {'type': 'null'}]}


def _closed(properties, required=None):
    return {'type': 'object', 'additionalProperties': False,
            'required': sorted(properties) if required is None else sorted(required), 'properties': properties}


def run_states_schema(rt, vocab, transitions):
    groups = ('health', 'stop_reason', 'cancellation_state', 'execution_state', 'semantic_verdict', 'admission_state',
              'result_status', 'evidence_outcome', 'orchestration_state', 'orchestration_terminal_state')
    schema = _header('run-states', 'CoCoLo run states',
                     'Every run-state code (STD-1..STD-6). The x-transitions table is derived by running the shipped '
                     'liveness clock and project monitor (scripts/cocolo_standard.py explore_transitions).')
    schema['$defs'] = {name: _enum(vocab[name]) for name in groups}
    schema['x-transitions'] = transitions
    schema['x-final'] = {name: sorted(set(vocab[name]) - set(table)) for name, table in transitions.items()}
    schema['type'] = 'object'
    schema['additionalProperties'] = False
    schema['properties'] = {name: {'$ref': '#/$defs/' + name} for name in groups}
    return schema


def result_envelope_schema(rt, vocab=None, drift=None):
    vocab = vocab or vocabularies(rt)
    shipped = json.loads((rt['root'] / 'schemas/result.schema.json').read_text())
    schema = _header('result-envelope', 'CoCoLo result envelope',
                     "A helper's result (STD-7..STD-9): a copy of the shipped schemas/result.schema.json.")
    for key, value in shipped.items():
        if key not in ('$schema', '$id', 'title', 'description'):
            schema[key] = value
    schema['x-source'] = 'packages/codex-agents/native-package/.codex/orchestration/schemas/result.schema.json'
    schema['x-result-validation-reason-codes'] = vocab['result_validation_reason_code']
    schema['x-result-diagnostic-only-reason-codes'] = vocab['result_diagnostic_only_reason_code']
    if drift is not None:  # the preflight template is a real result: every field it has is published
        task = {'assignment_id': 'a', 'required_evidence': [{'id': 'c', 'description': 'd'}]}
        try:
            template = rt['contracts'].result_preflight(task)['template']
        except Exception:
            template = None
        if template is not None:
            for name in sorted(set(template) - set(schema['properties'])):
                drift.append('result field %s is not in the result schema' % name)
    return schema


def core_api_schema(rt, vocab, drift=None):
    core = rt['core_api']
    methods = sorted(core.ALL_METHODS - {'initialize'})
    rid = {'type': ['string', 'integer']}
    seq = {'type': 'integer', 'minimum': 0}
    numeric = sorted(set(core.RPC_CODES.values()) | {core.APP_ERROR})
    schema = _header('core-api', 'CoCoLo core API',
                     'JSON-RPC 2.0 over newline-delimited JSON on a local socket (STD-10..STD-16).')
    schema['x-protocol-version'] = core.PROTOCOL_VERSION
    # R/core_api.py _initialize: a client of the same major version is accepted and answered with this version.
    schema['x-protocol-acceptance'] = 'same-major'
    schema['$defs'] = {
        'request': {'type': 'object', 'additionalProperties': False, 'required': ['jsonrpc', 'method'],
                    'properties': {'jsonrpc': {'const': '2.0'}, 'id': rid,
                                   'method': _enum(sorted(core.ALL_METHODS | core.WALLED)),
                                   'params': {'type': 'object'}}},
        'success': _closed({'jsonrpc': {'const': '2.0'}, 'id': _nullable(rid),
                            'result': {'type': 'object', 'required': ['seq_at'], 'properties': {'seq_at': seq}}}),
        'error': _closed({'jsonrpc': {'const': '2.0'}, 'id': _nullable(rid), 'error': _closed({
            'code': {'type': 'integer', 'enum': numeric}, 'message': {'type': 'string'},
            'data': {'type': 'object', 'required': ['code', 'seq_at'],
                     'properties': {'code': _enum(vocab['core_error_code']), 'seq_at': seq}}})}),
        'reply': {'oneOf': [{'$ref': '#/$defs/success'}, {'$ref': '#/$defs/error'}]},
        'initialize_result': _closed({'protocol': {'const': core.PROTOCOL_VERSION},
                                      'features': {'type': 'array', 'items': _enum(vocab['core_feature'])},
                                      'scope': _enum(list(core.SCOPES) + ['none']), 'seq_at': seq}),
        'schema_get_result': _closed({
            'protocol': {'const': core.PROTOCOL_VERSION},
            'methods': {'type': 'object', 'required': methods, 'propertyNames': _enum(methods),
                        'additionalProperties': _closed({'scope': _enum(vocab['core_scope']),
                                                         'confirm': {'type': 'boolean'}})},
            'walled': {'type': 'array', 'items': _enum(vocab['core_walled_method'])},
            'event_kinds': {'type': 'array', 'items': _enum(vocab['core_event_kind'])},
            'notifications': {'type': 'array', 'items': _enum(vocab['core_notification'])},
            'error_codes': {'type': 'array', 'items': _enum(vocab['core_error_code'])},
            'seq_at': seq}),
        'event': _closed({'seq': {'type': 'integer', 'minimum': 1}, 'ts': {'type': 'number'},
                          'kind': _enum(vocab['core_event_kind']), 'data': {'type': 'object'}, 'v': {'const': 1},
                          'unit_id': {'type': 'string'}, 'session': {'type': 'string'}},
                         required=['seq', 'ts', 'kind', 'data', 'v']),
    }
    schema['x-rpc-codes'] = dict(sorted(core.RPC_CODES.items()))
    schema['x-application-error-code'] = core.APP_ERROR
    schema['x-method-scopes'] = {name: next(s for s in core.SCOPES if name in core.SCOPE_METHODS[s]) for name in methods}
    # The full scope/method matrix: scopes are sets, not levels (orchestrator has goal.propose, owner has not).
    schema['x-scope-methods'] = {scope: sorted(core.SCOPE_METHODS[scope]) for scope in core.SCOPES}
    schema['x-needs-confirm'] = sorted(core.NEEDS_CONFIRM)
    schema['x-event-fields'] = {kind: sorted(fields) for kind, fields in core.EVENT_FIELDS.items()}
    schema['$ref'] = '#/$defs/reply'
    if drift is not None:
        _core_drift(drift, schema['$defs'], core)
    return schema


def _core_drift(drift, defs, core):
    """The core's closed result objects: published fields equal the keys the shipped code really returns.

    Each is produced by running the real method on an inert stand-in (no socket, file or token read):
    CoreService._initialize, the schema.get handler from CoreService._build_handlers (the dispatcher adds
    seq_at to every success result) and CoreService._public_event (the wire form of every event).
    """
    import types
    observed = {}
    service = core.CoreService
    try:
        session = types.SimpleNamespace(scope=None, initialized=False)
        observed['initialize_result'] = set(service._initialize(types.SimpleNamespace(_seq=0), session,
                                                                {'protocol': core.PROTOCOL_VERSION}))
    except Exception as error:  # a runtime whose initialize cannot be run here is drift too
        drift.append('initialize result could not be built: %s' % type(error).__name__)
    try:
        handler = service._build_handlers(types.SimpleNamespace())['schema.get']
        reply = handler(types.SimpleNamespace(), {}, None)
        observed['schema_get_result'] = set(reply) | {'seq_at'}
        entries = {frozenset(entry) for entry in reply['methods'].values()}
        published = set(defs['schema_get_result']['properties']['methods']['additionalProperties']['properties'])
        for entry in sorted(entries, key=sorted):
            for field in sorted(set(entry) ^ published):
                drift.append('schema_get_result.methods.%s differs between the schema and the real keys' % field)
    except Exception as error:
        drift.append('schema.get result could not be built: %s' % type(error).__name__)
    try:
        event = {'seq': 1, 'ts': 0.0, 'kind': sorted(core.EVENT_FIELDS)[0], 'data': {}, 'v': 1,
                 'unit_id': 'unit', 'session': 'session'}
        observed['event'] = set(service._public_event(service, event))
    except Exception as error:
        drift.append('event could not be built: %s' % type(error).__name__)
    for name, have in sorted(observed.items()):
        for field in sorted(have ^ set(defs[name]['properties'])):
            drift.append('%s.%s differs between the schema and the real keys' % (name, field))


def host_control_schema(rt, vocab, drift=None):
    proto, ctl, orch = rt['service_protocol'], rt['control_api'], rt['orchestration_api']
    integer = {'type': 'integer', 'minimum': 0}
    opaque = {'type': 'string', 'pattern': '^' + proto._OPAQUE_ID.pattern + '$'}
    digest = {'type': 'string', 'pattern': '^' + proto._DIGEST.pattern + '$'}
    generation = {'type': 'integer', 'minimum': 1, 'maximum': proto.MAX_GENERATION}
    scope = {'project_id': {'type': 'string', 'pattern': '^' + proto._PROJECT.pattern + '$'},
             'primary_session_id': opaque, 'supervisor_instance_id': opaque,
             'supervisor_generation': generation, 'runtime_digest': digest}
    target = _closed({'orchestration_handle': {'type': 'string', 'pattern': '^' + proto._ORCHESTRATION.pattern + '$'},
                      'run_handle': _nullable({'type': 'string', 'pattern': '^' + proto._RUN.pattern + '$'}),
                      'attempt': _nullable({'type': 'integer', 'minimum': 1, 'maximum': proto.MAX_ATTEMPT})})
    stop = _nullable(_enum(vocab['stop_reason']))
    schema = _header('host-control', 'CoCoLo project host control wire',
                     "CoCoLo's own project host: project.status and project.cancel between CoCoLo's client and its "
                     "host (STD-17..STD-22). Served by CoCoLo only; a consumer reaches it through learning-run-status "
                     "and learning-cancel-run (consumer-lifecycle.schema.json).")
    schema['x-protocol-version'] = proto.PROTOCOL_VERSION
    schema['x-protocol-acceptance'] = 'exact'
    schema['x-max-frame-bytes'] = ctl.MAX_CONTROL_FRAME_BYTES
    schema['x-max-request-bytes'] = proto.MAX_CONTROL_REQUEST_BYTES
    schema['$defs'] = {
        'scope': _closed(scope),
        'target': target,
        'request': _closed({'protocol_version': {'const': proto.PROTOCOL_VERSION},
                            'operation': _enum(vocab['control_operation']), 'request_id': opaque,
                            **scope, 'target': {'$ref': '#/$defs/target'}}),
        'liveness': _closed({'health': _enum(vocab['health']), 'elapsed_ms': integer,
                             'silence_age_ms': _nullable(integer), 'startup_remaining_ms': _nullable(integer),
                             'silence_remaining_ms': _nullable(integer), 'hard_deadline_remaining_ms': integer,
                             'activity_events': integer,
                             'last_activity_category': _nullable(_enum(['qualifying_work', 'startup'])),
                             'stop_reason': stop, 'terminal': {'type': 'boolean'}}),
        'attempt_result': _closed({'kind': {'const': 'attempt'}, 'health': _enum(vocab['health']),
                                   'liveness': _nullable({'$ref': '#/$defs/liveness'}),
                                   'liveness_frozen': {'type': 'boolean'}, 'stop_requested': {'type': 'boolean'},
                                   'stop_reason': stop, 'terminal_observed': {'type': 'boolean'},
                                   'cleanup_confirmed': {'type': 'boolean'},
                                   'cancellation_state': _enum(vocab['cancellation_state']),
                                   'durable': {'const': False}}),
        'orchestration_result': _closed({'kind': {'const': 'orchestration'}, 'tracked_attempts': integer,
                                         'health_counts': _closed({name: integer for name in vocab['health']}),
                                         'stop_requested': integer, 'terminal_observed': integer,
                                         'cleanup_confirmed': integer, 'durable': {'const': False}}),
        'reply': _closed({'protocol_version': {'const': proto.PROTOCOL_VERSION},
                          'request_id': _nullable(opaque), 'request_digest': _nullable(digest),
                          'scope': _nullable({'$ref': '#/$defs/scope'}), 'target': _nullable({'$ref': '#/$defs/target'}),
                          'ready': {'type': 'boolean'}, 'observed_at_ns': _nullable(integer),
                          'result': {'anyOf': [{'$ref': '#/$defs/attempt_result'},
                                               {'$ref': '#/$defs/orchestration_result'}, {'type': 'null'}]},
                          'reason_code': _nullable(_enum(vocab['control_reason_code']))}),
        'refusal': _closed({'refused': _enum(vocab['service_refusal'])}),
    }
    if drift is not None:
        _field_drift(drift, schema['$defs'], rt)
    schema['x-service-protocol-reason-codes'] = vocab['service_protocol_reason_code']
    schema['x-orchestration'] = {'protocol_version': orch.ORCHESTRATION_PROTOCOL_VERSION,
                                 'operations': vocab['orchestration_operation'],
                                 'states': vocab['orchestration_state'],
                                 'terminal_states': vocab['orchestration_terminal_state']}
    schema['oneOf'] = [{'$ref': '#/$defs/request'}, {'$ref': '#/$defs/reply'}, {'$ref': '#/$defs/refusal'}]
    return schema


def _field_drift(drift, defs, rt):
    """Each closed host object's published fields equal the runtime's field inventory and its real keys."""
    ctl, proto = rt['control_api'], rt['service_protocol']
    expected = {'request': set(proto._FIELDS), 'target': set(proto._TARGET_FIELDS), 'scope': set(ctl._SCOPE_FIELDS),
                'reply': set(ctl._RESPONSE_FIELDS), 'liveness': set(ctl._LIVENESS_FIELDS),
                'attempt_result': set(ctl._ATTEMPT_FIELDS), 'orchestration_result': set(ctl._SUMMARY_FIELDS)}
    observed = {'liveness': {f.name for f in dataclasses.fields(rt['liveness_clock'].LivenessSnapshot)}}
    try:
        status = rt['project_monitor'].AttemptStatus(_binding(rt), None, None, False, False)
        observed['attempt_result'] = set(rt['control_service']._attempt(status))
    except Exception as error:  # a runtime that cannot build an attempt view is drift too
        drift.append('attempt view could not be built: %s' % type(error).__name__)
    for name, fields in sorted(expected.items()):
        for source, have in (('field inventory', fields), ('real keys', observed.get(name, fields))):
            published = set(defs[name]['properties'])
            for field in sorted(have ^ published):
                drift.append('%s.%s differs between the schema and the %s' % (name, field, source))


# The consumer lifecycle (section 6): what a project such as local-routing runs, as a client of CoCoLo, with the
# shipped CLI. Each command must be a shipped primary host command (host_commands.PRIMARY_HOST_COMMANDS).
CONSUMER_STEPS = (
    ('check', ('validate', 'learning-status'), (), 'readiness: package_ready, project_ready, collector'),
    ('open_orchestration', ('learning-open-orchestration',), (), 'an orc_ handle'),
    ('route', ('learning-route',), ('task',), 'the route (provider, model, effort, dispatch)'),
    ('assign', ('validate-assignment', 'result-preflight'), ('task', 'assignment', 'parent_grant'),
     'the validated assignment; the literal result template and consistency rules'),
    ('open', ('provider-observe', 'learning-open-host-run'), ('task', 'assignment', 'parent_grant'),
     'an hrn_ run handle, or a refusal (usage: waiting_for_usage)'),
    ('dispatch', ('dispatch',), ('task', 'assignment', 'parent_grant'), 'the fenced result and bridge_report'),
    ('status_cancel', ('learning-run-status', 'learning-cancel-run'), (), 'run_control_reply'),
    ('record', ('validate-result', 'learning-record-host-result', 'learning-classify-host-run-abandoned'),
     ('result',), 'host_outcome_digest'),
    ('verify_qa', ('learning-run-operational-checks', 'learning-record-operational-qa', 'learning-review'),
     ('operational_checks', 'result'), 'operational QA: accepted or not, with its receipt'),
    ('checkpoint_close', ('learning-checkpoint-orchestration', 'learning-pause-orchestration',
                          'learning-resume-orchestration', 'learning-close-orchestration',
                          'learning-orchestration-status', 'learning-orchestration-report'), (),
     'orchestration state and its report'),
)
# Shipped primary host commands that are not part of the 0.1 consumer lifecycle, each with its reason.
CONSUMER_NOT_IN_01 = {
    'inventory': 'package inventory listing; not a lifecycle step',
    'route': 'the static router without learning state; local-routing uses learning-route',
    'dispatch-preflight': 'a dry check of dispatch inputs; not a lifecycle step',
    'learning-bind-host-agent': 'native (non-bridged) children only; every child of a Codex primary is bridged',
    'learning-observe-host-run': 'native (non-bridged) children only; every child of a Codex primary is bridged',
    'learning-restart-service': 'recovery of a frozen project service (UNFREEZE); not a lifecycle step',
}
CONSUMER_INPUT_SCHEMAS = {'task': 'schemas/task.schema.json', 'assignment': 'schemas/assignment.schema.json',
                          'parent_grant': 'schemas/parent-grant.schema.json', 'result': 'schemas/result.schema.json',
                          'operational_checks': 'schemas/operational-checks.schema.json'}


def consumer_lifecycle_schema(rt, vocab, drift=None):
    ctl = rt['control_api']
    host = host_control_schema(rt, vocab)
    commands = set(rt['host_commands'].PRIMARY_HOST_COMMANDS)
    listed = [command for _, step, _, _ in CONSUMER_STEPS for command in step]
    if drift is not None:
        for command in sorted(set(listed) - commands):
            drift.append('consumer command %s is not a shipped primary host command' % command)
        for command in sorted(commands - set(listed) - set(CONSUMER_NOT_IN_01)):
            drift.append('shipped primary host command %s is not classified for the consumer lifecycle' % command)
        for command in sorted(set(CONSUMER_NOT_IN_01) - commands):
            drift.append('excluded consumer command %s is not shipped' % command)
    integer = {'type': 'integer', 'minimum': 0}
    run = {'type': 'string', 'pattern': '^hrn_[0-9a-f]{48}$'}
    attempt = host['$defs']['attempt_result']['properties']
    summary = host['$defs']['orchestration_result']['properties']
    live = {'ready': {'const': True}, 'observed_at_ns': integer}
    recovery = {'ready': {'type': 'boolean'}, 'state': {'$ref': '#/$defs/usage_recovery_state'},
                'reason_code': _nullable(_enum(vocab['usage_recovery_reason_code'])), 'run_handle': run,
                'reset_at_ms': _nullable(integer), 'message': {'type': 'string'}, 'resets': integer,
                'orchestration_handle': {'type': 'string', 'minLength': 1}, 'replacement_run_handle': _nullable(run)}
    if drift is not None:  # the recovery view's keys, from running RunDriver._usage_view
        import types
        recovery_object = rt['project_driver'].UsageRecovery('request-1', {'id': 'task-1'}, owner='owner-1')
        fake = types.SimpleNamespace(_usage={'h': {'recovery': recovery_object, 'originals': {'orchestration_handle': 'o'}}})
        keys = set(rt['project_driver'].RunDriver._usage_view(fake, 'h')) | {'ready'}
        for field in sorted(keys ^ set(recovery)):
            drift.append('usage_recovery_view.%s differs between the schema and the real keys' % field)
    lost = sorted(set(rt['client_runtime'].LOST_CAPACITY.values()))
    defs = {
        'usage_recovery_state': _enum(vocab['usage_recovery_state']),
        'liveness': host['$defs']['liveness'],
        'live_attempt': _closed({**live, **attempt}),
        'live_orchestration': _closed({**live, **summary}),
        'usage_recovery_view': _closed(recovery),
        'refused': _closed({'ready': {'const': False}, 'reason_code': {'type': 'string', 'pattern': '^[a-z][a-z0-9_]*$'},
                            'error': {'type': 'string'}, 'terminal_state': {'const': 'abandoned'},
                            'outcome': {'const': 'unknown'}, 'capacity_state': _enum(lost)},
                           required=['ready', 'reason_code', 'error']),
        'run_control_reply': {'oneOf': [{'$ref': '#/$defs/live_attempt'}, {'$ref': '#/$defs/live_orchestration'},
                                        {'$ref': '#/$defs/usage_recovery_view'}, {'$ref': '#/$defs/refused'}]},
    }
    schema = _header('consumer-lifecycle', 'CoCoLo consumer lifecycle',
                     'The shipped lifecycle a project such as local-routing runs as a client of CoCoLo (STD-25..'
                     'STD-29): its inputs are the existing shipped schemas (x-input-schemas, by digest); the '
                     'learning-run-status / learning-cancel-run reply is run_control_reply. Future application and '
                     'executor interfaces are not part of 0.1.')
    schema['$defs'] = defs
    schema['x-steps'] = [{'step': name, 'commands': list(step), 'inputs': list(inputs), 'output': output}
                         for name, step, inputs, output in CONSUMER_STEPS]
    schema['x-not-in-0.1-commands'] = sorted(CONSUMER_NOT_IN_01)
    schema['x-input-schemas'] = {
        name: {'path': path, 'sha256': hashlib.sha256((rt['root'] / path).read_bytes()).hexdigest()}
        for name, path in sorted(CONSUMER_INPUT_SCHEMAS.items())}
    transitions = {'usage_recovery_state': explore_usage_recovery(rt)}
    schema['x-transitions'] = transitions
    schema['x-final'] = {'usage_recovery_state': sorted(set(vocab['usage_recovery_state'])
                                                         - set(transitions['usage_recovery_state']))}
    schema['x-control-reason-codes'] = sorted(ctl.CONTROL_REASON_CODES)
    schema['$ref'] = '#/$defs/run_control_reply'
    return schema


# -- inventory: every string-code constant of a public module is published or excluded by name --

PUBLISHED_CONSTANTS = {
    'contracts': {'RESULT_STATUSES', 'EXECUTION_STATES', 'SEMANTIC_VERDICTS', 'ADMISSION_STATES', 'EVIDENCE_TYPES',
                  'EVIDENCE_OUTCOMES', 'RESULT_VALIDATION_REASON_CODES', 'RESULT_DIAGNOSTIC_REASON_CODES'},
    'control_api': {'HEALTH_STATES', 'STOP_REASONS', 'CONTROL_REASON_CODES', '_SCOPE_FIELDS', '_RESPONSE_FIELDS',
                    '_LIVENESS_FIELDS', '_ATTEMPT_FIELDS', '_SUMMARY_FIELDS'},
    'core_api': {'FEATURES', 'SCOPES', 'ALL_METHODS', 'WALLED', 'EVENT_KINDS', 'NOTIFICATIONS', 'ERROR_CODES',
                 'NEEDS_CONFIRM', 'READ_METHODS', 'GOAL_COMMANDS', 'PROPOSE_METHODS', 'PUSH_METHODS', 'CONFIRM_ONLY',
                 'REPLY_METHODS', 'OWNER_ONLY'},
    'liveness_clock': {'LIVENESS_STOP_REASONS'},
    'orchestration_api': {'ORCHESTRATION_OPERATIONS', 'ORCHESTRATION_STATES', 'ORCHESTRATION_TERMINAL_STATES',
                          'SERVICE_REFUSALS'},
    'service_protocol': {'OPERATIONS', 'REASON_CODES', '_FIELDS', '_TARGET_FIELDS'},
    'service_transport': {'SERVICE_REFUSALS'},
    'control_service': {'HEALTH_STATES', 'OPERATIONS'},
}
EXCLUDED_CONSTANTS = {
    'contracts': {'TASK_FAMILIES': 'task input: checked by the shipped task schema and validate_task (STD-26)',
                  'COMPLEXITIES': 'task input (STD-26)', 'RISKS': 'task input (STD-26)',
                  'OPERATIONS': 'task input (STD-26)', 'AMBIGUITIES': 'task input (STD-26)',
                  'CONTEXT_BREADTHS': 'task input (STD-26)', 'ACCEPTANCE_STRENGTHS': 'task input (STD-26)',
                  'BOUND_FIELDS': 'assignment bounds (STD-26)',
                  'EVIDENCE_OUTCOME_SEVERITY': 'an ordering of the published evidence_outcome codes',
                  'FAILURE_REASONS': 'learning-record failure classification; not in 0.1'},
    'core_api': {'FORWARD_SCOPES': 'internal forwarding', 'AUDITED': 'internal audit rows',
                 'NEUTRAL_UNIT_KEYS': 'read-reply record keys; read shapes are not in 0.1',
                 'NEUTRAL_STATE_KEYS': 'read-reply record keys; not in 0.1',
                 'NEUTRAL_USAGE_KEYS': 'read-reply record keys; not in 0.1',
                 'NEUTRAL_DECISION_KEYS': 'read-reply record keys; not in 0.1',
                 'MONEY_WORDS': 'the money filter (STD-32), not a vocabulary',
                 'UNKNOWN_STATE_KEYS': 'internal', 'EVENT_TEXT_FIELDS': 'the event text filter (STD-14, STD-32)',
                 'CHANGE_KINDS': 'file kinds in the changes record; read shapes are not in 0.1',
                 'HEALTH_STORES': 'internal', 'PUSH_KINDS': 'context.push parameters; not in 0.1'},
    'liveness_clock': {'CLOCK_REASON_CODES': 'internal; mapped to monitor_unavailable'},
    'orchestration_api': {'HISTORY_REASON_CODES': 'orchestration message shapes are not in 0.1',
                          'SCOPE_FIELDS': 'orchestration message shapes are not in 0.1'},
    'project_monitor': {'MONITOR_REASON_CODES': 'internal; mapped to control_reason_code',
                        '_BINDING_FIELDS': 'internal', '_SCOPE_FIELDS': 'internal', '_LIMIT_FIELDS': 'internal',
                        '_SNAPSHOT_FIELDS': 'internal; the published liveness fields are control_api._LIVENESS_FIELDS'},
    'service_transport': {'REASON_CODES': 'transport-internal; a refusal line carries only SERVICE_REFUSALS'},
}


def _string_constants(module):
    return sorted(name for name, value in vars(module).items()
                  if name.lstrip('_').isupper() and type(value) in (set, frozenset, tuple, list) and value
                  and all(type(item) is str for item in value))


def inventory_drift(rt):
    drift = []
    for name in INVENTORIED_MODULES:
        found = set(_string_constants(rt[name]))
        classified = PUBLISHED_CONSTANTS.get(name, set()) | set(EXCLUDED_CONSTANTS.get(name, {}))
        for constant in sorted(found - classified):
            drift.append('drift: %s.%s is neither published nor excluded' % (name, constant))
        for constant in sorted(classified - found):
            drift.append('drift: %s.%s is classified but not in the code' % (name, constant))
    return drift


def build(rt=None):
    """(schemas, drift lines) built from the runtime."""
    rt = rt or _runtime()
    vocab = vocabularies(rt)
    transitions = explore_transitions(rt)
    drift = []
    schemas = {'run-states.schema.json': run_states_schema(rt, vocab, transitions),
               'result-envelope.schema.json': result_envelope_schema(rt, vocab, drift),
               'core-api.schema.json': core_api_schema(rt, vocab, drift),
               'host-control.schema.json': host_control_schema(rt, vocab, drift),
               'consumer-lifecycle.schema.json': consumer_lifecycle_schema(rt, vocab, drift)}
    return schemas, ['drift: ' + line for line in drift]


def build_schemas(rt=None):
    return build(rt)[0]


def render(schema):
    return json.dumps(schema, indent=1, sort_keys=True, ensure_ascii=True) + '\n'


# -- validation: a closed subset of JSON Schema 2020-12 --

_ANNOTATIONS = {'$schema', '$id', 'title', 'description', '$comment', '$defs', 'default', 'examples'}
_TYPES = {'object': dict, 'array': list, 'string': str, 'boolean': bool, 'null': type(None)}


def _is_type(value, name):
    if name == 'integer':
        return type(value) is int
    if name == 'number':
        return type(value) in (int, float)
    return type(value) is _TYPES[name]


def validate(instance, schema, root=None, path='$'):
    """Return a list of error strings (empty when the instance is valid)."""
    root = schema if root is None else root
    if schema is True:
        return []
    if schema is False:
        return [path + ': no value is allowed here']
    errors = []
    for key in schema:
        if key in _ANNOTATIONS or key.startswith('x-'):
            continue
        if key not in _KEYWORDS:
            raise ValueError('unsupported schema keyword: ' + key)
    if '$ref' in schema:
        ref = schema['$ref']
        if not ref.startswith('#/$defs/'):
            raise ValueError('unsupported reference: ' + ref)
        errors += validate(instance, root['$defs'][ref[len('#/$defs/'):]], root, path)
    if 'type' in schema:
        names = schema['type'] if isinstance(schema['type'], list) else [schema['type']]
        if not any(_is_type(instance, name) for name in names):
            return errors + [path + ': wrong type']
    if 'const' in schema and not _same(instance, schema['const']):
        errors.append(path + ': not the required value')
    if 'enum' in schema and not any(_same(instance, item) for item in schema['enum']):
        errors.append(path + ': not a published code')
    if isinstance(instance, str):
        if len(instance) < schema.get('minLength', 0) or len(instance) > schema.get('maxLength', len(instance)):
            errors.append(path + ': wrong length')
        if 'pattern' in schema and re.search(schema['pattern'], instance) is None:
            errors.append(path + ': does not match its pattern')
    if type(instance) in (int, float):
        if 'minimum' in schema and instance < schema['minimum']:
            errors.append(path + ': below its minimum')
        if 'maximum' in schema and instance > schema['maximum']:
            errors.append(path + ': above its maximum')
    if isinstance(instance, list) and 'items' in schema:
        for index, item in enumerate(instance):
            errors += validate(item, schema['items'], root, '%s[%d]' % (path, index))
    if isinstance(instance, dict):
        for name in schema.get('required', []):
            if name not in instance:
                errors.append(path + ': missing ' + name)
        properties = schema.get('properties', {})
        for name, value in instance.items():
            if 'propertyNames' in schema:
                errors += validate(name, schema['propertyNames'], root, path + '.' + name + '(name)')
            if name in properties:
                errors += validate(value, properties[name], root, path + '.' + name)
            elif 'additionalProperties' in schema:
                errors += validate(value, schema['additionalProperties'], root, path + '.' + name)
    for key in ('anyOf', 'oneOf'):
        if key in schema:
            passing = sum(not validate(instance, option, root, path) for option in schema[key])
            if passing == 0 or (key == 'oneOf' and passing > 1):
                errors.append(path + ': matches %d of its %s options' % (passing, key))
    return errors


_KEYWORDS = {'$ref', 'type', 'const', 'enum', 'minLength', 'maxLength', 'pattern', 'minimum', 'maximum', 'items',
             'required', 'properties', 'additionalProperties', 'propertyNames', 'anyOf', 'oneOf'}


def _same(left, right):
    return type(left) is type(right) and left == right


def check(write=False, runtime=None):
    """Stale schema file names, then drift lines; empty when the schemas equal what the code builds.

    `runtime` is (root, package) of another runtime copy (the source-mutation tests)."""
    rt = _runtime(*runtime) if runtime else _runtime()
    built, drift = build(rt)
    drift += inventory_drift(rt)
    stale = []
    if write:
        SCHEMA_DIR.mkdir(parents=True, exist_ok=True)
    for name in SCHEMA_FILES:
        text = render(built[name])
        target = SCHEMA_DIR / name
        if write:
            target.write_text(text)
        elif not target.is_file() or target.read_text() != text:
            stale.append(name)
    return stale + drift


def main(argv=None):
    parser = argparse.ArgumentParser(description='Build or check the CoCoLo standard 0.1 schemas from the code.')
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument('--check', action='store_true', help='exit 1 when a published schema differs from the code')
    mode.add_argument('--write', action='store_true', help='rewrite the published schemas from the code')
    args = parser.parse_args(argv)
    stale = check(write=args.write)
    for name in stale:
        print(name if name.startswith('drift:') else 'stale: docs/standard/schemas/' + name)
    return 1 if stale else 0


if __name__ == '__main__':
    raise SystemExit(main())
