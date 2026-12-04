#!/usr/bin/env python3
"""The owner's protected publish gate (owner decision 1034, design A).

This file is never run from the repository. ``scripts/install-publish-hook.py`` copies it, the scanner and
the publish policy into an owner-only folder outside the repository, named by the digest of their
manifest, and installs hooks that run this copy with ``python3 -I -B -S``. On every run it checks that
folder (owner-only, nothing group- or world-writable, exactly the expected files, every file matching
the manifest, the manifest matching the digest the hook was installed with) and refuses (exit 2) on any
difference. It then runs ONLY the protected scanner with the protected policy and ``--require-denylist``:
code and policy in a checked-out candidate's working tree are never executed or read.

Usage (from the installed hooks, at the top of the repository):
    publish_gate_hook.py DIGEST pre-push REMOTE URL     ref records on stdin, as git gives a pre-push hook
    publish_gate_hook.py DIGEST range BASE..HEAD [REF]  scan a range by hand (for example a pull request
                                                        before merging it)
    publish_gate_hook.py DIGEST pre-commit              scan staged content and the commit identity
"""

from __future__ import annotations

import hashlib
import os
import re
import stat
import subprocess
import sys
from pathlib import Path

FILES = ("check_identifiers.py", "publish-policy.json", "publish_gate_hook.py")
MANIFEST = "MANIFEST"
DENYLIST_PARTS = (".config", "codex-claude-agent-orchestration", "identifier-denylist.txt")
ZERO = re.compile(r"0{40}|0{64}")
MAX_FILE_BYTES = 16 * 1024 * 1024


class Refused(Exception):
    pass


def manifest_text(contents: dict[str, bytes]) -> bytes:
    """The manifest lists each protected file's SHA-256; its own SHA-256 is the install digest."""
    return "".join(f"{hashlib.sha256(contents[name]).hexdigest()}  {name}\n" for name in FILES).encode()


def digest_of(manifest: bytes) -> str:
    return hashlib.sha256(manifest).hexdigest()


def _owner_only(path: Path, *, directory: bool) -> None:
    info = os.lstat(path)
    kind = stat.S_ISDIR(info.st_mode) if directory else stat.S_ISREG(info.st_mode)
    if not kind or info.st_uid != os.geteuid() or info.st_mode & 0o077:
        raise Refused("the protected publish gate copy is not owner-only")


def _read(path: Path) -> bytes:
    _owner_only(path, directory=False)
    with open(path, "rb") as handle:
        data = handle.read(MAX_FILE_BYTES + 1)
    if len(data) > MAX_FILE_BYTES:
        raise Refused("a protected publish gate file is too large")
    return data


def verify(copy: Path, digest: str) -> None:
    """Refuse unless ``copy`` is exactly the owner-only, digest-matching protected copy."""
    if not re.fullmatch(r"[0-9a-f]{64}", digest) or copy.name != digest:
        raise Refused("the protected publish gate copy does not match its digest")
    try:
        _owner_only(copy.parent, directory=True)
        _owner_only(copy, directory=True)
        if sorted(os.listdir(copy)) != sorted((*FILES, MANIFEST)):
            raise Refused("the protected publish gate copy does not match its digest")
        manifest = _read(copy / MANIFEST)
        contents = {name: _read(copy / name) for name in FILES}
    except FileNotFoundError:
        raise Refused("the protected publish gate copy is missing") from None
    except OSError:
        raise Refused("the protected publish gate copy cannot be read") from None
    if digest_of(manifest) != digest or manifest_text(contents) != manifest:
        raise Refused("the protected publish gate copy does not match its digest")


def _environment() -> dict[str, str]:
    env = dict(os.environ)
    if not env.get("AO_IDENTIFIER_DENYLIST"):
        try:
            env["AO_IDENTIFIER_DENYLIST"] = str(Path.home().joinpath(*DENYLIST_PARTS))
        except (RuntimeError, KeyError):
            raise Refused("the home folder is unknown, so the private term list cannot be found") from None
    return env


def scan(copy: Path, revision: str, ref: str | None, known: tuple[str, ...] = ()) -> int:
    """Run the protected scanner, always with the owner's private terms, never reading stdin."""
    command = [sys.executable, "-I", "-B", "-S", str(copy / "check_identifiers.py"),
               "--policy", str(copy / "publish-policy.json"), "--range", revision, "--require-denylist"]
    for oid in known:
        command += ["--not", oid]
    if ref is not None:
        command += ["--ref", ref]
    return subprocess.run(command, stdin=subprocess.DEVNULL, env=_environment(), check=False).returncode


def scan_staged(copy: Path) -> int:
    """Staged content and identity with ONLY the protected scanner and the owner's private terms (PG-18)."""
    command = [sys.executable, "-I", "-B", "-S", str(copy / "check_identifiers.py"),
               "--staged", "--identity", "--require-denylist"]
    return subprocess.run(command, stdin=subprocess.DEVNULL, env=_environment(), check=False).returncode


def _fetch_missing(remote: str, oid: str, serial: int) -> bool:
    """Fetch an advertised tip this clone lacks into a temporary ref, then drop the ref (PG-20).
    Returns whether it is a commit now; any fetch failure refuses (fail closed)."""
    ref = f"refs/publish-gate/tmp-{os.getpid()}-{serial}"
    try:
        fetched = subprocess.run(["git", "fetch", "--no-tags", "--quiet", "--", remote, f"+{oid}:{ref}"],
                                 stdin=subprocess.DEVNULL, capture_output=True, timeout=300, check=False)
    except (OSError, subprocess.SubprocessError):
        raise Refused("an advertised remote tip cannot be fetched, so the new commits cannot be determined") from None
    if fetched.returncode:
        raise Refused("an advertised remote tip cannot be fetched, so the new commits cannot be determined")
    subprocess.run(["git", "update-ref", "-d", ref], stdin=subprocess.DEVNULL, capture_output=True, check=False)
    return subprocess.run(["git", "cat-file", "-e", oid + "^{commit}"], stdin=subprocess.DEVNULL,
                          capture_output=True, check=False).returncode == 0


def remote_commits(remote: str) -> tuple[str, ...]:
    """Commits the remote advertises (PG-17). A tip this repository lacks is fetched first (PG-20) so what it
    reaches is excluded exactly; if the remote's refs or a tip cannot be read the push is refused: a new ref
    is never scanned against a guessed baseline."""
    try:
        listing = subprocess.run(["git", "ls-remote", "--refs", "--", remote], stdin=subprocess.DEVNULL,
                                 capture_output=True, timeout=120, check=False)
    except (OSError, subprocess.SubprocessError):
        raise Refused("the remote's refs cannot be read, so the new commits cannot be determined") from None
    if listing.returncode:
        raise Refused("the remote's refs cannot be read, so the new commits cannot be determined")
    known: set[str] = set()
    serial = 0
    for line in listing.stdout.decode("ascii", "replace").splitlines():
        oid = line.split("\t")[0]
        if not re.fullmatch(r"[0-9a-f]{40}|[0-9a-f]{64}", oid):
            raise Refused("the remote's refs cannot be read, so the new commits cannot be determined")
        have = subprocess.run(["git", "cat-file", "-e", oid + "^{commit}"], stdin=subprocess.DEVNULL,
                              capture_output=True, check=False)
        if have.returncode == 0:
            known.add(oid)
        else:
            serial += 1
            if _fetch_missing(remote, oid, serial):
                known.add(oid)
    return tuple(sorted(known))


def pre_push(copy: Path, records: str, remote: str) -> int:
    for record in records.splitlines():
        fields = record.split()
        if len(fields) != 4:
            raise Refused("malformed pre-push ref record")
        _local_ref, local_oid, remote_ref, remote_oid = fields
        if ZERO.fullmatch(local_oid):
            continue  # a deletion adds nothing
        known = remote_commits(remote) if ZERO.fullmatch(remote_oid) else ()
        status = scan(copy, f"{remote_oid}..{local_oid}", remote_ref, known)
        if status:
            return status
    return 0


def main(argv: list[str]) -> int:
    try:
        if len(argv) < 2:
            raise Refused("usage: publish_gate_hook.py DIGEST pre-push|pre-commit|range ...")
        digest, mode, rest = argv[0], argv[1], argv[2:]
        copy = Path(os.path.realpath(os.path.dirname(os.path.abspath(__file__))))
        verify(copy, digest)
        if mode == "pre-push" and len(rest) <= 2:
            return pre_push(copy, sys.stdin.read(), rest[1] if len(rest) == 2 else rest[0] if rest else "")
        if mode == "pre-commit" and not rest:
            return scan_staged(copy)
        if mode == "range" and len(rest) in (1, 2):
            return scan(copy, rest[0], rest[1] if len(rest) == 2 else None)
        raise Refused("usage: publish_gate_hook.py DIGEST pre-push|pre-commit|range ...")
    except Refused as reason:
        print(f"REFUSED: {reason}. Reinstall it from a reviewed checkout with "
              "'python3 -I scripts/install-publish-hook.py'. Nothing was scanned or pushed.", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
