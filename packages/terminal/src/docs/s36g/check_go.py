"""Run Go checks with host-tool failure shims; --sockets is for the primary outside this sandbox."""
import argparse
import os
import re
import subprocess
import time
from pathlib import Path


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--run')
    parser.add_argument('--race', action='store_true')
    parser.add_argument('--sockets', action='store_true')
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[2]
    cache = root / '.gocache'
    shims = cache / 'no-tools'
    shims.mkdir(parents=True, exist_ok=True)
    (cache / 'tmp').mkdir(exist_ok=True)
    log = cache / 'tool-calls.log'
    log.write_text('')
    for name in ('osascript', 'open', 'mdfind', 'ps', 'Terminal', 'iTerm2', 'Ghostty',
                 'claude', 'codex', 'podman', 'xdg-open'):
        path = shims / name
        path.write_text('#!/bin/sh\nprintf "%s\\n" "$0" >> "$S33C_TOOL_LOG"\nexit 88\n')
        path.chmod(0o700)
    env = dict(os.environ, GOCACHE=str(cache), GOTMPDIR=str(cache / 'tmp'), GOPROXY='off',
               GOTOOLCHAIN='local', S33C_TOOL_LOG=str(log), PATH=str(shims) + os.pathsep + os.environ['PATH'])
    command = ['go', 'test', '-timeout=240s', '-count=1']
    if args.race:
        command.append('-race')
    if not args.sockets:
        tests = (root / 'docs/s36g/socket-tests.txt').read_text().splitlines()
        command += ['-skip', '^(' + '|'.join(re.escape(name) for name in tests) + ')$']
    if args.run:
        command += ['-run', args.run]
    command.append('./...')
    started = time.monotonic()
    result = subprocess.run(command, cwd=root, env=env, check=False)
    print(f'Wall seconds: {time.monotonic() - started:.3f}')
    print('Host-tool shim attempts:', log.read_text().splitlines())
    return result.returncode


if __name__ == '__main__':
    raise SystemExit(main())
