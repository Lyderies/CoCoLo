"""TERM-1: stdlib, read-only core event stream, one flushed line per change."""
import json
import os
import socket
import stat
import struct
import sys
from pathlib import Path


class Core:
    def __init__(self, path):
        # Match the Go client's local-only boundary before sending any token.
        path = Path(path).resolve()
        current = path.parent
        while True:
            info = current.stat()
            if info.st_uid not in (0, os.getuid()) or (info.st_mode & 0o022 and not info.st_mode & stat.S_ISVTX):
                raise ValueError('core socket folder is not private')
            if current == current.parent:
                break
            current = current.parent
        info = path.lstat()
        if not stat.S_ISSOCK(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o022:
            raise ValueError('core socket is not private')
        self.connection = socket.socket(socket.AF_UNIX)
        try:
            self.connection.settimeout(3)
            self.connection.connect(str(path))
            if hasattr(self.connection, 'getpeereid'):
                uid, _ = self.connection.getpeereid()
            elif sys.platform == 'darwin':
                # LOCAL_PEERCRED (xucred), effective uid after version (uint32).
                uid = struct.unpack_from('=I', self.connection.getsockopt(0, 1, 76), 4)[0]
            else:
                _, uid, _ = struct.unpack('3i', self.connection.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12))
            if uid != os.getuid():
                raise ValueError('core peer belongs to another user')
            self.reader = self.connection.makefile('rb')
            self.number = 0
        except BaseException:
            self.connection.close()
            raise

    def read(self):
        line = self.reader.readline(1048577)
        if not line or len(line) > 1048576 or not line.endswith(b'\n'):
            raise ValueError('core stream closed or exceeded its line limit')
        return json.loads(line)

    def call(self, method, params):
        self.number += 1
        self.connection.sendall((json.dumps({'jsonrpc': '2.0', 'id': self.number, 'method': method, 'params': params}) + '\n').encode())
        response = self.read()
        if response.get('jsonrpc') != '2.0' or response.get('id') != self.number or response.get('error'):
            raise ValueError('core refused the stream request')
        return response.get('result', {})

    def events(self):
        self.connection.settimeout(None)  # stays subscribed until interrupted or disconnected
        while True:
            notification = self.read()
            if notification.get('method') == 'events.event':
                yield notification['params']

    def close(self):
        self.reader.close()
        self.connection.close()


def stream(core, output):
    last = -1
    try:
        core.call('events.subscribe', {})
        for event in core.events():
            sequence = event.get('seq')
            if not isinstance(sequence, int) or sequence <= last:
                continue
            last = sequence
            summary = event.get('data', {}).get('summary', '')
            line = str(event.get('kind', 'change')) + (': ' + str(summary) if summary else '')
            # Strip all control characters, including terminal escapes and embedded newlines.
            print(' '.join(''.join(c if c.isprintable() else ' ' for c in line).split()), file=output, flush=True)
    except KeyboardInterrupt:
        return 0
    return 0


def run(project, arguments):
    def option(name, default):
        return arguments[arguments.index(name) + 1] if name in arguments else default
    path = option('--socket', os.environ.get('COCOLO_CORE_SOCKET'))
    if not path:
        print('CoCoLo — not installed or core not running; supply --socket to stream changes.', flush=True)
        return 0
    core = None
    try:
        core = Core(path)
        token_file = option('--token-file', None)
        token = Path(token_file).read_text().strip() if token_file else os.environ.get('COCOLO_TOKEN', '')
        core.call('initialize', {'protocol': '1.0', 'token': token})
        return stream(core, sys.stdout)
    except (OSError, ValueError, IndexError, KeyError, TypeError):
        print('CoCoLo — cannot read the core change stream; check the socket and read token.', file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        return 0
    finally:
        if core is not None:
            core.close()
