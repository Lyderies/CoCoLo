#!/usr/bin/env python3
"""CoCoLo terminal entry. --plain uses only Python's standard library; users need no Go."""
import argparse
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
    if not args.install_binary and (args.plain or not (sys.stdin.isatty() and sys.stdout.isatty())):
        # S33d's stdlib fallback is imported only when selected, so the native
        # launcher/cleanup hook is usable independently in this run-ahead branch.
        try:
            from setup_wizard import terminal_plain
        except ImportError:
            print('The plain terminal fallback is not included in this build.', file=sys.stderr)
            return 1
        return terminal_plain.run(args.project, forward)
    system, machine = platform.system().lower(), platform.machine().lower()
    arch = {'aarch64': 'arm64', 'x86_64': 'amd64'}.get(machine, machine)
    target = system + '-' + arch
    binary = args.release_dir / ('cocolo-terminal-' + target)
    try:
        if args.install_binary:
            terminal_release.install(binary, args.install_binary, target)
            return 0
        release = terminal_release.read_catalogue()
        return terminal_release.execute(binary, release, target, ['--project', str(args.project), *forward])
    except (OSError, ValueError, TypeError, AttributeError) as error:
        print(f'CoCoLo terminal could not start: {error}. Use --plain for the stdlib fallback.', file=sys.stderr)
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
