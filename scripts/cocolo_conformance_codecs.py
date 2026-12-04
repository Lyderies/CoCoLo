"""Suite-owned CoCoLo 0.1 reference wire codecs.

Shapes/vocabularies come only from docs/standard/schemas; cross-field rules are
section 6.6 of COCOLO-STANDARD-0.1.md. No target imports or persistence at import.
"""
from __future__ import annotations

import hashlib
import json
from functools import lru_cache
from pathlib import Path

from cocolo_standard import validate

SCHEMAS = Path(__file__).resolve().parents[1] / 'docs/standard/schemas'
SCOPE_FIELDS = ('project_id', 'primary_session_id', 'supervisor_instance_id',
                'supervisor_generation', 'runtime_digest')


class CodecError(ValueError):
    """Fixed reference-codec rejection; no target content in the message."""


def demand(condition):
    if not condition:
        raise CodecError('invalid wire value')


@lru_cache(maxsize=None)
def published(name, definition=None):
    value = json.loads((SCHEMAS / (name + '.schema.json')).read_text())
    return {'$defs': value['$defs'], '$ref': '#/$defs/' + definition} if definition else value


def checked(value, name, definition=None):
    demand(not validate(value, published(name, definition)))
    return value


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(',', ':'), ensure_ascii=True).encode('ascii')


def _unique(pairs):
    value = {}
    for key, item in pairs:
        demand(key not in value)
        value[key] = item
    return value


def _constant(_):
    raise CodecError('invalid wire value')


def decode(raw, maximum):
    demand(type(raw) is bytes and len(raw) + 1 <= maximum)
    try:
        return json.loads(raw.decode('utf-8'), object_pairs_hook=_unique, parse_constant=_constant)
    except (ValueError, UnicodeError, RecursionError):
        raise CodecError('invalid wire value') from None


def request(scope, operation, target):
    value = dict(scope, protocol_version=1, operation=operation, target=target, request_id='control-identity')
    checked(value, 'host-control', 'request')
    value['request_id'] = 'ctl_' + hashlib.sha256(canonical(value)).hexdigest()
    encode_request(value)
    return value


def encode_request(value):
    checked(value, 'host-control', 'request')
    target = value['target']
    demand((target['run_handle'] is None) == (target['attempt'] is None))
    demand(target['run_handle'] is not None or value['operation'] == 'project.status')
    identity = dict(value, request_id='control-identity')
    demand(value['request_id'] == 'ctl_' + hashlib.sha256(canonical(identity)).hexdigest())
    raw = canonical(value)
    demand(len(raw) + 1 <= published('host-control')['x-max-frame-bytes'])
    return raw


def decode_request(raw):
    value = decode(raw, published('host-control')['x-max-frame-bytes'])
    encode_request(value)
    return value


def _liveness(value):
    # Shape first, then the semantic constraints not expressible in the schema.
    checked(value, 'host-control', 'liveness')
    demand(value['health'] not in {'cleaned', 'unavailable'})
    demand(value['stop_reason'] != 'monitor_unavailable')
    maximum_ms = ((1 << 63) - 1 + 999_999) // 1_000_000
    for field in ('elapsed_ms', 'hard_deadline_remaining_ms', 'silence_age_ms',
                  'startup_remaining_ms', 'silence_remaining_ms'):
        demand(value[field] is None or value[field] <= maximum_ms)
    demand(value['activity_events'] <= (1 << 31) - 1)
    starting = value['silence_age_ms'] is None
    demand((value['startup_remaining_ms'] is not None) == starting)
    demand((value['silence_remaining_ms'] is None) == starting)
    if starting:
        demand(value['last_activity_category'] is None and value['activity_events'] == 0)
    else:
        demand(value['last_activity_category'] in {'startup', 'qualifying_work'})
        demand((value['last_activity_category'] == 'startup') == (value['activity_events'] == 0))
    demand((value['health'] == 'stopping') == (value['stop_reason'] is not None))
    demand((value['health'] == 'terminal') == value['terminal'])
    demand(value['health'] != 'starting' or starting)
    demand(value['health'] not in {'active', 'quiet', 'stale'} or not starting)


def _attempt(value, operation):
    checked(value, 'host-control', 'attempt_result')
    demand(value['stop_requested'] == (value['stop_reason'] is not None))
    live = value['liveness']
    if live is None:
        demand(value['health'] == ('cleaned' if value['cleanup_confirmed'] else 'unavailable'))
        demand(not value['liveness_frozen'])
        demand(value['cleanup_confirmed'] or value['stop_reason'] == 'monitor_unavailable')
    else:
        _liveness(live)
        demand(not value['cleanup_confirmed'] and value['health'] == live['health'])
        demand(value['stop_reason'] == live['stop_reason'])
        demand(value['liveness_frozen'] == (live['stop_reason'] is not None or live['terminal']))
        demand(not live['terminal'] or value['terminal_observed'])
        demand(not value['terminal_observed'] or live['terminal'] or value['stop_requested'])
    expected = ('cleanup_confirmed' if value['cleanup_confirmed'] else 'stop_requested' if value['stop_requested']
                else 'terminal_observed' if value['terminal_observed'] else 'running')
    demand(value['cancellation_state'] == expected)
    demand(operation != 'project.cancel' or expected != 'running')


def decode_response(raw, sent):
    encoded = encode_request(sent)
    value = checked(decode(raw, published('host-control')['x-max-frame-bytes']), 'host-control', 'reply')
    demand(value['request_id'] == sent['request_id'])
    demand(value['request_digest'] == hashlib.sha256(encoded).hexdigest())
    demand(value['scope'] == {key: sent[key] for key in SCOPE_FIELDS})
    demand(value['target'] == sent['target'])
    demand(value['ready'] == (value['reason_code'] is None))
    if not value['ready']:
        demand(value['result'] is None and value['observed_at_ns'] is None)
        return value
    demand(value['observed_at_ns'] is not None and value['observed_at_ns'] <= (1 << 63) - 1)
    if sent['target']['run_handle'] is not None:
        _attempt(value['result'], sent['operation'])
    else:
        result = checked(value['result'], 'host-control', 'orchestration_result')
        counts, total = result['health_counts'], result['tracked_attempts']
        demand(total <= 4096 and sum(counts.values()) == total)
        demand(counts['cleaned'] == result['cleanup_confirmed'])
        demand(all(result[key] <= total for key in ('stop_requested', 'terminal_observed', 'cleanup_confirmed')))
        stops = counts['stopping'] + counts['unavailable']
        demand(stops <= result['stop_requested'] <= stops + counts['cleaned'])
        demand(counts['terminal'] <= result['terminal_observed'] <= counts['terminal'] + stops + counts['cleaned'])
    return value


def decode_recovery(raw):
    value = checked(decode(raw, 1_048_576), 'consumer-lifecycle', 'usage_recovery_view')
    state = value['state']
    demand(value['reason_code'] == (state if state in {'waiting_for_usage', 'usage_exhausted'} else None))
    demand(value['resets'] <= 2)
    return value


def decode_core(raw, event=False):
    value = checked(decode(raw, 1_048_576), 'core-api', 'event' if event else None)
    if 'error' in value:
        spec = published('core-api')
        code = value['error']['data']['code']
        demand(value['error']['code'] == spec['x-rpc-codes'].get(code, spec['x-application-error-code']))
    return value
