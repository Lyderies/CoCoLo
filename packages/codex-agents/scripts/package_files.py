"""The source file list shared by the installer and owner attestation."""

from __future__ import annotations

import os
import subprocess
from pathlib import Path


class BundleError(RuntimeError):
    """The package's source file list cannot be established."""


def bundle_files(bundle: Path) -> dict[str, Path]:
    """List index-selected working files in a clone, or all files in a download.

    A checkout has packages/codex-agents/native-package beneath its root. A
    standalone Codex package has native-package directly beneath its root.
    An unrelated repository containing a download never supplies its allowlist.
    Working-tree bytes are intentional: setup also supports testing local edits.
    """

    bundle = bundle.resolve()
    package = bundle.parent
    clone = package.parent.parent if package.parent.name == "packages" else package
    paths = bundle.rglob("*")
    if (clone / ".git").exists():
        try:
            top = subprocess.run(
                ["git", "-C", str(bundle), "rev-parse", "--show-toplevel"],
                check=True, capture_output=True, timeout=30,
            ).stdout.rstrip(b"\n")
            if Path(os.fsdecode(top)).resolve() == clone:
                listed = subprocess.run(
                    ["git", "-C", str(bundle), "ls-files", "-z", "--", "."],
                    check=True, capture_output=True, timeout=30,
                ).stdout.split(b"\0")
                if b"VERSION" not in listed:
                    raise BundleError("native package VERSION must be tracked in the clone")
                paths = (bundle / os.fsdecode(name) for name in listed if name)
        except (OSError, subprocess.SubprocessError) as exc:
            raise BundleError("cannot list tracked native package files") from exc

    files: dict[str, Path] = {}
    for path in sorted(paths):
        if ("__pycache__" in path.parts or ".cocolo-bytecode" in path.parts
                or path.name == ".DS_Store" or path == bundle / "VERSION"):
            continue
        if path.is_symlink():
            raise BundleError("native package contains a symbolic link")
        if not path.is_file():
            continue
        relative = path.relative_to(bundle).as_posix()
        if relative != ".codex/orchestration/install-manifest.json":
            files[relative] = path
    if not files:
        raise BundleError("native package contains no files")
    return files
