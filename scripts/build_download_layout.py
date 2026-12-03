#!/usr/bin/env python3
"""ONE-A: lay out ONE download for ONE platform: the CoCoLo folder with that platform's terminal at the top as `cocolo`.

The release builds and the catalogue keep the names `cocolo-terminal-<target>` (terminal_release.py, terminal_launch_cleanup.py are
unchanged); only the shipped copy is named `cocolo`. It holds the very bytes the catalogue's digest names, so the terminal's own
check (by digest, not by name) and `./setup.sh` both keep working. Nothing is installed; the destination must be new or empty."""
import argparse
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from setup_wizard import terminal_release  # noqa: E402

# What a person needs in the download (tracked files only). Development material (tests, reviews, build logs, requirements
# notes) is not shipped.
SHIPPED = ('setup.sh', 'README.md', 'LICENSE', 'NOTICE', 'CHANGELOG.md', 'SECURITY.md', 'scripts', 'packages', 'docs')
NOT_SHIPPED = ('docs/requirements/', 'docs/batch-')


def shipped_files(source):
    source = Path(source)
    if (source / '.git').exists():
        listed = subprocess.run(['git', '-C', str(source), 'ls-files', '-z'], check=True, capture_output=True).stdout
        names = [item.decode() for item in listed.split(b'\0') if item]
    else:
        names = [str(path.relative_to(source)) for path in source.rglob('*') if path.is_file()]
    return sorted(name for name in names
                  if name.split('/')[0] in SHIPPED and not name.startswith(NOT_SHIPPED) and '__pycache__' not in name)


def lay_out(source, release_dir, target, destination):
    """Copy the shipped files of `source`, then the verified terminal for `target` to <destination>/cocolo (0755)."""
    source, destination = Path(source), Path(destination)
    if target not in terminal_release.TARGETS:
        raise ValueError('unknown target')
    if destination.exists() and any(destination.iterdir()):
        raise ValueError('the destination folder is not empty')
    binary = Path(release_dir) / ('cocolo-terminal-' + target)
    # Verify first: nothing is written when the binary is not the catalogue's.
    terminal_release.verified_bytes(binary, terminal_release.read_catalogue(), target)
    for name in shipped_files(source):
        origin = source / name
        if origin.is_symlink() or not origin.is_file():
            continue
        (destination / name).parent.mkdir(parents=True, exist_ok=True)
        (destination / name).write_bytes(origin.read_bytes())
        (destination / name).chmod(origin.stat().st_mode & 0o755)
    terminal_release.install(binary, destination / 'cocolo', target)
    return destination


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('release_dir', type=Path, help='folder with the four cocolo-terminal-<target> builds')
    parser.add_argument('target', choices=terminal_release.TARGETS)
    parser.add_argument('destination', type=Path)
    args = parser.parse_args()
    lay_out(Path(__file__).resolve().parent.parent, args.release_dir, args.target, args.destination)


if __name__ == '__main__':
    main()
