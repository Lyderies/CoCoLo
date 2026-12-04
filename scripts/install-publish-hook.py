#!/usr/bin/env python3
"""Install the owner's protected publish gate once (owner decision 1034, design A).

Run it from a checkout you have reviewed:

    python3 -I scripts/install-publish-hook.py --set-hooks-path

It copies this checkout's scanner (``scripts/check_identifiers.py``), publish policy
(``scripts/publish-policy.json``) and gate runner (``scripts/publish_gate_hook.py``) into
``~/.config/codex-claude-agent-orchestration/publish-gate/<digest>/`` (owner-only, read-only, named by the
SHA-256 of a manifest of the three files) and writes owner-only hooks in ``.../publish-gate/hooks/``:

- ``pre-push`` runs ONLY that protected copy, with ``--require-denylist``; the copy is checked against its
  digest on every push, and a missing or changed copy refuses the push;
- ``pre-commit`` runs the repository's own ``.githooks/pre-commit`` (staged content and identity);
- ``scan-range BASE..HEAD`` scans a range by hand with the protected copy (for example a pull request,
  fork pull requests included, before you merge it on GitHub).

``--set-hooks-path`` points this repository's ``core.hooksPath`` at that hooks folder, so a checked-out
branch cannot replace the pre-push hook. Without it, the tracked ``.githooks/pre-push`` (enabled with
``git config core.hooksPath .githooks``) forwards to the protected hook and refuses when it is missing.
Re-run after a reviewed change to the scanner or policy; earlier copies stay until you delete them.
"""

from __future__ import annotations

import argparse
import importlib.util
import os
import shlex
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(os.path.realpath(os.path.dirname(os.path.abspath(__file__))))
GATE_PARTS = (".config", "codex-claude-agent-orchestration", "publish-gate")


def _gate_module():
    spec = importlib.util.spec_from_file_location("publish_gate_hook", HERE / "publish_gate_hook.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _write(path: Path, data: bytes, mode: int) -> None:
    """Write beside the target, then rename over it, so a hook is never half-written."""
    descriptor, temporary = tempfile.mkstemp(dir=path.parent, prefix=".install-")
    try:
        with os.fdopen(descriptor, "wb") as handle:
            handle.write(data)
        os.chmod(temporary, mode)
        os.replace(temporary, path)
    except BaseException:
        if os.path.exists(temporary):
            os.unlink(temporary)
        raise


def _private_dir(path: Path) -> None:
    path.mkdir(mode=0o700, parents=True, exist_ok=True)
    if path.is_symlink() or path.stat().st_uid != os.geteuid():
        raise SystemExit(f"REFUSED: {path} must be a folder you own, not a link.")
    os.chmod(path, 0o700)


def install(repo: Path, set_hooks_path: bool) -> int:
    gate = _gate_module()
    contents = {name: (HERE / name).read_bytes() for name in gate.FILES}
    manifest = gate.manifest_text(contents)
    digest = gate.digest_of(manifest)
    root = Path.home().joinpath(*GATE_PARTS)
    _private_dir(root)
    copy = root / digest
    if copy.exists():
        try:
            gate.verify(copy, digest)
        except gate.Refused:
            print(f"REFUSED: {copy} exists but does not match its digest; delete it and run this again.",
                  file=sys.stderr)
            return 2
    else:
        staging = Path(tempfile.mkdtemp(dir=root, prefix=".staging-"))
        for name, data in contents.items():
            _write(staging / name, data, 0o400)
        _write(staging / gate.MANIFEST, manifest, 0o400)
        os.chmod(staging, 0o500)
        os.rename(staging, copy)
        gate.verify(copy, digest)
    hooks = root / "hooks"
    _private_dir(hooks)
    runner = shlex.quote(str(copy / "publish_gate_hook.py"))
    python = shlex.quote(sys.executable)
    check = (f'[ -f {runner} ] || {{ echo "REFUSED: the protected publish gate copy is missing. Reinstall it from a '
             'reviewed checkout with \'python3 -I scripts/install-publish-hook.py\'." >&2; exit 2; }\n')
    header = "#!/bin/sh\n# Installed by scripts/install-publish-hook.py (owner decision 1034). Do not edit.\n"
    _write(hooks / "pre-push", (header + "# Runs only the protected, digest-checked publish gate copy.\n" + check
                                + f'exec {python} -I -B -S {runner} {digest} pre-push "$@"\n').encode(), 0o500)
    _write(hooks / "scan-range", (header + "# Usage: scan-range BASE..HEAD [REF], at the top of the repository.\n"
                                  + check + f'exec {python} -I -B -S {runner} {digest} range "$@"\n').encode(), 0o500)
    _write(hooks / "pre-commit", (header + "# Staged content and identity: the repository's own pre-commit hook.\n"
                                  '[ -x .githooks/pre-commit ] || { echo "REFUSED: .githooks/pre-commit is missing." '
                                  '>&2; exit 2; }\nexec .githooks/pre-commit "$@"\n').encode(), 0o500)
    if set_hooks_path:
        subprocess.run(["git", "-C", str(repo), "config", "core.hooksPath", str(hooks)], check=True)
    print(f"Installed the protected publish gate {digest[:12]} in {root}.")
    print("Every push now runs only that copy, with your private term list required "
          "(~/.config/codex-claude-agent-orchestration/identifier-denylist.txt or $AO_IDENTIFIER_DENYLIST).")
    if set_hooks_path:
        print(f"This repository's hooks now come from {hooks}.")
    else:
        print("Enable it with 'git config core.hooksPath .githooks' (forwarder) or re-run with --set-hooks-path.")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--repo", default=".", help="the repository whose hooks to point at the gate (default: here)")
    parser.add_argument("--set-hooks-path", action="store_true",
                        help="set core.hooksPath in this repository to the protected hooks folder")
    args = parser.parse_args(argv)
    os.umask(0o077)
    return install(Path(args.repo), args.set_hooks_path)


if __name__ == "__main__":
    sys.exit(main())
