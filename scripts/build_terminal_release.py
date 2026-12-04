#!/usr/bin/env python3
"""Build all four terminal targets and record their digests without installing or publishing.

By default update packages/terminal/catalogue.json and its launcher source pin together.
--candidate writes review artifacts only; --repeat compares a second forced rebuild.
"""
import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from setup_wizard import terminal_release  # noqa: E402

LDFLAGS = '-s -w -buildid='


def source_commit(root):
    """Identify the repository snapshot whose source is being released."""
    commit = subprocess.check_output(['git', '-C', str(root), 'rev-parse', 'HEAD'], text=True).strip()
    if not re.fullmatch(r'[0-9a-f]{40}', commit):
        raise ValueError('terminal source must be pinned to a full repository commit')
    # A release must describe committed source, never silently include working-tree edits.
    changed = subprocess.check_output([
        'git', '-C', str(root), 'status', '--porcelain', '--untracked-files=all', '--', 'packages/terminal/src',
    ], text=True)
    if changed:
        raise ValueError('commit packages/terminal/src before building a release')
    return commit


def _write(path, data):
    """Replace a generated file without exposing a partial document."""
    descriptor, temporary = tempfile.mkstemp(prefix='.' + path.name + '-', dir=path.parent)
    try:
        with os.fdopen(descriptor, 'wb') as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
            os.fchmod(stream.fileno(), 0o644)
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def build_release(root, output, *, go='go', candidate=False, repeat=False):
    root, output = Path(root).resolve(), Path(output).resolve()
    source = root / 'packages/terminal/src'
    if output == source or source in output.parents:
        raise ValueError('release output must be outside the terminal source tree')
    commit = source_commit(root)
    environment = dict(os.environ, GOTOOLCHAIN='local', CGO_ENABLED='0', GOFLAGS='-mod=readonly',
                       GOWORK='off', GOENV='off', GOEXPERIMENT='', GOAMD64='v1', GOARM64='v8.0')
    version = subprocess.check_output([go, 'env', 'GOVERSION'], cwd=source, env=environment, text=True).strip()
    if version != 'go' + terminal_release.GO_VERSION:
        raise ValueError('release build requires Go ' + terminal_release.GO_VERSION)
    modules = {name: (source / name).read_bytes() for name in ('go.mod', 'go.sum')}
    subprocess.run([go, 'mod', 'verify'], cwd=source, env=environment, check=True)
    release = json.loads((root / 'packages/terminal/catalogue.json').read_text())
    if release.get('source_repository') != terminal_release.SOURCE_REPOSITORY:
        raise ValueError('catalogue must name this repository and terminal source path')
    pins = root / 'scripts/setup_wizard/terminal_release.py'
    pin_text = pins.read_text()
    updated_pins, count = re.subn(r"(?m)^SOURCE_COMMIT = '[0-9a-f]{40}'$", "SOURCE_COMMIT = '" + commit + "'", pin_text)
    if count != 1:
        raise ValueError('expected exactly one reviewed launcher source pin')
    output.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='.terminal-repeat-', dir=output) as second:
        for target in terminal_release.TARGETS:
            goos, goarch = target.split('-')
            target_env = dict(environment, GOOS=goos, GOARCH=goarch)
            name = 'cocolo-terminal-' + target
            command = [go, 'build', '-trimpath', '-buildvcs=false', '-ldflags=' + LDFLAGS]
            subprocess.run([*command, '-o', str(output / name), '.'], cwd=source, env=target_env, check=True)
            if repeat:
                subprocess.run([*command, '-a', '-o', str(Path(second) / name), '.'], cwd=source, env=target_env, check=True)
                if (output / name).read_bytes() != (Path(second) / name).read_bytes():
                    raise ValueError('terminal build is not reproducible: ' + target)
    if any((source / name).read_bytes() != data for name, data in modules.items()):
        raise ValueError('release build changed pinned Go modules')
    release.update(terminal_release.catalogue(output, commit))
    release['status'] = 'pending owner review of release build'
    data = (json.dumps(release, indent=2) + '\n').encode()
    _write(output / 'catalogue.candidate.json', data)
    sums = ''.join(hashlib.sha256((output / row['file']).read_bytes()).hexdigest() + '  ' + row['file'] + '\n'
                   for row in release['binaries'].values())
    _write(output / 'SHA256SUMS', sums.encode())
    if not candidate:
        # Both remain reviewed package files; committing/publishing is a separate owner step.
        _write(pins, updated_pins.encode())
        _write(root / 'packages/terminal/catalogue.json', data)
    return release


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('output', type=Path, help='directory for four binaries, SHA256SUMS and candidate catalogue')
    parser.add_argument('--go', default='go', help='Go executable (must be version 1.27.4)')
    parser.add_argument('--candidate', action='store_true', help='leave the reviewed package catalogue and launcher pin unchanged')
    parser.add_argument('--repeat', action='store_true', help='force a second build and compare every binary')
    args = parser.parse_args()
    build_release(Path(__file__).resolve().parents[1], args.output, go=args.go, candidate=args.candidate, repeat=args.repeat)


if __name__ == '__main__':
    main()
