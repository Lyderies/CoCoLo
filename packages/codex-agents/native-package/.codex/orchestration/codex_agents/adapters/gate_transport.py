"""S17c gate interface; attaching authority never enables a write mode."""
class GateAdapter:
    write_transport_enabled = False

    def gate_ready(self, *, run_id=None, attempt_id=None):
        from ..gate_server import GateServer
        server = getattr(self, '_bound_gate', None)
        return (self.write_transport_enabled is True and type(server) is GateServer
                and server.provider == self.provider_id and server._alive()
                and (run_id is None or run_id == server.run_id)
                and (attempt_id is None or attempt_id == server.attempt_id))

    def release_gate(self, server):
        if getattr(self, '_bound_gate', None) is server:
            self._bound_gate = None
            server._bound_adapters.remove(self)
            if not server.closed:
                server.close()

    def gate_binding(self, server):
        from contextlib import contextmanager
        @contextmanager
        def binding():
            self.bind_gate(server)
            try:
                yield self
            finally:
                self.release_gate(server)
        return binding()

    def bind_gate(self, server):
        from ..gate_server import GateServer
        if type(server) is not GateServer or server.provider != self.provider_id or not server._alive():
            raise ValueError('gate adapter binding differs')
        if getattr(self, '_bound_gate', None) is not None:
            raise ValueError('gate already bound')
        self._bound_gate = server
        server._bound_adapters.append(self)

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
