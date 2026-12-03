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


def audit_launches(log: Path) -> None:
    """Descendant coverage (ONE-3): an audit hook sees only its own process, so every process the stand-in python3
    starts through this file logs the Python launches it makes itself, by ANY interpreter path (argument text only)."""
    def hook(event, args):
        if event == "subprocess.Popen":
            exe, argv = args[0], args[1]
        elif event in ("os.posix_spawn", "os.exec"):
            exe, argv = args[0], args[1]
        else:
            return
        exe = os.fsdecode(exe)
        name = os.path.basename(exe)
        if name.startswith("python") or os.path.realpath(exe) in (os.path.realpath(sys.executable),
                                                                 os.path.realpath(getattr(sys, '_base_executable', sys.executable))):
            with open(log, "a") as handle:
                handle.write(f"{os.getpid()} {event} {exe} {' '.join(os.fsdecode(item)[-60:] for item in argv[1:13])}\n")
    sys.addaudithook(hook)


def main() -> None:
    audit_only = sys.argv[1:2] == ["--audit"]
    if audit_only:
        del sys.argv[1]
    script = sys.argv[1]
    sys.argv = [script, *sys.argv[2:]]
    audit_launches(Path(os.environ["COCOLO_SHIM_BASE"]) / "launches.log")
    if audit_only:
        runpy.run_path(script, run_name="__main__")
        return
    sys.path.append(str(Path(script).resolve().parent))
    from setup_wizard import inproc
    inproc.hook = make_hook(inproc)
    runpy.run_path(script, run_name="__main__")


if __name__ == "__main__":
    main()
