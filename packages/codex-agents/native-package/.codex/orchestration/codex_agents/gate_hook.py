"""Blocking Claude hook client. No socket or input read occurs at import."""
from __future__ import annotations

_DENY = '{"hookSpecificOutput":{"hookEventName":"PreToolUse","permissionDecision":"deny","permissionDecisionReason":"CoCoLo gate refused or is unavailable."}}'


def _blocking_failure():
    try:
        print(_DENY, flush=True)
    except BaseException:
        try:
            import os
            os.write(1, (_DENY + '\n').encode())
        except BaseException:
            pass  # Exit 2 still blocks when stdout itself is unavailable.
        # A second flush at interpreter shutdown would replace exit 2 with 120.
        try:
            import sys
            sys.stdout = None
        except BaseException:
            pass
    return 2


def _blocking_signal(signum, frame):
    raise SystemExit(2)

try:
    if __name__ == '__main__':
        import signal
        for _name in ('SIGTERM', 'SIGINT', 'SIGHUP', 'SIGQUIT'):
            if hasattr(signal, _name):
                signal.signal(getattr(signal, _name), _blocking_signal)
    import argparse
    import os
    from pathlib import Path
    import stat
    import sys
    import time

    from .adapters.claude_gate import answer
    from .gate_server import MAX_FRAME_BYTES, canonical, decode, identifier
except BaseException:
    raise SystemExit(_blocking_failure()) from None


def run_hook(raw, *, exchange):
    try:
        payload = decode(raw)
        if (not isinstance(payload, dict) or payload.get('hook_event_name') != 'PreToolUse'
                or not identifier(payload.get('tool_use_id'))):
            raise ValueError('invalid pre-effect hook')
        response = decode(exchange(canonical(payload)))
        if response not in (answer(True), answer(False)):
            raise ValueError('invalid gate answer')
        return (0 if response == answer(True) else 2), response
    except BaseException:
        return 2, answer(False)


def private_parent(path):
    path = Path(path)
    if not path.is_absolute() or path.parent.resolve(strict=True) != path.parent:
        raise ValueError('gate path must be canonical')
    info = path.parent.stat()
    if info.st_uid != os.getuid() or stat.S_IMODE(info.st_mode) & 0o077:
        raise ValueError('gate folder must be owner-private')
    return path


def exchange_hook(raw, *, socket_path, token_file, run_id, attempt_id):
    import socket
    if not identifier(run_id) or not identifier(attempt_id):
        raise ValueError('invalid gate binding')
    socket_path, token_file = private_parent(socket_path), private_parent(token_file)
    if socket_path.parent != token_file.parent:
        raise ValueError('gate and token must share private folder')
    info = socket_path.lstat()
    if not stat.S_ISSOCK(info.st_mode) or info.st_uid != os.getuid() or stat.S_IMODE(info.st_mode) != 0o600:
        raise ValueError('unsafe gate endpoint')
    fd = os.open(token_file, os.O_RDONLY | os.O_NOFOLLOW)
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or stat.S_IMODE(info.st_mode) != 0o600:
            raise ValueError('unsafe gate token')
        token = os.read(fd, 65).decode('ascii')
        if len(token) != 64 or any(c not in '0123456789abcdef' for c in token):
            raise ValueError('invalid gate token')
    finally:
        os.close(fd)
    request = canonical({'run_id': run_id, 'attempt_id': attempt_id, 'token': token, 'hook': decode(raw)}) + b'\n'
    deadline = time.monotonic() + 600
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as client:
        client.settimeout(600)
        client.connect(str(socket_path))
        client.sendall(request)
        response = b''
        while b'\n' not in response:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise TimeoutError('gate hook timed out')
            client.settimeout(remaining)
            chunk = client.recv(min(65536, MAX_FRAME_BYTES + 1 - len(response)))
            if not chunk:
                raise ValueError('gate disconnected')
            response += chunk
            if len(response) > MAX_FRAME_BYTES:
                raise ValueError('gate reply cap')
        line, tail = response.split(b'\n', 1)
        if tail:
            raise ValueError('extra gate reply')
        return line


def main(argv=None):
    try:
        import signal
        for name in ('SIGTERM', 'SIGINT', 'SIGHUP', 'SIGQUIT'):
            if hasattr(signal, name):
                signal.signal(getattr(signal, name), _blocking_signal)
        parser = argparse.ArgumentParser(description=__doc__)
        parser.add_argument('--socket', required=True)
        parser.add_argument('--token-file', required=True)
        parser.add_argument('--run-id', required=True)
        parser.add_argument('--attempt-id', required=True)
        try:
            args = parser.parse_args(argv)
        except SystemExit as exc:
            if exc.code == 0:
                return 0
            raise
        code, response = run_hook(sys.stdin.buffer.read(MAX_FRAME_BYTES + 1), exchange=lambda raw: exchange_hook(
            raw, socket_path=args.socket, token_file=args.token_file, run_id=args.run_id, attempt_id=args.attempt_id))
        print(canonical(response).decode(), flush=True)
        return code
    except BaseException:
        return _blocking_failure()


if __name__ == '__main__':
    raise SystemExit(main())
