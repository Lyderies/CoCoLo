"""TFAST3-B-2: one installed-project snapshot per run for the setup update / straight tests.

`SetupUpdateSupport.installed()` drove the real wizard through a whole install (about 7 s) for every test that
starts from an installed project (31 of them). The first test of a run still does exactly that, with the real
wizard and the real installer; right after it, the whole test folder (project, home with the learning state,
logs) is copied into the run's private folder (COCOLO_TEST_RUN_FOLDER, set by scripts/parallel_tests.py; a
per-process folder when a module is run alone). Every later test copies that snapshot into its own folder and
rewrites the one absolute path the install recorded (its own old folder -> its new folder) in every file that
holds it. Three records are path-bound and are rebuilt the way the installer builds them, not edited:
- the installer's ownership record is named by a hash of the project's real path (renamed to the new hash);
- the project's verified bytecode (.cocolo-bytecode) holds the source path in every code object, so each cache
  file is rewritten (both folders have the same length, so the marshalled strings stay valid), its digest
  entry in the cache manifest recomputed, and the manifest digest recorded in install-manifest.json updated
  with bytecode_runtime's own serialisation;
- install-manifest.json is committed, so the install commit is amended (same tree a fresh install at the new
  path commits; proved by comparing a restored folder with a real install at that very path).

Safe by construction: the snapshot is published only when no recorded path is outside the test folder
(the fake-python folder, the outside folder) and nothing under .git holds the old path (git's own files cannot be
rewritten safely). If a snapshot cannot be built that way, or another process is already building it, the test
does the real install itself, as before. After a restore, a leftover of the old folder in any file is an error.
"""
import atexit
import fcntl
import hashlib
import json
import os
import shutil
import subprocess
import tempfile
from pathlib import Path

RUN_FOLDER_ENV = "COCOLO_TEST_RUN_FOLDER"
_PROCESS_FOLDER: Path | None = None


def _folder() -> Path:
    global _PROCESS_FOLDER
    run = os.environ.get(RUN_FOLDER_ENV)
    if run and Path(run).is_dir():
        folder = Path(run) / "setup-installed-snapshot"
        folder.mkdir(exist_ok=True)
        return folder
    if _PROCESS_FOLDER is None:  # a module run alone: one snapshot for this process only
        _PROCESS_FOLDER = Path(tempfile.mkdtemp(prefix="setup-snapshot-"))
        atexit.register(shutil.rmtree, _PROCESS_FOLDER, True)
    return _PROCESS_FOLDER


def record_name(project: Path) -> str:
    """scripts/install.py OwnerState.record_name: the installer's ownership record file of a project."""
    digest = hashlib.sha256(os.path.realpath(project).encode("utf-8", "surrogateescape")).hexdigest()
    return f"claude-settings-{digest[:32]}.json"


def _git(test, project: Path, *args: str) -> None:
    subprocess.run(["git", "-C", str(project), *args], check=True, capture_output=True, env=test.env)


def _files(root: Path, skip_git_objects: bool = False):
    for path in root.rglob("*"):
        if path.is_symlink() or not path.is_file():
            continue
        if skip_git_objects and ".git" in path.relative_to(root).parts:
            continue
        yield path


def _holds(root: Path, needles: list[bytes], *, only_git: bool = False) -> list[Path]:
    found = []
    for path in root.rglob("*"):
        if path.is_symlink() or not path.is_file():
            continue
        parts = path.relative_to(root).parts
        if only_git and ".git" not in parts:
            continue
        if ".git" in parts and "objects" in parts:  # compressed objects: tracked contents are checked by the caller
            continue
        data = path.read_bytes()
        if any(needle in data for needle in needles):
            found.append(path)
    return found


def relocatable(test, base: Path) -> bool:
    """Whether everything the install recorded is a path under the test folder, so a copy can be rewritten."""
    foreign = [str(test.outside).encode(), str(test.fakes).encode()]
    if _holds(base, foreign):  # a path outside the folder is recorded: a copy would point at another test's
        return False
    if _holds(base, [str(base).encode()], only_git=True):  # git's own files hold the folder: not rewritable
        return False
    listed = subprocess.run(["git", "-C", str(base / "project"), "ls-files", "-z"], capture_output=True, check=True,
                            env=test.env).stdout.split(b"\0")
    tracked = {base / "project" / name.decode() for name in listed if name}
    if tracked & set(_holds(base, [str(base).encode()])):  # a committed file holds the folder: a rewrite would dirty it
        return False
    return True


def publish(test, folder: Path) -> None:
    """Called by the test that really installed: copy its folder as the snapshot (atomically)."""
    base = Path(test.base)
    meta = {"base": str(base), "project": str(base / "project"), "relocatable": relocatable(test, base)}
    staging = Path(tempfile.mkdtemp(prefix="building-", dir=folder))
    if meta["relocatable"]:
        shutil.copytree(base, staging / "base", symlinks=True)
    (staging / "meta.json").write_text(json.dumps(meta))
    os.rename(staging, folder / "snapshot")


def restore(test, snapshot: Path) -> Path | None:
    """Copy the snapshot into this test's folder, rewritten for it; None when the snapshot is not usable."""
    meta = json.loads((snapshot / "meta.json").read_text())
    if not meta["relocatable"]:
        return None
    old, new = Path(meta["base"]), Path(test.base)
    if len(str(old)) != len(str(new)):  # the bytecode's marshalled paths can only be replaced by an equal length
        return None
    shutil.copytree(snapshot / "base", new, symlinks=True, dirs_exist_ok=True)
    old_bytes, new_bytes = str(old).encode(), str(new).encode()
    moved = {}  # sha256 of a rewritten file before -> after: local-install.json records the hash of hooks.json
    plain = [path for path in _files(new) if not {".git", ".cocolo-bytecode"} & set(path.relative_to(new).parts)]
    for path in plain:
        data = path.read_bytes()
        if old_bytes in data:
            stat = path.stat()
            rewritten = data.replace(old_bytes, new_bytes)
            path.write_bytes(rewritten)
            os.utime(path, ns=(stat.st_atime_ns, stat.st_mtime_ns))
            moved[hashlib.sha256(data).hexdigest().encode()] = hashlib.sha256(rewritten).hexdigest().encode()
    for path in plain:
        data = path.read_bytes()
        if any(before in data for before in moved):
            stat = path.stat()
            for before, after in moved.items():
                data = data.replace(before, after)
            path.write_bytes(data)
            os.utime(path, ns=(stat.st_atime_ns, stat.st_mtime_ns))
    _rebuild_bytecode(test, old_bytes, new_bytes, new / "project")
    records = new / "home" / ".local" / "state" / "codex-agents" / "installer"
    before = records / record_name(Path(meta["project"]))
    if before.exists():
        os.rename(before, records / record_name(new / "project"))
    left = _holds(new, [old_bytes])
    if left:
        raise AssertionError(f"setup snapshot: the old folder is still recorded in {left}")
    return new / "project"


def _rebuild_bytecode(test, old: bytes, new: bytes, project: Path) -> None:
    orchestration = project / ".codex" / "orchestration"
    manifest_path = orchestration / "install-manifest.json"
    changed = False
    for cache in (orchestration / ".cocolo-bytecode").glob("*/*"):
        record = json.loads((cache / "manifest.json").read_bytes())
        before = hashlib.sha256((cache / "manifest.json").read_bytes()).hexdigest()
        moved = {}
        for pyc in cache.glob("*.pyc"):
            data = pyc.read_bytes()
            if old not in data:
                continue
            stat = pyc.stat()
            replaced = data.replace(old, new)
            pyc.chmod(0o600)
            pyc.write_bytes(replaced)
            pyc.chmod(stat.st_mode & 0o7777)
            os.utime(pyc, ns=(stat.st_atime_ns, stat.st_mtime_ns))
            moved[hashlib.sha256(data).hexdigest()] = hashlib.sha256(replaced).hexdigest()
        for entry in record["entries"].values():
            entry["bytecode"] = moved.get(entry["bytecode"], entry["bytecode"])
        # bytecode_runtime.bind_artifacts / artifacts: json.dumps(record, sort_keys=True, separators=(',', ':'))
        rebuilt = json.dumps(record, sort_keys=True, separators=(",", ":")).encode()
        mode = (cache / "manifest.json").stat().st_mode & 0o7777
        (cache / "manifest.json").chmod(0o600)
        (cache / "manifest.json").write_bytes(rebuilt)
        (cache / "manifest.json").chmod(mode)
        after = hashlib.sha256(rebuilt).hexdigest()
        text = manifest_path.read_text()
        if before not in text:
            raise AssertionError("setup snapshot: the install manifest does not record the bytecode digest")
        manifest_path.write_text(text.replace(before, after))
        changed = True
    if changed:  # install-manifest.json is committed: amend the install commit, as a fresh install commits it
        _git(test, project, "add", ".codex/orchestration/install-manifest.json")
        _git(test, project, "commit", "-q", "--amend", "--no-edit")


def installed(test, fresh):
    """The project `fresh()` (the real wizard install) makes, from the run's snapshot when there is one."""
    if os.environ.get("COCOLO_TEST_FRESH_SETUP"):  # measurement/debug: every test installs for real, as before
        return fresh()
    folder = _folder()
    snapshot = folder / "snapshot"
    if snapshot.is_dir():
        project = restore(test, snapshot)
        if project is not None:
            test.screen = test.transcript = ""
            return project
        return fresh()
    lock = (folder / "build.lock").open("w")
    try:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:  # another test is building it: do not wait, install as before
            return fresh()
        if snapshot.is_dir():  # built while this test was starting
            project = restore(test, snapshot)
            return project if project is not None else fresh()
        project = fresh()
        publish(test, folder)
        return project
    finally:
        lock.close()
