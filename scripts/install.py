#!/usr/bin/env python3
# ruff: noqa: E402 -- source-only bootstrap/import-path setup precedes application imports.
"""Install, verify or remove the Codex and Claude agent packages in one Git project.

Preview is the default; pass --apply to change files. Each package keeps its own
installer, namespace and manifest. Both packages preview first, and nothing is applied
unless both previews succeed.

    install.py install --target PATH [--apply] [--project-agent-routing FILE]
                       [--operational-checks FILE] [--replace-project-config]
    install.py verify  --target PATH
    install.py remove  --target PATH [--apply]

Install also merges Claude Code permission deny rules into the project's
.claude/settings.json, so a Claude primary cannot run the orchestrator's owner-only commands
or edit the orchestration, Claude settings or Git folders. Remove takes out only the
entries install added, and first removes the Codex commands rule with this repository's own
``remove-codex-rule``. Owner commands always run this repository's orchestrator, never the
project's copy; Git runs from a trusted real binary with hooks, signing and maintenance off,
and porcelain commands only while the repository's settings name no helper program. Run it
isolated: ``python3 -I -B -S -X pycache_prefix=/dev/null scripts/install.py``.
"""

from __future__ import annotations

# PY-MIN: the plain minimum-version refusal comes before the bootstrap loads anything newer than this file's syntax.
if __name__ == '__main__':
    import sys as _v_sys
    if _v_sys.version_info < (3, 14):
        _v_sys.stderr.write("CoCoLo needs Python 3.14 or newer; this computer has %d.%d.%d. "
                            "Install Python 3.14, then run setup again.\n" % tuple(_v_sys.version_info[:3]))
        raise SystemExit(1)

# S13H-2: entry-only activation; importing an owner tool performs no cache I/O.
if __name__ == '__main__':
    import os as _bc_os
    import sys as _bc_sys
    _bc_sys.dont_write_bytecode = True
    _bc_sys.pycache_prefix = '/dev/null'
    _bc_root = _bc_os.path.realpath(_bc_os.path.join(_bc_os.path.dirname(_bc_os.path.dirname(__file__)), 'packages/codex-agents/native-package/.codex/orchestration'))
    _bc_file = _bc_os.path.join(_bc_root, 'bytecode_runtime.py')
    _bc_namespace = {'__name__': '_cocolo_bytecode', '__file__': _bc_file}
    with open(_bc_file, 'rb') as _bc_handle:
        exec(compile(_bc_handle.read(), _bc_file, 'exec'), _bc_namespace)
    _bc_namespace['activate'](_bc_namespace['Path'](_bc_root))


import argparse
import ast
import contextlib
import contextvars
import fcntl
import errno
import hashlib
import importlib.util
import json
import os
import re
import secrets
import shlex
import stat
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CODEX_INSTALLER = ROOT / "packages" / "codex-agents" / "scripts" / "install.py"
CLAUDE_INSTALLER = ROOT / "packages" / "claude-agents" / "scripts" / "package.py"
ORCHESTRATION = ROOT / "packages" / "codex-agents" / "native-package" / ".codex" / "orchestration"
MANAGED_PATHS = (".codex", ".agents", ".claude")
CODEX_MANIFEST = Path(".codex") / "orchestration" / "install-manifest.json"
CODEX_PENDING = Path(".codex/orchestration/install-pending.json")
CLAUDE_MANIFEST = Path(".claude") / "claude-agents" / "install-manifest.json"
CLAUDE_SETTINGS = ".claude/settings.json"
# Where an earlier version kept its ownership record, inside the project. The record now
# lives in the owner's learning state (OwnerState); the old file is read once to migrate.
LEGACY_RECORD = ".claude/agent-orchestration-permissions.json"
OWNER_RECORD = "owner-record"  # the plan's key for the record in the owner's state
# Git on the project runs only plumbing (ls-files, ls-tree, rev-parse, hash-object,
# update-index, write-tree, commit-tree, update-ref): no status, add or commit, so no clean
# or smudge filter, textconv, hook, signing program, pager or maintenance can run whatever
# the project's configuration says. These options switch the helpers off as well, every
# transport is refused and lazy fetching is off, and a partial clone or promisor remote is
# refused (git_plumbing.repository_layout_problem) before any object is read.
GIT_SAFE = ("-c", "core.hooksPath=/dev/null", "-c", "core.fsmonitor=false",
            "-c", "commit.gpgSign=false", "-c", "tag.gpgSign=false",
            "-c", "gc.auto=0", "-c", "maintenance.auto=false")
GIT_ENVIRONMENT = {"xcrun_nocache": "1", "GIT_ALLOW_PROTOCOL": "", "GIT_NO_LAZY_FETCH": "1",
                   "GIT_TERMINAL_PROMPT": "0", "GIT_OPTIONAL_LOCKS": "0"}
# Repository settings that name a program Git may start (setup.sh uses the same pattern):
# filters, diff and merge drivers, transports, pagers, editors, signing and credential
# helpers, trailer commands, and includes, whose files cannot be vetted here.
GIT_HELPER_KEYS = (
    r"^(filter\..+\.(clean|smudge|process)|diff\.external|diff\..+\.(command|textconv)"
    r"|merge\..+\.driver|core\.(sshcommand|pager|editor|askpass|gitproxy|alternaterefscommand)"
    r"|gpg\.(.+\.)?program|gpg\.ssh\.defaultkeycommand|credential\.(.+\.)?helper|pager\..+"
    r"|sequence\.editor|include\.path|includeif\..+\.path|trailer\..+\.(command|cmd))$"
)
IN_PROGRESS = {
    "MERGE_HEAD": "a merge",
    "CHERRY_PICK_HEAD": "a cherry-pick",
    "REVERT_HEAD": "a revert",
    "REBASE_HEAD": "a rebase",
    "rebase-merge": "a rebase",
    "rebase-apply": "a rebase or am",
    "sequencer": "a cherry-pick or revert sequence",
    "BISECT_LOG": "a bisect",
}
# How to undo a package step that was applied before a later package failed.
REVERSE = {"install": "remove", "remove": "install"}
# A failed update is put back from a snapshot of the files the package itself would write (its own
# preview names them), taken just before the step ran; nothing else in these folders is touched.
# The settings file belongs to the settings step. The Claude package's control files are its
# unfinished-work marker and cooperative lock.
OWNED_ROOTS = {"codex": (".codex", ".agents"), "claude": (".claude",)}
# The Codex package also writes its Claude orchestration skill, and only that, under .claude.
CODEX_CLAUDE_SKILL = ".claude/skills/agent-orchestration"
CLAUDE_CONTROL = (".claude/claude-agents/install-pending.json", ".claude/claude-agents/install.lock")
# Owner commands a Claude primary may never run, whatever this checkout's parser lists.
ALWAYS_OWNER_ONLY = ("install-codex-rule", "remove-codex-rule")
# Paths a Claude primary may never edit with its file tools or recognised shell writes.
PROTECTED_EDITS = (
    "/.codex/**", "/.agents/**", "/.claude/settings*.json", "/.git/**",
    "~/.local/state/codex-agents/**",
)
# Shell commands a Claude primary may never run: any that names the owner's records, or
# replaces the owner key through the human step.
PROTECTED_SHELL = ("*.local/state/codex-agents*", "*attest.py*--replace-owner-key*",
                   # S53g EN-5: owner exceptions are made only by the owner (the guard refuses it too).
                   "*enforce.py*exception-add*")
CLI_PATTERN = "*.codex/orchestration/cli.py"
MAX_SETTINGS_BYTES = 1024 * 1024
# Every owner-only command an earlier release's installer denied (0.8.8 and 0.8.9). A recorded
# entry counts as the installer's own only when it is in the current or an earlier generated
# set, so a planted record can never make the installer delete a user's own rule.
HISTORICAL_OWNER_ONLY = (
    "learning-route-canary", "evaluate", "learning-validate", "learning-register", "learning-serve",
    "learning-backup-project", "learning-verify-backup", "learning-delete-project",
    "learning-normalize-app", "learning-ingest-app", "learning-compare",
    "learning-record-billing-attestation", "learning-prepare-upgrade-reconciliation",
    "learning-commit-upgrade-reconciliation", "learning-record-verified-outcome", "learning-expire",
    "learning-run-cycle", "learning-create-evaluation-assignment", "learning-record-trial",
    "learning-record-evidence-review", "learning-record-comparison", "learning-mine-case",
    "learning-review-case", "learning-analyze", "learning-generate-candidate",
    "learning-calibrate-grader", "learning-record-feedback", "learning-evaluate-candidate",
    "learning-start-canary", "learning-complete-canary", "learning-promote", "learning-record-drift",
    "learning-rollback", "learning-configure-owner-key", "learning-create-grant-request",
    "learning-attach-grant-signature", "host-command", "install-codex-rule", "remove-codex-rule",
)
HISTORICAL_PROTECTED_EDITS = (*PROTECTED_EDITS, "/" + LEGACY_RECORD)
_ATTEST_SPEC = importlib.util.spec_from_file_location("agent_orchestration_attest",
                                                      ROOT / "scripts" / "attest.py")
attest = importlib.util.module_from_spec(_ATTEST_SPEC)
_ATTEST_SPEC.loader.exec_module(attest)
# S53g ENFORCE: the orchestration guard's files and hooks (scripts/enforce.py).
_ENFORCE_SPEC = importlib.util.spec_from_file_location("agent_orchestration_enforce", ROOT / "scripts" / "enforce.py")
enforce = importlib.util.module_from_spec(_ENFORCE_SPEC)
_ENFORCE_SPEC.loader.exec_module(enforce)
enforce.attest = attest  # one owner-state rule for the installer and the guard's files
ENFORCE_RECORD = "enforce-record"  # the plan's key for the guard-hooks ownership record in the owner's state
# D1067 (b0886r2): S53g is switched off in 0.8.86. Setup installs, updates and removes nothing of it; an earlier test
# install is reported with its rollback command and left as it is. Only the S53g test modules switch this on.
ENFORCEMENT_OFFERED = enforce.guard.ENFORCEMENT_OFFERED
# The guard hooks name this machine's interpreter and owner-state folder, so they go in the project's local Claude
# settings (read by Claude Code with the project settings, edit-protected by PROTECTED_EDITS, never committed).
CLAUDE_LOCAL_SETTINGS = ".claude/settings.local.json"
# This repository's own runtime decides which git binary is real and trusted.
sys.path.insert(0, str(ORCHESTRATION))
from codex_agents.git_plumbing import git_executable, repository_layout_problem  # noqa: E402
# Files the Codex installer writes for one checkout only: the rendered learning hooks hold
# absolute paths to this checkout and its trusted Python. They are never committed: an
# untracked one is never a change, and a commit takes a tracked one (0.8.x committed the
# static hooks file) out of the index while the file itself stays.
from codex_agents.hook_config import LOCAL_FILES as LOCAL_ONLY  # noqa: E402


class InstallRefused(RuntimeError):
    """The target is not in a state where packages may be changed."""

    code = None


INSTALL_REFUSAL_CODES = frozenset({'codex_install_pending'})


class CommittedIndexStale(InstallRefused):
    """The commit was made, but the project's own index could not be updated to match it."""


# ONE-9b: one plumbing git step is bounded (a hung git stops the step as a failure, never waits for ever). Each such step is
# atomic on its own (objects, index file, a single ref update), so the bound never cuts a transaction in the middle of a write.
GIT_TIMEOUT_SECONDS = 120


def _git_binary(target: Path) -> str:
    """The real git binary at a fixed, trusted location (never macOS's xcrun shim), outside
    the project and every temporary folder."""

    found = git_executable([Path(os.path.realpath(target))])
    if found is None:
        raise InstallRefused("no trusted Git was found (macOS: the Command Line Tools or Homebrew's "
                             "git; Linux: /usr/bin/git)")
    return found


def _git_run(target: Path, *args: str, input: bytes | None = None, index: Path | None = None,
             text: bool = True) -> subprocess.CompletedProcess:
    """Run plumbing git on the project with every helper, transport and lazy fetch off."""

    env = {**os.environ, **GIT_ENVIRONMENT}
    if index is not None:
        env["GIT_INDEX_FILE"] = str(index)
    return subprocess.run(
        [_git_binary(target), "-C", str(target), *GIT_SAFE, "--literal-pathspecs", *args],
        capture_output=True, text=text, input=input,
        stdin=subprocess.DEVNULL if input is None else None, env=env, timeout=GIT_TIMEOUT_SECONDS)


def _git(target: Path, *args: str) -> str:
    result = _git_run(target, *args)
    if result.returncode != 0:
        raise InstallRefused(f"target is not a usable Git working tree: {target}")
    return result.stdout.rstrip("\n")  # Only the line ending: a path may end in spaces.


def _require_plain_repository(target: Path) -> None:
    """Refuse a repository Git could fetch into (a partial clone or promisor remote) or whose
    git directory lies inside its own working tree, before any object is read."""

    problem = repository_layout_problem(_git_binary(target), Path(os.path.realpath(target)))
    if problem is not None:
        raise InstallRefused(f"{problem}; setup does not run Git on it")


def _records(output: bytes) -> list[str]:
    return [item.decode("utf-8", "surrogateescape") for item in output.split(b"\0") if item]


def _blob_id(data: bytes, object_format: str) -> str:
    digest = hashlib.sha256 if object_format == "sha256" else hashlib.sha1
    return digest(b"blob %d\0" % len(data) + data).hexdigest()


WORKTREE_READ_LIMIT = 64 * 1024 * 1024  # A managed file larger than this is refused, not read whole.


def _write_all(handle: int, content: bytes) -> None:
    """Every byte, or OSError: os.write may write fewer than it was given."""
    view = memoryview(content)
    while view:
        written = os.write(handle, view)
        if written <= 0:
            raise OSError("no progress writing a file")
        view = view[written:]


def _worktree_entry(root_fd: int, relative: str) -> tuple[str, bytes] | None:
    """The working-tree file at `relative` as (mode, bytes), read without following any
    symlink and without any Git filter; None when it is absent, ("", b"") when it is not a
    file Git could hold (a folder, a device, a path through a symlinked folder)."""

    parts = relative.split("/")
    descriptor = os.dup(root_fd)
    try:
        for part in parts[:-1]:
            try:
                child = os.open(part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=descriptor)
            except FileNotFoundError:
                return None
            except OSError:
                return "", b""
            os.close(descriptor)
            descriptor = child
        try:
            info = os.stat(parts[-1], dir_fd=descriptor, follow_symlinks=False)
        except FileNotFoundError:
            return None
        if stat.S_ISLNK(info.st_mode):
            return "120000", os.fsencode(os.readlink(parts[-1], dir_fd=descriptor))
        if not stat.S_ISREG(info.st_mode):
            return "", b""
        handle = os.open(parts[-1], os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=descriptor)
        try:
            # Checked on the opened file and read within a bound, so a file swapped in after the
            # check, or one that keeps growing, cannot hang or exhaust setup (review 040-s5-wizard-2 c).
            if not stat.S_ISREG(os.fstat(handle).st_mode):
                return "", b""
            chunks, size = [], 0
            while chunk := os.read(handle, 1 << 20):
                size += len(chunk)
                if size > WORKTREE_READ_LIMIT:
                    raise InstallRefused(f"{relative} is larger than setup reads (64 MiB), so it was not checked")
                chunks.append(chunk)
        finally:
            os.close(handle)
        return ("100755" if info.st_mode & stat.S_IXUSR else "100644"), b"".join(chunks)
    finally:
        os.close(descriptor)


def _head(target: Path) -> str | None:
    result = _git_run(target, "rev-parse", "-q", "--verify", "HEAD^{commit}")
    return result.stdout.strip() if result.returncode == 0 and result.stdout.strip() else None


def _local_only(path: str) -> bool:
    cache = '.codex/orchestration/.cocolo-bytecode'
    # S53g: the local Claude settings carry the guard hooks, which name this machine's paths: never committed either.
    return path in LOCAL_ONLY or path == CLAUDE_LOCAL_SETTINGS or path == cache or path.startswith(cache + '/')


def project_changes(target: Path, paths: list[str] | tuple[str, ...]) -> list[str]:
    """The paths under `paths` with uncommitted changes, found with plumbing only.

    A path counts when the index differs from HEAD (staged or conflicted), when the working
    tree's bytes or mode differ from the index (hashed here, never through a filter), when it
    is gone from the working tree, or when it is untracked and not ignored. This is what
    `git status` reports, without running anything the repository's settings name.
    """

    _require_plain_repository(target)
    object_format = _git(target, "rev-parse", "--show-object-format") or "sha1"
    filemode = _git_run(target, "config", "--bool", "core.fileMode").stdout.strip() != "false"
    head = _head(target)
    tracked: dict[str, tuple[str, str]] = {}
    if head is not None:
        listing = _git_run(target, "ls-tree", "-r", "-z", "--full-tree", head, "--", *paths, text=False)
        if listing.returncode != 0:
            raise InstallRefused("Git could not read the project's last commit")
        for record in _records(listing.stdout):
            meta, path = record.split("\t", 1)
            mode, _kind, oid = meta.split(" ")
            tracked[path] = (mode, oid)
    staged = _git_run(target, "ls-files", "-s", "-z", "--", *paths, text=False)
    untracked = _git_run(target, "ls-files", "-z", "--others", "--exclude-standard", "--", *paths, text=False)
    if staged.returncode != 0 or untracked.returncode != 0:
        raise InstallRefused("Git could not read the project's index")
    changed: set[str] = {path for path in _records(untracked.stdout) if not _local_only(path)}
    index: dict[str, tuple[str, str]] = {}
    for record in _records(staged.stdout):
        meta, path = record.split("\t", 1)
        mode, oid, stage = meta.split(" ")
        if stage != "0":
            changed.add(path)
        else:
            index[path] = (mode, oid)
    changed.update(path for path in tracked if path not in index)
    root_fd = os.open(os.path.realpath(target), os.O_RDONLY | os.O_DIRECTORY)
    try:
        for path, (mode, oid) in index.items():
            if tracked.get(path) != (mode, oid):
                changed.add(path)
            if mode == "160000":  # a submodule: only its recorded commit is compared
                continue
            entry = _worktree_entry(root_fd, path)
            if entry is None or not entry[0]:
                changed.add(path)
                continue
            same_mode = entry[0] == mode or (not filemode and "120000" not in (mode, entry[0]))
            if not same_mode or _blob_id(entry[1], object_format) != oid:
                changed.add(path)
    finally:
        os.close(root_fd)
    return sorted(changed)


def commit_paths(target: Path, message: str, detail: str, paths: list[str]) -> str:
    """Commit exactly `paths` as they are in the working tree, with plumbing only.

    A LOCAL_ONLY path is always committed as removed from the index; its file stays.
    Blobs are written with ``hash-object -w --no-filters``, a private index built from HEAD
    gets them with ``update-index --index-info``, then ``write-tree``, ``commit-tree``
    (never signed) and ``update-ref`` with the old value, so a branch that moved meanwhile
    refuses. The project's own index then records the same entries for those paths and
    keeps everything else it had staged. Returns "committed" or "nothing".
    """

    if not paths:
        raise InstallRefused("there is nothing to commit")
    _require_plain_repository(target)
    helpers = repository_helpers(target)  # defence in depth: none of these commands would run them
    if helpers:
        raise InstallRefused(helpers_refusal(helpers))
    object_format = _git(target, "rev-parse", "--show-object-format") or "sha1"
    zero = "0" * (64 if object_format == "sha256" else 40)
    head = _head(target)
    branch = _git_run(target, "symbolic-ref", "-q", "HEAD")
    reference = branch.stdout.strip() if branch.returncode == 0 else None
    try:
        scratch = attest.make_scratch("index-")
    except attest.AttestError as exc:
        raise InstallRefused(str(exc)) from None
    try:
        private_index = scratch / "index"
        seeded = _git_run(target, "read-tree", *((head,) if head else ("--empty",)), index=private_index)
        if seeded.returncode != 0:
            raise InstallRefused("Git could not read the project's last commit")
        entries: list[tuple[str, tuple[str, bytes] | None]] = []
        root_fd = os.open(os.path.realpath(target), os.O_RDONLY | os.O_DIRECTORY)
        try:
            for path in paths:
                entry = None if _local_only(path) else _worktree_entry(root_fd, path)
                if entry is not None and not entry[0]:
                    raise InstallRefused(f"{path} is not a file Git can commit")
                entries.append((path, entry))
        finally:
            os.close(root_fd)
        # Every blob in one hash-object: the bytes already read (never through a link) go to private
        # copies, which Git stores without filters; each id is checked against those bytes.
        blobs = [(path, entry) for path, entry in entries if entry is not None]
        ids: dict[str, str] = {}
        if blobs:
            copies = []
            for number, (path, (_mode, content)) in enumerate(blobs):
                copy = scratch / f"blob-{number}"
                descriptor = os.open(copy, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
                try:
                    _write_all(descriptor, content)
                finally:
                    os.close(descriptor)
                copies.append(str(copy))
            written = _git_run(target, "hash-object", "-w", "--no-filters", "--stdin-paths",
                               input="\n".join(copies) + "\n")
            stored = written.stdout.split() if written.returncode == 0 else []
            if len(stored) != len(blobs):
                raise InstallRefused("Git could not store a file")
            for (path, (_mode, content)), blob in zip(blobs, stored):
                if blob != _blob_id(content, object_format):
                    raise InstallRefused("Git stored a file differently from what setup read")
                ids[path] = blob
        records = [f"0 {zero}\t{path}\0" if entry is None else f"{entry[0]} {ids[path]}\t{path}\0"
                   for path, entry in entries]
        info = "".join(records).encode("utf-8", "surrogateescape")
        if _git_run(target, "update-index", "-z", "--index-info", input=info, index=private_index,
                    text=False).returncode != 0:
            raise InstallRefused("Git could not stage the files")
        tree = _git_run(target, "write-tree", index=private_index)
        if tree.returncode != 0:
            raise InstallRefused("Git could not write the commit's tree")
        tree_id = tree.stdout.strip()
        if head and _git(target, "rev-parse", f"{head}^{{tree}}") == tree_id:
            return "nothing"
        created = _git_run(target, "commit-tree", tree_id, *(("-p", head) if head else ()), "--no-gpg-sign",
                           "-m", message, "-m", detail)
        if created.returncode != 0:
            raise InstallRefused("Git refused the commit; the usual cause is that your Git identity "
                                 "(user.name and user.email) is not set")
        commit = created.stdout.strip()
        if _deadline_passed():  # ONE-9b: the last safe boundary: only objects exist, no ref has moved
            raise InstallRefused("the commit's time limit passed before the branch was moved, so nothing was committed")
        moved = _git_run(target, "update-ref", "-m", message, *(("--no-deref",) if reference is None else ()),
                         reference or "HEAD", commit, head or zero)
        if moved.returncode != 0:
            raise InstallRefused("the branch moved while setup ran, so nothing was committed")
        if _git_run(target, "update-index", "-z", "--index-info", input=info, text=False).returncode != 0:
            raise CommittedIndexStale("the commit was made, but Git could not update the project's index; "
                                 "run git status and stage the committed files yourself")
        return "committed"
    finally:
        attest.remove_scratch(scratch)


def repository_helpers(target: Path) -> list[str]:
    """The repository's own settings that name a program Git could start, read with plumbing.

    Only the repository's configuration (and its worktree configuration, when enabled) is
    read, without following includes: an include is itself reported. The owner's own global
    and system settings are trusted.
    """

    scopes = ["--local"]
    enabled = _git_run(target, "config", "--local", "--no-includes", "--bool", "--get",
                       "extensions.worktreeConfig")
    if enabled.returncode == 0 and enabled.stdout.strip() == "true":
        scopes.append("--worktree")
    found: set[str] = set()
    for scope in scopes:
        result = _git_run(target, "config", scope, "--no-includes", "--name-only", "--get-regexp",
                          GIT_HELPER_KEYS)
        if result.returncode == 1:
            continue
        if result.returncode != 0:
            raise InstallRefused("the project's Git settings cannot be read, so setup will not run Git on it")
        found.update(re.sub(r"[\x00-\x1f\x7f]", "", line) for line in result.stdout.splitlines() if line)
    return sorted(found)


def helpers_refusal(helpers: list[str]) -> str:
    shown = ", ".join(helpers[:4]) + (" and more" if len(helpers) > 4 else "")
    return (f"the project's Git settings name programs Git would run ({shown}); setup does not run Git "
            "commands that could start them as you. Remove them from .git/config, or install and "
            "commit by hand")


def check_target(target: Path, *, mutating: bool) -> None:
    """Refuse targets that are mid-operation, conflicted, or dirty in managed paths."""

    top = Path(_git(target, "rev-parse", "--show-toplevel")).resolve()
    if top != target.resolve():
        raise InstallRefused(f"target must be the top of its working tree: {top}")
    git_dir = Path(_git(target, "rev-parse", "--absolute-git-dir"))
    for marker, operation in IN_PROGRESS.items():
        if (git_dir / marker).exists():
            raise InstallRefused(f"{operation} is in progress in the target; finish or abort it first")
    if _git(target, "ls-files", "--unmerged"):
        raise InstallRefused("the target has unmerged paths; resolve them first")
    if not mutating:
        return
    helpers = repository_helpers(target)
    if helpers:
        raise InstallRefused(helpers_refusal(helpers))
    if install_changes(target, MANAGED_PATHS):
        raise InstallRefused("managed paths (.codex, .agents, .claude) have uncommitted changes")


def install_changes(target: Path, paths) -> list[str]:
    """Dirty managed paths, excluding only digest-proven unfinished Codex writes."""
    changes = project_changes(target, paths)
    pending = target / CODEX_PENDING
    if not os.path.lexists(pending):
        return changes
    spec = importlib.util.spec_from_file_location('codex_pending_install', CODEX_INSTALLER)
    native = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(native)
    try:
        resumed = native.pending_install_paths(target)
    except native.PendingInstallError as exc:
        refused = InstallRefused(str(exc))
        refused.code = exc.code
        raise refused from None
    except (native.InstallError, OSError) as exc:
        raise InstallRefused(str(exc)) from None
    return [path for path in changes if path not in resumed]


def _python() -> str:
    try:
        return attest.trusted_python()
    except attest.AttestError as exc:
        raise InstallRefused(str(exc)) from None


# ONE-4/ONE-9b: set by the setup engine for the length of one in-process installer call. RUNNER(kind, argv) runs a nested
# package installer or the owner CLI inside the engine's own process and returns (status, stdout, stderr); DEADLINE_CHECK()
# says the protected scope's end-to-end deadline has passed. Both stay None when this file runs as its own process.
RUNNER = None
_PROJECT_WRITER = contextvars.ContextVar("project_writer", default=None)
DEADLINE_CHECK = None


def _deadline_passed() -> bool:
    return DEADLINE_CHECK is not None and bool(DEADLINE_CHECK())


def _run(installer: Path, operation: str, target: Path, apply: bool, extra: list[str]) -> dict:
    command = [_python(), *attest.PYTHON_FLAGS, str(installer), operation, "--target", str(target), *extra]
    writer = _PROJECT_WRITER.get() if apply else None
    if apply:
        command.append("--apply")
        if writer is not None:
            command.extend(["--project-lock-fd", str(writer)])
    if RUNNER is not None:  # the same trust check ran above; the program itself runs in this process
        status, out, err = RUNNER("nested", command[1 + len(attest.PYTHON_FLAGS):])
        result = subprocess.CompletedProcess(command, status, out.decode("utf-8", "replace"),
                                             err.decode("utf-8", "replace"))
    else:
        result = subprocess.run(command, capture_output=True, text=True, stdin=subprocess.DEVNULL,
                                pass_fds=() if writer is None else (writer,))
    try:
        report = json.loads(result.stdout)
    except json.JSONDecodeError:
        report = {"error": (result.stderr or result.stdout).strip()[-2000:] or "no output"}
    if not isinstance(report, dict):
        report = {"error": "unexpected installer output"}
    report["exit_code"] = result.returncode
    return report


def _failed(report: dict) -> bool:
    return "error" in report or report.get("exit_code") == 2


# --- the owner-only command list ----------------------------------------------------------


def _parser_commands(cli: Path) -> list[str]:
    """Every subcommand cli.py's build_parser adds, read from the source, never run."""

    tree = ast.parse(cli.read_text(encoding="utf-8"))
    names: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef) and node.name == "build_parser":
            for call in ast.walk(node):
                if (isinstance(call, ast.Call) and isinstance(call.func, ast.Attribute)
                        and call.func.attr == "add_parser"):
                    first = call.args[0] if call.args else None
                    if not (isinstance(first, ast.Constant) and isinstance(first.value, str)):
                        raise InstallRefused("the orchestrator's command list could not be read")
                    names.append(first.value)
    return names


def _primary_commands(host_commands: Path) -> list[str]:
    tree = ast.parse(host_commands.read_text(encoding="utf-8"))
    for node in tree.body:
        if (isinstance(node, ast.Assign) and isinstance(node.value, ast.Tuple)
                and any(isinstance(t, ast.Name) and t.id == "PRIMARY_HOST_COMMANDS" for t in node.targets)):
            values = [item.value for item in node.value.elts if isinstance(item, ast.Constant)]
            if len(values) == len(node.value.elts) and all(isinstance(v, str) for v in values):
                return values
    raise InstallRefused("the orchestrator's command list could not be read")


def owner_only_commands(orchestration: Path = ORCHESTRATION) -> list[str]:
    """CLI subcommands minus the primary-host ones, plus the rule commands: never Claude's."""

    parsed = _parser_commands(orchestration / "cli.py")
    primary = _primary_commands(orchestration / "codex_agents" / "host_commands.py")
    if not parsed or not primary or not set(primary) <= set(parsed):
        raise InstallRefused("the orchestrator's command list could not be read")
    names = [name for name in parsed if name not in primary]
    names += [name for name in ALWAYS_OWNER_ONLY if name not in names]
    if any(not re.fullmatch(r"[a-z][a-z0-9-]*", name) for name in names):
        raise InstallRefused("the orchestrator's command list could not be read")
    return names


def deny_rules(orchestration: Path = ORCHESTRATION) -> list[str]:
    """The Claude Code permission deny rules install adds, in a stable order.

    Each owner command gets two Bash rules: the command alone and the command with
    arguments. The leading ``*`` covers ``python3``, ``python3 -I -B -S``, an absolute
    interpreter, ``./`` and absolute paths to the CLI alike. Deny rules are a policy layer
    on Claude Code's tools, not a sandbox: a command spelled another way, or a script that
    starts the CLI itself, is not matched.
    """

    return [
        *_rules_for(owner_only_commands(orchestration), PROTECTED_EDITS),
        *(f"Bash({pattern})" for pattern in PROTECTED_SHELL),
    ]


def _rules_for(commands, edits) -> list[str]:
    rules: list[str] = []
    for name in commands:
        rules += [f"Bash({CLI_PATTERN} {name})", f"Bash({CLI_PATTERN} {name} *)"]
    rules += [f"Edit({path})" for path in edits]
    return rules


def generated_rules(orchestration: Path = ORCHESTRATION) -> set[str]:
    """Every rule this installer or an earlier release's ever adds."""

    return {*deny_rules(orchestration), *_rules_for(HISTORICAL_OWNER_ONLY, HISTORICAL_PROTECTED_EDITS)}


# --- .claude/settings.json ---------------------------------------------------------------


class _Project:
    """The target folder pinned by a descriptor; files below it are opened without following
    any symlink, so a planted link cannot redirect a read or a write."""

    def __init__(self, target: Path) -> None:
        self.fd = os.open(os.path.realpath(target), os.O_RDONLY | os.O_DIRECTORY)

    def close(self) -> None:
        os.close(self.fd)

    def _parent(self, relative: str, *, create: bool) -> tuple[int, str]:
        parts = relative.split("/")
        descriptor = os.dup(self.fd)
        try:
            for part in parts[:-1]:
                if create:
                    try:
                        os.mkdir(part, 0o755, dir_fd=descriptor)
                    except FileExistsError:
                        pass
                child = os.open(part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=descriptor)
                os.close(descriptor)
                descriptor = child
        except FileNotFoundError:
            os.close(descriptor)
            raise
        except OSError as exc:
            os.close(descriptor)
            raise InstallRefused(f"{relative} has a symlinked or unusable folder") from exc
        return descriptor, parts[-1]

    def read(self, relative: str) -> bytes | None:
        try:
            parent, name = self._parent(relative, create=False)
        except FileNotFoundError:
            return None
        try:
            try:
                info = os.stat(name, dir_fd=parent, follow_symlinks=False)
            except FileNotFoundError:
                return None
            if not stat.S_ISREG(info.st_mode):
                raise InstallRefused(f"{relative} is a symlink or not a regular file")
            handle = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=parent)
            try:
                data = os.read(handle, MAX_SETTINGS_BYTES + 1)
            finally:
                os.close(handle)
            if len(data) > MAX_SETTINGS_BYTES:
                raise InstallRefused(f"{relative} is too large to merge safely")
            return data
        finally:
            os.close(parent)

    def _current(self, parent: int, name: str) -> bytes | None:
        try:
            info = os.stat(name, dir_fd=parent, follow_symlinks=False)
        except FileNotFoundError:
            return None
        if not stat.S_ISREG(info.st_mode):
            return b"\0not a regular file"
        handle = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=parent)
        try:
            return os.read(handle, MAX_SETTINGS_BYTES + 1)
        finally:
            os.close(handle)

    def publish(self, relative: str, content: bytes, before: bytes | None, staging: int | None) -> None:
        """Replace `relative` with `content`, unless it no longer holds `before`.

        The new file is written in the owner's staging folder (`staging`, a pinned descriptor
        outside the project) and renamed into place from there, so no agent can swap it
        between writing and publishing; the destination is compared with `before` right
        before the rename. Only when the staging folder is on another file system does the
        file go through a fresh, randomly named temporary file beside the destination.
        """

        parent, name = self._parent(relative, create=True)
        temporary = f".{name}.{secrets.token_hex(8)}.tmp"
        source = None
        try:
            if staging is not None:
                _write_new(staging, temporary, content, 0o644)
                source = staging
            if self._current(parent, name) != before:
                raise InstallRefused(f"{relative} changed while setup ran, so it was not overwritten; "
                                     "run setup again")
            if source is not None:
                try:
                    os.rename(temporary, name, src_dir_fd=source, dst_dir_fd=parent)
                    return
                except OSError as exc:
                    if exc.errno != errno.EXDEV:
                        raise
                    os.unlink(temporary, dir_fd=source)
                    source = None
            _write_new(parent, temporary, content, 0o644)
            source = parent
            if self._current(parent, name) != before:
                raise InstallRefused(f"{relative} changed while setup ran, so it was not overwritten; "
                                     "run setup again")
            os.rename(temporary, name, src_dir_fd=parent, dst_dir_fd=parent)
            source = None
        finally:
            if source is not None:
                try:
                    os.unlink(temporary, dir_fd=source)
                except OSError:
                    pass
            os.close(parent)

    def remove(self, relative: str, before: bytes | None) -> None:
        try:
            parent, name = self._parent(relative, create=False)
        except FileNotFoundError:
            return
        try:
            current = self._current(parent, name)
            if current is None:
                return
            if current != before:
                raise InstallRefused(f"{relative} changed while setup ran, so it was not removed; "
                                     "run setup again")
            os.unlink(name, dir_fd=parent)
        finally:
            os.close(parent)


def _write_new(directory: int, name: str, content: bytes, mode: int) -> None:
    handle = os.open(name, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, mode, dir_fd=directory)
    try:
        _write_all(handle, content)
        os.fchmod(handle, mode)
        os.fsync(handle)
    except BaseException:
        os.close(handle)
        handle = -1
        try:
            os.unlink(name, dir_fd=directory)  # No partial file is left behind (review 040-s5-wizard-3 d).
        except OSError:
            print(f"Warning: a partial file, {name}, could not be removed; delete it.", file=sys.stderr)
        raise
    finally:
        if handle >= 0:
            os.close(handle)


NOT_SET_UP = "CoCoLo is not set up on this account yet"


class OwnerStateNotSetUp(InstallRefused):
    """A read-only preview found no owner state and no history of it: the account was never set up. Nothing was created."""


_FRESH_PREVIEW_REFUSAL = ("Run ./setup.sh first to create your private folder. "
                          "The installer needs it to preview changes safely.")


def _prepare_owner_state(*, preview: bool = False) -> None:
    """Check the owner location before Git. Only an accepted installation
    can initialize missing private directories. Guided setup owns migration.
    Existing state remains subject to all session and admission checks.
    """

    def present(path: Path) -> bool:
        # Only an absent entry proves freshness; unreadability is not absence.
        try:
            path.lstat()
        except FileNotFoundError:
            return False
        return True

    try:
        base = attest.default_state_root()
        default = attest.host_paths.default_state_root()
        legacy = attest.host_paths.legacy_state_root()
        older = legacy is not None and present(legacy)
        if older and present(default):
            raise InstallRefused("both legacy and default learning state folders exist; "
                                 "resolve the competing roots before installation")
        if older or base != default:
            raise InstallRefused("Older records need your approval to move. Run ./setup.sh for guided setup "
                                 "and review the signer before you approve the move.")
        if present(base):
            return
        admission = attest.clone_module("git_admission")
        roots = (default,) if legacy is None else (default, legacy)
        if any(present(admission._anchor_path(root)) for root in roots):
            raise InstallRefused("the learning state is missing but its Git admission history survives; "
                                 "restore the state or use explicit owner recovery")
        # Check history without recovery or writes, even when the whole parent
        # chain is absent. A lost primary must never become fresh state.
        admission._load(base)
        parent = base.parent
        while not present(parent):
            parent = parent.parent
        descriptor, _canonical = attest._open_verified_directory(parent)
        os.close(descriptor)
        if preview:
            raise OwnerStateNotSetUp(_FRESH_PREVIEW_REFUSAL)
        attest.host_paths.prepare_default_state_root()
        descriptor, _canonical = attest._open_verified_directory(base.parent)
        try:
            state_fd = attest._private_child(descriptor, base.name, create=True)
            os.close(state_fd)
        finally:
            os.close(descriptor)
    except (attest.AttestError, attest.host_paths.HostPathError) as exc:
        raise InstallRefused(str(exc)) from None
    except (OSError, ValueError) as exc:
        raise InstallRefused("the owner's learning state folder cannot be prepared safely") from exc


class OwnerState:
    """The installer's owner-only folder in the owner's learning state, opened by verified
    descriptors. It holds each project's ownership record (which deny rules the installer
    added) and stages settings files before they are published, outside every project."""

    FOLDER = "installer"

    def __init__(self, *, create: bool) -> None:
        self.fd: int | None = None
        try:
            base = attest.default_state_root()  # refuses a bad XDG_STATE_HOME or an unsafe ~/.local
        except attest.AttestError as exc:
            raise InstallRefused(str(exc)) from None
        try:
            if create:
                if base == attest.host_paths.default_state_root():
                    attest.host_paths.prepare_default_state_root()
                    base.mkdir(mode=0o700, exist_ok=True)
                else:
                    base.mkdir(mode=0o700, parents=True, exist_ok=True)
            elif not base.is_dir():
                return
            base_fd, _canonical = attest._open_verified_directory(base)
        except (OSError, attest.AttestError, attest.host_paths.HostPathError) as exc:
            raise InstallRefused(f"the owner's learning state folder cannot be used safely: {exc}") from None
        try:
            self.fd = attest._private_child(base_fd, self.FOLDER, create=create)
        except FileNotFoundError:
            self.fd = None
        except (OSError, attest.AttestError) as exc:
            raise InstallRefused(f"the installer's folder in the learning state cannot be used: {exc}") from None
        finally:
            os.close(base_fd)

    def close(self) -> None:
        if self.fd is not None:
            os.close(self.fd)

    @staticmethod
    def record_name(target: Path) -> str:
        digest = hashlib.sha256(os.path.realpath(target).encode("utf-8", "surrogateescape")).hexdigest()
        return f"claude-settings-{digest[:32]}.json"

    def read(self, name: str) -> bytes | None:
        if self.fd is None:
            return None
        try:
            handle = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=self.fd)
        except FileNotFoundError:
            return None
        try:
            if not stat.S_ISREG(os.fstat(handle).st_mode):
                raise InstallRefused("the installer's ownership record is not a regular file")
            return os.read(handle, MAX_SETTINGS_BYTES + 1)
        finally:
            os.close(handle)

    def write(self, name: str, content: bytes) -> None:
        temporary = f".{name}.{secrets.token_hex(8)}.tmp"
        _write_new(self.fd, temporary, content, 0o600)
        try:
            os.rename(temporary, name, src_dir_fd=self.fd, dst_dir_fd=self.fd)
        except BaseException:
            os.unlink(temporary, dir_fd=self.fd)
            raise

    def remove(self, name: str) -> None:
        if self.fd is None:
            return
        try:
            os.unlink(name, dir_fd=self.fd)
        except FileNotFoundError:
            pass

    def staging(self) -> int | None:
        """An owner-only staging folder's descriptor; the caller removes it with `unstage`."""

        if self.fd is None:
            return None
        name = f"staging-{secrets.token_hex(8)}"
        os.mkdir(name, 0o700, dir_fd=self.fd)
        self._staging = name
        return os.open(name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=self.fd)

    def unstage(self, descriptor: int | None) -> None:
        if descriptor is None:
            return
        try:
            for leftover in os.listdir(descriptor):
                os.unlink(leftover, dir_fd=descriptor)
        finally:
            os.close(descriptor)
            os.rmdir(self._staging, dir_fd=self.fd)


class EnforceState(OwnerState):
    """S53g: the guard's owner-only folder (beside the installer's), holding each project's guard-hooks record."""

    FOLDER = "enforce"


def _dump(value: dict) -> bytes:
    return (json.dumps(value, indent=2, ensure_ascii=False) + "\n").encode("utf-8")


def _load_settings(project: _Project) -> tuple[dict | None, bytes | None]:
    raw = project.read(CLAUDE_SETTINGS)
    if raw is None:
        return None, None
    try:
        data = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        raise InstallRefused(f"{CLAUDE_SETTINGS} is not valid JSON, so it cannot be merged safely") from None
    if not isinstance(data, dict):
        raise InstallRefused(f"{CLAUDE_SETTINGS} is not a JSON object, so it cannot be merged safely")
    permissions = data.get("permissions")
    if permissions is not None and not isinstance(permissions, dict):
        raise InstallRefused(f"{CLAUDE_SETTINGS} has a permissions value that is not an object")
    if isinstance(permissions, dict) and not isinstance(permissions.get("deny", []), list):
        raise InstallRefused(f"{CLAUDE_SETTINGS} has a permissions.deny value that is not a list")
    return data, raw


def _load_record(raw: bytes | None, generated: set[str], where: str) -> dict | None:
    """An ownership record of the entries the installer added, keeping only generated rules.

    An entry outside every set this installer generates is never treated as the installer's.
    """

    if raw is None:
        return None
    try:
        record = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        record = None
    flags = ("created_settings_file", "created_permissions", "created_deny")
    if (not isinstance(record, dict) or record.get("format") != 1
            or not all(isinstance(record.get(flag), bool) for flag in flags)
            or not isinstance(record.get("deny"), list)
            or not all(isinstance(item, str) for item in record["deny"])):
        raise InstallRefused(f"{where} is unreadable; restore or delete it before continuing")
    return {**record, "deny": [entry for entry in record["deny"] if entry in generated]}


def _record_bytes(record: dict) -> bytes:
    return (json.dumps(record, indent=2, sort_keys=True) + "\n").encode("utf-8")


def plan_settings(target: Path, operation: str, *, orchestration: Path = ORCHESTRATION) -> dict:
    """What install or remove does to .claude/settings.json, with the bytes to write.

    Install adds every missing deny rule and records which ones it added in the owner's
    learning state (OwnerState), outside the project, so nothing in the project can claim a
    rule for the installer; user entries are never dropped or reordered. Remove takes out
    only the entries recorded there, then the permissions and deny keys and the file itself
    when install created them and they are now empty. An entry not recorded is never
    removed. A record an earlier version kept in the project (LEGACY_RECORD) is used once,
    only while no owner record exists and only for generated rules, then deleted.
    Returns {"action", "changed_paths", "writes", "original", "order"}.
    """

    generated = generated_rules(orchestration)
    project = _Project(target)
    try:
        data, raw = _load_settings(project)
        legacy_raw = project.read(LEGACY_RECORD)
    finally:
        project.close()
    owner = OwnerState(create=False)
    try:
        owner_raw = owner.read(OwnerState.record_name(target))
    finally:
        owner.close()
    if owner_raw is not None:
        record = _load_record(owner_raw, generated, "the installer's ownership record")
    else:
        record = _load_record(legacy_raw, generated, LEGACY_RECORD)
    # The bytes this plan was made from: apply_settings writes nothing if any of them changed.
    original = {CLAUDE_SETTINGS: raw, LEGACY_RECORD: legacy_raw, OWNER_RECORD: owner_raw}
    writes: dict[str, bytes | None] = {}
    if legacy_raw is not None:
        writes[LEGACY_RECORD] = None
    if operation == "remove":
        removed: list[str] = []
        if record is not None and data is not None:
            ours = set(record["deny"])
            updated = json.loads(json.dumps(data))
            permissions = updated.get("permissions")
            if isinstance(permissions, dict) and isinstance(permissions.get("deny"), list):
                keep = []
                for entry in permissions["deny"]:
                    if isinstance(entry, str) and entry in ours:
                        removed.append(entry)
                    else:
                        keep.append(entry)
                permissions["deny"] = keep
                if record["created_deny"] and not keep:
                    del permissions["deny"]
                if record["created_permissions"] and not permissions:
                    del updated["permissions"]
            if record["created_settings_file"] and not updated:
                writes[CLAUDE_SETTINGS] = None
            elif updated != data:
                writes[CLAUDE_SETTINGS] = _dump(updated)
        if owner_raw is not None:
            writes[OWNER_RECORD] = None
        # Settings first, then the records: a failure in between leaves a record naming entries
        # already gone, which the next install or removal handles.
        order = [key for key in (CLAUDE_SETTINGS, OWNER_RECORD, LEGACY_RECORD) if key in writes]
        action = "remove" if writes else "none"
        return {"action": action, "changed_paths": sorted(set(writes) - {OWNER_RECORD}), "writes": writes,
                "removed": removed, "original": original, "order": order}
    desired = deny_rules(orchestration)
    previous = set(record["deny"]) if record else set()
    updated = json.loads(json.dumps(data)) if data is not None else {}
    permissions = updated.setdefault("permissions", {})
    deny = permissions.setdefault("deny", [])
    # Entries install added earlier that this version no longer wants go; everything else stays.
    deny[:] = [entry for entry in deny if not (isinstance(entry, str) and entry in previous
                                                 and entry not in desired)]
    present = {entry for entry in deny if isinstance(entry, str)}
    added = [rule for rule in desired if rule not in present]
    deny.extend(added)
    new_record = {
        "format": 1,
        "project": os.path.realpath(target),
        "created_settings_file": record["created_settings_file"] if record else data is None,
        "created_permissions": (record["created_permissions"] if record else False)
        or data is None or "permissions" not in data,
        "created_deny": (record["created_deny"] if record else False)
        or data is None or "deny" not in (data.get("permissions") or {}),
        "deny": [rule for rule in desired if rule in previous or rule in added],
    }
    if data is None or updated != data:
        writes[CLAUDE_SETTINGS] = _dump(updated)
    if owner_raw is None or _record_bytes(new_record) != owner_raw:
        writes[OWNER_RECORD] = _record_bytes(new_record)
    action = "unchanged" if not set(writes) - {OWNER_RECORD} else ("create" if data is None else "merge")
    # The owner record first, then the settings: a failure in between leaves a record that
    # claims entries not yet in the settings, which the next install adds and owns and a
    # removal skips. The project's old record goes last, once the owner record exists.
    order = [key for key in (OWNER_RECORD, CLAUDE_SETTINGS, LEGACY_RECORD) if key in writes]
    return {"action": action, "changed_paths": sorted(set(writes) - {OWNER_RECORD}), "writes": writes,
            "added": added, "original": original, "order": order}


def apply_settings(target: Path, plan: dict) -> None:
    """Write a plan made moments before; refuse if anything it read has changed.

    Every file is compared with the bytes the plan read; the settings file again right
    before its rename (Project.publish). The ownership record lives in the owner's state.
    """

    name = OwnerState.record_name(target)
    project = _Project(target)
    owner = OwnerState(create=OWNER_RECORD in plan["writes"] and plan["writes"][OWNER_RECORD] is not None
                       or CLAUDE_SETTINGS in plan["writes"])
    staging = None
    try:
        for key in (CLAUDE_SETTINGS, LEGACY_RECORD):
            if project.read(key) != plan["original"][key]:
                raise InstallRefused(f"{key} changed while setup ran, so it was not overwritten; run setup again")
        if owner.read(name) != plan["original"][OWNER_RECORD]:
            raise InstallRefused("the installer's ownership record changed while setup ran; run setup again")
        for key in plan["order"]:
            content = plan["writes"][key]
            if key == OWNER_RECORD:
                owner.remove(name) if content is None else owner.write(name, content)
            elif content is None:
                project.remove(key, plan["original"][key])
            else:
                staging = owner.staging()
                try:
                    project.publish(key, content, plan["original"][key], staging)
                finally:
                    owner.unstage(staging)
                    staging = None
    finally:
        owner.close()
        project.close()


def verify_settings(target: Path, *, orchestration: Path = ORCHESTRATION) -> dict:
    project = _Project(target)
    try:
        data, _ = _load_settings(project)
    except InstallRefused as exc:
        return {"ready": False, "error": str(exc)}
    finally:
        project.close()
    deny = ((data or {}).get("permissions") or {}).get("deny") or []
    missing = [rule for rule in deny_rules(orchestration) if rule not in deny]
    report = {"ready": data is not None and not missing, "settings": CLAUDE_SETTINGS, "missing": missing}
    if isinstance(data, dict) and "hooks" in data:
        # The installer never writes hooks here (its guard hooks go in the local settings, S53g); Claude Code runs
        # them on the host. A Codex session that can write the project could have added them, so the owner is told.
        report["warnings"] = [
            ".claude/settings.json defines hooks, which the installer did not write and Claude "
            "Code runs outside any sandbox; check that you added them yourself"
        ]
    if not report["ready"]:
        report["required_action"] = (
            "the Claude Code permission rules that keep owner commands away from a Claude primary "
            "are missing from .claude/settings.json; run install again (./setup.sh, Update the install)"
        )
    return report


def _settings_report(plan: dict) -> dict:
    return {key: value for key, value in plan.items() if key not in ("writes", "original", "order")}


# --- S53g ENFORCE: the orchestration guard in the Claude settings ------------------------------------------------

GUARD_COMMAND = re.compile(r"/enforce/guard-[0-9a-f]{16}\.py'( [0-9a-f]{64})? --host claude --event (pre-tool-use|"
                           r"subagent-start|session-start) --state '")


def _handlers(hooks) -> list:
    """Every handler command in a settings hooks value, or [] for a shape that is not hooks."""
    commands: list = []
    if not isinstance(hooks, dict):
        return commands
    for groups in hooks.values():
        for group in groups if isinstance(groups, list) else []:
            for handler in (group.get("hooks") if isinstance(group, dict) else None) or []:
                commands.append(handler.get("command") if isinstance(handler, dict) else None)
    return commands


def _load_local_settings(project: _Project) -> tuple[dict | None, bytes | None]:
    raw = project.read(CLAUDE_LOCAL_SETTINGS)
    if raw is None:
        return None, None
    try:
        data = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        raise InstallRefused(f"{CLAUDE_LOCAL_SETTINGS} is not valid JSON, so it cannot be merged safely") from None
    if not isinstance(data, dict):
        raise InstallRefused(f"{CLAUDE_LOCAL_SETTINGS} is not a JSON object, so it cannot be merged safely")
    return data, raw


def _enforce_record_name(target: Path) -> str:
    digest = hashlib.sha256(os.path.realpath(target).encode("utf-8", "surrogateescape")).hexdigest()
    return f"hooks-{digest[:32]}.json"


def _load_enforce_record(raw: bytes | None) -> dict | None:
    if raw is None:
        return None
    try:
        record = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        record = None
    if (not isinstance(record, dict) or set(record) != {"format", "project", "created_file", "created_hooks", "commands"}
            or record["format"] != 1 or not isinstance(record["created_hooks"], bool)
            or not isinstance(record["created_file"], bool)
            or not isinstance(record["commands"], list)
            or not all(isinstance(item, str) and GUARD_COMMAND.search(item) for item in record["commands"])):
        raise InstallRefused("the installer's guard-hooks record is unreadable; restore or delete it before continuing")
    return record


def _group_in_place(hooks, event: str, group: dict) -> bool:
    """True when `hooks` holds each handler of a desired guard group under `event` as it should be: synchronous, not
    disabled, with the group's matcher (PreToolUse: '*')."""
    if not isinstance(hooks, dict) or not isinstance(hooks.get(event), list):
        return False
    for handler in group["hooks"]:
        if event == "PreToolUse":
            if not enforce.guard.blocking_handler_present(hooks, handler["command"]):
                return False
            continue
        if not any(isinstance(candidate, dict) and isinstance(candidate.get("hooks"), list)
                   and any(isinstance(item, dict) and item.get("command") == handler["command"]
                           and item.get("type") == "command" and not item.get("async") and not item.get("disabled")
                           for item in candidate["hooks"])
                   for candidate in hooks[event]):
            return False
    return True


def plan_enforcement(target: Path, operation: str) -> dict:
    """What install or remove does to the guard hooks in .claude/settings.local.json (S53g EN-3, EN-6).

    Install adds CoCoLo's guard (PreToolUse, every tool) and its records (SubagentStart, SessionStart) as groups of
    their own, and replaces the ones an earlier install added (recorded in the owner's state, never in the project).
    User hooks and other settings are never changed. Remove takes out only recorded handlers, and the hooks key when
    install created it and it is now empty, and the file when install created it and it is now empty. Returns {"action", "changed_paths", "writes", "original", "order", ...}.
    """
    project = _Project(target)
    try:
        data, raw = _load_local_settings(project)
    finally:
        project.close()
    owner = EnforceState(create=False)
    try:
        owner_raw = owner.read(_enforce_record_name(target))
    finally:
        owner.close()
    record = _load_enforce_record(owner_raw)
    previous = set(record["commands"]) if record else set()
    hooks_value = (data or {}).get("hooks")
    if hooks_value is not None and (not isinstance(hooks_value, dict) or not all(
            isinstance(groups, list) for groups in hooks_value.values())):
        raise InstallRefused(f"{CLAUDE_LOCAL_SETTINGS} has a hooks value that is not an object of lists")
    original = {CLAUDE_LOCAL_SETTINGS: raw, ENFORCE_RECORD: owner_raw}
    desired: dict = {}
    interpreter = None
    if operation != "remove":
        try:
            interpreter = enforce.stable_interpreter(_python())
            desired = enforce.claude_hooks(interpreter, enforce.state_path())
        except (enforce.EnforceError, ValueError) as exc:
            raise InstallRefused(f"the orchestration guard cannot be set up: {exc}") from None
    wanted = {handler["command"] for groups in desired.values() for group in groups for handler in group["hooks"]}
    updated = json.loads(json.dumps(data)) if data is not None else {}
    hooks = updated.get("hooks")
    removed: list[str] = []
    if hooks is not None:
        for event in list(hooks):
            groups = []
            for group in hooks[event]:
                if isinstance(group, dict) and isinstance(group.get("hooks"), list):
                    kept = [handler for handler in group["hooks"]
                            if not (isinstance(handler, dict) and handler.get("command") in previous
                                    and handler.get("command") not in wanted)]
                    removed += [handler["command"] for handler in group["hooks"] if handler not in kept]
                    if not kept and group["hooks"]:
                        continue
                    group = {**group, "hooks": kept}
                groups.append(group)
            if groups:
                hooks[event] = groups
            else:
                del hooks[event]
    added: list[str] = []
    if desired and not all(_group_in_place(hooks, event, group) for event, groups in desired.items()
                           for group in groups):
        # R2-H6: a guard handler under the wrong event, with another matcher, async or disabled is repaired: every
        # handler running this release's guard is taken out and the right groups are added.
        if hooks is not None:
            for event in list(hooks):
                groups = []
                for group in hooks[event]:
                    if isinstance(group, dict) and isinstance(group.get("hooks"), list):
                        kept = [handler for handler in group["hooks"]
                                if not (isinstance(handler, dict) and handler.get("command") in wanted)]
                        removed += [handler["command"] for handler in group["hooks"] if handler not in kept]
                        if not kept and group["hooks"]:
                            continue
                        group = {**group, "hooks": kept}
                    groups.append(group)
                if groups:
                    hooks[event] = groups
                else:
                    del hooks[event]
        for event, groups in desired.items():
            for group in groups:
                if hooks is None:
                    hooks = updated["hooks"] = {}
                hooks.setdefault(event, []).append(json.loads(json.dumps(group)))
                added += [handler["command"] for handler in group["hooks"]]
    if operation == "remove" and record is not None and record["created_hooks"] and hooks == {}:
        del updated["hooks"]
    if operation == "remove" and record is not None and record["created_file"] and updated == {}:
        updated = None
    writes: dict[str, bytes | None] = {}
    if operation == "remove":
        if record is not None and data is not None and updated != data:
            writes[CLAUDE_LOCAL_SETTINGS] = None if updated is None else _dump(updated)
        if owner_raw is not None:
            writes[ENFORCE_RECORD] = None
        order = [key for key in (CLAUDE_LOCAL_SETTINGS, ENFORCE_RECORD) if key in writes]
        action = "remove" if writes else "none"
    else:
        created_hooks = (record["created_hooks"] if record else False) or data is None or "hooks" not in data
        # Commands an earlier install added stay owned while the settings still hold them: the record is written
        # before the settings, and an interrupted update must leave the old guard removable by the next run.
        still_there = previous & set(_handlers((data or {}).get("hooks")))
        created_file = (record["created_file"] if record else False) or data is None
        new_record = {"format": 1, "project": os.path.realpath(target), "created_file": created_file,
                      "created_hooks": created_hooks,
                      "commands": sorted(wanted | still_there)}
        if data is None or updated != data:
            writes[CLAUDE_LOCAL_SETTINGS] = _dump(updated)
        if owner_raw is None or _record_bytes(new_record) != owner_raw:
            writes[ENFORCE_RECORD] = _record_bytes(new_record)
        # The record first: a failure before the settings leaves a record naming hooks not there yet (added next run).
        order = [key for key in (ENFORCE_RECORD, CLAUDE_LOCAL_SETTINGS) if key in writes]
        action = "merge" if CLAUDE_LOCAL_SETTINGS in writes else "unchanged"
    return {"action": action, "changed_paths": [CLAUDE_LOCAL_SETTINGS] if CLAUDE_LOCAL_SETTINGS in writes else [],
            "writes": writes, "original": original, "order": order, "added": added, "removed": removed,
            "interpreter": interpreter, "operation": operation}


def apply_enforcement(target: Path, plan: dict) -> dict:
    """Install the guard files first (a new guard by digest; the old one stays), then the record and the settings,
    refusing if anything the plan read has changed. Returns the guard's file report on install."""
    report: dict = {}
    if plan["operation"] != "remove":
        try:
            report = enforce.install_guard(plan["interpreter"])
        except (enforce.EnforceError, OSError, ValueError) as exc:
            raise InstallRefused(f"the orchestration guard could not be installed: {exc}") from None
    name = _enforce_record_name(target)
    project = _Project(target)
    owner = EnforceState(create=True)
    try:
        if project.read(CLAUDE_LOCAL_SETTINGS) != plan["original"][CLAUDE_LOCAL_SETTINGS]:
            raise InstallRefused(f"{CLAUDE_LOCAL_SETTINGS} changed while setup ran, so it was not overwritten; run setup again")
        if owner.read(name) != plan["original"][ENFORCE_RECORD]:
            raise InstallRefused("the installer's guard-hooks record changed while setup ran; run setup again")
        for key in plan["order"]:
            content = plan["writes"][key]
            if key == ENFORCE_RECORD:
                owner.remove(name) if content is None else owner.write(name, content)
            elif content is None:
                project.remove(key, plan["original"][key])
            else:
                staging = owner.staging()
                try:
                    project.publish(key, content, plan["original"][key], staging)
                finally:
                    owner.unstage(staging)
    finally:
        owner.close()
        project.close()
    if plan["operation"] != "remove":
        report = {**report, **local_settings_excluded(target)}
    return report


LOCAL_EXCLUDE_LINE = "/" + CLAUDE_LOCAL_SETTINGS
# The owner rollback's backups (scripts/enforce-rollback.sh) keep the same machine paths (R2-F).
BACKUP_EXCLUDE_LINE = "/" + CLAUDE_LOCAL_SETTINGS + ".cocolo-off-*"


def local_settings_excluded(target: Path) -> dict:
    """Keep .claude/settings.local.json (it names this machine's paths) out of every commit: one line in the
    repository's own .git/info/exclude (local, never committed; added once), and a warning when it is tracked already."""
    warnings: list[str] = []
    result = _git_run(target, "rev-parse", "--git-common-dir")
    if result.returncode != 0 or not result.stdout.strip():
        return {"warnings": [f"{CLAUDE_LOCAL_SETTINGS} could not be excluded from commits: not a git checkout"]}
    common = Path(result.stdout.strip())
    common = common if common.is_absolute() else Path(target) / common
    exclude = common / "info" / "exclude"
    try:
        existing = exclude.read_text(encoding="utf-8") if exclude.is_file() else ""
    except (OSError, UnicodeDecodeError) as exc:
        raise InstallRefused(f"the repository's info/exclude cannot be read: {exc}") from None
    missing = [line for line in (LOCAL_EXCLUDE_LINE, BACKUP_EXCLUDE_LINE) if line not in existing.splitlines()]
    if missing:
        exclude.parent.mkdir(parents=True, exist_ok=True)
        with open(exclude, "a", encoding="utf-8") as handle:
            handle.write(("" if not existing or existing.endswith("\n") else "\n") + "".join(line + "\n"
                                                                                            for line in missing))
    tracked = _git_run(target, "ls-files", "--", CLAUDE_LOCAL_SETTINGS)
    if tracked.returncode == 0 and tracked.stdout.strip():
        warnings.append(f"{CLAUDE_LOCAL_SETTINGS} is committed in this repository, but it names this machine's paths: "
                        f"remove it from the index (git rm --cached {CLAUDE_LOCAL_SETTINGS}) and commit")
    return {"warnings": warnings} if warnings else {}


def restore_enforcement(target: Path, plan: dict) -> None:
    """Undo an applied plan exactly: the local settings and the record go back to the bytes the plan read (only if
    they are still what it wrote). Guard files are never deleted, so restored hooks name files that exist."""
    keys = (CLAUDE_LOCAL_SETTINGS, ENFORCE_RECORD)
    written = {key: plan["writes"][key] if key in plan["writes"] else plan["original"][key] for key in keys}
    reverse = {"operation": "remove", "writes": {key: plan["original"][key] for key in plan["order"]},
               "original": written, "order": list(reversed(plan["order"]))}
    apply_enforcement(target, reverse)


def _project_disables_hooks(target: Path) -> str | None:
    project = _Project(target)
    try:
        for name in (CLAUDE_SETTINGS, CLAUDE_LOCAL_SETTINGS):
            try:
                raw = project.read(name)
                data = json.loads(raw.decode("utf-8")) if raw is not None else None
            except (InstallRefused, UnicodeDecodeError, ValueError):
                return f"{name} cannot be read"
            if isinstance(data, dict) and data.get("disableAllHooks") is True:
                return f"{name} turns all hooks off (disableAllHooks)"
    finally:
        project.close()
    user = Path(os.environ.get("HOME") or os.path.expanduser("~")) / ".claude" / "settings.json"
    try:
        raw = enforce._read(user, MAX_SETTINGS_BYTES)
        data = json.loads(raw.decode("utf-8")) if raw is not None else None
    except (enforce.EnforceError, UnicodeDecodeError, ValueError):
        return "your user Claude settings (~/.claude/settings.json) cannot be read"
    if isinstance(data, dict) and data.get("disableAllHooks") is True:
        return "your user Claude settings (~/.claude/settings.json) turn all hooks off (disableAllHooks)"
    return None


def _codex_project_level(target: Path) -> tuple[str | None, str | None]:
    """('project', None) when the project's .codex/hooks.json holds this release's Codex guard as the synchronous
    PreToolUse handler for every tool (R2-M3; trust-dependent), else (None, why)."""
    try:
        folder = enforce.state_dir()
        install = enforce.read_install(folder)
        if install is None:
            return None, "the guard is not installed"
        expected = enforce.guard.hook_command(install["interpreter"], folder / install["guard"], folder, "codex",
                                              "pre-tool-use", install["sha256"])
        project = _Project(target)
        try:
            raw = project.read(".codex/hooks.json")
        finally:
            project.close()
        data = json.loads(raw.decode("utf-8")) if raw is not None else None
    except (InstallRefused, enforce.EnforceError, OSError, ValueError):
        return None, "the project's .codex/hooks.json cannot be read"
    if isinstance(data, dict) and enforce.guard.blocking_handler_present(data.get("hooks"), expected):
        return "project", None
    return None, "the project's .codex/hooks.json does not hold the guard (Codex has no project-level guard)"


def not_offered_report(target: Path) -> dict:
    """What setup reports while S53g is not offered (D1067): an earlier test install of its guard in this project or
    the owner's state, with the owner rollback command. Reads only; never raises, never changes a file."""
    existing: list[str] = []
    try:
        project = _Project(target)
        try:
            data, _ = _load_local_settings(project)
        finally:
            project.close()
        if any(isinstance(command, str) and GUARD_COMMAND.search(command)
               for command in _handlers((data or {}).get("hooks"))):
            existing.append(f"guard hooks in {CLAUDE_LOCAL_SETTINGS}")
    except (InstallRefused, OSError, ValueError):
        existing.append(f"{CLAUDE_LOCAL_SETTINGS} could not be read to look for guard hooks")
    try:
        owner = EnforceState(create=False)
        try:
            if owner.read(_enforce_record_name(target)) is not None:
                existing.append("this project's guard record in your CoCoLo state")
        finally:
            owner.close()
        folder = enforce.state_dir()
        if folder is not None and any(folder.glob("guard-*.py")):
            existing.append("guard files in your CoCoLo state (they do nothing without hooks)")
    except (InstallRefused, enforce.EnforceError, OSError, ValueError):
        existing.append("your CoCoLo state could not be read to look for the guard")
    report: dict = {"action": "not_offered", "note": enforce.guard.NOT_OFFERED, "changed_paths": []}
    if existing:
        report["existing"] = existing
        report["rollback"] = (f"sh {shlex.quote(str(ROOT / 'scripts' / 'enforce-rollback.sh'))} "
                              f"{shlex.quote(str(target))}")
    return report


def verify_enforcement(target: Path) -> dict:
    """Each host's enforcement level (S53g EN-3): managed, project or not_enforced, with the reason. Ready means the
    Claude guard is on (project or managed); Codex needs the owner's managed requirement and is reported, not assumed."""
    project_level, reason = None, None
    try:
        project = _Project(target)
        try:
            data, _ = _load_local_settings(project)
        finally:
            project.close()
        folder = enforce.state_dir()
        install = enforce.read_install(folder)
        expected = (enforce.guard.hook_command(install["interpreter"], folder / install["guard"], folder, "claude",
                                               "pre-tool-use", install["sha256"]) if install else None)
        disabled = _project_disables_hooks(target)
        if expected is None:
            reason = "the guard is not installed"
        elif not enforce.guard.blocking_handler_present((data or {}).get("hooks"), expected):
            reason = ("the project's local Claude settings do not hold the guard as a synchronous PreToolUse hook for "
                      "every tool; run setup (Update the install)")
        elif disabled:
            reason = disabled
        else:
            project_level = "project"
    except (InstallRefused, enforce.EnforceError, OSError, ValueError) as exc:
        reason = str(exc)
    codex_level, codex_reason = _codex_project_level(target)
    hosts = {"claude": enforce.host_status("claude", project_level=project_level, project_reason=reason),
             "codex": enforce.host_status("codex", project_level=codex_level, project_reason=codex_reason)}
    # Codex 'managed-unprobed' or 'not_enforced' never blocks readiness: it needs the owner's admin step and live probe.
    return {"hosts": hosts, "ready": hosts["claude"]["level"] in ("project", "managed")}


# --- the Codex commands rule -------------------------------------------------------------

RULE_COMMAND = "remove-codex-rule"


def _owner_cli(target: Path, args: list[str], *, needs_install: bool = True) -> dict:
    """Run this repository's own CLI for the project, isolated; never the project's copy.

    Commands that depend on the installed files first require the installed orchestrator to
    be this release, byte for byte (attest.check_project_runtime).
    """

    try:
        if needs_install:
            attest.check_project_runtime(target)
        command = attest.cli_command(target, args)
    except attest.AttestError as exc:
        raise InstallRefused(str(exc)) from None
    if RUNNER is not None:  # `command` was built (and its trust checks made) above; it runs in this process
        status, out, err = RUNNER("cli", command[1 + len(attest.PYTHON_FLAGS) + 1:])
        result = subprocess.CompletedProcess(command, status, out.decode("utf-8", "replace"), "")
    else:
        writer = _PROJECT_WRITER.get()
        result = subprocess.run(command, capture_output=True, text=True, stdin=subprocess.DEVNULL,
                                pass_fds=() if writer is None else (writer,))
    try:
        report = json.loads(result.stdout)
    except json.JSONDecodeError:
        report = None
    return report if isinstance(report, dict) else {"ready": False}


def plan_codex_rule(target: Path) -> dict:
    """Remove takes out the Codex commands rule and its protected copy first.

    This repository's own ``remove-codex-rule --project-root <root>`` does it. It needs only
    the project's resolved path, so it works whatever version the project has installed, for
    a project in a temporary folder, and when no rule exists (it then removes nothing).
    """

    return {"action": RULE_COMMAND}


def apply_codex_rule(target: Path, plan: dict) -> dict:
    report = _owner_cli(target, [RULE_COMMAND, "--project-root", str(target)], needs_install=False)
    removed = report.get("removed")
    if report.get("ready") is not True or not isinstance(removed, list):
        return {"action": RULE_COMMAND, "error": "the Codex commands rule could not be removed",
                "exit_code": 2}
    return {"action": RULE_COMMAND, "removed": [item for item in removed if isinstance(item, str)]}


# --- operations --------------------------------------------------------------------------


def _open_root(target: Path) -> tuple[int, tuple[int, int]]:
    """A descriptor for the project folder and its identity. The folder above is resolved; the project folder
    itself is opened without following a link, so a project folder replaced by a link is refused."""

    parent = os.open(target.parent.resolve(), os.O_RDONLY | os.O_DIRECTORY)
    try:
        descriptor = os.open(target.name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=parent)
    finally:
        os.close(parent)
    info = os.fstat(descriptor)
    return descriptor, (info.st_dev, info.st_ino)


def _open_folder(root: int, parts: list[str], create: bool = False, modes: dict | None = None) -> int:
    """A descriptor for the folder reached from root through parts, following no symbolic link. A folder made here
    takes the mode `modes` saved for its path (a folder an update removed and rollback makes again keeps its mode,
    for example a private 0700 bytecode folder), else 0755."""

    descriptor = os.dup(root)
    try:
        for count, part in enumerate(parts, 1):
            try:
                following = os.open(part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=descriptor)
            except FileNotFoundError:
                if not create:
                    raise
                saved = (modes or {}).get("/".join(parts[:count]))
                os.mkdir(part, 0o755 if saved is None else saved, dir_fd=descriptor)
                following = os.open(part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=descriptor)
                if saved is not None:
                    os.fchmod(following, saved)
            os.close(descriptor)
            descriptor = following
        return descriptor
    except BaseException:
        os.close(descriptor)
        raise


def _read_file(folder: int, name: str, identity: bool = False):
    """A regular file's (bytes, mode), None when absent; with identity, (bytes, mode, (st_dev, st_ino)) of the
    descriptor that was read. The entry is examined with lstat first, so a FIFO or any other special file is
    refused without being opened, and the descriptor must be that same entry."""

    try:
        info = os.stat(name, dir_fd=folder, follow_symlinks=False)
    except FileNotFoundError:
        return None
    if not stat.S_ISREG(info.st_mode):
        raise InstallRefused(f"{name} is not a regular file")
    try:
        descriptor = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=folder)
    except OSError:
        raise InstallRefused(f"{name} cannot be used safely (unsafe_or_unavailable_path)") from None
    with os.fdopen(descriptor, "rb") as handle:
        opened = os.fstat(handle.fileno())
        if not stat.S_ISREG(opened.st_mode):
            raise InstallRefused(f"{name} is not a regular file")
        if (opened.st_dev, opened.st_ino) != (info.st_dev, info.st_ino):
            raise InstallRefused(f"{name} changed while it was read (unsafe_or_unavailable_path)")
        content = handle.read()
    if identity:
        return content, stat.S_IMODE(opened.st_mode), (opened.st_dev, opened.st_ino)
    return content, stat.S_IMODE(opened.st_mode)


def _manifest_files(root: int, manifest: str) -> list[str]:
    """The paths an installed package manifest lists, read without following links; none if unreadable."""

    parts = manifest.split("/")
    try:
        folder = _open_folder(root, parts[:-1])
    except OSError:
        return []
    try:
        content = _read_file(folder, parts[-1])
        files = json.loads(content[0])["files"] if content else {}
        return [path for path in files if isinstance(path, str)]
    except (InstallRefused, OSError, ValueError, KeyError, TypeError):
        return []
    finally:
        os.close(folder)


def _check_roots(root: int, name: str) -> None:
    for owned in OWNED_ROOTS[name]:
        try:
            mode = os.stat(owned, dir_fd=root, follow_symlinks=False).st_mode
        except FileNotFoundError:
            continue
        if not stat.S_ISDIR(mode):
            raise InstallRefused(f"{owned} is a symlink or not a folder")


def _owned(relative, name: str, folder: bool = False) -> bool:
    """A path the package may write: under one of its own roots (for Codex also its Claude skill, and, for a
    folder, that skill's parents), never a settings file, and with no empty, . or .. part."""

    parts = relative.split("/") if isinstance(relative, str) else []
    if not parts or any(part in ("", ".", "..") for part in parts):
        return False
    if relative.startswith(".claude/settings") and relative.endswith(".json"):
        return False
    if parts[0] in OWNED_ROOTS[name]:
        return True
    if name == "codex":
        return relative.startswith(CODEX_CLAUDE_SKILL + "/") or (folder and CODEX_CLAUDE_SKILL.split("/")[:len(parts)] == parts)
    return False


def _owned_paths(target: Path, name: str, preview: dict, root: int | None = None) -> list[str]:
    """The project paths a package step may write: what its own preview names, its manifest, and the files its
    installed manifest lists (an update may remove those as obsolete). Never a folder walk. These are only the
    paths whose prior state is saved; what the step really wrote comes from its own write report."""

    manifest = CLAUDE_MANIFEST if name == "claude" else CODEX_MANIFEST
    if name == "claude":
        raw = [*(preview.get("changed_paths") or []), *CLAUDE_CONTROL]
    else:
        raw = [*(preview.get("files") or []), *(preview.get("local_files") or []),
               *(preview.get("project_configuration") or {}), CODEX_PENDING.as_posix()]
    raw.append(manifest.as_posix())
    opened = root is None
    if opened:
        root, _ = _open_root(target)
    try:
        raw += _manifest_files(root, manifest.as_posix())
    finally:
        if opened:
            os.close(root)
    return sorted({relative for relative in raw if _owned(relative, name)})


def _scan(root: int, paths) -> dict:
    """What each path holds now: (bytes, mode), or None when absent."""

    files: dict[str, tuple[bytes, int] | None] = {}
    for relative in paths:
        parts = relative.split("/")
        try:
            folder = _open_folder(root, parts[:-1])
        except FileNotFoundError:
            files[relative] = None
            continue
        except OSError:
            raise InstallRefused(f"{relative} cannot be used safely (unsafe_or_unavailable_path)") from None
        try:
            files[relative] = _read_file(folder, parts[-1])
        finally:
            os.close(folder)
    return files


def _snapshot(target: Path, name: str, preview: dict) -> dict:
    """What every path the package step may write holds before the step runs, and the project folder's identity."""

    root, identity = _open_root(target)
    try:
        _check_roots(root, name)
        paths = _owned_paths(target, name, preview, root)
        folders, modes = {}, {}
        for path in paths:
            parts = path.split("/")[:-1]
            for count in range(1, len(parts) + 1):
                relative = "/".join(parts[:count])
                if relative in folders:
                    continue
                try:
                    descriptor = _open_folder(root, parts[:count])
                except FileNotFoundError:
                    folders[relative] = None
                else:
                    info = os.fstat(descriptor)
                    os.close(descriptor)
                    folders[relative] = (info.st_dev, info.st_ino)
                    modes[relative] = stat.S_IMODE(info.st_mode)
        return {"identity": identity, "files": _scan(root, paths), "folders": folders, "modes": modes}
    finally:
        os.close(root)


class NoWriteReport(InstallRefused):
    """A package step gave no usable account of what it wrote: no reply, or a malformed one."""


_SHA256 = re.compile(r"[0-9a-f]{64}")


def _digest_of(state) -> str | None:
    return None if state is None else hashlib.sha256(state[0]).hexdigest()


def _report_path(path) -> bool:
    if not isinstance(path, str) or "\0" in path:
        return False
    try:
        path.encode(sys.getfilesystemencoding(), "strict")
    except UnicodeError:
        return False
    return True


def _write_report(name: str, reply) -> tuple[list[tuple], list[tuple[str, tuple]]]:
    """The step's own write report, validated: [(path, sha256 before, sha256 after, mode)] and [(folder, identity)].
    Anything missing or malformed is NoWriteReport."""

    problem = NoWriteReport(f"the {name} package gave no usable report of what it wrote (no_write_report)")
    writes = reply.get("writes") if isinstance(reply, dict) else None
    folders = reply.get("folders_created") if isinstance(reply, dict) else None
    if not isinstance(writes, list) or not isinstance(folders, list):
        raise problem
    entries, seen = [], set()
    for item in writes:
        if not (isinstance(item, dict) and _report_path(item.get("path")) and item["path"] not in seen
                and "before" in item and "after" in item
                and "mode" in item
                and (item["mode"] is None if item["after"] is None else
                     type(item["mode"]) is int and 0 <= item["mode"] <= 0o7777)
                and all(value is None or (isinstance(value, str) and _SHA256.fullmatch(value))
                        for value in (item["before"], item["after"]))):
            raise problem
        seen.add(item["path"])
        entries.append((item["path"], item["before"], item["after"], item["mode"]))
    made = []
    for item in folders:
        if not (isinstance(item, dict) and _report_path(item.get("path"))
                and type(item.get("device")) is int and type(item.get("inode")) is int):
            raise problem
        made.append((item["path"], (item["device"], item["inode"])))
    return entries, made


def _kept(name: str, reply: dict, failed: bool) -> bool:
    """Whether the Claude package kept unfinished work (its pending marker) that nothing may undo. rollback_state is
    a structured field, "none" or "pending"; when it is absent, the write report decides (the marker left
    written). Any other value, or a state the report contradicts, is NoWriteReport."""

    if name != "claude":
        return False
    state = reply.get("rollback_state")
    if failed and state == "pending":
        return True
    if "rollback_state" in reply and state not in ("none", "pending"):
        raise NoWriteReport(f"the {name} package gave a rollback_state it does not define (no_write_report)")
    marker_left = any(path == CLAUDE_CONTROL[0] and after is not None for path, _, after, _ in _write_report(name, reply)[0])
    if marker_left and (state is not None or not failed):
        raise NoWriteReport(f"the {name} package left its pending marker but did not say so (no_write_report)")
    return marker_left


def _journal_from(name: str, snapshot: dict, reply: dict) -> dict:
    """The undo journal, built from the package's own write report: each path it wrote with the state saved
    before the step and the digest the package wrote, and each folder it created with its identity. A path the
    package wrote over something other than the saved state, or outside its own roots, is never undone: it is
    named in "left"."""

    writes, made = _write_report(name, reply)
    saved = snapshot["files"]
    entries: dict = {}
    modes: dict = {}
    left: list[str] = []
    for path, before, after, mode in writes:
        if not _owned(path, name):
            left.append(path)
        elif path in saved and _digest_of(saved[path]) == before:
            entries[path] = (saved[path], after)
            modes[path] = mode
        else:  # what the package replaced is not what setup saved: there is no copy of it to put back
            left.append(path)
    created = []
    for path, identity in made:
        if (_owned(path, name, folder=True) and path in snapshot["folders"]
                and snapshot["folders"][path] is None):
            created.append((path, identity))
        else:
            left.append(path)
    return {"entries": entries, "modes": modes, "created": created, "left": sorted(set(left))}


def _check_journal(target: Path, name: str, snapshot: dict, journal: dict) -> None:
    """Check the journal against what is on disk now: a path that no longer holds what the package says it wrote
    was changed by someone else; it is moved to "left" and never undone. A changed project folder or an unsafe
    path refuses (InstallRefused or OSError): setup then stops at once."""

    root, identity = _open_root(target)
    try:
        if identity != snapshot["identity"]:
            raise InstallRefused("the project folder changed while the step ran (project_folder_changed; unsafe_or_unavailable_path)")
        _check_roots(root, name)
        now = _scan(root, snapshot["files"])
        created = dict(journal["created"])
        for path, before in snapshot["folders"].items():
            if before is not None:
                continue
            try:
                folder = _open_folder(root, path.split("/"))
            except FileNotFoundError:
                if path in created:
                    journal["left"].append(path)
                continue
            try:
                info = os.fstat(folder)
                if (info.st_dev, info.st_ino) != created.get(path):
                    journal["left"].append(path)
            finally:
                os.close(folder)
    finally:
        os.close(root)
    for path, (_, after) in list(journal["entries"].items()):
        if (_digest_of(now[path]) != after
                or (now[path] is not None and now[path][1] != journal["modes"][path])):
            del journal["entries"][path]
            journal["left"] = sorted({*journal["left"], path})
    omitted = {path for path, state in now.items()
               if state != snapshot["files"][path] and path not in journal["entries"]}
    journal["left"] = sorted({*journal["left"], *omitted})
    if journal["left"]:
        # Observation can detect omissions, but never grants authority to undo an omitted path.
        raise InstallRefused("the package write report does not match the saved paths and disk (no_write_report)")


def _journal(target: Path, name: str, snapshot: dict, reply: dict) -> dict:
    """_journal_from, then _check_journal."""

    journal = _journal_from(name, snapshot, reply)
    _check_journal(target, name, snapshot, journal)
    return journal


def _unaccounted(target: Path, name: str, snapshot: dict) -> list[str] | None:
    """For a step with no usable write report: the saved paths that differ now (named, never undone); None when
    that cannot be checked safely."""

    try:
        root, identity = _open_root(target)
    except OSError:
        return None
    try:
        if identity != snapshot["identity"]:
            return None
        _check_roots(root, name)
        now = _scan(root, snapshot["files"])
    except (InstallRefused, OSError):
        return None
    finally:
        os.close(root)
    return sorted(path for path, state in now.items() if state != snapshot["files"][path])


def _undo(target: Path, name: str, snapshot: dict, journal: dict) -> tuple[bool, list[str]]:
    """Undo exactly the journal's entries and folders. A path whose current state is not the one the package
    wrote is changed since, so it is left alone and named; so is a folder that is no longer the one the package
    created, or that cannot be removed. The package's control files go last, the lock before the marker, and
    the marker only when everything else was undone and no lock is held. Returns (all undone, paths left)."""

    entries, created = journal["entries"], journal.get("created", [])
    left = list(journal.get("left", []))
    everything = sorted({*entries, *(path for path, _ in created), *left})
    try:
        root, identity = _open_root(target)
    except OSError:
        return False, everything
    try:
        if identity != snapshot["identity"]:
            return False, everything
        try:
            _check_roots(root, name)
        except (InstallRefused, OSError):
            return False, everything
        pending, lock = CLAUDE_CONTROL if name == "claude" else (None, None)
        for relative in sorted(set(entries) - {pending, lock}):
            if not _undo_one(root, relative, *entries[relative], expected_mode=journal.get("modes", {}).get(relative),
                             folder_modes=snapshot.get("modes")):
                left.append(relative)
        if lock in entries and (left or not _undo_one(root, lock, *entries[lock])):
            left.append(lock)
        if pending in entries and (left or _present(root, lock) or not _undo_one(root, pending, *entries[pending])):
            left.append(pending)
        for relative, folder in sorted(created, key=lambda item: item[0].count("/"), reverse=True):
            if not _remove_folder(root, relative, folder):
                left.append(relative)
        return not left, sorted(set(left))
    finally:
        os.close(root)


def _present(root: int, relative: str) -> bool:
    """Whether anything is at relative (a lock another run holds); True when that cannot be told."""

    parts = relative.split("/")
    try:
        folder = _open_folder(root, parts[:-1])
    except FileNotFoundError:
        return False
    except OSError:
        return True
    try:
        os.stat(parts[-1], dir_fd=folder, follow_symlinks=False)
        return True
    except FileNotFoundError:
        return False
    except OSError:
        return True
    finally:
        os.close(folder)


def _same_entry(folder: int, name: str, identity: tuple[int, int]) -> bool:
    try:
        info = os.stat(name, dir_fd=folder, follow_symlinks=False)
    except OSError:
        return False
    return stat.S_ISREG(info.st_mode) and (info.st_dev, info.st_ino) == identity


def _undo_one(root: int, relative: str, prior, after: str | None, expected_mode: int | None = None,
              folder_modes: dict | None = None) -> bool:
    """Put one path back to `prior` when it still holds exactly what the package wrote (`after`, a digest). A file
    is renamed over or unlinked only while it is the same entry (st_dev, st_ino) whose content was checked;
    folders are made again only to put back a file the package removed, never for a file someone else
    removed."""

    parts = relative.split("/")
    try:
        folder = _open_folder(root, parts[:-1])
    except FileNotFoundError:
        if prior is None:
            return True  # nothing was there before, and nothing is there now
        if after is not None:
            return False  # what the package wrote was removed with its folder by someone else
        try:
            folder = _open_folder(root, parts[:-1], create=True, modes=folder_modes)
        except OSError:
            return False
    except OSError:
        return False
    try:
        current = _read_file(folder, parts[-1], identity=True)
        if current is None:
            if prior is None:
                return True
            if after is not None:
                return False
            return _put_back(folder, parts[-1], prior, None)
        content, mode, identity = current
        if prior is not None and (content, mode) == prior:
            return True
        if (after is None or hashlib.sha256(content).hexdigest() != after
                or (expected_mode is not None and mode != expected_mode)):
            return False
        if prior is None:
            if not _same_entry(folder, parts[-1], identity):
                return False
            os.unlink(parts[-1], dir_fd=folder)
            return True
        return _put_back(folder, parts[-1], prior, identity)
    except (InstallRefused, OSError):
        return False
    finally:
        os.close(folder)


def _put_back(folder: int, name: str, prior: tuple[bytes, int], identity: tuple[int, int] | None) -> bool:
    """Write prior to a new file and move it into place: over the checked entry only while it is still that entry
    (identity), or, with no identity, only where nothing is (a hard link never replaces anything)."""

    content, mode = prior
    temporary = f".restore-{secrets.token_hex(8)}"
    descriptor = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600, dir_fd=folder)
    try:
        with os.fdopen(descriptor, "wb") as handle:
            handle.write(content)
            os.fchmod(handle.fileno(), mode)
        if identity is None:
            try:
                os.link(temporary, name, src_dir_fd=folder, dst_dir_fd=folder, follow_symlinks=False)
            except FileExistsError:
                return False
            return True
        if not _same_entry(folder, name, identity):
            return False
        os.rename(temporary, name, src_dir_fd=folder, dst_dir_fd=folder)
        return True
    finally:
        try:
            os.unlink(temporary, dir_fd=folder)
        except FileNotFoundError:
            pass


def _remove_folder(root: int, relative: str, identity: tuple[int, int]) -> bool:
    """Remove a folder the package created, only while it is that same folder (st_dev, st_ino) and empty. True
    when it is gone; False (it is named) when it was replaced or cannot be removed."""

    parts = relative.split("/")
    try:
        upper = _open_folder(root, parts[:-1])
    except FileNotFoundError:
        return True
    except OSError:
        return False
    try:
        try:
            info = os.stat(parts[-1], dir_fd=upper, follow_symlinks=False)
        except FileNotFoundError:
            return True
        except OSError:
            return False
        if not stat.S_ISDIR(info.st_mode) or (info.st_dev, info.st_ino) != tuple(identity):
            return False
        try:
            os.rmdir(parts[-1], dir_fd=upper)
        except FileNotFoundError:
            return True
        except OSError:
            return False
        return True
    finally:
        os.close(upper)


def _roll_back(applied: list[tuple[str, object]], target: Path, records: dict | None = None,
               kept: frozenset = frozenset()) -> list[dict]:
    """Undo earlier steps in reverse order after a later step fails or setup stops. A step the journal covers
    (every install/update, and a step that failed or stopped setup) is undone from its journal alone, which is built
    from the package's own write report; a step with no usable report is not undone at all; a package named in
    `kept` reported a rollback pending: it keeps changes it did not make, so nothing is undone for it."""

    records = records or {}
    results = []
    for name, step in reversed(applied):
        if name == "codex_rule":
            results.append({"package": name, "action": None, "ok": False,
                            "note": "the Codex commands rule was removed; run ./setup.sh to allow it again"})
            continue
        if name == "enforcement":
            try:
                restore_enforcement(target, step)
                ok = True
            except (InstallRefused, OSError):
                ok = False
            results.append({"package": name, "action": "restore", "ok": ok})
            continue
        if name == "claude_settings":
            reverse = "install" if step == "remove" else "remove"
            try:
                apply_settings(target, plan_settings(target, reverse))
                ok = True
            except (InstallRefused, OSError):
                ok = False
            results.append({"package": name, "action": reverse, "ok": ok})
            continue
        installer, op = step
        record = records.get(name) or {}
        if name in kept:
            results.append({"package": name, "action": None, "ok": False,
                            "note": f"the {name} package stopped with its rollback pending and kept its unfinished "
                                    "files and marker; nothing more was undone for it. To go on: save any change "
                                    "you want to keep, put the package files back with git, delete "
                                    ".claude/claude-agents/install-pending.json and "
                                    ".claude/claude-agents/install.lock (only when no setup or install is "
                                    "running), then run setup again"})
            continue
        if record.get("use"):
            journal = record.get("journal")
            if journal is None:
                differ = record.get("unaccounted")
                entry = {"package": name, "action": None, "ok": False,
                         "note": f"the {name} package did not report what it wrote (no_write_report), so none of "
                                 "its files were undone"
                                 + (": these differ from before: " + ", ".join(differ) if differ else "")
                                 + ("; what differs could not be checked" if differ is None else "")
                                 + "; check git status in the project"}
                if differ:
                    entry["left_alone"] = differ
                results.append(entry)
                continue
            if record.get("completed_install") and name == "codex":
                # Codex removal deliberately retains project configuration. Keep that policy without
                # asking its reverse operation to prune parents that predate this run.
                retained = record.get("retained", [])
                journal = {**journal,
                           "entries": {path: state for path, state in journal["entries"].items()
                                       if path not in retained},
                           "created": [(path, identity) for path, identity in journal["created"]
                                       if not any(item.startswith(path + "/") for item in retained)]}
            ok, left = _undo(target, name, record["snapshot"], journal)
            entry = {"package": name, "action": "remove" if record.get("completed_install") else "restore", "ok": ok}
            if left:
                entry["left_alone"] = left
                entry["note"] = ("left as they are, because something other than this run changed them since the "
                                 "package wrote them, or they could not be undone safely: " + ", ".join(left)
                                 + "; check git status in the project")
            elif not ok:
                entry["note"] = (f"the {name} files could not be undone safely (the project folder changed); check "
                                 "git status in the project")
            results.append(entry)
            continue
        reverse = REVERSE.get(op)
        if reverse is None:
            results.append({"package": name, "action": None, "ok": False,
                            "note": f"a {op} cannot be undone automatically; restore from version control"})
            continue
        report = _run(installer, reverse, target, True, [])
        results.append({"package": name, "action": reverse, "ok": not _failed(report)})
    return results


def operate(operation: str, target: Path, *, apply: bool = False, codex_options: list[str] | None = None) -> dict:
    target = target.absolute()
    if not apply or operation == "verify":
        return _operate(operation, target, apply=apply, codex_options=codex_options)
    if _PROJECT_WRITER.get() is not None:
        # The wizard owns the transaction until registration. Check the
        # original directory again before the installer can change it.
        project_writer_fd(target)
        return _operate(operation, target, apply=apply, codex_options=codex_options)
    with project_writer(target):
        return _operate(operation, target, apply=apply, codex_options=codex_options)


def project_writer_fd(target: Path) -> int | None:
    writer = _PROJECT_WRITER.get()
    if writer is not None:
        try:
            if not os.path.samestat(os.fstat(writer), target.lstat()):
                raise InstallRefused("The installation project changed. Retry setup.")
            fcntl.flock(writer, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            raise InstallRefused("Cannot confirm the project lock. Retry setup.") from exc
    return writer


@contextlib.contextmanager
def project_writer(target: Path):
    """Always take a fresh lock for an independent installation attempt."""
    try:
        writer, _ = _open_root(target)
    except OSError as exc:
        raise InstallRefused("Cannot open the project for installation. Check the project folder.") from exc
    try:
        try:
            fcntl.flock(writer, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise InstallRefused("An installation is in progress for this project. Retry when it finishes.") from None
        except OSError as exc:
            raise InstallRefused("Cannot lock the project for installation. Retry setup.") from exc
        with _PROJECT_WRITER.set(writer):
            yield
    finally:
        # Never LOCK_UN here. A writing child may outlive this caller and
        # shares the open file description until its own last close.
        os.close(writer)


def _operate(operation: str, target: Path, *, apply: bool, codex_options: list[str] | None) -> dict:
    summary: dict = {"operation": operation, "target": str(target), "applied": False}
    if operation == "install":
        # Diagnose location errors without creating state or reaching guarded Git.
        # Recheck each call: a reused interpreter may have a different environment.
        try:
            attest.host_paths.default_state_root()
        except attest.host_paths.HostPathError as exc:
            summary.update(claude_settings={"error": str(exc)}, ok=False)
            return summary
        _prepare_owner_state(preview=not apply)
    check_target(target, mutating=apply and operation != "verify")
    codex_options = codex_options or []
    if operation == "verify":
        codex = _run(CODEX_INSTALLER, "verify", target, False, [])
        claude = _run(CLAUDE_INSTALLER, "verify", target, False, [])
        settings = verify_settings(target)
        enforcement = {**verify_enforcement(target), "offered": ENFORCEMENT_OFFERED}
        if not ENFORCEMENT_OFFERED:
            enforcement["note"] = enforce.guard.NOT_OFFERED
        summary.update(codex=codex, claude=claude, claude_settings=settings, enforcement=enforcement)
        # D1067: while S53g is not offered, readiness never waits for a guard setup does not install.
        summary["ready"] = (codex.get("ready") is True and claude.get("result") == "verified"
                            and settings["ready"] and (enforcement["ready"] or not ENFORCEMENT_OFFERED))
        return summary
    # An existing Codex install is adopted through its own update path; unchanged bytes are a no-op.
    codex_operation = operation
    if operation == "install" and (target / CODEX_MANIFEST).is_file():
        codex_operation = "update"
    # The Claude package is adopted the same way: its own update path accepts the installed
    # bundle when it is this one or a release the package records (previous-releases.json).
    claude_operation = operation
    if operation == "install" and (target / CLAUDE_MANIFEST).is_file():
        claude_operation = "update"
    order = [(CODEX_INSTALLER, "codex", codex_operation, codex_options),
             (CLAUDE_INSTALLER, "claude", claude_operation, [])]
    if operation == "remove":
        order.reverse()
    previews = {name: _run(installer, op, target, False, extra) for installer, name, op, extra in order}
    summary.update(previews)
    try:
        summary["claude_settings"] = _settings_report(plan_settings(target, operation))
    except (InstallRefused, OSError) as exc:
        summary["claude_settings"] = {"error": str(exc)}
    try:
        summary["enforcement"] = (_settings_report(plan_enforcement(target, operation)) if ENFORCEMENT_OFFERED
                                  else not_offered_report(target))
    except (InstallRefused, OSError) as exc:
        summary["enforcement"] = {"error": str(exc)}
    rule_plan = None
    if operation == "remove":
        try:
            rule_plan = plan_codex_rule(target)
        except (InstallRefused, OSError) as exc:
            rule_plan = {"error": str(exc)}
        summary["codex_rule"] = rule_plan
    failed = [report for report in (*previews.values(), summary["claude_settings"], summary["enforcement"],
                                    *([rule_plan] if rule_plan is not None else [])) if _failed(report)]
    if failed or not apply:
        summary["ok"] = not failed
        return summary
    applied: list[tuple[str, object]] = []

    def settings_step() -> bool:
        try:
            # Re-read both files now, so edits made while the packages were applied are kept.
            apply_settings(target, plan_settings(target, operation))
        except (InstallRefused, OSError) as exc:
            summary["claude_settings"] = {**summary["claude_settings"], "error": str(exc)}
            return False
        applied.append(("claude_settings", operation))
        return True

    def enforcement_step() -> bool:
        if not ENFORCEMENT_OFFERED:
            return True  # D1067: nothing installed, updated or removed; the report above says why and what exists
        try:
            plan = plan_enforcement(target, operation)
            files = dict(apply_enforcement(target, plan))
            warnings = files.pop("warnings", [])
            summary["enforcement"] = {**_settings_report(plan), **({"files": files} if files else {}),
                                      **({"warnings": warnings} if warnings else {})}
        except (InstallRefused, OSError) as exc:
            summary["enforcement"] = {**summary["enforcement"], "error": str(exc)}
            return False
        applied.append(("enforcement", plan))
        return True

    if operation == "remove":
        summary["codex_rule"] = apply_codex_rule(target, rule_plan)
        if _failed(summary["codex_rule"]):
            summary["ok"] = False
            return summary
        if summary["codex_rule"].get("removed"):
            applied.append(("codex_rule", None))
        if not enforcement_step() or not settings_step():
            summary["ok"] = False
            summary["rollback"] = _roll_back(applied, target)
            return summary
    records: dict = {}
    for installer, name, op, extra in order:
        if _deadline_passed():  # ONE-9b: fail and reconcile through the journal; never kill a writing step
            summary[name] = {"error": "the install transaction's deadline passed before the " + name + " step; it was rolled back"}
            summary["ok"] = False
            summary["rollback"] = _roll_back(applied, target, records)
            return summary
        record = records[name] = {"use": False}
        try:
            record["snapshot"] = _snapshot(target, name, previews[name])
        except (InstallRefused, OSError) as exc:
            reason = str(exc) if isinstance(exc, InstallRefused) else f"{exc} (unsafe_or_unavailable_path)"
            summary[name] = {"error": f"the {name} files could not be saved before the {op}: {reason}"}
            summary["ok"] = False
            summary["rollback"] = _roll_back(applied, target, records)
            return summary
        reply = summary[name] = _run(installer, op, target, True, extra)
        failed = _failed(reply)
        # The package's own write report is the journal: what a later failure may undo, and nothing else. No
        # usable report, or a check of it that cannot be done safely, stops setup here: no later step runs.
        stop, kept, problem = failed, False, None
        try:
            kept = _kept(name, reply, failed)
            if not kept:
                record["journal"] = _journal_from(name, record["snapshot"], reply)
                _check_journal(target, name, record["snapshot"], record["journal"])
        except NoWriteReport as exc:
            record["journal"], record["unaccounted"] = None, _unaccounted(target, name, record["snapshot"])
            stop, problem = True, str(exc)
        except (InstallRefused, OSError) as exc:  # the undo re-checks every path, and the folder, itself
            stop = True
            problem = (f"what the {name} step wrote could not be checked: "
                       + (str(exc) if isinstance(exc, InstallRefused) else f"{exc} (unsafe_or_unavailable_path)"))
        if problem:
            summary[name] = {**reply, "error": "; ".join(filter(None, (reply.get("error"), problem)))}
        if op == "update" or stop:
            record["use"] = True
            journal = record.get("journal")
            changed = (kept or record.get("unaccounted") != [] if journal is None
                       else journal["entries"] or journal["created"] or journal["left"])
            if op == "update" or changed:
                applied.append((name, (installer, op)))
        if stop:
            summary["ok"] = False
            summary["rollback"] = _roll_back(applied, target, records, frozenset({name}) if kept else frozenset())
            return summary
        if op != "update":
            if op == "install":
                record["use"] = record["completed_install"] = True
                record["retained"] = list(reply.get("project_configuration", {}))
            applied.append((name, (installer, op)))
    if _deadline_passed():  # ONE-9b: before the settings write and before success: fail and reconcile, never report done
        summary["error"] = "the install transaction's deadline passed after the last package step; it was rolled back"
        summary["ok"] = False
        summary["rollback"] = _roll_back(applied, target, records)
        return summary
    # The guard first: a failure there undoes only the packages (as a failed settings step always did), and a failed
    # settings step then puts the guard's earlier hooks back byte for byte, never a moment without them.
    if operation == "install" and not (enforcement_step() and settings_step()):
        summary["ok"] = False
        summary["rollback"] = _roll_back(applied, target, records)
        return summary
    summary["applied"] = True
    summary["ok"] = True
    return summary


def git_tool(argv: list[str]) -> int:
    """Plumbing-only git for ./setup.sh, which loads this file and calls it.

    ``changes PROJECT [PATH...]`` prints, NUL-delimited, the paths with uncommitted changes
    (project_changes); ``commit PROJECT MESSAGE DETAIL PATH...`` commits exactly those paths
    (commit_paths) and exits 3 when there was nothing to commit, 4 when the commit was made but the
    project's index could not be updated. A refusal exits 2 with its
    reason on stderr; any other failure exits 1.
    """

    import signal

    def unwind(signum, frame):  # SIGTERM or SIGHUP: unwind, so commit_paths' cleanup still runs.
        raise SystemExit(128 + signum)
    previous = {number: signal.signal(number, unwind) for number in (signal.SIGTERM, signal.SIGHUP)}
    try:
        return _git_tool(argv)
    finally:
        for number, handler in previous.items():
            signal.signal(number, handler)


def owner_state_not_set_up() -> bool:
    """D1711: read-only. True when this account has never been set up (no owner state, no surviving history).
    Never creates anything; any other refusal answers False and keeps its ordinary route."""
    try:
        _prepare_owner_state(preview=True)
    except OwnerStateNotSetUp:
        return True
    except InstallRefused:
        return False  # any other refusal keeps its ordinary route: project_changes/install_changes refuse again on their own
    return False


def _git_tool(argv: list[str]) -> int:
    try:
        if len(argv) >= 2 and argv[0] == "changes":
            # D1711: a read-only summary never prepares owner state; setup prepares it only after the install choice.
            if owner_state_not_set_up():
                print(f"(not checked: {NOT_SET_UP})", file=sys.stderr)
                return 2
            found = project_changes(Path(argv[1]), argv[2:] or list(MANAGED_PATHS))
            sys.stdout.buffer.write(b"".join(item.encode("utf-8", "surrogateescape") + b"\0" for item in found))
            return 0
        if len(argv) >= 5 and argv[0] == "commit":
            return 0 if commit_paths(Path(argv[1]), argv[2], argv[3], argv[4:]) == "committed" else 3
    except CommittedIndexStale as exc:
        print(exc, file=sys.stderr)
        return 4
    except InstallRefused as exc:
        print(exc, file=sys.stderr)
        return 2
    except (OSError, subprocess.SubprocessError, ValueError):
        return 1
    print("unknown git tool", file=sys.stderr)
    return 2


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("operation", choices=("install", "verify", "remove"))
    parser.add_argument("--target", required=True, type=Path)
    parser.add_argument("--apply", action="store_true", help="perform the previewed changes")
    parser.add_argument("--project-agent-routing", type=Path)
    parser.add_argument("--operational-checks", type=Path)
    parser.add_argument("--replace-project-config", action="store_true")
    args = parser.parse_args(argv)
    codex_options: list[str] = []
    if args.operation == "install":
        if args.project_agent_routing:
            codex_options += ["--project-agent-routing", str(args.project_agent_routing.absolute())]
        if args.operational_checks:
            codex_options += ["--operational-checks", str(args.operational_checks.absolute())]
        if args.replace_project_config:
            codex_options.append("--replace-project-config")
    try:
        summary = operate(args.operation, args.target, apply=args.apply, codex_options=codex_options)
    except InstallRefused as exc:
        report = {"operation": args.operation, "refused": str(exc)}
        if exc.code in INSTALL_REFUSAL_CODES:
            report['reason_code'] = exc.code
        print(json.dumps(report, indent=2))
        return 2
    except attest.clone_module("providers").NativeLaunchRefused as exc:
        # Resolve the type only at the reporting boundary; do not move guard imports earlier.
        print(json.dumps({"operation": args.operation, "refused": str(exc)}, indent=2))
        return 2
    print(json.dumps(summary, indent=2, sort_keys=True))
    if args.operation == "verify":
        return 0 if summary["ready"] else 1
    return 0 if summary["ok"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
