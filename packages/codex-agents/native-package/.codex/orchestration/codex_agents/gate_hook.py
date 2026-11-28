"""Blocking Claude hook client. No socket or input read occurs at import."""
from __future__ import annotations
import argparse
import os
from pathlib import Path
import stat
import sys
import time

from .adapters.claude_gate import answer
from .gate_server import MAX_FRAME_BYTES, canonical, decode, identifier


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
    except Exception:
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
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--socket', required=True)
    parser.add_argument('--token-file', required=True)
    parser.add_argument('--run-id', required=True)
    parser.add_argument('--attempt-id', required=True)
    args = parser.parse_args(argv)
    code, response = run_hook(sys.stdin.buffer.read(MAX_FRAME_BYTES + 1), exchange=lambda raw: exchange_hook(
        raw, socket_path=args.socket, token_file=args.token_file, run_id=args.run_id, attempt_id=args.attempt_id))
    print(canonical(response).decode())
    return code
