"""ONE-4 test observer for the REAL setup.sh runs: the stand-in python3 starts the wizard through this file, which sets
`inproc.hook` and runs setup-wizard.py. The hook is the stand-in python3's old per-argv branches (FAKE_*), moved 1:1 to
the calls the wizard now makes in its own process. It matches the SAME argument text, appends it to ops.log (and the
callable's provenance to ops-sources.log), and never logs secrets (argument text only, no environment)."""
import os
import runpy
import sys
from pathlib import Path
from fnmatch import fnmatchcase

PATCHED: list = []


def _append(path: Path, line: str) -> None:
    with open(path, "a") as log:
        log.write(line + "\n")


def _client_dirs(inproc) -> None:
    """The runtime's trusted client search path pointed at the test's fake clients (the old fake_client_tool.py)."""
    if PATCHED:
        return
    from setup_wizard import effects
    providers = effects.attest().clone_module("providers")
    providers.TRUSTED_SEARCH_DIRECTORIES = tuple(os.environ["FAKE_CLIENT_DIRS"].split(":"))
    original = providers.resolve_client

    def guarded_resolve(*args, **kwargs):
        result = original(*args, **kwargs)
        assert any(Path(result[0]).resolve().is_relative_to(Path(p).resolve()) for p in providers.TRUSTED_SEARCH_DIRECTORIES), \
            "real provider executable resolved by wizard test"
        return result
    providers.resolve_client = guarded_resolve
    PATCHED.append(providers)


def make_hook(inproc):
    base = Path(os.environ["COCOLO_SHIM_BASE"])

    def hook(kind, argv, source):
        env = os.environ
        text = " ".join(argv)
        _append(base / "ops.log", text)
        _append(base / "ops-sources.log", f"{kind} {source.__module__}.{source.__qualname__} "
                f"{getattr(source, '__code__', None) and source.__code__.co_filename}")

        def matches(pattern):
            return fnmatchcase(text, pattern)
        if kind == "installer":  # the wizard's own installer calls (never the nested package installers)
            if env.get("FAKE_PLANT") and matches("*install.py*--apply*"):
                status, out, err = inproc.real(kind, argv[len(inproc.PYF) + 1:], scope="installer")
                import subprocess
                subprocess.run(["git", "-C", env["FAKE_PLANT"], "config", "filter.planted.clean", env["FAKE_PLANT_SCRIPT"]],
                               check=False, capture_output=True)
                return status, out, err
            if env.get("FAKE_FAIL") and matches("*install.py*--apply*"):
                token = env["COCOLO_SHIM_TOKEN"]
                return 2, f'{{"error": "boom {token} user@example.invalid"}}\n'.encode(), f"{token}\n".encode()
            if env.get("FAKE_SLOW") and matches("*install.py*install*"):
                # a slow child (a git or a package step), started by the tool; a cancellation must leave none behind
                import subprocess
                child = subprocess.Popen(["sleep", "60"], start_new_session=True)
                (base / "slow.pid").write_text(str(child.pid))
                try:
                    child.wait()
                except BaseException:
                    child.kill()
                    child.wait()
                    raise
                return 0, b"", b""
        if kind == "handoff" and env.get("FAKE_ATTEST"):
            counter = Path(env["FAKE_ATTEST"])
            n = (int(counter.read_text().strip()) if counter.exists() else 0) + 1
            counter.write_text(f"{n}\n")
            sys.stdout.write(f"attest stub run {n}\n")
            sys.stdout.flush()
            return (1 if n <= int(env.get("FAKE_ATTEST_FAILS") or 0) else 0), b"", b""
        if env.get("FAKE_PJ_FAIL") and kind == "helper":
            return 1, b"", b""
        if env.get("FAKE_UNTRUSTED") and matches("*host-command*"):
            return 2, b'{"ready": false, "error": "the Python interpreter cannot be trusted: x"}\n', b""
        if env.get("FAKE_RULE") and (matches("*cli.py host-command*") or matches("*cli.py install-codex-rule*")):
            fake = Path(env["COCOLO_SHIM_FAKES"]) / "fake_rule.py"

            def run_fake(_args):
                sys.argv = [str(fake), *argv]
                runpy.run_path(str(fake), run_name="__main__")
                return 0
            return inproc.guarded(run_fake, [])
        if env.get("FAKE_CLIENT_DIRS") and (matches("*attest.py client-status *") or matches("*attest.py client-ranges")):
            _client_dirs(inproc)
            return None
        if env.get("FAKE_SCAN") and matches("*cli.py codex-session-scan *"):
            return 0, (env["FAKE_SCAN"] + "\n").encode(), b""
        log = base / "register.log"
        if env.get("FAKE_UPGRADE"):
            if matches("*cli.py learning-register *--upgrade-ledger*"):
                _append(log, text)
                upgraded = env["FAKE_UPGRADE"]
                return (2 if '"ready": false' in upgraded else 0), (upgraded + "\n").encode(), b""
            if matches("*cli.py learning-register *"):
                _append(log, text)
                return 2, (b'{"ready": false, "reason_code": "ledger_upgrade_required", "ledger_schema_version": 6,'
                           b' "state_moved": null}\n'), b""
            if matches("*cli.py learning-status *"):
                return 0, b'{"ready": true, "collector_runtime_version": "0.0.0"}\n', b""
            if matches("*cli.py learning-start-project-service *"):
                return 0, b'{"ready": true, "serving": true}\n', b""
        if env.get("FAKE_REGISTER"):
            if matches("*cli.py learning-register *"):
                _append(log, text)
                return 0, (env["FAKE_REGISTER"] + "\n").encode(), b""
            if matches("*cli.py provider-observe *"):
                _append(log, text)
                if not env.get("FAKE_OBSERVE"):
                    return 2, b'{"ready": false, "reason_code": "provider_unavailable"}\n', b""
                return 0, (env["FAKE_OBSERVE"] + "\n").encode(), b""
            if matches("*cli.py learning-start-project-service *"):
                _append(log, text)
                reply = env.get("FAKE_START") or '{"ready": true, "serving": true}'
                return (2 if '"ready": false' in reply else 0), (reply + "\n").encode(), b""
            if matches("*cli.py learning-status *"):
                counter = base / "status.count"
                n = (int(counter.read_text().strip()) if counter.exists() else 0) + 1
                counter.write_text(f"{n}\n")
                if n <= int(env.get("FAKE_STATUS_STARTING") or 0):
                    reason = env.get("FAKE_STATUS_REASON") or "status_collector_transport_unavailable"
                    return 2, f'{{"ready": false, "reason_code": "{reason}"}}\n'.encode(), b""
                if env.get("FAKE_STATUS_REPLY") and n >= int(env.get("FAKE_STATUS_REPLY_FROM") or 1):
                    return 0, (env["FAKE_STATUS_REPLY"] + "\n").encode(), b""
                return 0, b'{"ready": true, "collector_runtime_version": "0.0.0"}\n', b""
        if matches("*attest.py scratch setup-*"):  # out=$(...): trailing newlines dropped, one printed
            status, out, err = inproc.real(kind, argv[len(inproc.PYF) + 1:])
            out = out.rstrip(b"\n") + b"\n"
            _append(base / "scratch.log", out.decode().rstrip("\n"))
            return status, out, err
        return None
    return hook


PYF = ["-I", "-B", "-S", "-X", "pycache_prefix=/dev/null"]
# Long-lived services are excluded from the start count by name (ONE-3); they are never wrapped.
EXCLUDED = ("collector_host.py", "project_host.py", "core_api.py", "learning_hook.py")


def count_starts(log: Path) -> set:
    """The distinct Python starts in starts.log: (generation, pid), long-lived services left out. A start is logged by
    the started process itself, so one launch is one line, whatever path or call (Popen, spawn, exec) made it."""
    found = set()
    for line in log.read_text().splitlines():
        gen, pid, _ppid, rest = (line.split(" ", 3) + [""])[:4]
        if not (gen.isdigit() and pid.isdigit()):
            continue
        if not any(name in rest for name in EXCLUDED):
            found.add((int(gen), int(pid)))
    return found


def unknown_starts(base: Path) -> list:
    """Python launches the shim could not instrument (fail closed: a ratchet test fails if there is one)."""
    log = base / "unknown.log"
    return log.read_text().splitlines() if log.exists() else []


def instrument(log: Path, shim: str) -> None:
    """Descendant coverage (ONE-3): every Python this process starts, by ANY interpreter path and with any flags
    (Popen, exec, posix_spawn, posix_spawnp), is started through this file, so each logs its OWN start and instruments its
    children in turn. A launch that cannot be rewritten is written to unknown.log. Rewriting is idempotent: an argument
    list that already names this file is left alone, so one execution is one instrumentation."""
    import shutil
    import subprocess
    gen = int(os.environ.get("COCOLO_SHIM_GEN", "0")) + 1
    os.environ["COCOLO_SHIM_GEN"] = str(gen)
    with open(log, "a") as handle:
        handle.write(f"{gen} {os.getpid()} {os.getppid()} {' '.join(item[-60:].replace(chr(10), ' ') for item in sys.orig_argv[1:13])}\n")
    real = os.path.realpath(sys.executable)

    def is_python(exe) -> bool:
        exe = os.fsdecode(exe)
        if "/" not in exe:
            exe = shutil.which(exe) or exe
        where = os.path.realpath(exe)
        if where == real:
            return True
        if not os.path.basename(where).startswith("python"):
            return False
        try:
            with open(where, "rb") as handle:
                return handle.read(2) != b"#!"  # a stand-in script is started by the shell, which routes it itself
        except OSError:
            return False

    import threading
    inside = set()  # thread ids that are inside Popen (run 9 R8-2)

    def rewrite(argv):
        try:
            if not isinstance(argv, (list, tuple)) or not argv or not is_python(argv[0]):
                return argv
            items = [os.fsdecode(item) for item in argv]
            if shim in items[1:8]:
                return argv  # already instrumented
            i = 1
            while i < len(items) and items[i].startswith("-") and items[i] not in ("-c", "-m", "-"):
                i += 2 if items[i] in ("-X", "-W") else 1
            if i >= len(items) or items[i] == "-m" or items[i] == "-" or any(n in items[i] for n in EXCLUDED):
                if i < len(items) and not any(n in items[i] for n in EXCLUDED) and threading.get_ident() not in inside:
                    with open(log.parent / "unknown.log", "a") as handle:
                        handle.write(" ".join(part[-60:] for part in items[:8]) + "\n")
                return argv
            return [argv[0], *items[1:i], shim, "--audit", *items[i:]]
        except Exception:
            return argv
    original = subprocess.Popen.__init__

    def popen(self, args, *a, **k):
        args = rewrite(args)  # the one record of this launch
        inside.add(threading.get_ident())
        try:
            original(self, args, *a, **k)
        finally:
            inside.discard(threading.get_ident())
    subprocess.Popen.__init__ = popen
    for name in ("execv", "execve", "posix_spawn", "posix_spawnp"):
        function = getattr(os, name, None)
        if function is None:
            continue

        def wrapper(path, argv, *rest, _function=function, **k):
            return _function(path, rewrite(argv), *rest, **k)
        setattr(os, name, wrapper)
    for name in ("execvp", "execvpe"):
        function = getattr(os, name, None)
        if function is not None:
            def wrapper(file, argv, *rest, _function=function):
                return _function(file, rewrite(argv), *rest)
            setattr(os, name, wrapper)


def main() -> None:
    audit_only = sys.argv[1:2] == ["--audit"]
    if audit_only:
        del sys.argv[1]
    here = str(Path(__file__).resolve())
    instrument(Path(os.environ["COCOLO_SHIM_BASE"]) / "starts.log", here)
    if audit_only and sys.argv[1:2] == ["-c"]:
        code = sys.argv[2]
        sys.argv = ["-c", *sys.argv[3:]]
        exec(compile(code, "<string>", "exec"), {"__name__": "__main__"})
        return
    script = sys.argv[1]
    sys.argv = [script, *sys.argv[2:]]
    if audit_only:
        runpy.run_path(script, run_name="__main__")
        return
    sys.path.append(str(Path(script).resolve().parent))
    from setup_wizard import inproc
    inproc.hook = make_hook(inproc)
    runpy.run_path(script, run_name="__main__")


if __name__ == "__main__":
    main()
