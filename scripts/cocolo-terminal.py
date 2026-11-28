#!/usr/bin/env python3
"""CoCoLo terminal entry. --plain uses only Python's standard library; users need no Go."""
import argparse
import json
import os
import platform
import sys
from pathlib import Path

# Isolated Python intentionally excludes the script directory.
sys.path.insert(0, str(Path(__file__).resolve().parent))
from setup_wizard import terminal_release  # noqa: E402


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--plain', action='store_true')
    parser.add_argument('--project', type=Path, default=Path.cwd())
    parser.add_argument('--release-dir', type=Path, default=Path(__file__).resolve().parents[1] / 'terminal-release')
    parser.add_argument('--install-binary', type=Path, help='atomically install the verified platform binary here')
    args, forward = parser.parse_known_args(argv)
    if args.plain:
        # A read-only snapshot, with no subprocess, dependency or provider CLI.
        manifest = args.project / '.codex/orchestration/install-manifest.json'
        try:
            version = json.loads(manifest.read_text()).get('version', 'unknown')
            print('CoCoLo — installed version', version)
        except (OSError, ValueError):
            print('CoCoLo — not installed in this project')
        print('Plain mode: read-only. Start the core and use the terminal release for live screens.')
        return 0
    system, machine = platform.system().lower(), platform.machine().lower()
    arch = {'aarch64': 'arm64', 'x86_64': 'amd64'}.get(machine, machine)
    target = system + '-' + arch
    binary = args.release_dir / ('cocolo-terminal-' + target)
    try:
        release = terminal_release.read_catalogue(args.release_dir / 'catalogue.json')
        if args.install_binary:
            terminal_release.install(binary, args.install_binary, release, target)
            return 0
        terminal_release.verified_bytes(binary, release, target)
        os.execv(binary, [str(binary), '--project', str(args.project), *forward])
    except (OSError, ValueError, TypeError, AttributeError) as error:
        print(f'CoCoLo terminal could not start: {error}. Use --plain for the stdlib fallback.', file=sys.stderr)
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
