"""Read-only payload executed in the disposable proxy, never on the owner host."""
import hashlib
import json
import os
from pathlib import Path
import sys


def read(kind):
    if kind == 'status':
        return dict(line.split(':', 1) for line in Path('/proc/1/status').read_text().splitlines() if ':' in line)
    if kind == 'identity':
        stat = Path('/proc/1/stat').read_text()
        start = stat[stat.rfind(')') + 2:].split()[19]
        policy = hashlib.sha256(Path('/tmp/cocolo-egress/policy.json').read_bytes()).hexdigest()
        command = hashlib.sha256(Path('/proc/1/cmdline').read_bytes()).hexdigest()
        return [start + ':' + command, policy, os.readlink('/proc/1/ns/pid')]
    if kind in ('memory', 'pids'):
        # cgroup v2, with either a private cgroup namespace root or the full path.
        rows = Path('/proc/1/cgroup').read_text().splitlines()
        paths = [row[3:] for row in rows if row.startswith('0::/')]
        if len(paths) != 1 or '..' in Path(paths[0]).parts:
            raise ValueError('proxy cgroup v2 identity unavailable')
        root = Path('/sys/fs/cgroup') / paths[0].lstrip('/')
        return (root / ('memory.max' if kind == 'memory' else 'pids.max')).read_text().strip()
    raise ValueError('unknown proxy evidence read')


if __name__ == '__main__':
    print(json.dumps(read(sys.argv[1])))
