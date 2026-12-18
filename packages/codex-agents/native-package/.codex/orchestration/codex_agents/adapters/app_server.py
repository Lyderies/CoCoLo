"""Codex read-only account observation wire transport. No approval or write requests."""
from ..child_launch import child_launch, refuse_native
from ..immutable_import import parse_json

class ReadOnlyAppServerSession:
    """A stdio app-server session that can send only the allow-listed reads."""

    def __init__(self, runtime, project_root, *, environ, tmpdir, popen, timeout, untrusted):
        refuse_native('codex', 'observation')  # GL-SCOPE-1: no host app-server during a runner session
        self._runtime = runtime
        self._runtime._require_no_api_keys(environ)
        executable, self.client_sha256 = self._runtime.resolve_client('codex', untrusted=untrusted)
        self.client_path = executable
        environment = self._runtime.client_environment(environ, tmpdir)
        launch = child_launch('codex', [executable, 'app-server', '--listen', 'stdio://'], environment, path='observation')
        self._timeout = timeout
        self._next_id = 0
        self._buffer = b''
        self._received = 0
        try:
            self._process = popen(launch.argv, cwd=project_root, env=launch.environment, stdin=self._runtime.subprocess.PIPE, stdout=self._runtime.subprocess.PIPE, stderr=self._runtime.subprocess.DEVNULL, start_new_session=True)
        except OSError as exc:
            raise self._runtime.ObservationError('Codex app-server is unavailable', 'client_unavailable') from exc

    def request(self, method, params):
        if method not in self._runtime.APP_SERVER_METHODS:
            raise self._runtime.ContractError(f'app-server method is not allow-listed: {method}')
        identifier = self._next_id
        self._next_id += 1
        message = {'method': method, 'id': identifier, 'params': params}
        try:
            self._process.stdin.write((self._runtime.json.dumps(message) + '\n').encode())
            self._process.stdin.flush()
        except (OSError, ValueError) as exc:
            raise self._runtime.ContractError('Codex app-server request failed') from exc
        response = self._response(identifier)
        if 'error' in response or not isinstance(response.get('result'), dict):
            raise self._runtime.ContractError(f'Codex app-server {method} failed')
        return response['result']

    def notify(self, method):
        if method not in self._runtime.APP_SERVER_NOTIFICATIONS:
            raise self._runtime.ContractError(f'app-server notification is not allow-listed: {method}')
        try:
            self._process.stdin.write((self._runtime.json.dumps({'method': method}) + '\n').encode())
            self._process.stdin.flush()
        except (OSError, ValueError) as exc:
            raise self._runtime.ContractError('Codex app-server notification failed') from exc

    def _response(self, identifier):
        MAX_OBSERVATION_BYTES = self._runtime.MAX_OBSERVATION_BYTES
        deadline = self._runtime.time.monotonic() + self._timeout
        stdout = self._process.stdout
        with self._runtime.selectors.DefaultSelector() as selector:
            selector.register(stdout, self._runtime.selectors.EVENT_READ)
            while True:
                while b'\n' in self._buffer:
                    line, self._buffer = self._buffer.split(b'\n', 1)
                    if not line.strip():
                        continue
                    try:
                        message = parse_json(line)
                    except (ValueError, RecursionError) as exc:
                        raise self._runtime.ContractError('Codex app-server output is invalid') from exc
                    if isinstance(message, dict) and message.get('id') == identifier:
                        return message
                remaining = deadline - self._runtime.time.monotonic()
                if remaining <= 0 or not selector.select(remaining):
                    raise self._runtime.ObservationError('Codex app-server did not respond in time', 'observation_timed_out')
                chunk = self._runtime.os.read(stdout.fileno(), 65536)
                if not chunk:
                    raise self._runtime.ContractError('Codex app-server closed early')
                self._received += len(chunk)
                if self._received > MAX_OBSERVATION_BYTES:
                    raise self._runtime.ContractError('Codex app-server output is too large')
                self._buffer += chunk

    def close(self):
        process = self._process
        for stream in (process.stdin, process.stdout):
            try:
                stream.close()
            except (OSError, AttributeError):
                pass
        if callable(getattr(type(process), 'anchored_cleanup', None)):
            process.anchored_cleanup()
            return
        try:
            self._runtime.os.killpg(process.pid, self._runtime.signal.SIGTERM)
        except (ProcessLookupError, PermissionError, OSError):
            pass
        try:
            process.wait(timeout=3)
        except self._runtime.subprocess.TimeoutExpired:
            try:
                self._runtime.os.killpg(process.pid, self._runtime.signal.SIGKILL)
            except (ProcessLookupError, PermissionError, OSError):
                pass
            process.wait(timeout=3)
