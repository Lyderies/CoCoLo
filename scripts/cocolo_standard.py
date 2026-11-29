#!/usr/bin/env python3
"""The CoCoLo standard 0.1 schemas (S40, M6 C2): built from the code's own vocabularies, never by hand.

    python3 -B scripts/cocolo_standard.py --check   exit 1 when docs/standard/schemas differs from the code
    python3 -B scripts/cocolo_standard.py --write   rewrite docs/standard/schemas from the code

Every enumerated code in a published schema is read from a constant in the shipped runtime (or, for the
cancellation states and the run-state transitions, computed by running the shipped runtime's own code). The
result envelope is the shipped `schemas/result.schema.json`, copied, plus the standard's version field.

`validate(instance, schema)` is a small stdlib JSON Schema (2020-12) subset validator for these schemas; it
refuses any keyword it does not implement, so a schema can never pass by using a keyword nobody checks.
Nothing here does I/O at import time.
"""
from __future__ import annotations

import argparse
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
                'host-control.schema.json')
# The exploration that derives the run-state transitions from the shipped monitor (fixed seed: reproducible).
EXPLORE_SEED, EXPLORE_WALKS, EXPLORE_STEPS = 40, 3000, 12
_SECOND = 1_000_000_000


def _runtime():
    if str(ORCHESTRATION) not in sys.path:
        sys.path.insert(0, str(ORCHESTRATION))
    from codex_agents import (contracts, control_api, control_service, core_api, liveness_clock, orchestration_api,
                              project_monitor, service_protocol, service_transport)
    from codex_agents.history_contracts import AttemptBinding
    return dict(contracts=contracts, control_api=control_api, control_service=control_service, core_api=core_api,
                liveness_clock=liveness_clock, orchestration_api=orchestration_api, project_monitor=project_monitor,
                service_protocol=service_protocol, service_transport=service_transport, AttemptBinding=AttemptBinding)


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


def result_envelope_schema(rt):
    shipped = json.loads((ORCHESTRATION / 'schemas/result.schema.json').read_text())
    schema = _header('result-envelope', 'CoCoLo result envelope',
                     "A helper's result (STD-7..STD-9): a copy of the shipped schemas/result.schema.json.")
    for key, value in shipped.items():
        if key not in ('$schema', '$id', 'title', 'description'):
            schema[key] = value
    schema['x-source'] = 'packages/codex-agents/native-package/.codex/orchestration/schemas/result.schema.json'
    return schema


def core_api_schema(rt, vocab):
    core = rt['core_api']
    methods = sorted(core.ALL_METHODS - {'initialize'})
    rid = {'type': ['string', 'integer']}
    seq = {'type': 'integer', 'minimum': 0}
    numeric = sorted(set(core.RPC_CODES.values()) | {core.APP_ERROR})
    schema = _header('core-api', 'CoCoLo core API',
                     'JSON-RPC 2.0 over newline-delimited JSON on a local socket (STD-10..STD-16).')
    schema['x-protocol-version'] = core.PROTOCOL_VERSION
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
    schema['x-needs-confirm'] = sorted(core.NEEDS_CONFIRM)
    schema['x-event-fields'] = {kind: sorted(fields) for kind, fields in core.EVENT_FIELDS.items()}
    schema['$ref'] = '#/$defs/reply'
    return schema


def host_control_schema(rt, vocab):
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
    schema = _header('host-control', 'CoCoLo project host control contract',
                     "The project host's control operations project.status and project.cancel (STD-17..STD-22).")
    schema['x-protocol-version'] = proto.PROTOCOL_VERSION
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
    schema['x-service-protocol-reason-codes'] = vocab['service_protocol_reason_code']
    schema['x-orchestration'] = {'protocol_version': orch.ORCHESTRATION_PROTOCOL_VERSION,
                                 'operations': vocab['orchestration_operation'],
                                 'states': vocab['orchestration_state'],
                                 'terminal_states': vocab['orchestration_terminal_state']}
    schema['oneOf'] = [{'$ref': '#/$defs/request'}, {'$ref': '#/$defs/reply'}, {'$ref': '#/$defs/refusal'}]
    return schema


def build_schemas():
    rt = _runtime()
    vocab = vocabularies(rt)
    transitions = explore_transitions(rt)
    return {'run-states.schema.json': run_states_schema(rt, vocab, transitions),
            'result-envelope.schema.json': result_envelope_schema(rt),
            'core-api.schema.json': core_api_schema(rt, vocab),
            'host-control.schema.json': host_control_schema(rt, vocab)}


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


def check(write=False):
    built = build_schemas()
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
    return stale


def main(argv=None):
    parser = argparse.ArgumentParser(description='Build or check the CoCoLo standard 0.1 schemas from the code.')
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument('--check', action='store_true', help='exit 1 when a published schema differs from the code')
    mode.add_argument('--write', action='store_true', help='rewrite the published schemas from the code')
    args = parser.parse_args(argv)
    stale = check(write=args.write)
    for name in stale:
        print('stale: docs/standard/schemas/' + name)
    return 1 if stale else 0


if __name__ == '__main__':
    raise SystemExit(main())
