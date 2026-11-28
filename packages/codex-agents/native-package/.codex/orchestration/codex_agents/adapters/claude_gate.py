"""Claude synchronous PreToolUse transport. Errors produce a blocking answer."""
from .. import gate_policy as gp
from ..gate_server import canonical, identifier


def answer(allow):
    return {'hookSpecificOutput': {'hookEventName': 'PreToolUse',
            'permissionDecision': 'allow' if allow else 'deny',
            'permissionDecisionReason': 'CoCoLo gate allowed this request.' if allow else 'CoCoLo gate refused or is unavailable.'}}


class ClaudeGateTransport:
    def __init__(self, server):
        if server.provider != 'claude':
            raise ValueError('Claude gate binding required')
        self.server = server

    def handle(self, payload, *, timeout=600):
        try:
            canonical(payload)
            fields = {'hook_event_name', 'session_id', 'tool_use_id', 'tool_name', 'tool_input', 'cwd'}
            optional = {'transcript_path', 'permission_mode'}
            if (not isinstance(payload, dict) or not fields <= payload.keys() or payload.keys() - fields - optional
                    or payload['hook_event_name'] != 'PreToolUse' or not identifier(payload['session_id'])
                    or not identifier(payload['tool_use_id'])
                    or ('transcript_path' in payload and not isinstance(payload['transcript_path'], str))
                    or payload.get('permission_mode', 'dontAsk') not in {'default', 'dontAsk', 'plan'}):
                raise ValueError('invalid Claude pre-effect hook')
            request = {key: payload[key] for key in ('tool_name', 'tool_input', 'cwd')}
            ticket = self.server.authorize(payload['tool_use_id'], request, timeout=timeout)
            if not isinstance(ticket, dict):
                raise ValueError('missing gate reply')
            if ticket.get('outcome') == 'read':
                rule = gp.decide_for_adapter(self.server.policy, request, provider='claude')
                return answer(not self.server.closed and rule.outcome == 'allow' and not rule.record)
            effect = self.server.effect(payload['tool_use_id'], request)
            return answer(self.server.consume(effect, ticket, now_ms=self.server.now_ms()))
        except Exception:
            self.server.close()
            return answer(False)
