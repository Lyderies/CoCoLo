"""GL-CON-11: switched-off trusted-side authentication transport; no I/O on import.

Only the external proxy may call this API. `connection` is an identity obtained by its
trusted network acceptor, NEVER an HTTP header. Binding/policy come from admission.
The TLS transport must verify the upstream certificate using private trusted configuration
before `send`; it must never follow redirects. CA keys, upstream trust, login store,
refresh implementation and this process belong outside workload shares/process access.

The transport below provides bounded HTTP/1.1 TLS interception, not provider compatibility.
The contained launcher owns a trusted process; login_confidentiality remains closed until U19/U21 prove
network attribution, TLS interception, endpoint policy, tool isolation and real sign-ins.
No placeholder credential is issued: whether a CLI needs one is also a live blocker.
"""
import contextlib
import fcntl
import hashlib
import http.client
import ipaddress
import os
from pathlib import Path
import re
import shutil
import socket
import ssl
import stat
import subprocess
import threading
import time
import uuid
from dataclasses import dataclass, field

from .login_store import Login, validate_login, paths_overlap


class ProxyRefused(ValueError):
    """Plain refusal, never containing credential or upstream exception text."""


@dataclass(frozen=True)
class ProxyBinding:
    project: str
    session: str
    connection: str
    login: Login = field(repr=False)
    account: str


# Narrow unit-tested candidates, not approval for production provider endpoints.
_INFERENCE = {
    'codex': frozenset({('POST', 'api.openai.com', '/v1/responses')}),
    'claude': frozenset({('POST', 'api.anthropic.com', '/v1/messages')}),
}
_HEADERS = frozenset({'content-type', 'accept', 'anthropic-version'})


class LoginProxy:
    def __init__(self, store, binding, endpoints, refresh, upstream):
        self.store, self.binding = store, binding
        self.endpoints = frozenset(endpoints)
        self.refresh, self.upstream = refresh, upstream

    def forward(self, *, connection, method, host, path, headers, body):
        """Refresh under the existing S20-6 writer, inject only on the trusted upstream leg.

        The injected callbacks are trusted proxy components, never provider/tool code.
        `refresh(login)` returns a current token or None for revoked/unavailable sign-in.
        Identity observations are from the protected store; refresh must update that store
        if the account changes. Writer ownership stays with launch/recovery until gone.
        """
        try:
            binding = self.binding
            selected = validate_login(binding.login, require_writer=True)
            endpoint = (method, host, path)
            if (not binding.project or not binding.session or not binding.connection or not binding.account
                    or connection != binding.connection or selected.state_root != self.store.root
                    or endpoint not in self.endpoints or endpoint not in _INFERENCE[selected.provider]
                    or self.store.bound_identity(selected.provider, selected.name) != binding.account):
                raise ValueError('authority')
            clean = {}
            for name, value in headers.items():
                key = name.lower()
                if (key not in _HEADERS or key in clean or not isinstance(value, str)
                        or any(c in value for c in '\r\n\0')):
                    raise ValueError('header')
                clean[key] = value
            token = self.refresh(selected)
            if (not isinstance(token, str) or not token or any(c.isspace() or c == '\0' for c in token)
                    or not selected.writer.active
                    or self.store.bound_identity(selected.provider, selected.name) != binding.account):
                raise ValueError('login')
            if self.upstream.verify(host) is not True:
                raise ValueError('TLS')
            if selected.provider == 'codex':
                clean['authorization'] = 'Bearer ' + token
            else:
                clean['x-api-key'] = token
            return self.upstream.send(method=method, host=host, path=path, headers=clean,
                                      body=body, follow_redirects=False)
        except Exception:
            pass    # D1229: refused below, outside the handler, so the refusal carries no original error (no __context__)
        raise ProxyRefused('Trusted proxy authentication refused; no login is exposed to the child.')


# The contained launcher owns the transport on the trusted side. The egress
# container must NEVER receive this code's store or private keys.



@dataclass(frozen=True)
class TransportPolicy:
    """Trusted, reviewed provider data. Empty until owner-live route evidence exists."""
    hosts: frozenset[str] = frozenset()
    endpoints: frozenset[tuple[str, str, str]] = frozenset()
    # Numeric addresses supplied by trusted admission; no request-time DNS.
    addresses: tuple[tuple[str, str], ...] = ()

    def __post_init__(self):
        object.__setattr__(self, 'hosts', frozenset(self.hosts))
        object.__setattr__(self, 'endpoints', frozenset(self.endpoints))
        object.__setattr__(self, 'addresses', tuple(tuple(pair) for pair in self.addresses))
        if len(dict(self.addresses)) != len(self.addresses):
            _refuse()
        for host, address in self.addresses:
            if host not in self.hosts:
                _refuse()
            ipaddress.ip_address(address)
        for host in self.hosts:
            if not re.fullmatch(r'[a-z0-9]+(?:[.-][a-z0-9]+)*\.[a-z]{2,}', host):
                raise ProxyRefused('Proxy policy refused.')
        for method, host, path in self.endpoints:
            if host not in self.hosts or not re.fullmatch('[A-Z]+', method) or not path.startswith('/'):
                raise ProxyRefused('Proxy policy refused.')


@dataclass(frozen=True)
class NetworkPeer:
    """Read back by a TRUSTED network owner, never constructed from a request.

    Each transport has a dedicated listener on its run's private network. The
    owner must prove isolation and the exact workload address before returning.
    Linux placement is supplied by the launch owner; VM placement remains refused.
    """
    connection: str
    peer: str
    listen: str


@dataclass(frozen=True)
class ProxyResponse:
    status: int
    body: bytes
    headers: tuple[tuple[str, str], ...] = ()


@dataclass(frozen=True)
class ProxyTrustPlan:
    """Launch stages these public bytes at certificate_path, read-only.

    This is a certificate CONTENT plan, never a mount of the trusted directory.
    The production launch adapter and effective trust-store readback remain gated.
    """
    certificate: bytes
    proxy_url: str
    certificate_path: str = '/run/cocolo-trust/ca.pem'

    @property
    def environment(self):
        return {'HTTPS_PROXY': self.proxy_url, 'https_proxy': self.proxy_url,
                'SSL_CERT_FILE': self.certificate_path, 'NODE_EXTRA_CA_CERTS': self.certificate_path}


def unavailable_credentials(selected):
    """No provider implementation. Refresh/authentication needs owner-live evidence."""
    return None


def _refuse(*, recorded=False):
    error = ProxyRefused('Trusted proxy transport refused.')
    error.refusal_recorded = recorded
    raise error


MAX_HEADER_BYTES = 65536
MAX_BODY_BYTES = 1048576
MAX_RESPONSE_BYTES = 1048576
FORWARD_TIMEOUT_SECONDS = 10
STOP_TIMEOUT_SECONDS = 12


def _head(stream):
    lines = []
    size = 0
    while True:
        line = stream.readline(MAX_HEADER_BYTES + 1)
        size += len(line)
        if size > MAX_HEADER_BYTES or not line.endswith(b'\r\n'):
            _refuse()
        lines.append(line)
        if line == b'\r\n':
            return b''.join(lines)


def _parse(head):
    try:
        lines = head.decode('ascii').split('\r\n')
        method, target, version = lines[0].split(' ')
        if version != 'HTTP/1.1' or lines[-2:] != ['', '']:
            _refuse()
        headers = {}
        for line in lines[1:-2]:
            name, value = line.split(':', 1)
            if not re.fullmatch('[A-Za-z0-9-]+', name) or name.lower() in headers:
                _refuse()
            value = value.strip(' ')
            if any(ord(char) < 32 or ord(char) == 127 for char in value):
                _refuse()
            headers[name.lower()] = value
        return method, target, headers
    except (ValueError, UnicodeError):
        pass
    _refuse()


def read_request(stream, host):
    method, path, headers = _parse(_head(stream))
    if (not path.startswith('/') or path.startswith('//') or '#' in path
            or headers.pop('host', host) != host or 'transfer-encoding' in headers):
        _refuse()
    length = headers.pop('content-length', '0')
    if not re.fullmatch('[0-9]{1,8}', length) or int(length) > MAX_BODY_BYTES:
        _refuse()
    # One bounded request, no pipelining or upgrades. Connection: close is inert.
    if headers.pop('connection', 'close').lower() != 'close':
        _refuse()
    body = stream.read(int(length))
    if len(body) != int(length):
        _refuse()
    return method, path, headers, body


class VerifiedUpstream:
    """Verify before auth injection; send on that SAME TLS connection, no reconnect.

    System trust paths are selected without SSL_CERT_FILE/SSL_CERT_DIR overrides.
    HTTP redirects are returned, never followed; transport refuses every redirect.
    """
    def __init__(self, *, addresses=()):
        self.addresses = dict(addresses)
        self.deadline = time.monotonic() + FORWARD_TIMEOUT_SECONDS
        self.context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        paths = ssl.get_default_verify_paths()
        cafile = paths.openssl_cafile if os.path.isfile(paths.openssl_cafile) else None
        capath = paths.openssl_capath if os.path.isdir(paths.openssl_capath) else None
        if not cafile and not capath:
            _refuse()
        self.context.load_verify_locations(cafile=cafile, capath=capath)
        self.connection = None
        self.host = None
        self._mutex = threading.Lock()
        self._cancelled = False
        self._socket = None
        self._closing = False
        self._closer = None
        self._closed = threading.Event()

    def _remaining(self):
        remaining = self.deadline - time.monotonic()
        if self._cancelled or remaining <= 0:
            _refuse()
        return remaining

    def _connect_tcp(self, address, timeout=None, source_address=None):
        host, port = address
        # Admission supplies exactly one numeric address per allowed host. Empty
        # policy refuses, with no resolver thread/process left behind on retirement.
        numeric = ipaddress.ip_address(self.addresses[host])
        with self._mutex:
            self._remaining()
            sock = socket.socket(socket.AF_INET6 if numeric.version == 6 else socket.AF_INET,
                                 socket.SOCK_STREAM)
            self._socket = sock
        sock.settimeout(self._remaining())
        sock.connect((str(numeric), port))
        self._remaining()
        return sock

    def _wrap_tls(self, sock, *, server_hostname):
        # Wrapping detaches the raw fd: serialize that non-handshaking ownership
        # transfer with cancellation, then publish TLS BEFORE the blocking handshake.
        with self._mutex:
            self._remaining()
            tls = self.context.wrap_socket(sock, server_hostname=server_hostname,
                                           do_handshake_on_connect=False)
            self._socket = tls
            self.connection.sock = tls
        tls.settimeout(self._remaining())
        tls.do_handshake()
        self._remaining()
        return tls

    def verify(self, host):
        try:
            with self._mutex:
                if self._cancelled:
                    return False
                connection = http.client.HTTPSConnection(host, 443, context=self.context,
                                                         timeout=self._remaining())
                self.connection = connection
                connection._create_connection = self._connect_tcp
                # HTTPSConnection still handles its normal HTTP setup. Only its
                # socket acquisition and TLS ownership transition are specialized.
                owner = self
                class TLSWrapper:
                    def wrap_socket(self, sock, *, server_hostname):
                        return owner._wrap_tls(sock, server_hostname=server_hostname)
                connection._context = TLSWrapper()
            connection.connect()
            with self._mutex:
                self._remaining()
                self._socket = connection.sock
                self.host = host
                return True
        except Exception:
            self.close()
            return False

    def send(self, *, method, host, path, headers, body, follow_redirects):
        with self._mutex:
            connection = self.connection
            if (self._cancelled or follow_redirects or host != self.host
                    or connection is None or connection.sock is None):
                _refuse()
        connection.sock.settimeout(self._remaining())
        connection.auto_open = 0
        connection.request(method, path, body=body, headers=headers)
        connection.sock.settimeout(self._remaining())
        response = connection.getresponse()
        payload = response.read(MAX_RESPONSE_BYTES + 1)
        with self._mutex:
            if self._cancelled or len(payload) > MAX_RESPONSE_BYTES:
                _refuse()
        return ProxyResponse(response.status, payload)

    def close(self, *, deadline=None):
        # Keep custody until physical close finishes. Concurrent callers join the
        # same attempt; a failed attempt can be retried once its thread exits.
        if deadline is None:
            deadline = time.monotonic() + STOP_TIMEOUT_SECONDS
        with self._mutex:
            self._cancelled = True
            if not self._closing and (self._closer is None or not self._closer.is_alive()):
                self._closing = True
                connection = self.connection
                sock = self._socket
                if sock is None and connection is not None:
                    sock = connection.sock
                def finish():
                    complete = True
                    if sock is not None:
                        with contextlib.suppress(Exception):
                            sock.shutdown(socket.SHUT_RDWR)
                    # Always try the socket independently: the connection may
                    # fail to close it, or HTTPResponse may have detached it.
                    for resource in (connection, sock):
                        if resource is not None:
                            try:
                                resource.close()
                            except Exception:
                                complete = False
                    with self._mutex:
                        if complete:
                            self.connection = self._socket = self.host = None
                            self._closed.set()
                        else:
                            self._closing = False  # retain references for retry
                try:
                    self._closer = threading.Thread(target=finish, name='trusted-login-close', daemon=True)
                    self._closer.start()
                except Exception:
                    self._closing = False
                    self._closer = None
                    return False
            closer = self._closer
        closer.join(max(0, deadline - time.monotonic()))
        return self._closed.is_set() and not closer.is_alive()


class _Retirement(threading.Event):
    """Owner callbacks and stop share the transport's send-admission mutex."""
    def __init__(self, mutex):
        super().__init__()
        self.mutex = mutex

    def set(self):
        with self.mutex:
            super().set()


class _Forward:
    """One bounded request; an unfinished cancelled worker retains cleanup custody.

    A trusted hook may be uninterruptible. The caller still refuses at
    the total deadline; stop returns False if the worker cannot prove completion
    within its join budget. No new request can replace an unfinished operation.
    """
    def __init__(self, exchange):
        self.deadline = time.monotonic() + FORWARD_TIMEOUT_SECONDS
        self.cancelled = threading.Event()
        self.done = threading.Event()
        self.mutex = threading.Lock()
        self.upstream = None
        self.response = None
        self.sent = False
        self.completion_mutex = threading.Lock()
        self.completion_thread = None
        self.retry_completion = None
        self.completion_requested = threading.Event()
        self.completion_recorded = False
        self.completion_id = uuid.uuid4().hex
        self.successful = None
        self.record_failed = False
        self.finish = None
        self.thread = threading.Thread(target=self._run, args=(exchange,),
                                       name='trusted-login-forward', daemon=True)

    def remaining(self):
        return max(0, self.deadline - time.monotonic())

    def check(self):
        if self.cancelled.is_set() or not self.remaining():
            _refuse()

    def attach(self, upstream):
        if isinstance(upstream, VerifiedUpstream):
            upstream.deadline = self.deadline
        with self.mutex:
            self.upstream = upstream
        if self.cancelled.is_set():
            upstream.close()
        self.check()

    def cancel(self, *, deadline=None):
        self.cancelled.set()
        with self.mutex:
            upstream = self.upstream
        if isinstance(upstream, VerifiedUpstream):
            return upstream.close(deadline=deadline)
        if upstream is not None:
            upstream.close()
        return True

    def cleanup_complete(self):
        upstream = self.upstream
        return ((not self.sent or self.completion_recorded)
                and not self.thread.is_alive()
                and (self.completion_thread is None or not self.completion_thread.is_alive())
                and (not isinstance(upstream, VerifiedUpstream)
                     or (upstream._closed.is_set() and not upstream._closer.is_alive())))

    def _run(self, exchange):
        try:
            self.check()
            response = exchange(self)
            self.check()
            self.response = response
        except Exception:
            pass  # Only the public refusal crosses the trusted worker boundary.
        finally:
            try:
                if isinstance(self.upstream, VerifiedUpstream):
                    if not self.upstream.close():
                        self.response = None
                        self.cancelled.set()
                elif self.upstream is not None:
                    self.upstream.close()
            finally:
                try:
                    if self.finish is not None:
                        self.finish(self)
                finally:
                    self.completion_requested.set()
                    self.done.set()


class ProxyTransport:
    """One trusted acceptor and network lease per admitted run; never a container.

    `network.start(binding)` returns an inspected NetworkPeer; stop/recover(binding)
    must remove ONLY that binding's owned network/volumes and return literal True
    only after absence proof. These trusted methods must be bounded and idempotent.
    No default network adapter exists. A failed cleanup retains custody for retry.
    Recovery takes the same OS lock and destroys stale TLS material; it NEVER resumes
    old connections or reuses a CA. The persistent lock inode is an ownership record.
    private_root must be outside all workload shares, mounts and process access.
    """
    def __init__(self, store, binding, network, private_root, *, policy=None,
                 credential=unavailable_credentials, upstream_factory=VerifiedUpstream, required_roots=(), record=None):
        if not callable(record):
            _refuse()
        self.store, self.binding, self.network = store, binding, network
        self.root = Path(private_root)
        self.policy = policy if policy is not None else TransportPolicy()
        self.credential, self.upstream_factory = credential, upstream_factory
        digest = hashlib.sha256((binding.project + '\0' + binding.session + '\0' + binding.connection).encode()).hexdigest()
        self.tls_path = self.root / (digest + '.tls')
        self.lock_path = self.root / (digest + '.lock')
        self._lock_file = None
        self._mutex = threading.RLock()
        self._thread = self._listener = self._client = None
        self._active = False
        self._retired = False
        self._retirement = _Retirement(self._mutex)
        self._starting = False
        self._start_done = threading.Event()
        self._start_done.set()
        self._network_started = False
        self._tls_owned = False
        self._contexts = {}
        self._operation = None
        self.required_roots = tuple(required_roots)
        self.record = record
        self.peer = None
        self.address = None

    def _lock(self):
        if self._lock_file is not None:
            _refuse()
        self.root.mkdir(mode=0o700, parents=True, exist_ok=True)
        for path in (self.root, *self.root.parents):
            if path.is_symlink():
                _refuse()
        info = self.root.stat()
        if info.st_uid != os.getuid() or stat.S_IMODE(info.st_mode) != 0o700:
            _refuse()
        fd = os.open(self.lock_path, os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
        try:
            info = os.fstat(fd)
            if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or info.st_nlink != 1:
                _refuse()
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except Exception:
            os.close(fd)
            raise
        self._lock_file = fd

    def _unlock(self):
        if self._lock_file is not None:
            os.close(self._lock_file)
            self._lock_file = None

    def _startup_check(self):
        if self._retired or self._retirement.is_set():
            _refuse()

    def _openssl(self, *args):
        self._startup_check()
        # Fixed trusted executable, no shell, no inherited OpenSSL config/engine env.
        subprocess.run(['/usr/bin/openssl', *args], cwd=self.tls_path,
                       env={'PATH': '/usr/bin:/bin'}, stdin=subprocess.DEVNULL,
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=True, timeout=10)
        self._startup_check()

    def _certificates(self):
        self.tls_path.mkdir(mode=0o700)
        self._tls_owned = True
        config = self.tls_path / 'ca.cnf'
        config.write_text('[req]\ndistinguished_name=dn\nx509_extensions=ca\nprompt=no\n'
                          '[dn]\nCN=CoCoLo ephemeral run CA\n[ca]\nbasicConstraints=critical,CA:TRUE\n'
                          'keyUsage=critical,keyCertSign,cRLSign\nsubjectKeyIdentifier=hash\n')
        self._openssl('req', '-x509', '-newkey', 'rsa:2048', '-nodes', '-days', '1',
                      '-keyout', 'ca.key', '-out', 'ca.pem', '-config', 'ca.cnf')
        os.chmod(self.tls_path / 'ca.key', 0o600)
        for index, host in enumerate(sorted(self.policy.hosts)):
            stem = str(index)
            (self.tls_path / (stem + '.cnf')).write_text(
                '[req]\ndistinguished_name=dn\nprompt=no\n[dn]\nCN=' + host + '\n'
                '[leaf]\nsubjectAltName=DNS:' + host + '\nbasicConstraints=critical,CA:FALSE\n'
                'keyUsage=critical,digitalSignature,keyEncipherment\nextendedKeyUsage=serverAuth\n'
                'subjectKeyIdentifier=hash\nauthorityKeyIdentifier=keyid,issuer\n')
            self._openssl('req', '-new', '-newkey', 'rsa:2048', '-nodes', '-keyout', stem + '.key',
                          '-out', stem + '.csr', '-config', stem + '.cnf')
            self._openssl('x509', '-req', '-in', stem + '.csr', '-CA', 'ca.pem', '-CAkey', 'ca.key',
                          '-set_serial', str(index + 1), '-days', '1', '-out', stem + '.pem',
                          '-extfile', stem + '.cnf', '-extensions', 'leaf')
            os.chmod(self.tls_path / (stem + '.key'), 0o600)
            context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
            context.minimum_version = ssl.TLSVersion.TLSv1_2
            context.load_cert_chain(self.tls_path / (stem + '.pem'), self.tls_path / (stem + '.key'))
            # CONNECT authority also pins SNI; a different name is never intercepted.
            def check_sni(sock, name, ctx, expected=host):
                if name != expected:
                    return ssl.ALERT_DESCRIPTION_UNRECOGNIZED_NAME
            context.set_servername_callback(check_sni)
            self._contexts[host] = context

    def start(self, *, workload_roots=()):
        self._check_roots(workload_roots)
        with self._mutex:
            if self._lock_file is not None or self._starting or self._retired:
                _refuse()
            self._startup_check()
            self._starting = True
            self._start_done.clear()
        try:
            self._startup_check()
            self._lock()
            self._startup_check()
            if self.tls_path.exists():
                _refuse()  # stale state needs explicit recovery before admission
            self._certificates()
            self._startup_check()
            self._network_started = True  # partial start belongs to this owner
            self.peer = self.network.start(self.binding)
            self._startup_check()
            if not isinstance(self.peer, NetworkPeer) or self.peer.connection != self.binding.connection:
                _refuse()
            ipaddress.IPv4Address(self.peer.peer)
            ipaddress.IPv4Address(self.peer.listen)
            if self.peer.listen == '0.0.0.0':
                _refuse()
            self._listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            self._startup_check()
            self._listener.settimeout(0.1)
            self._listener.bind((self.peer.listen, 0))
            self._startup_check()
            self._listener.listen(1)
            self.address = self._listener.getsockname()
            with self._mutex:
                self._startup_check()
                self._active = True
                self._thread = threading.Thread(target=self._accept, name='trusted-login-proxy', daemon=True)
                self._thread.start()
            return self.launch_plan(workload_roots=workload_roots)
        except Exception:
            pass
        finally:
            with self._mutex:
                self._starting = False
                self._start_done.set()
        # Failed/retired startup owns cleanup once no more resources can appear.
        if self._lock_file is not None:
            self.stop()
        _refuse()

    @property
    def ready(self):
        return self._active and not self._retirement.is_set()

    def _check_roots(self, roots, *, prospective=()):
        roots = tuple(roots)
        if (not roots or (self.required_roots and set(map(str, roots)) != set(map(str, self.required_roots)))
                or any(not Path(root).is_absolute() or (not Path(root).exists() and str(root) not in prospective)
                       for root in roots)
                or any(paths_overlap(private, root) for private in (self.root, self.store.root) for root in roots)):
            _refuse()

    def launch_plan(self, *, workload_roots=()):
        """Public bytes only, after checking every effective workload source."""
        self._check_roots(workload_roots)
        if not self.ready:
            _refuse()
        return ProxyTrustPlan((self.tls_path / 'ca.pem').read_bytes(), f'http://{self.address[0]}:{self.address[1]}')

    def _check_peer(self, peer):
        if not self.ready or self.peer is None or peer != self.peer.peer:
            _refuse()

    def check_peer(self, peer):
        """Refuse and audit before either acceptor reads untrusted head bytes."""
        try:
            with self._mutex:
                self._check_peer(peer)
            return
        except ProxyRefused:
            if self.record is not None:
                with contextlib.suppress(OSError, ValueError):
                    self.record(peer, "", "deny", "CONNECT refused")
        _refuse(recorded=True)

    def connect_host(self, peer, head):
        try:
            return self._connect_host(peer, head)
        except Exception:
            if self.record is not None:
                try:
                    self.record(peer, "", "deny", "CONNECT refused")
                except (OSError, ValueError):
                    pass  # owner recorder attempted fallback; never record the exchange twice
        _refuse(recorded=True)

    def _connect_host(self, peer, head):
        with self._mutex:
            self._check_peer(peer)
            method, target, headers = _parse(head)
            host, sep, port = target.rpartition(':')
            if (method != 'CONNECT' or not sep or port != '443' or host not in self.policy.hosts
                    or headers.pop('host', target) != target or headers):
                _refuse()
            return host

    def server_context(self, host):
        with self._mutex:
            if not self.ready or host not in self._contexts:
                _refuse()
            return self._contexts[host]

    def forward(self, *, peer, host, method, path, headers, body):
        operation = None
        response = None
        recorded = False

        def complete(current, deadline=None):
            # Serialize persistence independently: stop never waits for this lock.
            # A failed attempt leaves completion_recorded false for the other side.
            with current.completion_mutex:
                with self._mutex:
                    if not current.sent or current.completion_recorded:
                        return
                    if current.successful is None:
                        try:
                            current.successful = bool(
                                self.ready and not current.cancelled.is_set() and current.remaining()
                                and isinstance(current.response, ProxyResponse)
                                and 200 <= current.response.status < 300)
                        except Exception:
                            current.successful = False
                            current.record_failed = True
                    successful = current.successful
                if deadline is not None and time.monotonic() >= deadline:
                    return
                try:
                    recorder = self.record
                    if not callable(recorder):
                        raise RuntimeError('completion recorder unavailable')
                    recorder(peer, host, "allow" if successful else "error", "provider request completed",
                             completion_id=current.completion_id)
                except Exception as exc:
                    current.record_failed = True
                    # TrustedRunOwner marks an exception only after the fallback
                    # append succeeds. A bare exception proves no persistence.
                    current.completion_recorded = getattr(exc, 'completion_recorded', False) is True
                else:
                    current.completion_recorded = True

        def completion_retry(current):
            current.completion_requested.wait()
            complete(current)

        def caller_complete(current):
            # Callers never acquire completion_mutex or run a recorder. The helper
            # is published at admission, so stop cannot miss its cleanup custody.
            current.completion_requested.set()
            # Durable persistence can precede helper exit. Join even after the
            # row is recorded so a sequential request sees completed custody.
            pending = current.completion_thread
            if pending is None or pending.ident is None:
                return False
            pending.join(max(0, current.deadline - time.monotonic()))
            return (time.monotonic() < current.deadline
                    and not pending.is_alive() and current.completion_recorded)

        def retry_completion(current, deadline):
            # Called under lifecycle only. The retained operation is the retry
            # obligation; stop can start another bounded persistence participant
            # after both original participants fail. Never do recorder I/O here.
            pending = current.completion_thread
            if current.thread.is_alive() or (pending is not None and pending.is_alive()):
                return
            if not current.sent or current.completion_recorded:
                return
            if time.monotonic() >= deadline:
                return
            def retry():
                # Scheduling may consume the budget after Thread.start returns.
                if time.monotonic() < deadline:
                    complete(current, deadline)
            current.completion_thread = threading.Thread(
                target=retry, name='trusted-login-complete', daemon=True)
            current.completion_thread.start()

        try:
            if self.record is not None:
                self.record(peer, host, "error", "request pending policy check")
                recorded = True
            with self._mutex:
                self._check_peer(peer)
                if (host not in self.policy.hosts or (method, host, path) not in self.policy.endpoints
                        or self.credential is unavailable_credentials
                        or (self._operation is not None and (self._operation.thread.is_alive()
                            or not self._operation.cleanup_complete()))):
                    _refuse()
                connection = self.peer.connection

                def exchange(current):
                    # Even an eager trusted factory is not constructed before a
                    # refusing hook: connection acquisition begins only at verify.
                    transport = self
                    class DeferredUpstream:
                        def verify(self, host):
                            current.check()
                            upstream = (VerifiedUpstream(addresses=transport.policy.addresses)
                                        if transport.upstream_factory is VerifiedUpstream
                                        else transport.upstream_factory())
                            current.attach(upstream)
                            return upstream.verify(host)

                        def send(self, **kwargs):
                            # Linearize send admission with retirement. Blocking
                            # upstream I/O stays outside the lifecycle mutex so
                            # stop can cancel an already admitted exchange.
                            with transport._mutex:
                                current.check()
                                transport._check_peer(peer)
                                current.sent = True
                            return current.upstream.send(**kwargs)

                    def credential(selected):
                        current.check()
                        token = self.credential(selected)
                        current.check()
                        return token

                    proxy = LoginProxy(self.store, self.binding, self.policy.endpoints, credential, DeferredUpstream())
                    return proxy.forward(connection=connection, method=method, host=host,
                                         path=path, headers=headers, body=body)

                operation = self._operation = _Forward(exchange)
                operation.finish = complete
                operation.retry_completion = retry_completion
                operation.completion_thread = threading.Thread(
                    target=completion_retry, args=(operation,), name='trusted-login-complete', daemon=True)
                operation.completion_thread.start()
                operation.thread.start()
            # No request I/O holds the lifecycle mutex. A single monotonic deadline
            # includes factory, TLS connect, credential hook, send and complete read.
            if not operation.done.wait(operation.remaining()):
                with self._mutex:
                    timely = operation.successful is True
                if not timely:
                    operation.cancel(deadline=operation.deadline)
                    _refuse()
            # done is published in the worker's finally, just before thread exit.
            # Join within the same deadline so a sequential forward cannot mistake
            # that completed worker for an unfinished exchange.
            operation.thread.join(operation.remaining())
            # Persistence can outlive the caller, but cannot extend its deadline.
            if not caller_complete(operation):
                _refuse()
            with self._mutex:
                self._check_peer(peer)
                candidate = operation.response
                if (operation.record_failed or not operation.successful
                        or operation.cancelled.is_set() or not isinstance(candidate, ProxyResponse)
                        or not 200 <= candidate.status < 300):
                    _refuse()
                response = candidate
        except Exception as exc:
            recorded = recorded or getattr(exc, 'refusal_recorded', False) is True
        finally:
            # A cancelled worker may not have returned yet. Retain a persistence
            # participant without making the caller wait past its deadline.
            if operation is not None:
                if response is None:
                    # An exceptional wait may bypass the timeout cancellation.
                    operation.cancelled.set()
                retained = caller_complete(operation)
                if not retained or operation.record_failed:
                    response = None
        if response is not None:
            return response
        _refuse(recorded=recorded or (operation is not None and operation.completion_recorded))

    def _accept(self):
        while self.ready:
            try:
                client, address = self._listener.accept()
            except socket.timeout:
                continue
            except OSError:
                return
            with self._mutex:
                if not self.ready:
                    client.close()
                    return
                self._client = client
            try:
                self._serve(client, address[0])
            except Exception:
                with contextlib.suppress(OSError):
                    self._client.sendall(b'HTTP/1.1 403 Forbidden\r\nContent-Length: 0\r\nConnection: close\r\n\r\n')
            finally:
                with self._mutex:
                    self._client.close()
                    self._client = None

    def _serve(self, client, peer):
        client.settimeout(10)
        self.check_peer(peer)
        # Unbuffered CONNECT read cannot consume bytes from the subsequent TLS handshake.
        with client.makefile('rb', buffering=0) as stream:
            host = self.connect_host(peer, _head(stream))
        client.sendall(b'HTTP/1.1 200 Connection established\r\n\r\n')
        with self._mutex:
            self._check_peer(peer)
            tls = self.server_context(host).wrap_socket(client, server_side=True, do_handshake_on_connect=False)
            self._client = tls
        tls.do_handshake()
        with tls.makefile('rb') as stream:
            method, path, headers, body = read_request(stream, host)
        response = self.forward(peer=peer, host=host, method=method, path=path, headers=headers, body=body)
        tls.sendall(f'HTTP/1.1 {response.status} OK\r\nContent-Length: {len(response.body)}\r\n'
                    'Content-Type: application/json\r\nConnection: close\r\n\r\n'.encode() + response.body)

    def stop(self, *, deadline=None):
        deadline = time.monotonic() + STOP_TIMEOUT_SECONDS if deadline is None else deadline
        # Retirement is visible even while startup is in OpenSSL/network/bind I/O.
        with self._mutex:
            self._retirement.set()
            self._active = False
        if not self._start_done.wait(max(0, deadline - time.monotonic())):
            return False
        with self._mutex:
            if time.monotonic() >= deadline:
                return False
            self._active = False
            self._retired = True
            for sock in (self._client, self._listener):
                if sock is not None:
                    with contextlib.suppress(OSError):
                        sock.shutdown(socket.SHUT_RDWR)
                    sock.close()
            thread = self._thread
            operation = self._operation
            if operation is not None and operation.retry_completion is not None:
                try:
                    operation.retry_completion(operation, deadline)
                except Exception:
                    return False  # Retry startup failed; keep the tracked obligation.
        if operation is not None and not operation.cancel(deadline=deadline):
            return False
        for pending in (operation.thread if operation is not None else None,
                        operation.completion_thread if operation is not None else None, thread):
            if pending is not None:
                if pending.ident is not None:
                    pending.join(max(0, deadline - time.monotonic()))
                if pending.is_alive():
                    return False
        with self._mutex:
            if time.monotonic() >= deadline:
                return False
            if operation is not None and not operation.cleanup_complete():
                return False  # A dead helper is not proof of persisted completion.
            if self._lock_file is None:
                return True
            try:
                if time.monotonic() >= deadline:
                    return False
                if self._network_started and self.network.stop(self.binding) is not True:
                    return False
                self._network_started = False
                if time.monotonic() >= deadline:
                    return False
                if self._tls_owned and self.tls_path.exists():
                    shutil.rmtree(self.tls_path)
                self._tls_owned = False
                self._contexts.clear()
                if time.monotonic() >= deadline:
                    return False
                before_unlock = getattr(type(self.network), 'before_unlock', None)
                if before_unlock is not None:
                    before_unlock(self.network)
                if time.monotonic() >= deadline:
                    return False
                self._unlock()
                return True
            except Exception:
                return False

    def recover(self, *, deadline=None):
        with self._mutex:
            if self._starting or self._lock_file is not None:
                return False
            try:
                self._lock()
                if self.network.recover(self.binding) is not True:
                    self._unlock()
                    return False
                if self.tls_path.exists():
                    shutil.rmtree(self.tls_path)
                before_unlock = getattr(type(self.network), 'before_unlock', None)
                if before_unlock is not None:
                    before_unlock(self.network)
                self._unlock()
                self._retired = True
                return True
            except Exception:
                if self._lock_file is not None:
                    self._unlock()
        _refuse()


class ListenerProcess:
    """Trusted Linux rootless-netns acceptor. Authentication stays in the owner.

    Pipes are private inherited descriptors, never sockets exposed to a workload.
    VM placement remains refused until the separate guest-layout proof is supplied.
    """
    def __init__(self, owner):
        self.owner = owner
        self.child = None
        self.thread = None
        self.marker = f'cocolo-trusted-listener:{owner.runtime.project_id}:{owner.token}'

    @property
    def ready(self):
        return self.child is not None and self.child.poll() is None and self.owner.transport.ready

    def command(self):
        import sys
        from .container_runtime import SubprocessPodman
        if sys.platform != 'linux' or self.owner.runtime.machine is not None:
            _refuse()  # H-N09-2: no inferred VM namespace or mount identity.
        runner = self.owner.runtime.runner
        if not isinstance(runner, SubprocessPodman):
            _refuse()
        bootstrap = ('import sys; sys.path.insert(0, ' + repr(str(Path(__file__).parent.parent)) + '); '
                     'from codex_agents.login_proxy import listener_worker; listener_worker()')
        return [runner.path(), 'unshare', '--rootless-netns', sys.executable, '-I', '-B',
                   '-c', bootstrap, self.marker]

    def start(self):
        command = self.command()
        runner = self.owner.runtime.runner
        self.owner.phase('process-starting', process_possible=True)
        self.child = subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL, env=(runner.client_environment() if hasattr(runner, 'client_environment')
                                          else {'PATH': '/usr/bin:/bin'}), start_new_session=True, bufsize=0)
        self.owner.phase('process-starting', process={'pid': self.child.pid, 'marker': self.marker})
        configuration = {'listen': self.owner.gateway, 'tls': str(self.owner.transport.tls_path),
                         'hosts': sorted(self.owner.transport.policy.hosts)}
        os.set_blocking(self.child.stdin.fileno(), False)
        self._send(configuration, time.monotonic() + FORWARD_TIMEOUT_SECONDS)
        frame = self._read(time.monotonic() + FORWARD_TIMEOUT_SECONDS)
        address = frame.get('address')
        if (not isinstance(address, list) or len(address) != 2 or address[0] != self.owner.gateway
                or type(address[1]) is not int or not 0 < address[1] < 65536):
            _refuse()
        self.owner.transport.address = tuple(address)
        self.thread = threading.Thread(target=self._rpc, name='trusted-listener-control', daemon=True)
        self.thread.start()

    def _send(self, frame, deadline):
        import json
        import select
        data = memoryview((json.dumps(frame) + '\n').encode())
        while data:
            remaining = deadline - time.monotonic()
            if remaining <= 0 or not select.select([], [self.child.stdin], [], remaining)[1]:
                _refuse()
            try:
                count = os.write(self.child.stdin.fileno(), data[:4096])
            except BlockingIOError:
                continue
            if count <= 0:
                _refuse()
            data = data[count:]

    def _read(self, deadline):
        import json
        import select
        data = getattr(self, '_buffer', b'')
        limit = MAX_BODY_BYTES * 3
        while len(data) <= MAX_BODY_BYTES * 3:
            line, separator, rest = data.partition(b'\n')
            if separator:
                self._buffer = rest
                return json.loads(line)
            remaining = deadline - time.monotonic()
            if remaining <= 0 or not select.select([self.child.stdout], [], [], remaining)[0]:
                _refuse()
            chunk = os.read(self.child.stdout.fileno(), min(65536, limit + 1 - len(data)))
            if not chunk:
                _refuse()
            data += chunk
        _refuse()

    def _rpc(self):
        while self.ready:
            try:
                frame = self._read(time.monotonic() + FORWARD_TIMEOUT_SECONDS)
                reply = self.handle(frame)
                self._send(reply, time.monotonic() + FORWARD_TIMEOUT_SECONDS)
            except Exception:
                # An idle pipe is not a failed listener; termination closes it.
                if not self.ready:
                    return

    def handle(self, frame):
        try:
            if frame['op'] == 'record':
                self.owner.record_attempt(frame['peer'], '', 'deny', 'malformed proxy request')
                return {}
            if frame['op'] == 'peer':
                self.owner.transport.check_peer(frame['peer'])
                return {}
            if frame['op'] == 'connect':
                return {'host': self.owner.transport.connect_host(frame['peer'], bytes.fromhex(frame['head']))}
            if frame['op'] == 'forward':
                response = self.owner.transport.forward(peer=frame['peer'], host=frame['host'],
                    method=frame['method'], path=frame['path'], headers=frame['headers'], body=bytes.fromhex(frame['body']))
                return {'status': response.status, 'body': response.body.hex()}
        except Exception as exc:
            if getattr(exc, 'refusal_recorded', False):
                return {'refused': True, 'recorded': True}
        return {'refused': True}

    @staticmethod
    def _members(marker, deadline=None):
        """Exact marker plus OS uid; unreadable process evidence is never absence."""
        members = []
        if deadline is not None and time.monotonic() >= deadline:
            _refuse()
        if not Path('/proc').is_dir():
            result = subprocess.run([os.path.realpath('/bin/ps'), '-axo', 'pid=,uid=,command='],
                                    capture_output=True, text=True, check=True,
                                    env={'PATH': '/usr/bin:/bin', 'LC_ALL': 'C'},
                                    timeout=min(1, max(.001, deadline - time.monotonic())) if deadline is not None else 1)
            for line in result.stdout.splitlines():
                parts = line.split(None, 2)
                if len(parts) != 3 or not parts[0].isdecimal() or not parts[1].isdecimal():
                    _refuse()
                if int(parts[1]) == os.getuid() and marker in parts[2].split():
                    members.append(int(parts[0]))
            return members
        for directory in Path('/proc').iterdir():
            if deadline is not None and time.monotonic() >= deadline:
                _refuse()
            if not directory.name.isdecimal():
                continue
            try:
                if directory.stat().st_uid != os.getuid():
                    continue
                args = (directory / 'cmdline').read_bytes().split(b'\0')
                if marker.encode() in args:
                    members.append(int(directory.name))
            except FileNotFoundError:
                continue
            except PermissionError:
                _refuse()
        return members

    def stop(self, deadline, *, join=True):
        import signal
        try:
            # Signal only processes bearing the exact durable per-run marker.
            for pid in self._members(self.marker, deadline):
                with contextlib.suppress(ProcessLookupError):
                    if hasattr(os, 'pidfd_open') and hasattr(signal, 'pidfd_send_signal'):
                        fd = os.pidfd_open(pid)
                        try:
                            # Pin the OS process before rechecking its exact marker.
                            if self.marker.encode() not in (Path(f'/proc/{pid}/cmdline').read_bytes().split(b'\0')):
                                return False
                            signal.pidfd_send_signal(fd, signal.SIGTERM)
                        finally:
                            os.close(fd)
                    elif self.child is not None and self.child.pid == pid and self.child.poll() is None:
                        self.child.terminate()  # unreaped direct child: its pid cannot be reused
                    else:
                        return False
            if self.child is not None:
                try:
                    self.child.wait(timeout=max(0, deadline - time.monotonic()))
                except subprocess.TimeoutExpired:
                    return False
            if join and self.thread is not None:
                self.thread.join(max(0, deadline - time.monotonic()))
                if self.thread.is_alive():
                    return False
            return not self._members(self.marker, deadline)
        except Exception:
            return False


def listener_worker():
    """The trusted process's bounded TLS acceptor; no store or credential enters it."""
    import json
    import sys
    source, sink = sys.stdin.buffer, sys.stdout.buffer

    def receive():
        line = source.readline(MAX_BODY_BYTES * 3 + 1)
        if not line.endswith(b'\n'):
            _refuse()
        return json.loads(line)

    def emit(frame):
        sink.write((json.dumps(frame) + '\n').encode())
        sink.flush()

    def rpc(frame):
        emit(frame)
        reply = receive()
        if reply.get('refused'):
            error = ProxyRefused('Trusted proxy transport refused.')
            error.refusal_recorded = reply.get('recorded') is True
            raise error
        return reply

    config = receive()
    contexts = {}
    for index, host in enumerate(config['hosts']):
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.minimum_version = ssl.TLSVersion.TLSv1_2
        folder = Path(config['tls'])
        context.load_cert_chain(folder / f'{index}.pem', folder / f'{index}.key')
        def check_sni(sock, name, ctx, expected=host):
            if name != expected:
                return ssl.ALERT_DESCRIPTION_UNRECOGNIZED_NAME
        context.set_servername_callback(check_sni)
        contexts[host] = context
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as listener:
        listener.bind((config['listen'], 0))
        listener.listen(8)
        emit({'address': list(listener.getsockname())})
        while True:
            client, address = listener.accept()
            with client:
                client.settimeout(FORWARD_TIMEOUT_SECONDS)
                try:
                    rpc({'op': 'peer', 'peer': address[0]})
                    with client.makefile('rb', buffering=0) as stream:
                        head = _head(stream)
                    host = rpc({'op': 'connect', 'peer': address[0], 'head': head.hex()})['host']
                    client.sendall(b'HTTP/1.1 200 Connection established\r\n\r\n')
                    with contexts[host].wrap_socket(client, server_side=True) as tls:
                        with tls.makefile('rb') as stream:
                            method, path, headers, body = read_request(stream, host)
                        reply = rpc({'op': 'forward', 'peer': address[0], 'host': host, 'method': method,
                                     'path': path, 'headers': headers, 'body': body.hex()})
                        response = bytes.fromhex(reply['body'])
                        tls.sendall(f"HTTP/1.1 {reply['status']} OK\r\nContent-Length: {len(response)}\r\n"
                                    'Connection: close\r\n\r\n'.encode() + response)
                except Exception as exc:
                    if not getattr(exc, 'refusal_recorded', False):
                        with contextlib.suppress(Exception):
                            rpc({'op': 'record', 'peer': address[0]})
                    with contextlib.suppress(OSError):
                        client.sendall(b'HTTP/1.1 403 Forbidden\r\nContent-Length: 0\r\nConnection: close\r\n\r\n')
