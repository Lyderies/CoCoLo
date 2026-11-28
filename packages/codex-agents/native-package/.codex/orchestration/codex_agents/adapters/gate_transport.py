"""S17c gate interface; attaching authority never enables a write mode."""
class GateAdapter:
    def bind_gate(self, server):
        from ..gate_server import GateServer
        if type(server) is not GateServer or server.provider != self.provider_id or server.closed:
            raise ValueError('gate adapter binding differs')
        if getattr(self, '_bound_gate', None) is not None:
            raise ValueError('gate already bound')
        self._bound_gate = server

    def verify_gate_authority(self, route, effect, decision, *, now_ms):
        server = getattr(self, '_bound_gate', None)
        return (server is not None and isinstance(route, dict)
                and route.get('provider') == self.provider_id and route.get('mode') == 'contained-write'
                and route.get('run_id') == server.run_id and route.get('attempt_id') == server.attempt_id
                and server.verify(effect, decision, now_ms=now_ms))

    def gate(self, effect, decision, *, now_ms):
        server = getattr(self, '_bound_gate', None)
        allowed = server is not None and server.consume(effect, decision, now_ms=now_ms)
        return {'decision': 'allow' if allowed else 'deny'}
