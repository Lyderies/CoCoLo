"""The wizard's effects (S5): the only code that reads or writes files or runs anything. Each ports
setup.sh exactly; `steps` decides what they mean."""

import contextlib
import importlib.machinery
import importlib.util
import os
import stat
import subprocess
import sys
import tempfile
from pathlib import Path

CLONE = Path(__file__).resolve().parents[2]

PROFILE_READ_LIMIT = 65536  # One byte past it is read, so a larger file shows as larger.
ROUTING_READ_LIMIT = 1024 * 1024  # A routing file is read whole up to this; a larger one is refused.
HASH_LIMIT = 256 * 1024 * 1024  # A planned file larger than this is not hashed (it counts as changed).


class SourceOnly(importlib.machinery.SourceFileLoader):
    """ONE-6: a source loader that compiles the file itself. `bytecode_runtime.activate` replaces the ordinary source
    loader's `get_code` (the verified-bytecode cache, which can persist or read bytecode); modules the engine loads before
    its first persisting operation use this one, so they are loaded from SOURCE whatever was activated."""

    def get_code(self, fullname):
        path = self.get_filename(fullname)
        return compile(self.get_data(path), path, "exec", dont_inherit=True)


@contextlib.contextmanager
def source_only():
    """For the length of a load, every ordinary source loader compiles its file itself: modules the loaded file in turn
    loads by their own spec (install.py loads attest.py, attest.py loads host_paths.py) are source-loaded too (ONE-6)."""
    loader = importlib.machinery.SourceFileLoader
    present = "get_code" in loader.__dict__  # False until something (the cache loader) replaces the inherited one
    saved = loader.__dict__.get("get_code")
    loader.get_code = SourceOnly.get_code
    try:
        yield
    finally:
        if present:
            loader.get_code = saved
        else:
            del loader.get_code


def load_from_source(name: str, path):
    """The module at `path` (not on sys.path), loaded from source by `SourceOnly`; not entered in sys.modules."""
    spec = importlib.util.spec_from_file_location(name, path, loader=SourceOnly(name, str(path)))
    module = importlib.util.module_from_spec(spec)
    with source_only():
        spec.loader.exec_module(module)
    return module


class EffectRefused(RuntimeError):
    """An effect refused before changing anything; its message is fixed text, safe to show."""


def read_owned_file(path, limit: int = PROFILE_READ_LIMIT) -> bytes | None:
    """The bytes of a regular file the owner owns, without ever following a symlink or opening a FIFO
    or device; None when it is absent or refused. Only root-owned system links on the way (such as
    /var on macOS) are resolved. Ported from setup.sh's read_profile."""
    try:
        uid = os.geteuid()
        full = os.path.abspath(str(path))
        for _ in range(40):
            parts = [part for part in full.split("/") if part]
            current = "/"
            for index, part in enumerate(parts):
                current = os.path.join(current, part)
                if stat.S_ISLNK(os.lstat(current).st_mode):
                    if index == len(parts) - 1 or os.lstat(current).st_uid != 0:
                        return None
                    full = os.path.join(os.path.realpath(current), *parts[index + 1:])
                    break
            else:
                break
        else:
            return None
        parts = [part for part in full.split("/") if part]
        if not parts:
            return None
        # Walk by directory descriptors, each opened relative to its checked parent without following
        # a link, so a swapped parent cannot redirect the read.
        directory = os.open("/", os.O_RDONLY | os.O_DIRECTORY)
        try:
            for part in parts[:-1]:
                following = os.open(part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=directory)
                os.close(directory)
                directory = following
                if os.fstat(directory).st_uid not in (0, uid):
                    return None
            leaf = parts[-1]
            info = os.stat(leaf, dir_fd=directory, follow_symlinks=False)
            if not stat.S_ISREG(info.st_mode) or info.st_uid != uid:
                return None
            descriptor = os.open(leaf, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=directory)
            try:
                info = os.fstat(descriptor)
                if not stat.S_ISREG(info.st_mode) or info.st_uid != uid:
                    return None
                chunks, size = [], 0
                while size <= limit:
                    chunk = os.read(descriptor, min(65536, limit + 1 - size))
                    if not chunk:
                        break
                    chunks.append(chunk)
                    size += len(chunk)
                return b"".join(chunks)
            finally:
                os.close(descriptor)
        finally:
            os.close(directory)
    except OSError:
        return None


def read_routing(path) -> tuple[str, bytes | None]:
    """W4.5: ("absent", None) when there is no routing file, ("present", bytes) for a regular file read
    safely and whole, and ("refused", None) for one over ROUTING_READ_LIMIT, a symlink or any other
    kind of file, which is never opened."""
    path = Path(path)
    try:
        info = os.lstat(path)
    except FileNotFoundError:
        return "absent", None
    except OSError:
        return "refused", None
    if not stat.S_ISREG(info.st_mode):
        return "refused", None
    raw = read_owned_file(path, ROUTING_READ_LIMIT)
    if raw is None:
        return "refused", None
    # Never decided from part of the file (review 040-s5-wizard d): larger than the limit is refused.
    return ("refused", None) if len(raw) > ROUTING_READ_LIMIT else ("present", raw)


def write_project_routing(project, content: str) -> None:
    """W4.4: write `.codex/orchestration/provider-routing.json` atomically, never through a symlink.
    Each folder is opened without following a link and held open, and every later step (the new
    file, its mode, the rename) is relative to it, so a folder swapped for a symlink after the checks
    cannot redirect the write (review 040-s5-wizard c). Refuses, changing nothing, when a folder on the
    way is a symlink or not a folder, or the destination is a symlink or not a regular file."""
    import secrets
    directory = os.open(os.path.realpath(project), os.O_RDONLY | os.O_DIRECTORY)
    try:
        for part in (".codex", "orchestration"):
            try:
                following = os.open(part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=directory)
            except OSError as exc:
                raise EffectRefused(f"refused: {part} is not a real directory inside the project") from exc
            os.close(directory)
            directory = following
        try:
            info = os.stat("provider-routing.json", dir_fd=directory, follow_symlinks=False)
        except FileNotFoundError:
            info = None
        if info is not None and not stat.S_ISREG(info.st_mode):
            raise EffectRefused("refused: provider-routing.json is a symlink or not a regular file")
        temporary = f".provider-routing.{secrets.token_hex(6)}"
        descriptor = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600, dir_fd=directory)
        try:
            with os.fdopen(descriptor, "w") as handle:
                handle.write(content)
                handle.flush()
                os.fchmod(handle.fileno(), 0o644)
            os.replace(temporary, "provider-routing.json", src_dir_fd=directory, dst_dir_fd=directory)
        except BaseException:
            try:
                os.unlink(temporary, dir_fd=directory)
            except OSError:
                pass
            raise
    finally:
        os.close(directory)


_INSTALLER = None


def installer():
    """W1.8: this clone's scripts/install.py, loaded by its path (as setup.sh does), never found on
    sys.path, so nothing from the project or the current folder can stand in for it."""
    global _INSTALLER
    if _INSTALLER is None:
        _INSTALLER = load_from_source("agent_orchestration_install", CLONE / "scripts" / "install.py")
    return _INSTALLER


def git_helpers(project) -> list[str] | None:
    """W1.4: the project's own Git settings that name a program Git could start (none: []), read with
    plumbing; None when the settings cannot be read."""
    install = installer()
    try:
        return install.repository_helpers(Path(project))
    except (install.InstallRefused, OSError, subprocess.SubprocessError):
        return None


def git_changes(project, paths: list[str], why: list | None = None, *, resume_install: bool = False,
                refusal_codes: list | None = None) -> list[str] | None:
    """W5.1, W5.2: the paths under `paths` with uncommitted changes (a rename's both names), literal
    paths only; None when Git could not answer or must not run (a helper named, W1.4). `why`, when
    given, receives the installer's reason (a fixed sentence) for a None."""
    if git_helpers(project) != []:
        return None
    install = installer()
    try:
        # D1711: a read-only summary never prepares owner state; setup prepares it only after the install choice.
        if install.owner_state_not_set_up():
            if why is not None:
                why.append(install.NOT_SET_UP)
            return None
        changes = install.install_changes if resume_install else install.project_changes
        return changes(Path(project), list(paths))
    except install.InstallRefused as exc:
        if refusal_codes is not None and exc.code in install.INSTALL_REFUSAL_CODES:
            refusal_codes.append(exc.code)
        if why is not None:
            why.append(str(exc))
        return None
    except (OSError, subprocess.SubprocessError, ValueError):
        if why is not None:
            why.append("Git could not be run")
        return None


# setup.sh's owner_git loader, word for word: install.py loaded by path, its git_tool run.
OWNER_GIT = ("import importlib.util, sys\n"
             "spec = importlib.util.spec_from_file_location(\"agent_orchestration_install\", sys.argv[1])\n"
             "module = importlib.util.module_from_spec(spec)\n"
             "spec.loader.exec_module(module)\n"
             "sys.exit(module.git_tool(sys.argv[2:]))")
PYF = ["-I", "-B", "-S", "-X", "pycache_prefix=/dev/null"]


def owner_git_argv(python: str, *args: str) -> list[str]:
    """setup.sh's owner_git: the installer's plumbing-only git tool, in the trusted Python, isolated.
    `commit PROJECT MESSAGE DETAIL PATH...` exits 0 committed, 3 nothing to commit, 2 refused (the
    reason on standard error), 1 failed."""
    return [python, *PYF, "-c", OWNER_GIT, str(CLONE / "scripts" / "install.py"), *args]


def git_commit(project, message: str, detail: str, paths: list[str], python: str | None = None) -> tuple[str, str]:
    """W5.3-W5.5: commit exactly `paths` with the installer's plumbing (no hook, filter or signing
    program runs), as a process (the wizard runs the same argv under its runner): ("committed", ""),
    ("nothing", "") when no path changed (W5.4: not a failure), or ("failed", the refusal, or "")."""
    import sys
    done = subprocess.run(owner_git_argv(python or sys.executable, "commit", str(project), message, detail, *paths),
                          capture_output=True, text=True, stdin=subprocess.DEVNULL)
    from . import steps
    state, line = steps.commit_status(done.returncode)
    return state, line if state != "failed" else (done.stderr.strip() if done.returncode == 2 else "")


_ATTEST = None


def attest():
    """W1.8: this clone's scripts/attest.py, loaded by its path, never found on sys.path."""
    global _ATTEST
    if _ATTEST is None:
        _ATTEST = load_from_source("agent_orchestration_attest", CLONE / "scripts" / "attest.py")
    return _ATTEST






# S19b-4: the VM step's reads and its one write. Each reads through this setup's own orchestrator package; the
# only podman command here is the read-only `machine list` (the init runs in the flow, after the owner's yes).
def containers_on() -> bool:
    """Whether this setup's own orchestrator runs children in containers (`container_launch.SETTINGS`)."""
    try:
        return attest().clone_module("container_launch").SETTINGS is not None
    except Exception:
        return False


def podman_path() -> str | None:
    """podman at the runtime's fixed paths, or None."""
    try:
        return attest().clone_module("container_runtime").SubprocessPodman().path()
    except Exception:
        return None


def machine_names(podman: str) -> list[str] | None:
    """The podman machines' names (`podman machine list`, read only), or None when they cannot be listed."""
    try:
        module = attest().clone_module("container_runtime")
        result = module.run_guarded([podman, "machine", "list", "--format", "{{.Name}}"], 30)
    except Exception:
        return None
    if result.returncode != 0:
        return None
    return [line.strip().rstrip("*") for line in result.stdout.splitlines() if line.strip()]


def vm_workspace() -> tuple[str, str] | None:
    """(workspace root, workspace base) for CoCoLo's machine: the private scratch container and its base."""
    try:
        paths = attest().clone_module("host_paths")
        base = paths.host_scratch_base()
        if not base:
            return None
        base = os.path.realpath(base)
        return os.path.join(base, paths.BRIDGE_SCRATCH_CONTAINER), base
    except Exception:
        return None


def ensure_folder(path: str) -> bool:
    """The workspace root exists as an owner-only folder of yours (made so when missing)."""
    try:
        os.makedirs(path, mode=0o700, exist_ok=True)
        info = os.lstat(path)
    except OSError:
        return False
    return stat.S_ISDIR(info.st_mode) and info.st_uid == os.getuid()


def stored_machine_name() -> str | None:
    """The machine named in user-settings.json, or None."""
    try:
        module = attest()
        machine = module.clone_module("user_settings").load(module.default_state_root()).machine
    except Exception:
        return None
    return machine.name if machine is not None else None


def store_machine(setting: dict) -> str | None:
    """Store the machine setting (user_settings.store_machine); None when stored, else the plain reason."""
    try:
        module = attest()
        settings = module.clone_module("user_settings")
    except Exception:
        return "this setup's own orchestrator package could not be loaded"
    try:
        settings.store_machine(module.default_state_root(), setting)
    except settings.StoreRefused as error:
        return str(error)
    except Exception:
        return "the setting could not be written"
    return None


def runtime_problem(project) -> str:
    """W1.6: why the project's installed orchestrator is not this release byte for byte, or ""."""
    module = attest()
    try:
        module.check_project_runtime(Path(project))
    except module.AttestError as exc:
        return str(exc)
    except OSError:
        return "the orchestrator installed in this project could not be read"
    return ""








def active_runtime_digest(state_root) -> str | None:
    """E1-9 (review 040-rse-s6 r1): the digest of the runtime the collector itself would start from this state,
    or None. The collector's own active-identity check (require_authorized_collector_runtime: owner-only plain file
    never read through a link, exact schema, a version, a digest, not quiesced for an upgrade) run from this
    setup's own package, whose runtime the project's installed copy was attested to equal (runtime_problem)."""
    if state_root is None:
        return None
    try:
        module = attest()
        paths = module.clone_module("collector_paths")
        contracts = module.clone_module("collector_contracts")
        runtime = module.clone_module("collector_runtime")
    except Exception:  # noqa: BLE001 - this setup's own package cannot be loaded: nothing is checked, nothing passes
        return None
    try:
        identity = runtime.require_authorized_collector_runtime(paths.CollectorPaths(Path(state_root)))
    except (contracts.CollectorError, paths.StateError, OSError, ValueError):
        return None
    digest = identity.get("runtime_digest") if isinstance(identity, dict) else None
    return digest if isinstance(digest, str) else None


def unsafe_name(rel) -> bool:
    """A managed file name must be a plain, printable, relative UTF-8 path (setup.sh's helper)."""
    import unicodedata
    if not isinstance(rel, str) or not rel or rel[0] == " " or rel[-1] == " ":
        return True
    try:
        rel.encode("utf-8")
    except UnicodeEncodeError:
        return True
    if any(unicodedata.category(char) in ("Cc", "Cs") for char in rel):
        return True
    return rel.startswith(("-", "/")) or ".." in rel.split("/")


def _digest(path) -> str | None:
    """A file's SHA-256, or None: never through a symlink, never a FIFO or device, read in chunks and
    only up to HASH_LIMIT (review 040-s5-wizard f). None counts as changed."""
    import hashlib
    try:
        descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except OSError:
        return None
    try:
        info = os.fstat(descriptor)
        if not stat.S_ISREG(info.st_mode) or info.st_size > HASH_LIMIT:
            return None
        digest, size = hashlib.sha256(), 0
        while chunk := os.read(descriptor, 1024 * 1024):
            size += len(chunk)
            if size > HASH_LIMIT:
                return None
            digest.update(chunk)
        return digest.hexdigest()
    except OSError:
        return None
    finally:
        os.close(descriptor)


def _manifest(target: Path):
    import json
    raw = read_owned_file(target / ".codex" / "orchestration" / "install-manifest.json", ROUTING_READ_LIMIT)
    try:
        return json.loads(raw) if raw is not None and len(raw) <= ROUTING_READ_LIMIT else None
    except ValueError:
        return None


def plan_entries(reply, target, bundle) -> list[tuple[str, str | None]]:
    """Step 4's per-path plan from the install preview (setup.sh's `pj plan`): ADD, UPDATE, KEEP,
    LOCAL (written for this checkout only), REMOVE and UNTRACK (from the earlier manifest), CONFIG;
    ("UNSAFE", None) for a name that may not reach the screen."""
    target, bundle = Path(target), Path(bundle)
    reply = reply if isinstance(reply, dict) else {}
    codex, claude = reply.get("codex") or {}, reply.get("claude") or {}
    out: list[tuple[str, str | None]] = []
    files = codex.get("files") or []
    for rel in files:
        if unsafe_name(rel):
            out.append(("UNSAFE", None))
        elif not os.path.lexists(target / rel):
            out.append(("ADD", rel))
        elif (found := _digest(target / rel)) is not None and found == _digest(bundle / rel):
            out.append(("KEEP", rel))
        else:
            out.append(("UPDATE", rel))
    local = [rel for rel in (codex.get("local_files") or []) if isinstance(rel, str)]
    out.extend(("UNSAFE", None) if unsafe_name(rel) else ("LOCAL", rel) for rel in local)
    manifest = _manifest(target)
    old = manifest.get("files") if isinstance(manifest, dict) else None
    if isinstance(old, dict):
        for rel in sorted(set(old) - {name for name in files if isinstance(name, str)}):
            out.append(("UNSAFE", None) if unsafe_name(rel) else ("UNTRACK" if rel in local else "REMOVE", rel))
    settings = reply.get("claude_settings") or {}
    for rel in (claude.get("changed_paths") or []) + (settings.get("changed_paths") or []):
        if unsafe_name(rel):
            out.append(("UNSAFE", None))
        else:
            out.append(("UPDATE" if os.path.lexists(target / rel) else "ADD", rel))
    import re
    for rel, action in sorted((codex.get("project_configuration") or {}).items()):
        word = re.sub(r"[^A-Za-z0-9_ .+-]", "", str(action or ""))[:30] or "unknown"
        out.append(("UNSAFE", None) if unsafe_name(rel) else ("CONFIG", f"{rel} -> {word}"))
    return out


def plan_paths(entries) -> list[str] | None:
    """setup.sh's `pj planpaths`: the added, updated, removed and untracked paths, sorted; None when
    any name was unsafe."""
    if any(kind == "UNSAFE" for kind, _ in entries):
        return None
    return sorted({rel for kind, rel in entries if kind in ("ADD", "UPDATE", "REMOVE", "UNTRACK")})


def git_ignored(project, candidates: list[str]) -> list[str] | None:
    """W5.7: the candidates that exist untracked but are ignored by .gitignore (which a commit made by
    hand would refuse); None when Git could not answer, never read as "nothing is ignored"."""
    if not candidates:
        return []
    install = installer()
    try:
        result = install._git_run(Path(project), "ls-files", "-z", "--others", "--ignored", "--exclude-standard",
                                  "--", *candidates, text=False)
    except (OSError, subprocess.SubprocessError, install.InstallRefused):
        return None
    if result.returncode != 0:
        return None
    local = attest().clone_module('host_commands').installed_bytecode_files(Path(project))
    wanted = set(candidates) - {'.codex/orchestration/' + name for name in local}
    names = [item.decode("utf-8", "surrogateescape") for item in result.stdout.split(b"\0") if item]
    return [name for name in names if name in wanted]


def commit_candidates(project, reply, planned: list[str]) -> list[str]:
    """setup.sh's `pj paths`: what may be committed after the install: the planned paths, project
    configuration written (not preserved), Claude's changed paths, the manifest and the routing, each
    kept when it exists or is tracked. EffectRefused for an unsafe name or when Git cannot answer."""
    project = Path(project)
    reply = reply if isinstance(reply, dict) else {}
    codex, claude = reply.get("codex") or {}, reply.get("claude") or {}
    local = attest().clone_module('host_commands').installed_bytecode_files(project)
    found = set(planned) - {'.codex/orchestration/' + name for name in local}
    found.update(rel for rel, action in (codex.get("project_configuration") or {}).items() if action != "preserve")
    found.update(claude.get("changed_paths") or [])
    found.update((reply.get("claude_settings") or {}).get("changed_paths") or [])
    found.update((".codex/orchestration/install-manifest.json", ".codex/orchestration/provider-routing.json"))
    if any(unsafe_name(rel) for rel in found):
        raise EffectRefused("unsafe file name in managed paths")
    install = installer()
    ordered = sorted(found)
    try:  # One ls-files for every candidate (literal pathspecs), not one Git per path.
        result = install._git_run(project, "ls-files", "-z", "--", *ordered, text=False)
    except (OSError, subprocess.SubprocessError, install.InstallRefused) as exc:
        raise EffectRefused("the path list could not be built") from exc
    if result.returncode != 0:
        raise EffectRefused("the path list could not be built")
    tracked = [item.decode("utf-8", "surrogateescape") for item in result.stdout.split(b"\0") if item]
    keep = [rel for rel in ordered
            if os.path.lexists(project / rel)
            or any(entry == rel or entry.startswith(rel + "/") for entry in tracked)]
    return keep


def git_executable(untrusted) -> str | None:
    """W1.4: the git binary the runtime would choose (git_plumbing.git_executable): never macOS's xcrun
    shim, never one in a temporary or an untrusted folder; None when none qualifies."""
    try:
        return attest().clone_module("git_plumbing").git_executable([Path(item) for item in untrusted])
    except Exception:
        return None


def projects_file() -> Path | None:
    """W3.2: where setup keeps its list of projects: the records' installer folder, only when that is a
    real folder of yours that only you can open (attest.py projects-file)."""
    try:
        folder = attest().default_state_root() / "installer"
        info = folder.lstat()
    except Exception:
        return None
    if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077:
        return None
    return folder / "setup-projects"


def read_projects(path) -> list[str]:
    """The remembered projects, one per line; nothing from a symlink or anything not a regular file."""
    path = Path(path)
    try:
        if path.is_symlink() or not path.is_file():
            return []
        return path.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return []


def write_projects(path, lines: list[str]) -> None:
    """Replace the remembered list in one step: a new owner-only file renamed into place."""
    path = Path(path)
    try:
        descriptor, temporary = tempfile.mkstemp(prefix=path.name + ".", dir=path.parent)
    except OSError:
        return
    try:
        with os.fdopen(descriptor, "w") as handle:
            handle.write("".join(line + "\n" for line in lines))
        os.replace(temporary, path)
    except OSError:
        Path(temporary).unlink(missing_ok=True)


def projects_snapshot(path) -> bytes | None:
    """The remembered list's exact bytes, None when there is no regular file (so restore_projects can remove a new one)."""
    path = Path(path)
    try:
        if path.is_symlink() or not path.is_file():
            return None
        return path.read_bytes()
    except OSError:
        return None


def restore_projects(path, snapshot: bytes | None) -> None:
    """Put the remembered list back exactly as projects_snapshot saw it (an owner-only file renamed into place)."""
    path = Path(path)
    try:
        if snapshot is None:
            if path.is_file() and not path.is_symlink():
                path.unlink()
            return
        descriptor, temporary = tempfile.mkstemp(prefix=path.name + ".", dir=path.parent)
    except OSError:
        return
    try:
        with os.fdopen(descriptor, "wb") as handle:
            handle.write(snapshot)
        os.replace(temporary, path)
    except OSError:
        Path(temporary).unlink(missing_ok=True)


def copy_input(source, destination) -> bool:
    """A private snapshot of an owner-chosen input (attest.copy_input): a regular file of at most
    1 MiB, opened so a FIFO never hangs; False, writing nothing, otherwise."""
    module = attest()
    try:
        module.copy_input(Path(source), Path(destination))
        return True
    except (module.AttestError, OSError):
        return False


def legacy_report() -> dict | None:
    """W6.2: the old macOS records' report (attest.legacy_state_report), None when it cannot be read."""
    try:
        report = attest().legacy_state_report()
    except Exception:
        return None
    return report if isinstance(report, dict) else None


def fresh_default_owner_state() -> bool:
    """Read-only entry classification; absence is established without following links.

    Existing or legacy-only state keeps its ordinary route. Ambiguous roots,
    unsafe components and surviving admission history never count as fresh.
    """
    module = attest()

    def present(path, *, private=False):
        path = Path(path)
        if not path.is_absolute() or ".." in path.parts:
            raise EffectRefused("Setup could not locate the private state safely.")
        directory = os.open("/", os.O_RDONLY | os.O_DIRECTORY)
        try:
            for index, part in enumerate(path.parts[1:]):
                try:
                    info = os.stat(part, dir_fd=directory, follow_symlinks=False)
                except FileNotFoundError:
                    return False
                if stat.S_ISLNK(info.st_mode) or module._component_problem(info):
                    raise EffectRefused("Setup refused an unsafe private state path.")
                last = index == len(path.parts) - 2
                if last and not private:
                    return True
                child = os.open(part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=directory)
                os.close(directory)
                directory = child
                info = os.fstat(directory)
                if module._component_problem(info):
                    raise EffectRefused("Setup refused an unsafe private state path.")
                if last and (info.st_uid != os.geteuid() or info.st_mode & 0o077):
                    raise EffectRefused("The private state folder is not yours alone.")
            return True
        finally:
            os.close(directory)

    try:
        with source_only():
            default = module.host_paths.default_state_root()
            legacy = module.host_paths.legacy_state_root()
            existing = present(default, private=True)
            old = legacy is not None and present(legacy)
            if existing and old:
                raise EffectRefused("Both legacy and default state folders exist; resolve the competing roots first.")
            if existing or old:
                return False
            if module.default_state_root() != default:
                raise EffectRefused("Setup could not identify a fresh default state folder.")
            admission = module.clone_module("git_admission")
            roots = (default,) if legacy is None else (default, legacy)
            if any(present(admission._anchor_path(root)) for root in roots):
                raise EffectRefused("State is missing but its Git admission history survives; restore it or use owner recovery.")
            admission._load(default)  # read only; no recovery or new history
            return True
    except (module.AttestError, module.host_paths.HostPathError, OSError, ValueError) as exc:
        raise EffectRefused("Setup could not check the private state safely; nothing was prepared.") from exc


def require_reviewed_owner_state() -> None:
    """The separate reviewed adapter has no pre-inspection owner-choice contract.

    Keep legacy/unknown/fresh state closed before its project checks. Ordinary
    setup supplies signer review and an Install choice with preparation disclosure;
    never infer either consent from script approval or reviewed-build approval.
    """
    report = legacy_report()
    if not isinstance(report, dict) or report.get("present") is not False:
        reason = ("Reviewed installation needs the old records checked and moved through ordinary setup first; "
                  "its adapter has no early signer-review consent step. Nothing was installed.")
        print(reason, file=sys.stderr)
        raise OSError(reason)
    module = attest()
    try:
        module.default_state_root().lstat()
    except (module.AttestError, OSError) as exc:
        reason = ("Reviewed installation needs existing private state; its adapter has no disclosed Install "
                  "choice before project checks. Use ordinary setup first. Nothing was installed.")
        print(reason, file=sys.stderr)
        raise OSError(reason) from exc


def owner_key_report() -> dict | None:
    """W7.3: the records' owner key report, None when the record cannot be read."""
    module = attest()
    try:
        store = module.clone_module("learning_store")
        return store.LearningState(module.default_state_root(), create=False).owner_key_report()
    except Exception:
        return None


def project_in_temp(project) -> bool:
    """Step 8: whether the project lies in a temporary folder a Codex session can write, decided with
    this clone's own host_paths, never the project's copy."""
    try:
        host_paths = attest().clone_module("host_paths")
        real = Path(os.path.realpath(project))
        return any(host_paths.within(real, root) for root in host_paths.temp_roots())
    except Exception:
        return False


def create_profile(folder, content: str) -> bool:
    """W8.1, step 7: create `orchestrator.config.toml` in the Codex home, new only (an existing file is
    never overwritten), mode 0600; every folder it creates is owner-only. All or nothing: a write that
    fails or is interrupted removes the new file (review 040-s5-wizard c, 040-s5-wizard-2 a)."""
    folder = Path(folder)
    path = folder / "orchestrator.config.toml"
    try:
        for missing in reversed([part for part in (folder, *folder.parents) if not os.path.lexists(part)]):
            missing.mkdir(mode=0o700)
            os.chmod(missing, 0o700)
        descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    except OSError:
        return False
    try:
        with os.fdopen(descriptor, "w") as handle:
            handle.write(content + "\n")
            handle.flush()
            os.fchmod(handle.fileno(), 0o600)
        return True
    except BaseException as exc:
        try:
            os.close(descriptor)
        except OSError:
            pass
        try:
            path.unlink(missing_ok=True)
        except OSError as kept:
            if not isinstance(exc, OSError):  # A stop stays a stop; the kept file is still named.
                import sys
                import re
                shown = re.sub(r"[\x00-\x1f\x7f-\x9f]", "", str(path))  # Never drives the terminal.
                print(f"Warning: {shown} may be incomplete and could not be removed; delete it.", file=sys.stderr)
                raise exc from None
            raise EffectRefused(f"{path} may be incomplete and could not be removed; delete it, then run setup "
                                "again") from kept
        if isinstance(exc, OSError):
            return False
        raise
