"""Foreground native terminal process boundary, separate from setup/install wizard commands.

The catalogue verifier supplies the private binary path. Inherit the real descriptors and lease;
never capture output or input. Kept outside setup_wizard because its audited process builders
accept isolated Python/Git commands only, while this process is the verified native terminal.
"""
from pathlib import Path
import subprocess


def run(binary, arguments, lease):
    script = Path(__file__).resolve().parents[1] / 'setup.sh'
    argv = [str(binary), '--setup-script', str(script), *arguments]
    return subprocess.run(argv, check=False, pass_fds=(lease,)).returncode
