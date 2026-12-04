#!/usr/bin/env python3
"""Block personal and machine identifiers from entering this public repository.

Findings report only a category, path and line, never the matched text, so CI logs
cannot leak a denylisted value. A path that itself holds a value (an identifier, a denylisted
term, a control or format character, or bytes that are not valid UTF-8) is printed as ``[redacted]``,
and no error message ever names a file. A listed file that cannot be read, a path that leaves the
project, a link above a listed file, a pipe, socket or device, a repository whose configuration moves
its work tree, a run from a subdirectory and an oversize file list are all refusals (exit 2), never a
smaller scan. Owner-specific terms live in a private denylist file
outside the repository (one term per line, ``#`` comments allowed):

- ``$AO_IDENTIFIER_DENYLIST`` when set, otherwise
- ``~/.config/codex-claude-agent-orchestration/identifier-denylist.txt``.

Usage:
    check_identifiers.py                 scan tracked files plus untracked files that are not ignored
                                         (the git file manifest; refuses when git cannot produce it, and
                                         refuses to run anywhere but the top of the repository)
    check_identifiers.py --staged        scan staged content (pre-commit)
    check_identifiers.py --identity      check the configured commit identity
    check_identifiers.py --commits REV   check author/committer emails reachable from REV
    check_identifiers.py --range A..B    scan every commit's added lines, raw-evidence additions, messages
                                         and identities, and an annotated tag at B (an all-zero A means all
                                         history reachable from B for a new ref)
        [--ref NAME ...]                 also scan the ref names being published
        [--policy PATH]                  the publish policy (default scripts/publish-policy.json in the
                                         current directory; the protected pre-push gate passes its own copy)
        [--require-denylist]             refuse unless $AO_IDENTIFIER_DENYLIST names a file with private terms
        [--general-only]                 read no private term list (CI, which holds no secret)
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import threading
import unicodedata
from collections.abc import Callable
from dataclasses import dataclass
from fnmatch import fnmatchcase
from pathlib import Path

MAX_BYTES = 2 * 1024 * 1024
MAX_MANIFEST_BYTES = 16 * 1024 * 1024  # the same bound the QA host puts on the list it hands over
MAX_DENYLIST_BYTES = 1024 * 1024
GIT_SECONDS = 120
DEFAULT_DENYLIST_PARTS = (".config", "codex-claude-agent-orchestration", "identifier-denylist.txt")

# Where /Users or /home may start: not inside another path or word, but also right after a file URL
# scheme (a file URL) and after the macOS data-volume prefix (/System/Volumes/Data).
HOME_ROOT = r"(?:(?<![\w/])|(?<=file://)|(?<=/System/Volumes/Data))"
PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("macos-temp-path", re.compile(r"/var/folders/[A-Za-z0-9_-]{2}/[A-Za-z0-9_-]{16,}(?![A-Za-z0-9_-])")),
    ("home-path", re.compile(rf"{HOME_ROOT}/Users/(?!Shared\b)[A-Za-z0-9._-]+")),
    ("home-path", re.compile(rf"{HOME_ROOT}/home/[A-Za-z0-9._-]+")),
    ("home-path", re.compile(r"\b[A-Za-z]:\\+Users\\+[A-Za-z0-9._-]+", re.IGNORECASE)),
    ("hostname", re.compile(r"\b[A-Za-z0-9-]+\.local\b(?!\.)")),
    ("hostname", re.compile(r"\b[A-Za-z0-9]+-MacBook(?:-[A-Za-z0-9]+)*\b")),
    # A match starts only at a local-part boundary (linear time on long lines), may carry leading marks, and needs a letter or digit, so a diff marker before a decorator line (a plus sign, then the decorator) is not an address,
    # and an address after a marker (+alice@...) is matched from its first letter (R0886-S2 combined with the publish gate).
    ("email", re.compile(r"(?<![A-Za-z0-9._%+-])[._%+-]*[A-Za-z0-9][A-Za-z0-9._%+-]*@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")),
)
ALLOWED_EMAILS = (
    re.compile(r"^\d+\+[A-Za-z0-9-]+@users\.noreply\.github\.com$"),
    re.compile(r"^noreply@github\.com$"),
    re.compile(r"^noreply@anthropic\.com$"),
    re.compile(r"^[A-Za-z0-9._%+-]+@example\.(?:com|org|net)$"),
    re.compile(r"^[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]*\.(?:invalid|test|example|localhost)$"),
    re.compile(r"^[A-Za-z0-9._-]+@openssh\.com$"),  # SSH key-type names, not mailboxes
)
# Obvious placeholder account names in documentation and evidence (/Users/x, /home/user). The exemption is
# exact: the whole path component must be one of these lower-case tokens, so "User", "X", "User Smith" and
# a name that merely starts with a token are all findings. A token counts as a whole component only when the
# next character ends it. A path separator, the end of the line and the characters Windows forbids in an
# account name (a double quote, ``<``, ``>``, ``:``) always end it. A character that is legal inside a name
# (an apostrophe, backquote, bracket, comma, semicolon) ends it only as prose punctuation: when what
# follows is the end of the line, a space or more punctuation, never more name (``user'smith`` is an
# account). Anything else, including a space or a non-ASCII letter, might continue a real account name.
ALLOWED_HOME_NAMES = frozenset({"x", "user", "you", "name", "username", "yourname", "example"})
COMPONENT_END = frozenset("/\\\"<>:")
PROSE_PUNCTUATION = frozenset("'`)]},;")
AFTER_PROSE = frozenset(" \t'`)]},;:!?\"<>")
REDACTED = "[redacted]"
# Command-line git, run with no user or system configuration so every machine lists the same files.
GIT_LIST_ARGS = ("ls-files", "-z", "--cached", "--others", "--exclude-per-directory=.gitignore")
MANIFEST_ENVIRONMENT = "AO_QA_FILE_MANIFEST"
# Project namespaces that look like mDNS hostnames but identify no machine; "events.local" is the tail of the kernel's
# cgroup v2 files memory.events.local and pids.events.local (S29a).
ALLOWED_HOSTNAMES = frozenset({"codex-agents.local", "claude-agents.local", "events.local"})


@dataclass(frozen=True)
class Finding:
    category: str
    location: str

    def __str__(self) -> str:
        return f"{self.location}: {self.category}"


class ScanRefused(Exception):
    """The scan cannot be done as specified; it refuses rather than scan fewer files."""


def _terms(text: str) -> tuple[str, ...]:
    terms = (line.strip() for line in text.splitlines())
    return tuple(term.casefold() for term in terms if term and not term.startswith("#"))


def load_denylist(path: Path | None = None) -> tuple[str, ...]:
    """Return lower-cased private terms; a missing file yields no terms, an unreadable one refuses."""

    if path is None:
        configured = os.environ.get("AO_IDENTIFIER_DENYLIST")
        if configured:
            path = Path(configured)
        else:
            try:  # QA's sandbox has no home folder; it is handed AO_IDENTIFIER_DENYLIST instead
                path = Path.home().joinpath(*DEFAULT_DENYLIST_PARTS)
            except (RuntimeError, KeyError):
                raise ScanRefused("the home folder is unknown, so the private denylist cannot be found") from None
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return ()
    except (OSError, UnicodeError):
        raise ScanRefused("the private denylist exists but cannot be read") from None
    return _terms(text)


def load_required_denylist() -> tuple[str, ...]:
    """The denylist the QA host provisioned, and nothing else.

    QA has no home folder, and the host writes the owner's denylist (an empty file when the owner has none)
    and names it in ``$AO_IDENTIFIER_DENYLIST``. Unset, missing, oversize, unreadable or not UTF-8 is a
    refusal: falling back to a default location, or to no terms, would scan with a weaker list than CI.
    """

    configured = os.environ.get("AO_IDENTIFIER_DENYLIST")
    if not configured:
        raise ScanRefused("the host supplied no private denylist; QA must not scan without the owner's terms")
    try:
        with open(configured, "rb") as handle:
            data = handle.read(MAX_DENYLIST_BYTES + 1)
        if len(data) > MAX_DENYLIST_BYTES:
            raise ScanRefused("the private denylist supplied by the host is too large")
        return _terms(data.decode("utf-8"))
    except (OSError, UnicodeError):
        raise ScanRefused("the private denylist supplied by the host cannot be read") from None


def email_allowed(address: str) -> bool:
    address = address.lstrip("._%+-")  # a match may start at a diff marker or punctuation before the local part
    return any(pattern.fullmatch(address) for pattern in ALLOWED_EMAILS)


def _placeholder_home(match: re.Match[str], line: str, strict: bool = False) -> bool:
    """True only for an exact, lower-case placeholder token that is a whole path component.

    ``strict`` is for file names, which have no prose around them: only a separator or the end ends the token.
    """

    if re.split(r"[\\/]+", match.group(0))[-1] not in ALLOWED_HOME_NAMES:
        return False
    following = line[match.end():match.end() + 1]
    if following == "" or following in COMPONENT_END:
        return True
    if strict:
        return False
    if following in PROSE_PUNCTUATION:
        # The whole run of prose punctuation must be followed by the end, a space or a separator, never more name.
        rest = line[match.end() + 1:].lstrip("'`)]},;")
        return rest == "" or rest[0] in AFTER_PROSE or (rest[0] == "." and rest[1:2] in ("", " ", "\t"))
    return False


def scan_text(text: str, location: str, denylist: tuple[str, ...], strict: bool = False) -> list[Finding]:
    findings = []
    for number, line in enumerate(text.splitlines(), start=1):
        where = f"{location}:{number}"
        for category, pattern in PATTERNS:
            for match in pattern.finditer(line):
                if category == "email" and email_allowed(match.group(0)):
                    continue
                if category == "hostname" and match.group(0).casefold() in ALLOWED_HOSTNAMES:
                    continue
                if category == "home-path" and _placeholder_home(match, line, strict):
                    continue
                findings.append(Finding(category, where))
        folded = line.casefold()
        if any(term in folded for term in denylist):
            findings.append(Finding("denylisted-term", where))
    return findings


def _git_environment() -> dict[str, str]:
    """No GIT_* variables and no user or system git configuration: the same file list on every machine."""

    environment = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    environment.update({
        "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": os.devnull, "GIT_OPTIONAL_LOCKS": "0",
        "GIT_TERMINAL_PROMPT": "0", "xcrun_nocache": "1",
    })
    return environment


# Repository-local settings that change which files git lists: ignore rules are matched case-sensitively
# whatever a checkout's own config says, so every machine lists what a case-sensitive CI checkout lists.
GIT_FIXED_CONFIG = ("-c", "core.fsmonitor=false", "-c", "core.untrackedCache=false", "-c", "core.ignorecase=false")


def _within(path: str, parent: str) -> bool:
    return path == parent or path.startswith(parent.rstrip(os.sep) + os.sep)


def _git_executable(project: Path | None) -> str:
    """The git on PATH, ignoring relative entries and entries inside the project (project code could plant one)."""

    entries = [entry for entry in os.environ.get("PATH", os.defpath).split(os.pathsep) if os.path.isabs(entry)]
    if project is not None:
        top = os.path.realpath(project)
        entries = [entry for entry in entries if not _within(os.path.realpath(entry), top)]
    git = shutil.which("git", path=os.pathsep.join(entries))
    if git is None:
        raise ScanRefused("git is unavailable, so the files to scan cannot be listed")
    return git


def _run_git(
    args: tuple[str | bytes, ...], *, root: Path | None, limit: int, hardened: bool = True,
) -> tuple[int, bytes, bool]:
    """Run git; return (exit status, at most ``limit`` bytes of output, whether there was more).

    Never raises anything that names an argument: every failure is a fixed ScanRefused message. The
    ``hardened`` runs (the file list) use no user or system configuration and no GIT_* variables; the
    staged and commit checks keep the caller's environment, which a pre-commit hook relies on.
    """

    command: list[str | bytes] = [_git_executable(root), *(GIT_FIXED_CONFIG if hardened else ())]
    if root is not None:
        command += ["-C", str(root)]
    command += args
    try:
        process = subprocess.Popen(
            command, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, stdin=subprocess.DEVNULL,
            env=_git_environment() if hardened else None,
        )
    except (OSError, ValueError):
        raise ScanRefused("git could not be run") from None
    expired = threading.Event()

    def expire() -> None:
        expired.set()
        process.kill()

    timer = threading.Timer(GIT_SECONDS, expire)
    timer.start()
    try:
        data = process.stdout.read(limit + 1)
        over = len(data) > limit
        if over:
            process.kill()
        process.wait()
    except OSError:
        process.kill()
        raise ScanRefused("git output could not be read") from None
    finally:
        timer.cancel()
        process.stdout.close()
    if expired.is_set():
        raise ScanRefused("git took too long")
    return process.returncode, data[:limit], over


def parse_manifest(data: bytes) -> list[bytes]:
    """NUL-separated git path names to a sorted, de-duplicated list; entries ending in ``/`` are nested repositories."""

    return sorted({name for name in data.split(b"\0") if name and not name.endswith(b"/")})


def git_manifest(root: Path) -> list[bytes]:
    """The one file list every identifier scan uses, straight from git: tracked files (even when an
    ignore rule names them) plus untracked files that no ``.gitignore`` ignores.

    Only ``.gitignore`` files count (not ``.git/info/exclude`` or a global ignore file), so a clean
    checkout in CI lists exactly what QA lists. Refuses when git cannot produce the list, when the
    repository's configuration puts its work tree somewhere other than ``root``, or when the list is
    larger than the bound the QA host applies.
    """

    status, data, over = _run_git(("rev-parse", "--show-toplevel"), root=root, limit=65_536)
    if status != 0 or over or os.path.realpath(os.fsdecode(data).strip()) != os.path.realpath(root):
        raise ScanRefused("the project is not the top of its git work tree, so the files to scan cannot be listed")
    status, data, over = _run_git(GIT_LIST_ARGS, root=root, limit=MAX_MANIFEST_BYTES)
    if over:
        raise ScanRefused("the git file list is larger than the scan allows")
    if status != 0:
        raise ScanRefused("git could not list the files to scan (not a repository?)")
    return parse_manifest(data)


def read_manifest(path: Path) -> list[bytes]:
    try:
        with open(path, "rb") as handle:
            data = handle.read(MAX_MANIFEST_BYTES + 1)
    except OSError:
        raise ScanRefused("the file manifest supplied by the host cannot be read") from None
    if len(data) > MAX_MANIFEST_BYTES:
        raise ScanRefused("the file manifest supplied by the host is larger than the scan allows")
    return parse_manifest(data)


def manifest_from_environment() -> list[bytes]:
    """The manifest the QA host wrote from git before the sandbox started (QA cannot run git itself)."""

    configured = os.environ.get(MANIFEST_ENVIRONMENT)
    if not configured:
        raise ScanRefused("the host supplied no git file manifest; QA must not scan a smaller set of files")
    return read_manifest(Path(configured))


def _decode(data: bytes) -> str | None:
    if len(data) > MAX_BYTES or b"\0" in data:
        return None
    return data.decode("utf-8", errors="replace")


def list_scan_files(root: Path, *, manifest: list[bytes] | None = None) -> list[str]:
    """Display form of the scan manifest (git's when none is given); for tests and reporting."""

    return [os.fsdecode(name) for name in (git_manifest(root) if manifest is None else manifest)]


def _display_name(raw: bytes, denylist: tuple[str, ...]) -> str:
    """The path as printed: itself only if it is valid UTF-8, passes the scan and holds no control,
    format, surrogate or unassigned character (which could hide or reorder what is printed)."""

    try:
        name = raw.decode("utf-8")
    except UnicodeDecodeError:
        return REDACTED
    if any(unicodedata.category(ch)[0] == "C" for ch in name) or scan_text(name, "", denylist, strict=True):
        return REDACTED
    return name


def _scan_named(raw: bytes, content: Callable[[], bytes | None], denylist: tuple[str, ...]) -> list[Finding]:
    """Scan one listed path: its name, then its text. A name that is not valid UTF-8 is a finding."""

    name = os.fsdecode(raw)
    findings: list[Finding] = []
    try:
        raw.decode("utf-8")
    except UnicodeDecodeError:
        findings.append(Finding("non-utf8-name", f"{REDACTED}:0"))
    display = _display_name(raw, denylist)
    findings.extend(Finding(f.category, f"{REDACTED}:0") for f in scan_text(name, "", denylist, strict=True))
    data = content()
    if data is not None and (text := _decode(data)) is not None:
        findings.extend(scan_text(text, display, denylist))
    return findings


def _unsafe() -> ScanRefused:
    return ScanRefused("a listed file cannot be read safely (unreadable, replaced, below a link, or not a plain file)")


def _read_all(descriptor: int) -> bytes:
    chunks: list[bytes] = []
    total = 0
    while total <= MAX_BYTES:
        chunk = os.read(descriptor, MAX_BYTES + 1 - total)
        if not chunk:
            break
        chunks.append(chunk)
        total += len(chunk)
    return b"".join(chunks)


def _read_listed(root_descriptor: int, raw: bytes) -> bytes | None:
    """The content of one listed path, or its link target text; None when only its name can be scanned.

    The path is walked one component at a time from the project's directory descriptor, and no
    component is ever followed through a link. A path that is gone (a deleted file) or is a directory (a
    submodule) has only its name scanned. Everything else that cannot be read exactly as listed is a refusal:
    an unreadable or replaced file, a link above the file, a pipe, socket or device.
    """

    parts = raw.split(b"/")
    if raw.startswith(b"/") or any(part in (b"", b".", b"..") for part in parts):
        raise ScanRefused("a listed path is not a plain path inside the project")
    opened: list[int] = []
    flags = os.O_RDONLY | getattr(os, "O_CLOEXEC", 0)
    try:
        current = root_descriptor
        for part in parts[:-1]:
            try:
                current = os.open(part, flags | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=current)
            except FileNotFoundError:
                return None
            opened.append(current)
        leaf = parts[-1]
        try:
            info = os.stat(leaf, dir_fd=current, follow_symlinks=False)
        except FileNotFoundError:
            return None
        if stat.S_ISLNK(info.st_mode):
            return os.readlink(leaf, dir_fd=current)
        if stat.S_ISDIR(info.st_mode):
            return None
        if not stat.S_ISREG(info.st_mode):
            raise _unsafe()
        descriptor = os.open(leaf, flags | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=current)
        opened.append(descriptor)
        held = os.fstat(descriptor)
        if not stat.S_ISREG(held.st_mode) or (held.st_dev, held.st_ino) != (info.st_dev, info.st_ino):
            raise _unsafe()
        return _read_all(descriptor)
    except OSError:
        raise _unsafe() from None
    finally:
        for descriptor in opened:
            os.close(descriptor)


def scan_tree(root: Path, denylist: tuple[str, ...], *, manifest: list[bytes] | None = None) -> list[Finding]:
    """Scan every file in the manifest (git's own list when none is given).

    A symbolic link is never followed: its name and its target text are scanned. A listed path that
    does not exist or is a directory (a deleted file, a submodule) has only its name scanned; any other
    path that cannot be read exactly as listed refuses the whole scan (see ``_read_listed``).
    """

    names = git_manifest(root) if manifest is None else manifest
    try:
        root_descriptor = os.open(root, os.O_RDONLY | os.O_DIRECTORY | getattr(os, "O_CLOEXEC", 0))
    except OSError:
        raise ScanRefused("the project directory cannot be opened") from None
    try:
        findings: list[Finding] = []
        for raw in names:
            findings.extend(_scan_named(raw, lambda raw=raw: _read_listed(root_descriptor, raw), denylist))
        return findings
    finally:
        os.close(root_descriptor)


def scan_paths(staged: bool, denylist: tuple[str, ...]) -> list[Finding]:
    if not staged:
        return scan_tree(Path.cwd(), denylist)
    # Staged content: names and modes from the index. A submodule (mode 160000) has no blob to read here,
    # so only its name is scanned.
    status, data, over = _run_git(
        ("diff", "--cached", "--raw", "-z", "--no-renames", "--diff-filter=ACMR"),
        root=None, limit=MAX_MANIFEST_BYTES, hardened=False,
    )
    if status != 0 or over:
        raise ScanRefused("git could not list the staged files")
    fields = data.split(b"\0")
    findings: list[Finding] = []
    for meta, raw in zip(fields[0::2], fields[1::2]):
        modes = meta.lstrip(b":").split(b" ")
        if len(modes) < 2 or not raw:
            raise ScanRefused("git listed the staged files in an unexpected form")

        def staged_blob(raw: bytes = raw) -> bytes:
            code, blob, over = _run_git(("show", b":" + raw), root=None, limit=MAX_BYTES + 1, hardened=False)
            if code != 0 and not over:
                raise ScanRefused("a staged file could not be read")
            return blob

        findings.extend(_scan_named(raw, (lambda: None) if modes[1] == b"160000" else staged_blob, denylist))
    return findings


def check_person(name: str, email: str, role: str, denylist: tuple[str, ...]) -> list[Finding]:
    findings = []
    if not email_allowed(email):
        findings.append(Finding("non-noreply-email", role))
    if any(term in f"{name} {email}".casefold() for term in denylist):
        findings.append(Finding("denylisted-term", role))
    return findings


def check_identity(denylist: tuple[str, ...]) -> list[Finding]:
    def config(key: str) -> str:
        result = subprocess.run(["git", "config", key], capture_output=True, text=True)
        return result.stdout.strip()

    return check_person(config("user.name"), config("user.email"), "git config user", denylist)


def check_commits(revision: str, denylist: tuple[str, ...]) -> list[Finding]:
    status, data, over = _run_git(
        ("log", "--format=%H%x00%an%x00%ae%x00%cn%x00%ce", revision),
        root=None, limit=MAX_MANIFEST_BYTES, hardened=False,
    )
    if status != 0 or over:
        raise ScanRefused("git could not list the commits to check")
    log = data.decode("utf-8", "replace")
    findings = []
    for line in filter(None, log.splitlines()):
        commit, author, author_email, committer, committer_email = line.split("\0")
        findings += check_person(author, author_email, f"commit {commit[:12]} author", denylist)
        findings += check_person(committer, committer_email, f"commit {commit[:12]} committer", denylist)
    return findings


def _range_git(*args: str | bytes) -> bytes:
    """Bounded, configuration-independent reads; replacement objects cannot hide history."""
    status, data, over = _run_git(
        ('--no-replace-objects', '--literal-pathspecs', *args), root=Path.cwd(), limit=MAX_MANIFEST_BYTES,
    )
    if status != 0 or over:
        raise ScanRefused('git could not completely list or read the publish range')
    return data


def _commit_oid(revision: str) -> str:
    data = _range_git('rev-parse', '--verify', '--end-of-options', revision + '^{commit}').strip()
    if not re.fullmatch(rb'[0-9a-f]{40}|[0-9a-f]{64}', data):
        raise ScanRefused('git did not resolve a publish range endpoint')
    return data.decode('ascii')


@dataclass(frozen=True)
class PublishPolicy:
    forbidden_additions: tuple[str, ...]
    forbidden_added_lines: tuple[re.Pattern[str], ...]
    transcript_added_lines: tuple[re.Pattern[str], ...] = ()
    transcript_allowlist: tuple[str, ...] = ()

    def transcript_lines_for(self, raw_path: bytes) -> tuple[re.Pattern[str], ...]:
        """Test-run transcript lines are refused in every file except the explicit allowlist (PG-19)."""
        path = os.fsdecode(raw_path).casefold()
        if any(fnmatchcase(path, pattern.casefold()) for pattern in self.transcript_allowlist):
            return ()
        return self.transcript_added_lines

    def matches(self, raw_path: bytes) -> bool:
        """Raw-evidence paths match regardless of case (RED.txt, RUN.TXT; decision 1034 C4)."""
        path = os.fsdecode(raw_path).casefold()
        return any(fnmatchcase(path, pattern.casefold()) for pattern in self.forbidden_additions)


DEFAULT_POLICY = Path('scripts/publish-policy.json')


def load_publish_policy(path: Path = DEFAULT_POLICY) -> PublishPolicy:
    """Exceptions inventory legacy files; they never exempt re-additions.

    By default the policy is read from the working tree the scanner runs in: CI runs the scanner in a
    trusted default-branch checkout. The owner's protected pre-push gate passes ``--policy`` with its own
    digest-checked copy, so a checked-out candidate's edits to this file cannot narrow either scan.
    """
    try:
        with Path(path).open('rb') as handle:
            data = handle.read(MAX_MANIFEST_BYTES + 1)
        if len(data) > MAX_MANIFEST_BYTES:
            raise ValueError
        policy = json.loads(data)
        patterns = policy['forbidden_additions']
        if (policy['version'] != 1 or not isinstance(patterns, list) or not patterns
                or any(not isinstance(p, str) or not p for p in patterns)
                or not isinstance(policy['known_exceptions'], list)
                or any(not isinstance(p, str) for p in policy['known_exceptions'])
                or not isinstance(policy.get('known_case_variant_exceptions', []), list)
                or any(not isinstance(p, str) for p in policy.get('known_case_variant_exceptions', []))):
            raise ValueError
        lines = policy['forbidden_added_lines']
        if not isinstance(lines, list) or not lines or any(not isinstance(p, str) or not p for p in lines):
            raise ValueError
        transcript = policy['transcript_added_lines']
        allow = policy['transcript_allowlist']
        if (not isinstance(transcript, list) or not transcript or any(not isinstance(p, str) or not p for p in transcript)
                or not isinstance(allow, list) or any(not isinstance(p, str) or not p for p in allow)):
            raise ValueError
        return PublishPolicy(tuple(patterns), tuple(re.compile(p) for p in lines),
                             tuple(re.compile(p) for p in transcript), tuple(allow))
    except (OSError, ValueError, KeyError, TypeError, re.error):
        raise ScanRefused('the publish policy is missing or invalid') from None


def _added_lines(patch: bytes, location: str, denylist: tuple[str, ...],
                 raw_lines: tuple[re.Pattern[str], ...] = (), refuse_all: bool = False) -> list[Finding]:
    """Read zero-context hunks; filenames and diff headers are never content.

    ``raw_lines`` applies to files already matching a raw-evidence path (legacy files): an added line
    that looks like raw evidence (a home path, a run transcript) is refused there even when the
    general patterns allow it. ``refuse_all`` (a modified legacy raw-evidence file) refuses every added
    line, so only deletion-only clean-up passes (decision 1034 C3).
    """
    findings: list[Finding] = []
    number: int | None = None
    for line in patch.split(b'\n'):
        if line.startswith(b'@@ '):
            match = re.match(rb'@@ -[0-9]+(?:,[0-9]+)? \+([0-9]+)(?:,[0-9]+)? @@', line)
            if match is None:
                raise ScanRefused('git produced an unreadable publish diff')
            number = int(match[1])
        elif number is not None:
            if line.startswith(b'+'):
                # scan_text owns allowlists and private-term matching. Map its offsets to the
                # actual added line; even huge or binary blobs are never silently skipped.
                text = line[1:].decode('utf-8', 'replace')
                findings.extend(Finding(f.category, f'{location}:{number}')
                                for f in scan_text(text, location, denylist))
                if refuse_all or any(pattern.search(text) for pattern in raw_lines):
                    findings.append(Finding('raw-evidence', f'{location}:{number}'))
                number += 1
            elif line.startswith(b' '):
                number += 1
    return findings


PERSON_LINE = re.compile(r'(author|committer|tagger) (.*) <([^<>]*)> -?[0-9]+ [+-][0-9]{4}')
OBJECT_ID_HEADER = re.compile(r'(?:tree|parent|object) (?:[0-9a-f]{40}|[0-9a-f]{64})|type (?:commit|tree|blob|tag)')


def _scan_object(raw: bytes, where: str, denylist: tuple[str, ...]) -> list[Finding]:
    """Scan a commit or tag object's identities, every other header value and all message text.

    Nothing is skipped as "signature-shaped" (decision 1034 C1): signatures are not verified here, so a
    signature block, its Version:/Comment: lines, an encoding header and any unknown header are scanned
    like any other text. Only structural headers whose whole value is a valid object ID or object type
    are not text.
    """
    text = raw.decode('utf-8', 'replace')
    header, _, message = text.partition('\n\n')
    findings: list[Finding] = []
    for number, line in enumerate(header.split('\n'), start=1):
        continued = line.startswith(' ')
        body = line[1:] if continued else line
        person = None if continued else PERSON_LINE.fullmatch(body)
        if person:
            findings.extend(check_person(person[2], person[3], f'{where} {person[1]}', denylist))
        elif continued or not OBJECT_ID_HEADER.fullmatch(line):
            findings.extend(Finding(f.category, f'{where} header:{number}')
                            for f in scan_text(body, where, denylist))
    for number, body in enumerate(message.split('\n'), start=1):
        findings.extend(Finding(f.category, f'{where} message:{number}')
                        for f in scan_text(body, where, denylist))
    return findings


def scan_refs(names: list[str], denylist: tuple[str, ...]) -> list[Finding]:
    """Ref names are published too; a finding names only the ref's position, never the name."""
    findings: list[Finding] = []
    for index, name in enumerate(names, start=1):
        if '\n' in name or '\r' in name:
            raise ScanRefused('a ref name holds a line break')
        findings.extend(Finding(f.category, f'ref name {index}')
                        for f in scan_text(name, 'ref', denylist, strict=True))
    return findings


def scan_range(revision: str, denylist: tuple[str, ...], policy_path: Path = DEFAULT_POLICY,
               exclude: tuple[str, ...] = ()) -> list[Finding]:
    """Scan each commit against EACH parent (root commits against the empty tree).

    Intermediate leaks remain findings after a scrub/delete. Rename detection is disabled so
    paths cannot launder raw evidence. Missing objects, timeouts and truncated output refuse.
    ``exclude`` lists commits the remote already has (PG-17): everything they reach is never rescanned.
    """
    if revision.count('..') != 1 or '...' in revision:
        raise ScanRefused('the publish range must have two endpoints')
    base, head = revision.split('..')
    if not base or not head or base.startswith('-') or head.startswith('-'):
        raise ScanRefused('the publish range must have two endpoints')
    top = _range_git('rev-parse', '--show-toplevel').rstrip(b'\n')
    if os.path.realpath(os.fsdecode(top)) != os.path.realpath(Path.cwd()):
        raise ScanRefused('the publish scan must run at the repository root')
    if _range_git('rev-parse', '--is-shallow-repository').strip() != b'false':
        raise ScanRefused('the publish range needs complete history')
    policy = load_publish_policy(policy_path)
    end = _commit_oid(head)
    findings: list[Finding] = []
    # An annotated tag at the head is published with its own message and tagger (nested tags too).
    tagged = _range_git('rev-parse', '--verify', '--end-of-options', head).strip().decode('ascii', 'replace')
    for _ in range(16):
        if _range_git('cat-file', '-t', tagged).strip() != b'tag':
            break
        raw = _range_git('cat-file', 'tag', tagged)
        findings.extend(_scan_object(raw, f'tag {tagged}', denylist))
        target = re.match(rb'object ([0-9a-f]{40}|[0-9a-f]{64})\n', raw)
        if target is None:
            raise ScanRefused('git produced an unreadable tag')
        tagged = target[1].decode('ascii')
    else:
        raise ScanRefused('the published tag chain is too deep')
    start = None if re.fullmatch(r'0{40}|0{64}', base) else _commit_oid(base)
    skipped = ['^' + start] if start else []
    skipped += ['^' + _commit_oid(known) for known in exclude]
    listed = _range_git('rev-list', '--reverse', end, *skipped, '--')
    commits = listed.splitlines()
    if any(not re.fullmatch(rb'[0-9a-f]{40}|[0-9a-f]{64}', c) for c in commits):
        raise ScanRefused('git produced an unreadable publish commit list')
    for raw_commit in commits:
        commit = raw_commit.decode('ascii')
        findings.extend(_scan_object(_range_git('cat-file', 'commit', commit), f'commit {commit}', denylist))
        parents = _range_git('show', '-s', '--format=%P', commit).decode('ascii').split()
        for parent in parents or [None]:
            endpoints = (parent, commit) if parent else (commit,)
            changes = _range_git('diff-tree', '--root', '--no-commit-id', '-r', '--no-renames',
                                 '--raw', '-z', *endpoints, '--').split(b'\0')
            if changes[-1] != b'' or (len(changes) - 1) % 2:
                raise ScanRefused('git produced an unreadable publish file list')
            for header, raw_path in zip(changes[:-1:2], changes[1::2], strict=True):
                fields = header.split()
                if len(fields) != 5 or fields[4] not in (b'A', b'M', b'D', b'T'):
                    raise ScanRefused('git produced an unreadable publish change')
                if fields[4] == b'D':
                    continue
                location = f'commit {commit} {_display_name(raw_path, denylist)}'
                findings.extend(Finding(f.category, f'commit {commit} {f.location}')
                                for f in _scan_named(raw_path, lambda: None, denylist))
                raw_file = policy.matches(raw_path)
                if fields[4] == b'A' and raw_file:
                    findings.append(Finding('raw-evidence', location + ':0'))
                diff = _range_git('diff-tree', '--root', '--no-commit-id', '-r', '--no-renames',
                                  '--no-ext-diff', '--no-textconv', '--text', '--unified=0',
                                  '-p', *endpoints, '--', raw_path)
                findings.extend(_added_lines(diff, location, denylist,
                                             policy.forbidden_added_lines if raw_file
                                             else policy.transcript_lines_for(raw_path),
                                             refuse_all=raw_file and fields[4] != b'A'))
    return findings


def report(findings: list[Finding], denylist_terms: int = 0) -> int:
    """Print value-free findings; the exit status is 1 with any finding, else 0."""

    for finding in findings:
        print(finding, file=sys.stderr)
    if findings:
        print(f"FAIL: {len(findings)} identifier finding(s); values are not printed.", file=sys.stderr)
        return 1
    print(f"PASS: no identifiers found ({denylist_terms} private denylist terms loaded).")
    return 0


def refuse(reason: ScanRefused) -> int:
    print(f"REFUSED: {reason}. Nothing was scanned.", file=sys.stderr)
    return 2


class ScanArgumentParser(argparse.ArgumentParser):
    def error(self, message: str) -> None:
        # argparse's default echoes attacker-controlled arguments (which can contain private values).
        self.exit(2, 'REFUSED: invalid scan arguments. Nothing was scanned.\n')


def main(argv: list[str] | None = None) -> int:
    parser = ScanArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--staged", action="store_true", help="scan staged content")
    parser.add_argument("--identity", action="store_true", help="check the configured commit identity")
    parser.add_argument("--commits", metavar="REV", help="check commit identities reachable from REV")
    parser.add_argument("--range", metavar="BASE..HEAD", help="scan every commit added to a pushed range")
    parser.add_argument("--not", dest="known", action="append", default=[], metavar="COMMIT",
                        help="a commit the remote already has; with --range it and its history are not scanned")
    parser.add_argument("--ref", action="append", default=[], metavar="NAME", help="a ref name being published")
    parser.add_argument("--policy", metavar="PATH", help="the publish policy for --range (default scripts/publish-policy.json)")
    parser.add_argument("--general-only", action="store_true",
                        help="general patterns only: read no private term list (CI; decision 1034)")
    parser.add_argument("--require-denylist", action="store_true",
                        help="refuse unless $AO_IDENTIFIER_DENYLIST names a file with private terms")
    args = parser.parse_args(argv)

    try:
        if args.general_only and args.require_denylist:
            raise ScanRefused('--general-only and --require-denylist cannot be combined')
        if args.general_only:
            denylist: tuple[str, ...] = ()
        elif args.require_denylist:
            denylist = load_required_denylist()
            if not denylist:
                raise ScanRefused('the private denylist named by AO_IDENTIFIER_DENYLIST holds no terms')
        else:
            denylist = load_denylist()
        if args.range is not None and (args.staged or args.identity or args.commits):
            raise ScanRefused('the publish range cannot be combined with other scan modes')
        if (args.ref or args.policy) and args.range is None:
            raise ScanRefused('ref names and a policy are used only with a publish range')
        if args.known and args.range is None:
            raise ScanRefused('known commits are used only with a publish range')
        policy = Path(args.policy) if args.policy else DEFAULT_POLICY
        findings = (scan_range(args.range, denylist, policy, tuple(args.known)) if args.range is not None
                    else scan_paths(args.staged, denylist))
        findings += scan_refs(args.ref, denylist)
        if args.identity:
            findings += check_identity(denylist)
        if args.commits:
            findings += check_commits(args.commits, denylist)
    except ScanRefused as reason:
        return refuse(reason)
    except Exception as error:  # an error message can hold a file name, so only its type is reported
        return refuse(ScanRefused(f"unexpected {type(error).__name__}"))
    return report(findings, len(denylist))


if __name__ == "__main__":
    sys.exit(main())
