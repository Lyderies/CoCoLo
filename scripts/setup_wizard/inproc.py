"""ONE-4, ONE-6, ONE-9a: the owner tools, this clone's CLI operations and the path helper, run INSIDE the wizard's own
Python instead of as one Python start each.

Every call keeps the signature and the reply of the process it replaces (arguments in, exit status, standard output
and standard error out). One wrapper (`guarded`) isolates a call: streams, standard input, working folder, environment,
umask, argument list and signal handlers are saved and put back, a tool's SystemExit becomes its exit status, and the
wizard's cancellation (SIGINT, SIGTERM, SIGHUP) is kept for the whole call: it is latched, so a tool that swallows the
interruption still cannot return normally, and no other step runs. No file or database I/O at import time."""

import contextlib
import io
import os
import signal
import sys
import threading
import traceback
from pathlib import Path
from types import SimpleNamespace

from . import effects
from .terminal import Stop

CLONE = effects.CLONE
ORCH_DIR = CLONE / "packages" / "codex-agents" / "native-package" / ".codex" / "orchestration"
CLONE_CLI = ORCH_DIR / "cli.py"
ATTEST = CLONE / "scripts" / "attest.py"
WIZARD = CLONE / "scripts" / "setup-wizard.py"
PYF = ["-I", "-B", "-S", "-X", "pycache_prefix=/dev/null"]
# The only CLI commands that run in-process. `learning-serve` replaces its process (os.execv): never here.
CLI_OPS = frozenset({
    "learning-register", "learning-status", "learning-start-project-service", "learning-update-check",
    "learning-update-takeover", "provider-observe", "codex-session-scan", "host-command", "install-codex-rule"})
CANCEL_SIGNALS = tuple(getattr(signal, name) for name in ("SIGINT", "SIGTERM", "SIGHUP") if hasattr(signal, name))
# Test observer (None in production): hook(kind, argv, source) -> None (run for real) or (status, stdout, stderr).
# `argv` is the argument text the replaced process had after the interpreter (flags first); `source` the callable.
hook = None
_CLI: list = []


def observer_argv(kind: str, args) -> list[str]:
    """The argument list the replaced process would have had after the interpreter."""
    script = {"cli": str(CLONE_CLI), "tool": str(ATTEST)}.get(kind)
    if kind == "helper":
        return [*PYF, str(WIZARD), "--helper", *args]
    return [*PYF, script, *args]


def _status(code) -> int:
    """`sys.exit(code)` as a process reports it."""
    if code is None:
        return 0
    if isinstance(code, int):
        return code & 0xFF
    print(code, file=sys.stderr)
    return 1


def _redirect(out_path, err_path):
    """Descriptors 0, 1 and 2 to nothing, the output file and the error file; returns the saved copies and the
    stream objects that now write to them."""
    saved, streams = [], []
    for number, path in ((0, os.devnull), (1, out_path), (2, err_path)):
        flags = os.O_RDONLY if number == 0 else os.O_WRONLY | os.O_CREAT | os.O_TRUNC
        fd = os.open(path, flags, 0o600)
        if number == 1:
            sys.stdout.flush()
        elif number == 2:
            sys.stderr.flush()
        saved.append((number, os.dup(number)))
        os.dup2(fd, number)
        os.close(fd)
    streams.append(open(os.devnull, encoding="utf-8"))  # noqa: SIM115
    for number in (1, 2):
        streams.append(open(number, "w", encoding="utf-8", errors="surrogateescape", closefd=False))  # noqa: SIM115
    return saved, streams


def guarded(function, args, *, out_path=None, err_path=None, environ=None, patches=()) -> tuple[int, bytes, bytes]:
    """function(args) as `sys.exit(function(args))` in a process of its own: (status, stdout, stderr).
    Output goes to the two files when given (also at descriptor level, so a program the call starts writes there
    as it did before), else to memory. Stop and KeyboardInterrupt propagate; a cancellation that arrived during the
    call is raised again after it even when the tool caught it (ONE-9a). `patches` are (object, name, value)
    replaced for the call only."""
    main_thread = threading.current_thread() is threading.main_thread()
    umask = os.umask(0)
    os.umask(umask)
    saved = SimpleNamespace(env=dict(os.environ), cwd=os.getcwd(), argv=list(sys.argv), path=list(sys.path),
                            streams=(sys.stdin, sys.stdout, sys.stderr))
    handlers, latched = {}, []
    if main_thread:
        for number in CANCEL_SIGNALS:
            previous = signal.getsignal(number)
            handlers[number] = previous
            if callable(previous):
                def latch(signum, frame, previous=previous):
                    latched.append(signum)
                    previous(signum, frame)
                signal.signal(number, latch)
    undo = [(target, name, getattr(target, name)) for target, name, _ in patches]
    for target, name, value in patches:
        setattr(target, name, value)
    copies, memory = [], None
    try:
        if out_path is not None:
            copies, streams = _redirect(out_path, err_path)
            sys.stdin, sys.stdout, sys.stderr = streams
        else:
            memory = (io.BytesIO(), io.BytesIO())
            sys.stdin = io.StringIO("")
            sys.stdout = io.TextIOWrapper(memory[0], encoding="utf-8", errors="surrogateescape", write_through=True)
            sys.stderr = io.TextIOWrapper(memory[1], encoding="utf-8", errors="surrogateescape", write_through=True)
        os.environ.update(environ or {})
        try:
            status = _status(function(list(args)))
        except SystemExit as leave:
            status = _status(leave.code)
        except Exception as error:
            if isinstance(error, Stop):
                raise
            traceback.print_exc()
            status = 1
        for stream in (sys.stdout, sys.stderr):
            with contextlib.suppress(Exception):
                stream.flush()
        if memory is not None:
            captured = (memory[0].getvalue(), memory[1].getvalue())
    finally:
        for stream in (sys.stdin, sys.stdout, sys.stderr):
            if stream not in saved.streams:
                with contextlib.suppress(Exception):
                    stream.flush()
        for number, copy in copies:
            os.dup2(copy, number)
            os.close(copy)
        for stream in (sys.stdin, sys.stdout, sys.stderr):
            if stream not in saved.streams and memory is None:
                with contextlib.suppress(Exception):
                    stream.close()
        sys.stdin, sys.stdout, sys.stderr = saved.streams
        for target, name, value in undo:
            setattr(target, name, value)
        for number, previous in handlers.items():
            signal.signal(number, previous)
        os.environ.clear()
        os.environ.update(saved.env)
        os.chdir(saved.cwd)
        os.umask(umask)
        sys.argv[:] = saved.argv
        sys.path[:] = saved.path
        if _CLI and str(ORCH_DIR) not in sys.path:
            sys.path.append(str(ORCH_DIR))  # lazy imports of the loaded CLI keep working in later calls
    for number in latched:  # a cancellation that the tool swallowed
        handlers[number](number, None)
    if memory is not None:
        return status, captured[0], captured[1]
    return status, Path(out_path).read_bytes(), Path(err_path).read_bytes()


def _cli_main(args):
    if not _CLI:
        import importlib.util
        spec = importlib.util.spec_from_file_location("cocolo_clone_cli", CLONE_CLI)
        module = importlib.util.module_from_spec(spec)
        sys.modules["cocolo_clone_cli"] = module
        try:
            spec.loader.exec_module(module)  # a refusal at load (SystemExit) is the call's reply
        except BaseException:
            sys.modules.pop("cocolo_clone_cli", None)
            raise
        _CLI.append(module)
    sys.argv = [str(CLONE_CLI), *args]
    return _CLI[0].main()


def _paths_helper(args):
    """setup-wizard.py `--helper paths` (the one helper the wizard itself runs): NUL-separated paths to commit."""
    import json
    if len(args) != 5 or args[0] != "paths":
        print("unknown helper", file=sys.stderr)
        return 2
    try:
        planned = [item.decode("utf-8") for item in Path(args[3]).read_bytes().split(b"\0") if item]
    except (OSError, UnicodeDecodeError):
        return 3
    try:
        with open(args[1], encoding="utf-8") as handle:
            applied = json.load(handle)
    except Exception:
        applied = None
    try:
        items = effects.commit_candidates(args[2], applied or {}, planned)
    except effects.EffectRefused as exc:
        return 3 if "unsafe" in str(exc) else 4
    sys.stdout.buffer.write(b"".join(item.encode("utf-8", "surrogateescape") + b"\0" for item in items))
    return 0


def _source(kind: str):
    if kind == "tool":
        return effects.attest().owner_tool
    if kind == "helper":
        return _paths_helper
    return _cli_main


def execute(kind: str, args, *, out_path=None, err_path=None, environ=None) -> tuple[int, bytes, bytes]:
    """One in-process operation: kind "cli" (this clone's cli.py), "tool" (attest.py owner_tool) or "helper"
    (the path helper). The test observer sees the argument text and the callable first."""
    args = [str(item) for item in args]
    if kind == "cli" and (not args or args[0] not in CLI_OPS):
        raise ValueError("not an operation that runs in the wizard's own process")
    if kind == "helper" and args[:1] != ["paths"]:
        raise ValueError("not an operation that runs in the wizard's own process")
    if hook is not None:
        replaced = hook(kind, observer_argv(kind, args), _source(kind))
        if replaced is not None:
            if out_path is not None:
                Path(out_path).write_bytes(replaced[1])
                Path(err_path).write_bytes(replaced[2])
            return replaced
    return real(kind, args, out_path=out_path, err_path=err_path, environ=environ)


def real(kind: str, args, *, out_path=None, err_path=None, environ=None) -> tuple[int, bytes, bytes]:
    """The operation itself, never the observer's stand-in."""
    args = [str(item) for item in args]
    function = _source(kind)
    patches = ()
    if kind == "tool":  # attest's own signal handlers would replace the wizard's: never during a call (ONE-9a)
        attest = effects.attest()
        patches = ((attest, "_install_handlers", lambda: {}), (attest, "_restore_handlers", lambda previous: None))
    return guarded(function, args, out_path=out_path, err_path=err_path, environ=environ, patches=patches)
